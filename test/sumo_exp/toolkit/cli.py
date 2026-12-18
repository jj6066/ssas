import argparse
import csv
import json
import shutil
import sys
from pathlib import Path
from engine import Model, compare, folder, match, number, save, simulate, version
from replay import replay

MODES = {
    "traffic_volume": "factor",
    "speed_limit": "speed-kmh",
    "vehicle_mix": "ratio",
    "car_following": "tau",
    "lane_changing": "cooperative",
}
LABELS = {
    "check_environment": "環境與模型檢查",
    "replay_observed": "觀測點重播",
    "run_baseline": "現況自由模擬",
    "compare_observed": "實測速度比較",
    "calibrate_model": "跟車時間候選比較",
    "traffic_volume": "需求倍率",
    "speed_limit": "全路網速限 km/h",
    "vehicle_mix": "車種比例",
    "car_following": "跟車時間 tau 秒",
    "lane_changing": "合作程度 lcCooperative",
    "batch_run": "批次實驗",
    "compare_scenarios": "方案比較",
}


def positive(x):
    return number(x)


def nonnegative(x):
    return number(x, True)


def calibrate(out, rows):
    common = None
    data = []
    for run in rows:
        with (out / run["directory"] / "paired.csv").open(encoding="utf-8-sig") as f:
            values = {
                (r["id"], r["time_s"]): float(r["abs_error_mps"])
                for r in csv.DictReader(f)
                if r["abs_error_mps"]
            }
        common = set(values) if common is None else common.intersection(values)
        data.append(values)
    if not common:
        raise ValueError("無共同樣本，無法校估")
    pairs = sorted(common)
    scores = [
        dict(tau_s=r["value"], mae_mps=sum(v[k] for k in pairs) / len(pairs))
        for v, r in zip(data, rows)
    ]
    save(
        out / "calibration.json",
        dict(
            common=len(common),
            valid=rows[0]["valid"],
            coverage=len(common) / rows[0]["valid"],
            ranked=sorted(scores, key=lambda x: x["mae_mps"]),
        ),
    )
    print("共同樣本", len(common), "僅列候選結果，未通過獨立驗證")


def run(mode, args=None):
    p = argparse.ArgumentParser(description=LABELS[mode])
    p.add_argument(
        "--out", type=Path, default=Path(__file__).resolve().parent / "results"
    )
    if mode == "compare_scenarios":
        p.add_argument("folders", nargs="+", type=Path)
        a = p.parse_args(args)
        if len(a.folders) < 2:
            p.error("至少兩個結果目錄")
        compare(
            [json.loads((d / "summary.json").read_text("utf8")) for d in a.folders],
            folder(a.out, mode),
        )
        return
    p.add_argument("--model", type=Path, required=mode != "check_environment")
    if mode == "check_environment":
        a = p.parse_args(args)
        print(sys.version, version(), "sumo-gui:", shutil.which("sumo-gui"))
        if a.model:
            Model(a.model).ready()
        return
    if mode == "replay_observed":
        p.add_argument("--gui", action="store_true")
        p.add_argument("--start", type=nonnegative)
        p.add_argument("--end", type=nonnegative)
        p.add_argument("--rate", type=positive, default=1)
        a = p.parse_args(args)
        replay(Model(a.model), a.out, a.gui, a.start, a.end, a.rate)
        return
    p.add_argument("--step", required=True, type=positive)
    if mode == "compare_observed":
        p.add_argument("--result", type=Path, required=True)
        a = p.parse_args(args)
        model = Model(a.model)
        model.ready()
        r = json.loads((a.result / "summary.json").read_text("utf8"))
        if (
            r["sha256"] != model.sha
            or r["experiment"] != "run_baseline"
            or r["step_s"] != a.step
        ):
            raise ValueError("請指定同一模型、步長的現況結果")
        out = folder(a.out, mode)
        result = match(model, a.result / "sim.xml", out)
        print(result)
        save(out / "observed.json", dict(source=r, **result))
        return
    batch = mode == "batch_run"
    cal = mode == "calibrate_model"
    if batch or cal:
        p.add_argument("--values", nargs="+", type=nonnegative, required=True)
    if batch:
        p.add_argument("--experiment", choices=list(MODES), required=True)
        p.add_argument("--seeds", nargs="+", type=int, required=True)
    else:
        p.add_argument("--seed", required=True, type=int)
    if not (batch or cal):
        group = p.add_mutually_exclusive_group()
        group.add_argument("--gui", action="store_true")
        group.add_argument("--prepare", action="store_true")
        if mode in MODES:
            p.add_argument(
                "--" + MODES[mode], type=nonnegative, dest="value", required=True
            )
    if batch or mode == "vehicle_mix":
        p.add_argument("--vehicle-type")
    a = p.parse_args(args)
    exp = a.experiment if batch else "car_following" if cal else mode
    seeds = a.seeds if batch else [a.seed]
    values = a.values if batch or cal else [getattr(a, "value", None)]
    target = getattr(a, "vehicle_type", None)
    if bool(target) != (exp == "vehicle_mix"):
        p.error("只有車種實驗需要 --vehicle-type")
    if (
        len(set(values)) != len(values)
        or len(set(seeds)) != len(seeds)
        or min(seeds) < 0
    ):
        p.error("請使用不重複參數及非負、不重複種子")
    if cal and len(values) < 2:
        p.error("至少兩組跟車時間")
    model = Model(a.model)
    model.ready()
    base = folder(a.out, mode) if batch or cal else a.out
    runs = []
    for x in values:
        if x is not None:
            number(x, exp in ("vehicle_mix", "lane_changing"))
        for seed in seeds:
            runs.append(
                simulate(
                    model,
                    exp,
                    x,
                    seed,
                    a.step,
                    getattr(a, "gui", False),
                    base,
                    target,
                    cal,
                    getattr(a, "prepare", False),
                )
            )
    if batch or cal:
        compare(runs, base)
        if cal:
            calibrate(base, runs)


def entry(mode, args=None):
    try:
        run(mode, args)
    except Exception as e:
        sys.exit(f"無法完成 {LABELS[mode]}：{e}")
