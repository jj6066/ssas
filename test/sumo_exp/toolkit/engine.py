"""Offline SSAS experiments. No server imports or network downloads."""

import bisect
import csv
import hashlib
import json
import math
import random
import shutil
import statistics
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

VERSION = "1.0.0"


def number(x, zero=False):
    v = float(x)
    if not math.isfinite(v) or v < 0 or (v == 0 and not zero):
        raise ValueError(f'參數必須是有限的{"非負" if zero else "正"}數值：{x}')
    return v


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
    )


def table(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def folder(base, name):
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=name + "-", dir=base)).resolve()
    print(path, flush=True)
    return path


def executable(gui=False):
    name = "sumo-gui" if gui else "sumo"
    binary = shutil.which(name)
    if not binary:
        raise ValueError("請先安裝並加入 PATH：" + name)
    return binary


def version():
    return subprocess.check_output(
        [executable(), "--version"], text=True, errors="replace"
    ).splitlines()[0]


def parse(data):
    text = data.decode("utf-8-sig")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("不接受 DTD")
    root = ET.fromstring(text)
    if any(
        x.tag in ("include", "xi:include") or "}" in x.tag or "file" in x.attrib
        for x in root.iter()
    ):
        raise ValueError("不接受外部 XML 引用")
    return root


class Model:
    def __init__(self, path):
        with Path(path).open("rb") as f, ZipFile(f) as z:
            f.seek(0)
            self.sha = hashlib.file_digest(f, "sha256").hexdigest()

            def read(name):
                if z.namelist().count(name) != 1:
                    raise ValueError("缺少或重複檔案 " + name)
                return z.read(name)

            m = json.loads(read("display-manifest.json"))
            self.run = m["run_id"]
            self.excluded = m.get("fcd_excluded_observations")

            def checked(name):
                data = read(name)
                if hashlib.sha256(data).hexdigest() != m["files"][name]:
                    raise ValueError("SHA256 不符 " + name)
                return data

            self.net = checked("net.xml")
            self.routes = checked("routes.rou.xml")
            self.fcd = checked("observed.fcd.xml")
        net, r = parse(self.net), parse(self.routes)
        self.types = [x.attrib["id"] for x in r.findall("vType")]
        self.count = len(r.findall("vehicle"))
        if (
            net.tag != "net"
            or not net.findall("edge/lane")
            or r.tag != "routes"
            or not self.count
            or any(x.tag not in ("vehicle", "route", "vType") for x in r)
        ):
            raise ValueError("需要 SSAS 逐車模型")
        self.frames = parse(self.fcd)
        if self.frames.tag != "fcd-export" or not len(self.frames):
            raise ValueError("無觀測軌跡")
        self.ids = {v.attrib["id"] for v in r.findall("vehicle")}
        self.first = {}
        last = None
        for ts in self.frames:
            t = number(ts.attrib["time"], True)
            if last is not None and t <= last:
                raise ValueError("觀測時間順序錯誤")
            last = t
            for v in ts:
                if v.get("speed") is not None:
                    self.first.setdefault(v.attrib["id"], number(v.get("speed"), True))
        self.mismatch = sum(
            v.get("id") not in self.first
            or not math.isclose(
                number(v.get("departSpeed"), True), self.first[v.get("id")]
            )
            for v in r.findall("vehicle")
        )
        print(
            "Run",
            self.run,
            "車數",
            self.count,
            "車種",
            self.types,
            "初速待查",
            self.mismatch,
            "排除觀測",
            self.excluded,
        )

    def ready(self):
        if (
            self.excluded != 0
            or self.mismatch
            or len(self.ids) != self.count
            or self.ids != {v.get("id") for ts in self.frames for v in ts}
        ):
            raise ValueError(
                "來源有排除、車號或初速不一致，請核對原始匯出版本，禁止自動補值"
            )


