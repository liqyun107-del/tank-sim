import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from tanksim.cli import main
from tanksim.io.export import export_dataset, load_dataset


@pytest.fixture
def config_file(tmp_path):
    config = {"duration": .3, "dt": .05, "fine_period": .1, "coarse_period": .15, "seed": 41}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def test_cli_validate_run_and_replay(config_file, tmp_path, capsys):
    assert main(["validate", str(config_file)]) == 0
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["seed"] == 41
    output, replay = tmp_path / "first.npz", tmp_path / "second.json"
    assert main(["run", str(config_file), "-o", str(output)]) == 0
    assert main(["replay", str(output), "-o", str(replay)]) == 0
    first, second = load_dataset(output), load_dataset(replay)
    for key in first["data"]:
        np.testing.assert_array_equal(first["data"][key], second["data"][key])


def test_batch_grid_records_success_and_failure(config_file, tmp_path):
    output = tmp_path / "batch"
    result = main(["batch", str(config_file), "--seeds", "3,7", "--scan", "dt=0.05,-1", "-o", str(output)])
    assert result == 1
    manifest = json.loads((output / "manifest.json").read_text())
    records = json.loads((output / "index.json").read_text())
    assert len(manifest["jobs"]) == len(records) == 4
    assert [row["trial_id"] for row in records] == [0, 1, 2, 3]
    assert [row["status"] for row in records] == ["passed", "passed", "failed", "failed"]
    assert all("quality" in row for row in records[:2])
    assert all("error" in row for row in records[2:])
    first = load_dataset(output / records[0]["file"])
    assert first["meta"]["config"]["trial_id"] == 0
    assert main(["batch", str(config_file), "--seeds", "1", "-o", str(output)]) == 2


def test_invalid_cli_config_returns_error(tmp_path, capsys):
    path = tmp_path / "bad.yaml"
    path.write_text("dt: -1\n", encoding="utf-8")
    assert main(["validate", str(path)]) == 2
    assert "错误" in capsys.readouterr().err


def test_replay_partial_export_keeps_prefix_and_pending_events(config_file, tmp_path):
    from tanksim.config import load_config
    from tanksim.sim.runner import Runner

    config = load_config(config_file)
    config["events"] = [{"time": .25, "set": {"gamma": [.6, .7]}}]
    runner = Runner(config)
    runner.step(2)
    original = runner.dataset()
    assert not original["meta"]["complete"]
    path, replay = tmp_path / "partial.npz", tmp_path / "replay.npz"
    export_dataset(original, path)
    assert main(["replay", str(path), "-o", str(replay)]) == 0
    restored = load_dataset(replay)
    assert not restored["meta"]["complete"]
    assert restored["meta"]["event_log"] == []
    for key, array in original["data"].items():
        np.testing.assert_array_equal(restored["data"][key], array)


def test_yaml_syntax_error_is_readable(tmp_path, capsys):
    path = tmp_path / "bad.yaml"
    path.write_text("duration: [\n", encoding="utf-8")
    assert main(["validate", str(path)]) == 2
    assert "错误" in capsys.readouterr().err


def test_batch_nested_source_mismatch_grid(config_file, tmp_path):
    output = tmp_path / "source_grid"
    assert main([
        "batch", str(config_file), "--seeds", "5,9", "--scan", "source.enabled=true",
        "--scan", "source.mismatch.a=0,0.1", "-o", str(output),
    ]) == 0
    records = json.loads((output / "index.json").read_text())
    assert len(records) == 4
    for record in records:
        data = load_dataset(output / record["file"])
        assert data["data"]["source_state"].shape[1] == 2
        assert data["meta"]["config"]["source"]["mismatch"]["a"] == record["parameters"]["source.mismatch.a"]


def test_replay_rejects_inconsistent_time_axis(config_file, tmp_path, capsys):
    from tanksim.config import load_config
    from tanksim.sim.runner import Runner

    dataset = Runner(load_config(config_file)).run()
    dataset["data"]["t"][-1] += .001
    path = export_dataset(dataset, tmp_path / "inconsistent.npz")
    assert main(["replay", str(path), "-o", str(tmp_path / "out.npz")]) == 2
    assert "时间轴" in capsys.readouterr().err
