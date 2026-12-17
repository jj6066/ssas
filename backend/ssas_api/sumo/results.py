from collections import Counter, defaultdict
import math
import re
import sqlite3
import xml.etree.ElementTree as ET

from .common import encode, issue, require
from .compare import compare, summarize
from .source import number


def identities(path, vehicles, mode):
    mapped, trips, removed = {}, {}, Counter()
    expected = {("flow_" + vid + ".0" if mode == "flows" else vid): vid for vid in vehicles}
    for tr in ET.parse(path / "tripinfo.xml").findall("tripinfo"):
        sid = tr.get("id")
        vid = expected.get(sid)
        require(
            vid is not None and vid not in trips and tr.get("vType") == vehicles[vid]["type_id"],
            "identity_mapping_invalid",
            "SUMO 車號或車種無法一對一對應",
        )
        mapped[sid] = vid
        depart = number(tr.get("depart"))
        if depart < 0:
            status = "not_departed"
        elif tr.get("vaporized"):
            status = "removed"
            removed[tr.get("vaporized")] += 1
        else:
            status = "arrived" if number(tr.get("arrival")) >= 0 else "running_at_end"
        trips[vid] = dict(
            sumo_vehicle_id=sid, actual_depart_s=depart if depart >= 0 else None, arrival_status=status
        )
    require(trips.keys() == vehicles.keys(), "identity_mapping_invalid", "SUMO 車號缺失")
    return mapped, trips, removed