def generate(model, mode, x, seed, target):
    net, r = parse(model.net), parse(model.routes)
    rng = random.Random(seed)
    vehicles = r.findall("vehicle")
    if mode == "traffic_volume":
        # Largest-remainder allocation by route/lane/type, sampling within strata.
        groups = defaultdict(list)
        for v in vehicles:
            groups[tuple(v.get(k) for k in ("route", "departLane", "type"))].append(v)
        counts = {k: math.floor(len(g) * x) for k, g in groups.items()}
        total = round(len(vehicles) * x)
        if total == 0:
            raise ValueError("倍率導致需求為零")
        keys = list(groups)
        rng.shuffle(keys)
        keys.sort(key=lambda k: len(groups[k]) * x - counts[k], reverse=True)
        for k in keys[: total - sum(counts.values())]:
            counts[k] += 1
        selected = []
        for k, g in groups.items():
            copies, extra = divmod(counts[k], len(g))
            selected.extend(g * copies + rng.sample(g, extra))
        r[:] = [v for v in r if v.tag != "vehicle"]
        used = set(model.ids)
        seen = set()
        for i, v in enumerate(sorted(selected, key=lambda v: float(v.get("depart")))):
            if v in seen:
                uid = "extra_" + str(i)
                while uid in used:
                    uid += "_"
                used.add(uid)
                v = ET.Element("vehicle", dict(v.attrib, id=uid, departPos="base"))
            seen.add(v)
            r.append(v)
    elif mode == "speed_limit":
        for lane in net.findall("edge/lane"):
            lane.set("speed", str(x / 3.6))
        for v in vehicles:
            v.set("departSpeed", str(min(float(v.get("departSpeed")), x / 3.6)))
    elif mode == "vehicle_mix":
        if target not in model.types or x > 1:
            raise ValueError("請指定包內車種及 0 至 1 的比例")
        current = [v for v in vehicles if v.get("type") == target]
        other = [v for v in vehicles if v.get("type") != target]
        diff = round(x * len(vehicles)) - len(current)
        if diff < 0 and not other:
            raise ValueError("沒有其他實測車種供重新分配")
        alternatives = [v.get("type") for v in other]
        for v in rng.sample(other if diff > 0 else current, abs(diff)):
            v.set("type", target if diff > 0 else rng.choice(alternatives))
    elif mode in ("car_following", "lane_changing"):
        for v in r.findall("vType"):
            v.set("tau" if mode == "car_following" else "lcCooperative", str(x))
    elif mode != "run_baseline":
        raise ValueError(mode)
    return net, r


def match(model, path, out):
    # Interpolate only between consecutive ticks of the same simulated vehicle.
    series = defaultdict(list)
    tick = 0
    for _, ts in ET.iterparse(path):
        if ts.tag != "timestep":
            continue
        tick += 1
        for v in ts:
            series[v.get("id")].append(
                (float(ts.get("time")), tick, float(v.get("speed")))
            )
        ts.clear()
    rows = []
    missing = 0
    for ts in model.frames:
        t = float(ts.get("time"))
        for v in ts:
            if v.get("speed") is None:
                missing += 1
                continue
            uid = v.get("id")
            a = series[uid]
            j = bisect.bisect_left(a, (t,))
            sim = None
            if j < len(a) and a[j][0] == t:
                sim = a[j][2]
            elif 0 < j < len(a) and a[j][1] == a[j - 1][1] + 1:
                t0, _, s0 = a[j - 1]
                t1, _, s1 = a[j]
                sim = s0 + (s1 - s0) * (t - t0) / (t1 - t0)
            obs = float(v.get("speed"))
            rows.append(
                dict(
                    id=uid,
                    time_s=t,
                    obs_mps=obs,
                    sim_mps=sim,
                    abs_error_mps=None if sim is None else abs(sim - obs),
                )
            )
    if not rows:
        raise ValueError("無有效觀測速度")
    table(out / "paired.csv", rows)
    errors = [r["abs_error_mps"] for r in rows if r["sim_mps"] is not None]
    return dict(
        valid=len(rows),
        missing=missing,
        matched=len(errors),
        coverage=len(errors) / len(rows),
        mae_mps=statistics.mean(errors) if errors else None,
    )


