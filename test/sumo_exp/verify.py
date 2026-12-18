"""Run against an explicitly selected local SSAS ZIP copy under Xvfb."""

import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

src = Path(sys.argv[1]).resolve()
root = Path(sys.argv[2]).resolve()


def digest():
    return hashlib.sha256(src.read_bytes()).hexdigest()


original = digest()
seed, step = sys.argv[3:5]
with tempfile.TemporaryDirectory(dir="results") as tmp:
    tmp = Path(tmp).resolve()

    def go(name, *options, fail=False, zip_path=src):
        args = [] if name == "compare_scenarios" else ["--model", zip_path]
        if name not in ("check_environment", "compare_scenarios", "replay_observed"):
            args += ["--step", step]
            if name not in ("batch_run", "compare_observed"):
                args += ["--seed", seed]
        old = set(tmp.iterdir())
        p = subprocess.run(
            [sys.executable, root / (name + ".py"), "--out", tmp, *args, *options],
            capture_output=True,
            text=True,
            timeout=90,
        )
        print(name, p.returncode, p.stdout, p.stderr[-380:], flush=True)
        assert (p.returncode != 0) == fail
        return next(iter(set(tmp.iterdir()) - old), None)

    go("check_environment")
    base = go("run_baseline")

    def read(d, n="summary.json"):
        return json.loads((d / n).read_text())

    n = read(base)["requested"]

    def rows(d, file):
        return list(csv.DictReader((d / file).open(encoding="utf-8-sig")))

    paired = go("compare_observed", "--result", base)
    check = read(paired, "observed.json")
    assert 0 < check["matched"] <= check["valid"] == len(rows(paired, "paired.csv"))
    with zipfile.ZipFile(src) as z:
        times = ET.fromstring(z.read("observed.fcd.xml"))
        end = times[2].get("time")
        damaged = tmp / "bad.zip"
        with zipfile.ZipFile(damaged, "w") as b:
            b.writestr("display-manifest.json", z.read("display-manifest.json"))
            b.writestr("net.xml", "damaged")
    go("check_environment", fail=True, zip_path=damaged)
    obs = go("replay_observed", "--end", end, "--gui", "--rate", "10")
    assert len(rows(obs, "observed.csv")) == sum(map(len, times[:3]))
    vol = go("traffic_volume", "--factor", "1.2")
    assert read(vol)["completed"] == round(n * 1.2)
    speed = go("speed_limit", "--speed-kmh", "40", "--prepare")
    assert all(
        float(lane.get("speed")) == 40 / 3.6
        for lane in ET.parse(speed / "net.xml").findall("edge/lane")
    )
    subprocess.run(
        ["sumo", "-c", "scenario.sumocfg", "--no-step-log"], cwd=speed, check=True
    )
    mix = go("vehicle_mix", "--vehicle-type", "motorcycle", "--ratio", "0.6")
    assert read(mix)["types"]["motorcycle"] == round(n * 0.6)
    go("car_following", "--tau", "1.5")
    go("lane_changing", "--cooperative", "0.5")
    go("vehicle_mix", "--vehicle-type", "motorcycle", "--ratio", "1.2", fail=True)
    go("traffic_volume", "--factor", "nan", fail=True)
    cal = go("calibrate_model", "--values", "1", "1.5")
    assert read(cal, "calibration.json")["common"] > 0
    batch = go(
        "batch_run",
        "--experiment",
        "traffic_volume",
        "--values",
        "0.8",
        "1",
        "--seeds",
        seed,
        str(int(seed) + 1),
    )
    assert (
        len(rows(batch, "comparison.csv")) == 4 and len(rows(batch, "groups.csv")) == 2
    )
    summary = go("compare_scenarios", base, vol)
    assert len(rows(summary, "comparison.csv")) == 2
    gui = go("traffic_volume", "--factor", "0.01", "--gui")
    assert read(gui)["completed"] == round(n * 0.01)
    assert digest() == original
    print("PASS", original)
