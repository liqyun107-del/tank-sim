import io
import json
import time
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import pytest

from tanksim.io.export import load_dataset
from tanksim.server.app import create_app
from tanksim.sim.runner import Runner


CONFIG = {"duration": .5, "dt": .05, "fine_period": .1, "coarse_period": .05, "seed": 41,
          "process": {"mode": "diffusion", "target_sigma": [.01]*4}}


@pytest.fixture
def service():
    app = create_app(CONFIG, background=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield app.state.owner, client


def command(client, run_id, action, **kwargs):
    return client.post("/api/control", json={"run_id": run_id, "action": action, **kwargs})


def test_health_config_model_and_strict_json(service):
    owner, client = service
    assert client.get("/api/health").json()["app"] == "tanksim"
    assert client.get("/api/config").json()["seed"] == 41
    assert len(client.get("/api/model").json()["Pi"]) == 2
    assert len(client.get("/api/presets").json()["items"]) >= 2
    raw = client.get("/api/state").text
    state = json.loads(raw, parse_constant=lambda value: pytest.fail(value))
    assert state["status"] == "paused"
    assert state["latest"]["fine_observation"][2:] == [None, None]


def test_web_default_excites_both_pumps_moves_levels_and_replays():
    app = create_app(background=False)
    owner = app.state.owner
    with TestClient(app, base_url="http://127.0.0.1") as client:
        config = client.get("/api/config").json()
        presets = client.get("/api/presets").json()["items"]
        p_minus = next(p["config"] for p in presets if p["id"] == "p_minus")
        assert config["initial"] == "steady"
        assert [inp["kind"] for inp in config["inputs"]] == ["prbs", "prbs"]
        assert config["inputs"] == p_minus["inputs"]
        assert command(client, owner.run_id, "run").status_code == 200
        while owner.status == "running":
            owner.advance(64)
        data = owner.runner.dataset()["data"]
        u = data["u_target"]
        # Both pumps must actually switch during the initial default run;
        # different amplitudes alone would not establish independent excitation.
        assert np.all(np.ptp(u, axis=0) > 0)
        assert np.linalg.matrix_rank(u - u.mean(axis=0)) == 2
        assert np.all((u >= 0) & (u <= config["params"]["v_max"]))
        first_ten_seconds = data["target_state"][data["t"] <= 10]
        assert np.max(np.abs(first_ten_seconds - first_ten_seconds[0])) > .1
        replay = Runner(config).run()["data"]
        for key, value in data.items():
            np.testing.assert_array_equal(value, replay[key], err_msg=key)


def test_explicit_constant_input_still_preserves_steady_state():
    config = {"duration": 10, "inputs": [{"kind": "constant", "bias": 3.0}] * 2}
    data = Runner(config).run()["data"]
    np.testing.assert_array_equal(data["u_target"], np.full_like(data["u_target"], 3.0))
    np.testing.assert_allclose(data["target_state"], np.broadcast_to(data["target_state"][0], data["target_state"].shape), atol=1e-12, rtol=0)


def test_single_step_pause_resume_and_offline_identity(service):
    owner, client = service
    run_id = owner.run_id
    assert command(client, run_id, "step").status_code == 200
    assert owner.runner.tick == 1
    assert command(client, run_id, "run").status_code == 200
    owner.advance(3)
    assert command(client, run_id, "step").status_code == 409
    assert command(client, run_id, "pause").json()["status"] == "paused"
    before = owner.runner.tick
    assert owner.advance(64) == 0
    assert owner.runner.tick == before
    command(client, run_id, "run")
    owner.advance(64)
    assert owner.status == "completed"
    expected = Runner(CONFIG).run()
    for key, actual in owner.runner.dataset()["data"].items():
        np.testing.assert_array_equal(actual, expected["data"][key])
    assert command(client, run_id, "run").status_code == 409


@pytest.mark.parametrize("speed", [1, 200])
def test_speed_does_not_change_trajectory(service, speed):
    owner, client = service
    assert command(client, owner.run_id, "speed", speed=speed).status_code == 200
    command(client, owner.run_id, "run")
    owner.advance(64)
    np.testing.assert_array_equal(owner.runner.dataset()["data"]["target_state"], Runner(CONFIG).run()["data"]["target_state"])


def test_batch_bounded_blocks_and_reset_stale_commands(service):
    owner, client = service
    old = owner.run_id
    assert command(client, old, "batch", steps=3).json()["status"] == "running"
    assert owner.advance(10000) == 3
    assert owner.status == "paused"
    assert owner.runner.tick == 3
    response = client.post("/api/reset", json={"config": CONFIG, "run_id": old})
    new = response.json()["run_id"]
    assert new != old
    assert client.post("/api/reset", json={"config": CONFIG, "run_id": old}).status_code == 409
    assert owner.run_id == new
    assert command(client, old, "step").status_code == 409
    assert client.get("/api/export", params={"format": "json", "run_id": old}).status_code == 409
    assert client.post("/api/event", json={"run_id": old, "set": {"gamma": [.6, .6]}}).status_code == 409


def test_online_event_uses_next_tick_and_replays(service):
    owner, client = service
    command(client, owner.run_id, "step")
    response = client.post("/api/event", json={"run_id": owner.run_id, "set": {"gamma": [.6, .7]}})
    assert response.status_code == 200
    assert response.json()["event"]["time"] == .1
    command(client, owner.run_id, "run")
    owner.advance(64)
    replay = Runner(client.get("/api/config").json()).run()
    for key, value in owner.runner.dataset()["data"].items():
        np.testing.assert_array_equal(value, replay["data"][key])
    current = client.get("/api/model").json()
    assert current["target"]["params"]["gamma"] == [.6, .7]
    assert np.max(np.abs(current["target"]["linear"]["f_ref"])) > 0
    assert owner.runner.dataset()["model"]["target"]["params"]["gamma"] == [.7, .6]


@pytest.mark.parametrize("fmt", ["json", "npz", "mat", "csv"])
def test_export_snapshot_and_csv_companion(service, tmp_path, fmt):
    owner, client = service
    command(client, owner.run_id, "step")
    response = client.get("/api/export", params={"format": fmt, "run_id": owner.run_id})
    assert response.status_code == 200
    if fmt == "csv":
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert set(archive.namelist()) == {"data.csv", "data.meta.json"}
            archive.extractall(tmp_path)
        path = tmp_path / "data.csv"
    else:
        path = tmp_path / f"data.{fmt}"
        path.write_bytes(response.content)
    data = load_dataset(path)
    assert data["meta"]["complete"] is False
    assert data["data"]["t"].shape == (2,)
    np.testing.assert_array_equal(data["data"]["target_state"][-1], owner.runner.x)


def test_snapshot_window_limit_and_full_data_retention(service):
    owner, client = service
    command(client, owner.run_id, "run")
    owner.advance(64)
    state = client.get("/api/state", params={"window": .2, "limit": 3}).json()
    assert len(state["tail"]["t"]) == 3
    assert state["tail"]["t"][0] >= .3 - 1e-12
    assert state["tail"]["t"][-1] == .5
    assert state["total_records"] == len(owner.runner.rows) == 11
    all_state = client.get("/api/state", params={"window": 0, "limit": 3}).json()
    assert all_state["tail"]["t"][0] == 0
    assert all_state["display_decimated"]


def test_websocket_multiclient_disconnect_does_not_drop_data(service):
    owner, client = service
    with client.websocket_connect("ws://127.0.0.1/ws?window=0&limit=2") as first:
        with client.websocket_connect("ws://127.0.0.1/ws?window=0&limit=2") as second:
            assert first.receive_json()["run_id"] == second.receive_json()["run_id"] == owner.run_id
            command(client, owner.run_id, "run")
            owner.advance(3)
    owner.advance(64)
    assert owner.status == "completed"
    assert len(owner.runner.rows) == 11


def test_origin_host_and_invalid_command_rejections(service):
    owner, client = service
    assert client.post("/api/reset", json={"config": CONFIG}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/health", headers={"Origin": "http://127.0.0.1"}).status_code == 200
    assert command(client, owner.run_id, "speed", speed=201).status_code == 422
    assert command(client, owner.run_id, "batch", steps=True).status_code == 422
    assert command(client, owner.run_id, "step", steps=True).status_code == 422
    assert client.post("/api/reset", json={"config": {"source": None}, "run_id": owner.run_id}).status_code == 422
    assert client.post("/api/event", json={"run_id": owner.run_id, "set": []}).status_code == 422
    assert client.post("/api/event", json={"run_id": owner.run_id, "set": {"gamma": {}}}).status_code == 422
    assert client.post("/api/event", json={"run_id": owner.run_id, "domain": "source", "set": {"gamma": [.6, .7]}}).status_code == 422
    assert client.get("/api/state?limit=1001").status_code == 422


def test_real_background_worker_starts_and_stops():
    app = create_app({**CONFIG, "duration": .1}, background=True)
    owner = app.state.owner
    with TestClient(app, base_url="http://127.0.0.1") as client:
        command(client, owner.run_id, "speed", speed=200)
        command(client, owner.run_id, "run")
        deadline = time.monotonic() + 2
        while owner.status != "completed" and time.monotonic() < deadline:
            time.sleep(.01)
        assert owner.status == "completed"
        assert len(owner.runner.rows) == 3
    assert not owner.worker.is_alive()


def test_step_error_enters_error_state_and_blocks_more_steps(service, monkeypatch):
    owner, client = service
    command(client, owner.run_id, "step")
    before = owner.runner.dataset()

    def fail(*args, **kwargs):
        raise RuntimeError("模拟积分错误")

    # Fail after integration changed x/t but before the next row is committed.
    monkeypatch.setattr(owner.runner, "_record", fail)
    response = command(client, owner.run_id, "step")
    assert response.status_code == 200
    assert response.json()["status"] == "error"
    assert "模拟积分错误" in response.json()["error"]
    assert command(client, owner.run_id, "step").status_code == 409
    exported = client.get("/api/export", params={"format": "json", "run_id": owner.run_id}).json()
    assert exported["meta"]["recorded_until"] == exported["data"]["t"][-1] == .05
    assert exported["meta"]["complete"] is False
    assert "模拟积分错误" in exported["meta"]["failure"]
    np.testing.assert_array_equal(exported["data"]["target_state"], before["data"]["target_state"])
    np.testing.assert_array_equal(response.json()["latest"]["target_state"], before["data"]["target_state"][-1])
    assert response.json()["t"] == exported["meta"]["recorded_until"]
