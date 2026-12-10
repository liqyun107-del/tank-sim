import json

import numpy as np
import pytest

from tanksim.io.export import clean_json, export_dataset, load_dataset


def example_dataset(n=3):
    return {
        "schema_version": 2,
        "meta": {"config": {"seed": 17}, "中文": "可复现", "units": {"t": "s"}},
        "model": {"Pi": [[.5, 0, .5, 0], [0, .5, 0, .5]]},
        "quality": {"mass_residual": 1e-13},
        "data": {
            "t": np.arange(n, dtype=np.float64) * .1,
            "target_state": np.arange(n * 4, dtype=np.float64).reshape(n, 4) / 7,
            "fine_measurement": np.full((n, 4), np.nan),
            "source_state": np.empty((n, 0)),
            "source_noise": np.arange(n * 2, dtype=np.float32).reshape(n, 2),
            "mask": np.array([[True, False]] * n, dtype=bool).reshape(n, 2),
            "counter": np.arange(n, dtype=np.int64) + 2**53,
            "matrix": np.arange(n * 4, dtype=np.int32).reshape(n, 2, 2),
        },
    }


@pytest.mark.parametrize("fmt", ["json", "npz", "mat", "csv"])
@pytest.mark.parametrize("n", [0, 1, 3])
def test_roundtrip_exact_arrays_and_metadata(tmp_path, fmt, n):
    dataset = example_dataset(n)
    path = export_dataset(dataset, tmp_path / f"data.{fmt}")
    restored = load_dataset(path)
    for key in ("schema_version", "meta", "model", "quality"):
        assert restored[key] == dataset[key]
    for name, expected in dataset["data"].items():
        actual = restored["data"][name]
        assert actual.dtype == expected.dtype
        assert actual.shape == expected.shape
        np.testing.assert_array_equal(actual, expected)


def test_json_is_strict_and_csv_sidecar_required(tmp_path):
    data = example_dataset()
    p = export_dataset(data, tmp_path / "data.json")
    value = json.loads(p.read_text(), parse_constant=lambda x: pytest.fail(x))
    assert value["data"]["fine_measurement"][0] == [None] * 4
    p = export_dataset(data, tmp_path / "data.csv")
    assert p.with_suffix(".meta.json").is_file()
    p.with_suffix(".meta.json").unlink()
    with pytest.raises(FileNotFoundError):
        load_dataset(p)


def test_npz_contains_no_pickle(tmp_path):
    p = export_dataset(example_dataset(), tmp_path / "data.npz")
    with np.load(p, allow_pickle=False) as data:
        for key in data:
            assert data[key].dtype.kind != "O"


def test_invalid_arrays_rejected(tmp_path):
    data = example_dataset()
    data["data"]["bad"] = np.ones((2, 4))
    with pytest.raises(ValueError, match="第一维"):
        export_dataset(data, tmp_path / "bad.json")
    data["data"]["bad"] = np.full((3, 4), np.inf)
    with pytest.raises(ValueError, match="无穷"):
        export_dataset(data, tmp_path / "bad.json")


def test_clean_json_numpy_and_missing():
    assert clean_json({"x": np.array([np.nan, 1.]), "b": np.bool_(True)}) == {"x": [None, 1.], "b": True}


@pytest.mark.parametrize("fmt", ["json", "npz", "mat", "csv"])
def test_full_target_source_contract_roundtrip(tmp_path, fmt):
    from tanksim.sim.runner import Runner

    dataset = Runner({
        "duration": .3,
        "fine_period": .1,
        "coarse_period": .05,
        "initial": "zero",
        "source": {"enabled": True, "initial": "zero", "mismatch": {"a": .1}},
        "process": {"mode": "diffusion", "target_sigma": [.1]*4, "source_sigma": [.1]*2},
        "observation": {"channels": [0, 2], "dropout": .3, "outlier_probability": .2},
        "events": [{"time": .13, "set": {"gamma": [.6, .7]}}],
    }).run()
    restored = load_dataset(export_dataset(dataset, tmp_path / f"actual.{fmt}"))
    assert restored["meta"] == clean_json(dataset["meta"])
    assert restored["model"] == clean_json(dataset["model"])
    assert restored["quality"] == clean_json(dataset["quality"])
    assert restored["data"].keys() == dataset["data"].keys()
    for key, expected in dataset["data"].items():
        np.testing.assert_array_equal(restored["data"][key], expected)
