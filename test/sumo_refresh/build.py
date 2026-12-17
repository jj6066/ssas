"""Stage selected current Run downloads only. No simulation job or analysis mutation."""

import argparse, gc, json, shutil, subprocess, zipfile
from pathlib import Path
from uuid import UUID
import xml.etree.ElementTree as ET
from api_test_runtime import running_api_environment
from ssas_api.sumo.common import (
    RUN,
    artifacts,
    source_file,
    directory,
    observed_query,
    signature,
    file_hash,
    policy,
    encode,
)
from ssas_api.sumo.worker import connect
from ssas_api.sumo.source import validate
from sumo_display_export import (
    read_network,
    export_observations,
    export_demand,
    DEPART_SPEED_NOTE,
    write_json,
    validate_export_xml,
    sumo_environment,
)
from sumo_depart_speed import estimated_depart_speeds


def build(sid, root, config):
    out = root / str(sid)
    out.mkdir(parents=True)
    with connect(running_api_environment()["SSAS_DATABASE_DSN"]) as db:
        db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        run = db.execute(
            RUN + " WHERE r.id=%s AND r.id=p.current_run_id AND p.status<>'archived'", (sid,)
        ).fetchone()
        assert run and run["run_status"] in ("approved", "qa_required")
        data, base = directory(db, run)
        prior = artifacts(db, run)
        assert len(prior) <= 1
        sig = signature(db, sid)
        print(sid, sig, flush=True)
        rows = db.execute(observed_query(), (sid,)).fetchall()
        assert all(r["physical_time_seconds"] is not None for r in rows), "Missing physical time"
        speeds = estimated_depart_speeds(rows)
        meta = {"sig": sig, "prior": prior[0]["checksum_sha256"] if prior else None}
        if prior:
            old = source_file(db, run, prior[0])
            assert old.parent == base / "sumo" and file_hash(old) == meta["prior"]
            with zipfile.ZipFile(old) as z:
                assert not z.testzip()
                for name in z.namelist():
                    assert name == Path(name).name
                    shutil.copyfile(old.parent / name, out / name)
                    assert (out / name).read_bytes() == z.read(name) or name == "display-manifest.json"
                m = json.loads(z.read("display-manifest.json"))
                assert m["run_id"] == str(sid) and not m["fcd_excluded_observations"]
                assert all(
                    file_hash(out / k) == m["files"][k]
                    for k in z.namelist()
                    if k != "display-manifest.json"
                )
                assert json.loads(z.read("source-observations.json")) == rows
                if sum(i.file_size for i in z.infolist()) > config["max_input_bytes"]:
                    with (out / "source-observations.json").open("w") as stream:
                        json.dump(rows, stream, separators=(",", ":"), allow_nan=False)
            old_attrs = {}
            for name, tag in [("routes.rou.xml", "vehicle"), ("flows.rou.xml", "flow")]:
                old_attrs[name] = [
                    {k: v for k, v in e.items() if k != "departSpeed"}
                    for e in ET.parse(out / name).findall(tag)
                ]
        else:
            network = base / "sumo-network"
            src = json.loads((network / "network-export-manifest.json").read_text())
            shutil.copyfile(
                network / "network-export-manifest.json", out / "network-source-manifest.json"
            )
            for n, h in src["files"].items():
                assert Path(n).name == n and file_hash(network / n) == h
                shutil.copyfile(network / n, out / n)
            cal = run["calibration"]
            media = db.execute(
                "SELECT metadata FROM storage.artifact WHERE run_id=%s AND artifact_type='aerial_replay_video' AND available",
                (sid,),
            ).fetchone()["metadata"]
            m = dict(
                run_id=str(sid),
                project_id=str(run["project_id"]),
                calibration_id=str(run["calibration_id"]),
                variant="sumo",
                paired_variant="aerial",
                fps=media["fps"],
                frame_count=media["frame_count"],
                width=cal["aerial_grid_width"],
                height=cal["aerial_grid_height"],
                grid_meters=cal["grid_meters"],
                coordinate_source="tracking.carlist.bottom_center_x_m/bottom_center_y_m",
                fcd_coordinate_source="canonical pose converted to SUMO front bumper",
                network_source_run_id=str(sid),
                observations=len(rows),
                vehicles=len(speeds),
                fcd_observations=len(rows),
                fcd_excluded_observations=0,
                files={},
                limitations=src["limitations"]
                + ["Demand-only export. No HLS or replay media generated."],
            )
        m["limitations"].append(DEPART_SPEED_NOTE)
        net = ET.parse(out / "net.xml")
        kw = dict(
            height_m=(m["height"] - 1) * m["grid_meters"],
            offset=tuple(map(float, net.find("location").get("netOffset").split(","))),
        )
        if not prior:
            export_observations(rows, out, **kw)
            traffic = {}
            for table in (
                "traffic_analysis_run",
                "vehicle_operation_summary",
                "traffic_interval_summary",
                "traffic_line_crossing",
            ):
                if table in ("traffic_interval_summary", "traffic_line_crossing"):
                    query = f"SELECT t.* FROM analysis.{table} t JOIN analysis.traffic_analysis_run r ON r.id=t.traffic_analysis_run_id WHERE r.run_id=%s"
                else:
                    query = f"SELECT * FROM analysis.{table} WHERE run_id=%s"
                traffic[table] = db.execute(query, (sid,)).fetchall()
            write_json(out / "existing-traffic.json", traffic)
        export_demand(rows, read_network(out / "net.xml"), out, speeds=speeds, **kw)
        for name, tag in [("routes.rou.xml", "vehicle"), ("flows.rou.xml", "flow")]:
            entries = ET.parse(out / name).findall(tag)
            if prior:
                assert old_attrs[name] == [
                    {k: v for k, v in e.items() if k != "departSpeed"} for e in entries
                ]
            assert len(entries) == len(speeds)
            assert {
                int(e.get("id").removeprefix("flow_")): float(e.get("departSpeed")) for e in entries
            } == speeds
        del rows
        gc.collect()
        sumo, env = sumo_environment()
        validate_export_xml(out, env)
        files = sorted(p for p in out.iterdir() if p.name != "display-manifest.json")
        m["files"].update({p.name: file_hash(p) for p in files})
        write_json(out / "display-manifest.json", m)
        bundle = out / "sumo-export.zip"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files + [out / "display-manifest.json"]:
                z.write(f, f.name)
        m["bundle_sha256"] = file_hash(bundle)
        write_json(out / "display-manifest.json", m)
        candidate = dict(size_bytes=bundle.stat().st_size, checksum_sha256=m["bundle_sha256"])
        validate(db, bundle, run, candidate, config)
        print("source verified", sid, flush=True)
    for name in ("simulation", "flows"):
        trip = root / (str(sid) + "-" + name + ".xml")
        log = trip.with_suffix(".log")
        args = [
            sumo,
            "-c",
            name + ".sumocfg",
            "--tripinfo-output",
            str(trip.resolve()),
            "--no-step-log",
            "--duration-log.statistics",
            "--seed",
            str(config["parameter_policy"]["seed"]["default"]),
            "--step-length",
            str(config["parameter_policy"]["step_length_s"]["default"]),
        ]
        with log.open("wb") as stream:
            subprocess.run(
                args,
                cwd=out,
                env=env,
                stdout=stream,
                stderr=subprocess.STDOUT,
                timeout=config["limits"]["wall_timeout_s"],
                check=True,
            )
        trips = ET.parse(trip).findall("tripinfo")
        assert len(trips) == len(speeds) and all(
            not t.get("vaporized") and float(t.get("arrival")) >= 0 for t in trips
        )
        assert {
            int(t.get("id").removeprefix("flow_").removesuffix(".0")) for t in trips
        } == speeds.keys()
        print(name, len(trips), log.read_text().count("Warning:"), flush=True)
    meta.update(candidate)
    (root / (str(sid) + ".ready")).write_bytes(encode(meta))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run_id", type=UUID)
    p.add_argument("output", type=Path)
    p.add_argument("policy", type=Path)
    a = p.parse_args()
    build(a.run_id, a.output, policy(a.policy))
