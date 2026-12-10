"""One lossless numeric dataset contract, with four portable representations."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np
from scipy.io import loadmat, savemat


FORMATS = ("json", "npz", "mat", "csv")


def clean_json(obj: Any) -> Any:
    """Return a strict-JSON value; missing numeric data are null, never NaN."""
    if isinstance(obj, np.ndarray):
        return clean_json(obj.tolist())
    if isinstance(obj, np.generic):
        return clean_json(obj.item())
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    if isinstance(obj, complex):
        return clean_json(obj.real) if obj.imag == 0 else {"real": obj.real, "imag": obj.imag}
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _dumps(obj: Any) -> str:
    return json.dumps(clean_json(obj), ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _bad_constant(value: str) -> None:
    raise ValueError(f"非法 JSON 数值: {value}")


def _loads(value: str) -> Any:
    return json.loads(value, parse_constant=_bad_constant)


def _prepare(dataset: dict) -> tuple[dict, dict[str, np.ndarray]]:
    if dataset.get("schema_version") != 2:
        raise ValueError("仅支持 Dataset schema_version=2")
    arrays = {k: np.asarray(v) for k, v in dataset["data"].items()}
    if "t" not in arrays or arrays["t"].ndim != 1:
        raise ValueError("数据必须含一维公共时间轴 t")
    n = len(arrays["t"])
    for key, arr in arrays.items():
        if not arr.ndim or arr.shape[0] != n:
            raise ValueError(f"数组 {key} 第一维必须等于公共时间轴长度")
        if arr.dtype.kind not in "bifu":
            raise ValueError(f"数组 {key} 必须为布尔、整数或浮点类型")
        if arr.dtype.kind == "f" and np.isinf(arr).any():
            raise ValueError(f"数组 {key} 不能含无穷大；缺失值请用 NaN")
    envelope = clean_json({k: v for k, v in dataset.items() if k != "data"})
    envelope["array_schema"] = {
        k: {"shape": list(a.shape), "dtype": a.dtype.str}
        for k, a in arrays.items()
    }
    return envelope, arrays


def _restore(envelope: dict, values: dict) -> dict:
    if envelope.get("schema_version") != 2:
        raise ValueError("不支持的数据版本")
    descriptors = envelope.pop("array_schema")
    arrays = {}
    for key, spec in descriptors.items():
        dtype = np.dtype(spec["dtype"])
        if dtype.kind not in "bifu":
            raise ValueError("不支持的数据类型")
        arrays[key] = np.asarray(values[key], dtype=dtype).reshape(spec["shape"])
    envelope["data"] = arrays
    _prepare(envelope)
    return envelope


def export_dataset(dataset: dict, path: str | Path, format: str | None = None) -> Path:
    """Write a dataset; CSV always has a required <stem>.meta.json companion."""
    path = Path(path)
    fmt = (format or path.suffix.lstrip(".")).lower()
    if fmt not in FORMATS:
        raise ValueError(f"不支持的格式 {fmt!r}；选择 {FORMATS}")
    envelope, arrays = _prepare(dataset)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        path.write_text(_dumps({**envelope, "data": arrays}), encoding="utf-8")
    elif fmt == "npz":
        # Numbered names avoid clashes with user dataset field names.
        payload = {f"d{i}": a for i, a in enumerate(arrays.values())}
        payload["manifest"] = np.asarray(_dumps(envelope))
        with path.open("wb") as stream:
            np.savez_compressed(stream, **payload)
    elif fmt == "mat":
        payload = {f"d{i}": a for i, a in enumerate(arrays.values())}
        payload["manifest"] = _dumps(envelope)
        savemat(str(path), payload, appendmat=False, do_compression=True, oned_as="column")
    else:
        flat = {k: a.reshape((len(a), int(np.prod(a.shape[1:])))) for k, a in arrays.items()}
        columns = [(key, i) for key, a in flat.items() for i in range(a.shape[1])]
        headers = [key if arrays[key].ndim == 1 else f"{key}[{i}]" for key, i in columns]
        if len(set(headers)) != len(headers):
            raise ValueError("CSV 列名有歧义")
        envelope["csv_columns"] = headers
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(headers)
            for row in range(len(arrays["t"])):
                values = []
                for key, i in columns:
                    value = flat[key][row, i]
                    if arrays[key].dtype.kind == "f":
                        values.append("" if np.isnan(value) else repr(float(value)))
                    elif arrays[key].dtype.kind == "b":
                        values.append(int(value))
                    else:
                        values.append(int(value))
                writer.writerow(values)
        path.with_suffix(".meta.json").write_text(_dumps(envelope), encoding="utf-8")
    return path


def load_dataset(path: str | Path) -> dict:
    """Read any supported export without pickle or implicit NaN JSON extensions."""
    path = Path(path)
    fmt = path.suffix.lstrip(".").lower()
    if fmt == "json":
        envelope = _loads(path.read_text(encoding="utf-8"))
        return _restore(envelope, envelope.pop("data"))
    if fmt == "npz":
        with np.load(path, allow_pickle=False) as payload:
            envelope = _loads(str(payload["manifest"].item()))
            values = {key: payload[f"d{i}"].copy() for i, key in enumerate(envelope["array_schema"])}
        return _restore(envelope, values)
    if fmt == "mat":
        payload = loadmat(path, chars_as_strings=True)
        envelope = _loads(str(payload["manifest"].reshape(-1)[0]))
        values = {key: payload[f"d{i}"] for i, key in enumerate(envelope["array_schema"])}
        return _restore(envelope, values)
    if fmt == "csv":
        envelope = _loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.reader(stream)
            if next(reader) != envelope.pop("csv_columns"):
                raise ValueError("CSV 列与元数据不一致")
            rows = list(reader)
        expected = sum(int(np.prod(spec["shape"][1:])) for spec in envelope["array_schema"].values())
        if any(len(row) != expected for row in rows):
            raise ValueError("CSV 行列数不一致")
        values, col = {}, 0
        for key, spec in envelope["array_schema"].items():
            shape, dtype = spec["shape"], np.dtype(spec["dtype"])
            if len(rows) != shape[0]:
                raise ValueError("CSV 行数与元数据不一致")
            count = int(np.prod(shape[1:]))
            raw = [r[col:col + count] for r in rows]
            if dtype.kind == "f":
                raw = [[np.nan if value == "" else value for value in row] for row in raw]
            elif dtype.kind == "b":
                if any(value not in ("0", "1") for row in raw for value in row):
                    raise ValueError("CSV 布尔值必须为0或1")
                raw = [[value == "1" for value in row] for row in raw]
            values[key] = np.asarray(raw, dtype=dtype).reshape(shape)
            col += count
        return _restore(envelope, values)
    raise ValueError(f"不支持的文件格式: {fmt}")