def simulate(
    model, mode, x, seed, step, gui, base, target=None, paired=False, prepare=False
):
    model.ready()
    if step * 1000 != round(step * 1000):
        raise ValueError("步長須為整毫秒")
    if mode == "car_following" and x < step:
        raise ValueError("跟車時間不可短於步長")
    if mode == "lane_changing" and x > 1:
        raise ValueError("合作程度須介於 0 至 1")
    net, r = generate(model, mode, x, seed, target)
    counts = Counter(v.get("type") for v in r.findall("vehicle"))
    out = folder(base, mode)
    meta = dict(
        directory=out.name,
        toolkit=VERSION,
        run=model.run,
        sha256=model.sha,
        experiment=mode,
        value=x,
        vehicle_type=target,
        seed=seed,
        step_s=step,
        types=dict(counts),
        requested=sum(counts.values()),
    )
    for filename, root in [("net.xml", net), ("routes.rou.xml", r)]:
        ET.ElementTree(root).write(out / filename, encoding="utf8")
    config = ET.Element("configuration")
    for group, attrs in {
        "input": {"net-file": "net.xml", "route-files": "routes.rou.xml"},
        "time": {"step-length": step},
        "random_number": {"seed": seed},
    }.items():
        node = ET.SubElement(config, group)
        for k, v in attrs.items():
            ET.SubElement(node, k, value=str(v))
    ET.ElementTree(config).write(out / "scenario.sumocfg", encoding="utf8")
    save(out / "settings.json", meta)
    if prepare:
        return
    meta["sumo"] = version()
    cmd = [
        executable(gui),
        "-c",
        "scenario.sumocfg",
        "--tripinfo-output",
        "trips.xml",
        "--fcd-output",
        "sim.xml",
        "--precision",
        "6",
        "--statistic-output",
        "stats.xml",
        "--no-step-log",
    ]
    if gui:
        cmd += ["--start", "--quit-on-end"]
    with (out / "sumo.log").open("wb") as log:
        code = subprocess.run(
            cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT
        ).returncode
    if code:
        raise ValueError(f"SUMO 結束碼 {code}，請查看 {out}/sumo.log")
    stats = ET.parse(out / "stats.xml")
    trips = ET.parse(out / "trips.xml").findall("tripinfo")
    entered = int(stats.find("vehicles").get("inserted"))
    done = [v for v in trips if float(v.get("arrival")) >= 0 and not v.get("vaporized")]
    meta.update(
        entered=entered,
        completed=len(done),
        teleports=int(stats.find("teleports").get("total")),
        collisions=int(stats.find("safety").get("collisions")),
    )
    save(out / "counts.json", meta)
    if not done or len(done) != entered or entered != meta["requested"]:
        raise ValueError("未完整完成，見 counts.json 及 sumo.log")
    for k in ("duration", "departDelay", "timeLoss"):
        meta[k + "_s"] = statistics.mean(float(v.get(k)) for v in done)
    if paired:
        meta.update(match(model, out / "sim.xml", out))
    save(out / "summary.json", meta)
    print(meta)
    return meta


def compare(rows, out):
    if len({(r["sha256"], r["step_s"], r["sumo"], r["toolkit"]) for r in rows}) != 1:
        raise ValueError("來源、版本或步長不一致")
    keys = "experiment value vehicle_type seed requested entered completed teleports collisions duration_s departDelay_s timeLoss_s valid matched mae_mps".split()
    table(out / "comparison.csv", [{k: r.get(k) for k in keys} for r in rows])
    groups = defaultdict(list)
    for r in rows:
        groups[(r["experiment"], r["value"], r["vehicle_type"])].append(r)
    results = []
    for (mode, x, target), runs in groups.items():
        if len(set(r["seed"] for r in runs)) != len(runs):
            raise ValueError("同組種子重複")
        item = dict(experiment=mode, value=x, vehicle_type=target, n=len(runs))
        for k in ("duration_s", "departDelay_s", "timeLoss_s"):
            values = [r[k] for r in runs]
            item[k + "_mean"] = statistics.mean(values)
            item[k + "_sd"] = statistics.stdev(values) if len(values) > 1 else None
        results.append(item)
    table(out / "groups.csv", results)