def process(path, job, run, data):
    grouped, types, vehicles, geo = data
    policy = job["policy"]["comparison_policy"]
    mapped, trips, removed = identities(path, vehicles, job["parameters"]["mode"])
    teleports = set()
    for line in (path / "warnings.log").read_text().splitlines():
        match = re.search(r"Teleporting vehicle '([^']+)'", line)
        if match:
            require(match[1] in mapped, "identity_mapping_invalid", "瞬移車號不符")
            teleports.add(mapped[match[1]])
    collisions = len(ET.parse(path / "collisions.xml").findall("collision"))
    sim = defaultdict(list)
    ox, oy = geo["offset"]
    h, w = geo["height"], geo["width"]

    def append(points, vid, source, t, x, y, angle, speed, frame=None, lane=None):
        kind = types[vehicles[vid]["type_id"]]
        if points:
            require(t > points[-1]["time_s"], "identity_mapping_invalid", "車輛時間重複或倒序")
        segment = (
            points[-1]["segment_id"]
            if points and t - points[-1]["time_s"] <= policy[f"max_{source}_gap_s"]
            else f"{source}:{vid}:{t}"
        )
        points.append(
            dict(
                source=source,
                vehicle_id=vid,
                sumo_vehicle_id=trips[vid]["sumo_vehicle_id"] if source == "simulated" else None,
                time_s=t,
                frame_id=frame,
                x_m=x,
                y_m=y,
                heading_rad=angle,
                speed_mps=speed,
                lane_id=lane,
                type_id=kind["type_id"],
                length_m=kind["length_m"],
                width_m=kind["width_m"],
                segment_id=segment,
            )
        )

    total = 0
    for _, step in ET.iterparse(path / "simulated.fcd.xml"):
        if step.tag != "timestep":
            continue
        t = number(step.get("time"))
        for obj in step:
            vid = mapped.get(obj.get("id"))
            require(
                vid is not None
                and obj.get("type") == vehicles[vid]["type_id"]
                and trips[vid]["actual_depart_s"] is not None,
                "identity_mapping_invalid",
                "FCD 車號不符",
            )
            angle = math.remainder(math.radians(number(obj.get("angle")) - 90), math.tau)
            half = types[obj.get("type")]["length_m"] / 2
            append(
                sim[vid],
                vid,
                "simulated",
                t,
                number(obj.get("x")) - ox - half * math.cos(angle),
                h - number(obj.get("y")) + oy - half * math.sin(angle),
                angle,
                number(obj.get("speed")) if obj.get("speed") else None,
                lane=obj.get("lane"),
            )
            total += 1
        step.clear()
    rows = []
    db = sqlite3.connect(path / "samples.sqlite")
    try:
        db.execute(
            "CREATE TABLE point(t REAL,src TEXT,vid INTEGER,data BLOB,PRIMARY KEY(t,src,vid)) WITHOUT ROWID"
        )
        for vid, raw in grouped.items():
            obs = []
            for r in raw:
                append(
                    obs,
                    vid,
                    "observed",
                    r["physical_time_seconds"],
                    r["center_x_m"],
                    r["center_y_m"],
                    r["safety_heading_rad"],
                    r["speed_mps"],
                    r["frameid"],
                )
            db.executemany(
                "INSERT INTO point VALUES(?,?,?,?)",
                ((p["time_s"], p["source"], int(vid), encode(p)) for p in obs + sim[vid]),
            )
            rows.append(compare(vid, vehicles[vid], trips[vid], obs, sim[vid], geo, vid in teleports))
        db.execute("CREATE INDEX by_vehicle ON point(vid,t,src)")
        db.execute("CREATE INDEX by_source ON point(src,t,vid)")
        db.commit()
    finally:
        db.close()
    counts, metrics = summarize(rows, teleports, collisions, removed)
    last = step_length = None
    for _, step in ET.iterparse(path / "summary.xml"):
        if step.tag == "step":
            if last and step_length is None:
                step_length = number(step.get("time")) - number(last["time"])
            last = dict(step.attrib)
            step.clear()
    require(
        last
        and int(last["inserted"]) == counts["departed_vehicles"]
        and int(last["arrived"]) == counts["arrived_vehicles"],
        "identity_mapping_invalid",
        "模擬計數與車號不符",
    )
    require(not int(last["teleports"]) or teleports, "parse_failed", "無法辨別瞬移車號")
    progress = dict(
        simulation_time_s=number(last["time"]),
        simulation_end_s=job["end"],
        loaded=int(last["loaded"]),
        departed=counts["departed_vehicles"],
        arrived=counts["arrived_vehicles"],
        running=int(last["running"]),
        waiting=int(last["waiting"]),
    )
    warnings = list(job["warnings"])
    for code, msg in [
        ("not_departed_vehicles", "有車輛未插入"),
        ("unfinished_vehicles", "截止時仍有車輛行駛"),
        ("removed_vehicles", "有車輛遭移除"),
        ("teleported_vehicles", "有車輛瞬移"),
    ]:
        if counts[code]:
            warnings.append(issue(code, msg, count=counts[code]))
    time = dict(
        kind="physical_time_seconds",
        observed_begin_s=min(r["observed_first_s"] for r in rows),
        observed_end_s=max(r["observed_last_s"] for r in rows),
        simulated_begin_s=min((p[0]["time_s"] for p in sim.values() if p), default=None),
        simulated_end_s=max((p[-1]["time_s"] for p in sim.values() if p), default=None),
    )
    coords = dict(
        id="ssas_calibrated_m",
        x_axis="right",
        y_axis="down",
        position_anchor="vehicle_center",
        heading_unit="radian",
        heading_zero="positive_x",
        heading_positive="toward_positive_y",
        bounds=dict(min_x=0, min_y=0, max_x=w, max_y=h),
        grid_meters=run["calibration"]["grid_meters"],
        calibration_id=run["calibration_id"],
        conversion_version="front_to_center_v1",
    )
    scene = dict(
        simulation_id=job["simulation_id"],
        run_id=run["run_id"],
        coordinate_system=coords,
        time_basis=time,
        network=geo["network"],
        observation_region=geo["region"],
        vehicle_types=list(types.values()),
        warnings=warnings,
    )
    comparison = dict(
        simulation_id=job["simulation_id"],
        policy=dict(
            **policy,
            observation_region=geo["region"],
            time_basis=time,
            position_anchor="vehicle_center",
            speed="scalar_magnitude_mps",
            interpolation="linear_simulated_at_observed_time_within_segment",
            quantile="linear_per_vehicle",
        ),
        counts=counts,
        metrics=metrics,
        warnings=warnings,
    )
    (path / "comparison.json").write_bytes(encode(comparison))
    return dict(
        rows=rows,
        step_length_s=step_length,
        progress=progress,
        scene=scene,
        comparison=comparison,
        simulated_samples=total,
    )
