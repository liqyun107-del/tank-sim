"""Command-line simulation, replay, and reproducible trial grids."""
from __future__ import annotations

import argparse
import copy
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import yaml

from tanksim.io.export import clean_json, export_dataset, load_dataset


def _json_write(path: Path, obj: dict | list) -> None:
    path.write_text(json.dumps(clean_json(obj), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _scan(spec: str) -> tuple[str, list]:
    key, separator, values = spec.partition("=")
    if not separator or not key or not values or any(not p for p in key.split(".")):
        raise ValueError("扫描格式应为 source.mismatch.a=0,0.1")
    parsed = [yaml.safe_load(value) for value in values.split(",")]
    if any(isinstance(value, (dict, list)) for value in parsed):
        raise ValueError("扫描仅接受逗号分隔的标量值")
    return key, parsed


def _set_path(config: dict, dotted: str, value) -> None:
    parts, current = dotted.split("."), config
    for part in parts[:-1]:
        if part not in current:
            current[part] = {}
        if not isinstance(current[part], dict):
            raise ValueError(f"扫描路径 {dotted} 的 {part} 不是对象")
        current = current[part]
    current[parts[-1]] = value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tanksim", description="四水箱跨尺度本地仿真：校验、生成、重放与批量试验")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="校验配置并输出解析配置")
    validate.add_argument("config")
    run = sub.add_parser("run", help="按配置生成数据")
    run.add_argument("config")
    run.add_argument("-o", "--output", required=True, help=".json/.npz/.mat/.csv")
    replay = sub.add_parser("replay", help="从数据内保存的配置重放")
    replay.add_argument("dataset")
    replay.add_argument("-o", "--output", required=True)
    batch = sub.add_parser("batch", help="多个种子及参数网格；每次保存质量报告")
    batch.add_argument("config")
    batch.add_argument("--seeds", required=True, help="例如 1,2,3")
    batch.add_argument("--scan", action="append", default=[], help="可重复：source.mismatch.a=0,0.1")
    batch.add_argument("-o", "--output", required=True, help="新结果目录")
    return parser


def _batch(args) -> int:
    from tanksim.config import load_config
    from tanksim.sim.runner import Runner

    base = load_config(args.config)
    seeds = [int(value) for value in args.seeds.split(",")]
    if not seeds or any(seed < 0 for seed in seeds):
        raise ValueError("种子须为非负整数")
    scans = [_scan(spec) for spec in args.scan]
    if len({key for key, _ in scans}) != len(scans):
        raise ValueError("扫描路径不能重复")
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("批量输出目录必须为空，避免覆盖已有试验")
    output.mkdir(parents=True, exist_ok=True)
    jobs = []
    combinations = list(itertools.product(*(values for _, values in scans)))
    for values in combinations:
        for seed in seeds:
            trial_id = len(jobs)
            jobs.append({"trial_id": trial_id, "seed": seed, "parameters": dict(zip((key for key, _ in scans), values))})
    _json_write(output / "manifest.json", {"schema_version": 2, "base_config": base, "jobs": jobs})
    results = []
    for job in jobs:
        config = copy.deepcopy(base)
        config["seed"], config["trial_id"] = job["seed"], job["trial_id"]
        for key, value in job["parameters"].items():
            _set_path(config, key, value)
        try:
            resolved = load_config(config)
            dataset = Runner(resolved).run()
            name = f"trial_{job['trial_id']:04d}_seed_{job['seed']}.npz"
            export_dataset(dataset, output / name)
            results.append({**job, "status": "passed", "file": name, "quality": dataset["quality"]})
        except Exception as exc:
            # A failed parameter combination is part of the experiment record.
            results.append({**job, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "config": config})
        _json_write(output / "index.json", results)
    passed = sum(row["status"] == "passed" for row in results)
    print(json.dumps({"passed": passed, "total": len(results), "index": str(output / "index.json")}, ensure_ascii=False))
    return 0 if passed == len(results) else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        from tanksim.config import load_config
        from tanksim.sim.runner import Runner

        if args.command == "validate":
            resolved = load_config(args.config)
            # Initialization also validates model-dependent steady states/lifts.
            Runner(resolved)
            print(json.dumps(clean_json(resolved), ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        if args.command == "batch":
            return _batch(args)
        previous = None
        if args.command == "replay":
            previous = load_dataset(args.dataset)
            config = previous["meta"].get("config", previous["meta"].get("resolved_config"))
            if config is None:
                raise ValueError("数据中缺少 meta.config，无法重放")
        else:
            config = args.config
        runner = Runner(load_config(config))
        if previous is None:
            dataset = runner.run()
        else:
            # A paused export is a prefix, not a request to finish the original run.
            count = len(previous["data"]["t"])
            if count < 1:
                raise ValueError("无法重放没有初始状态的数据")
            runner.step(count - 1)
            dataset = runner.dataset()
            if not np.array_equal(dataset["data"]["t"], previous["data"]["t"]):
                raise ValueError("保存的时间轴与配置不一致，无法精确重放")
        destination = export_dataset(dataset, args.output)
        print(json.dumps({"file": str(destination), "quality": clean_json(dataset["quality"])}, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, TypeError, KeyError, OSError, yaml.YAMLError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
