"""Read-only live smoke test, or --isolated for synthetic POSTs in a disposable database."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import traceback
from uuid import UUID, uuid4
import zipfile
import xml.etree.ElementTree as ET

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from api_client import ApiClient
from api_test_runtime import load_backend, local_api_as_user, running_api_environment

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from ssas_api.sumo.common import digest, encode, file_hash, policy
from ssas_api.sumo.worker import Worker, check_sources, connect


@contextmanager
def disposable():
    source = os.environ.get("SSAS_DATABASE_DSN") or running_api_environment()["SSAS_DATABASE_DSN"]
    params = conninfo_to_dict(source)
    env = dict(os.environ, **{"PG" + k.upper(): v for k, v in params.items()})
    env["PGDATABASE"] = params["dbname"]
    schema = subprocess.check_output(
        ["pg_dump", "--schema-only", "--no-owner", "--no-privileges"], env=env
    )
    name = "simulation_test_" + uuid4().hex
    with psycopg.connect(source, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            subprocess.run(
                ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1"],
                input=schema,
                env=dict(env, PGDATABASE=name),
                check=True,
                stdout=subprocess.DEVNULL,
            )
            dsn = make_conninfo(source, dbname=name)
            os.environ["SSAS_DATABASE_DSN"] = dsn
            os.environ["SSAS_SUMO_POLICY"] = str(ROOT / "tests/sumo_policy.fixture.json")
            os.environ["PYTHONPATH"] = str(ROOT / "backend")
            with connect(dsn) as db, TemporaryDirectory() as tmp:
                assert db.info.dbname == name
                if not db.execute("SELECT to_regclass('simulation.experiment') AS t").fetchone()["t"]:
                    db.execute((ROOT / "migrations/060_sumo_simulation.sql").read_text())
                yield db, Path(tmp), dsn
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def fixture(db, root, args):
    def insert(stmt, *args):
        return db.execute("INSERT INTO " + stmt + " RETURNING id", args).fetchone()["id"]

    case, trans = uuid4().hex, uuid4().hex
    db.execute(
        "INSERT INTO public._systeminfo(config_key,config_value) VALUES ('root_path',%s),('trans_directory',%s)",
        (Jsonb(str(root)), Jsonb(trans)),
    )
    actor = insert(
        "iam.app_user(email,display_name) VALUES (%s,%s)", f"{uuid4()}@example.test", args.user
    )
    workspace = insert("iam.workspace(name,owner_user_id) VALUES(%s,%s)", case, actor)
    db.execute(
        "INSERT INTO iam.workspace_member(workspace_id,user_id,role) VALUES(%s,%s,'analyst')",
        (workspace, actor),
    )
    site = insert(
        "core.site(workspace_id,name,casename) VALUES (%s,%s,%s)", workspace, args.sitename, case
    )
    camera = insert("core.camera(site_id,name) VALUES (%s,%s)", site, case)
    cal = insert("core.calibration_version(camera_id,version) VALUES (%s,1)", camera)
    pid = insert(
        "core.project(site_id,calibration_id,name,status) VALUES(%s,%s,%s,'ready')", site, cal, case
    )
    rid = args.run_id
    snapshot = dict(
        grid_meters=1,
        aerial_grid_width=101,
        aerial_grid_height=11,
        image_control_points={
            k: dict(x=x, y=y)
            for k, x, y in [("lt", 0, 0), ("rt", 100, 0), ("rb", 100, 10), ("lb", 0, 10)]
        },
    )
    insert(
        """core.processing_run(id,project_id,calibration_id,status,finished_at,parameters)
           VALUES(%s,%s,%s,'qa_required',now(),%s)""",
        rid,
        pid,
        cal,
        Jsonb(dict(calibration_snapshot=snapshot)),
    )
    db.execute("UPDATE core.project SET current_run_id=%s WHERE id=%s", (rid, pid))
    path = root / trans / case / "projects" / "runs" / str(rid) / "sumo"
    path.mkdir(parents=True)
    (path / "nodes.xml").write_text(
        '<nodes><node id="a" x="0" y="5"/><node id="b" x="100" y="5"/></nodes>'
    )
    (path / "edges.xml").write_text(
        '<edges><edge id="road" from="a" to="b" speed="15" width="4" spreadType="center"/></edges>'
    )
    subprocess.run(
        ["netconvert", "-n", "nodes.xml", "-e", "edges.xml", "-o", "net.xml"], cwd=path, check=True
    )
    net = ET.parse(path / "net.xml")
    ox, oy = map(float, net.find("location").get("netOffset").split(","))
    samples = []
    fcd = ET.Element("fcd-export")
    for i, t in enumerate([2.0, 2.25, 2.5, 4.0]):
        step = ET.SubElement(fcd, "timestep", time=str(t))
        for vid in (1, 2):
            x = vid * 10.0 + i
            speed = None if i == 0 else 0.0 if vid == 1 else 4.0
            row = dict(
                flag=vid,
                frameid=i,
                classid=2,
                physical_time_seconds=t,
                bottom_center_x_m=x,
                bottom_center_y_m=5.0,
                center_x_m=x,
                center_y_m=5.0,
                safety_heading_rad=0.0,
                speed_mps=speed,
                acceleration_mps2=None,
            )
            samples.append(row)
            db.execute(
                """INSERT INTO tracking.carlist(run_id,image_time_seconds,bottom_center_x_px,
                bottom_center_y_px,"""
                + ",".join(row)
                + ") VALUES (%s,%s,1,1,"
                + ",".join(["%s"] * len(row))
                + ")",
                (rid, i / 7.5, *row.values()),
            )
            v = ET.SubElement(
                step,
                "vehicle",
                id=str(vid),
                type="passenger",
                x=str(x + 2 + ox),
                y=str(5 + oy),
                angle="90",
            )
            if speed is not None:
                v.set("speed", str(speed))
    files = {
        "net.xml": (path / "net.xml").read_bytes(),
        "geometry-evidence.json": encode(
            {
                "calibration": dict(
                    width=101, height=11, grid_meters=1, homography=[[1, 0, 0], [0, 1, 0], [0, 0, 1]]
                )
            }
        ),
        "observed.fcd.xml": ET.tostring(fcd),
        "source-observations.json": encode(samples),
    }
    for mode in ("routes", "flows"):
        tree = ET.Element("routes")
        ET.SubElement(tree, "vType", id="passenger", vClass="passenger", length="4")
        ET.SubElement(tree, "route", id="r", edges="road")
        for vid in (1, 2):
            kw = dict(
                type="passenger",
                route="r",
                departLane="0",
                departPos="12",  # competing insertion at the same lane position
                departSpeed="0" if vid == 1 else "4",
            )
            if mode == "routes":
                ET.SubElement(tree, "vehicle", id=str(vid), depart="2", **kw)
            else:
                ET.SubElement(
                    tree, "flow", id="flow_" + str(vid), begin="2", end="2.25", number="1", **kw
                )
        files[mode + ".rou.xml"] = ET.tostring(tree)
    context = dict(project_id=pid, calibration_id=cal, current_run_id=rid)
    files["network-source-manifest.json"] = encode(
        dict(context=context, files={k: digest(v) for k, v in files.items()})
    )
    manifest = dict(
        project_id=pid,
        calibration_id=cal,
        run_id=rid,
        width=101,
        height=11,
        grid_meters=1,
        vehicles=2,
        observations=len(samples),
        limitations=["estimated initial speed"],
    )

    def pack(old):
        data = dict(files)
        if old:
            for k in ("routes.rou.xml", "flows.rou.xml"):
                data[k] = data[k].replace(b'departSpeed="4"', b'departSpeed="0"')
        archive = path / (uuid4().hex + ".zip")
        with zipfile.ZipFile(archive, "w") as z:
            for k, v in data.items():
                z.writestr(k, v)
            z.writestr(
                "display-manifest.json",
                encode(dict(manifest, files={k: digest(v) for k, v in data.items()})),
            )
        return insert(
            """storage.artifact(site_id,project_id,run_id,artifact_type,relative_path,checksum_sha256,size_bytes)
                       VALUES(%s,%s,%s,'sumo_export_bundle',%s,%s,%s)""",
            site,
            pid,
            rid,
            str(archive.relative_to(root)),
            file_hash(archive),
            archive.stat().st_size,
        )

    return pid, pack(False), pack(True)


def exercise(args, db, root, dsn):
    pid, aid, old = fixture(db, root, args)
    cfg = policy(os.environ["SSAS_SUMO_POLICY"])
    worker = Worker(dsn, cfg)
    worker.beat(db)
    check_sources(dsn, cfg)
    backend = load_backend()
    assert conninfo_to_dict(backend.settings.database_dsn)["dbname"] == db.info.dbname
    base = f"/api/runs/{args.run_id}"
    cap = base + "/sumo-capabilities"
    url = base + "/sumo-simulations"
    with local_api_as_user(args.user) as api:
        assert isinstance(api, ApiClient)
        try:

            def call(method, path, status=200, body=None, key=None):
                if key:
                    response = api.http.request(
                        method,
                        path,
                        json=body,
                        headers={"Origin": api.base_url, "Idempotency-Key": str(key)},
                    )
                else:
                    response = api.request(method, path, payload=body)
                if response.status_code != status:
                    print(method, path.split("?")[0], response.status_code, response.text[:200])
                api.expect(response, status)
                assert response.headers["cache-control"] == "private, no-store"
                return api.json(response)

            actor = backend.app.dependency_overrides.pop(backend.current_user)
            call("GET", cap, 401)
            backend.app.dependency_overrides[backend.current_user] = lambda: dict(id=uuid4())
            call("GET", cap, 404)
            backend.app.dependency_overrides[backend.current_user] = actor
            caps = call("GET", cap)
            print("source checks", [(v["ready"], v["blockers"]) for v in caps["source_options"]])
            assert caps["available"]

            def body(source=aid, mode="routes"):
                option = next(
                    x
                    for x in call("GET", cap)["source_options"]
                    if x["source_artifact_id"] == str(source)
                )
                return dict(
                    source_artifact_id=str(source),
                    source_token=option["source_token"],
                    mode=mode,
                    **{k: v["default"] for k, v in cfg["parameter_policy"].items()},
                )

            assert (
                call("POST", url, 409, body(old), uuid4())["detail"]["code"]
                == "source_export_needs_refresh"
            )
            for role in ("viewer", "admin", "owner", "analyst"):
                db.execute("UPDATE iam.workspace_member SET role=%s", (role,))
                assert call("GET", cap)["permissions"]["can_create"] == (role != "viewer")
                if role == "viewer":
                    call("POST", url, 403, body(), uuid4())
            request = body()
            call("POST", url, 422, dict(request, extra=True), uuid4())
            call("POST", url, 409, dict(request, source_token="invalid"), uuid4())
            with patch("ssas_api.sumo.routes.datetime") as clock:
                clock.now.return_value = datetime.now(timezone.utc) + timedelta(
                    seconds=cfg["limits"]["source_token_ttl_s"] + 1
                )
                assert call("POST", url, 409, request, uuid4())["detail"]["code"] == "source_changed"
            key = uuid4()

            def submit(_):
                return api.http.post(
                    url, json=request, headers={"Origin": api.base_url, "Idempotency-Key": str(key)}
                )

            with ThreadPoolExecutor(2) as pool:
                pair = list(pool.map(submit, range(2)))
            assert sorted(r.status_code for r in pair) == [200, 202]
            assert pair[0].json()["simulation_id"] == pair[1].json()["simulation_id"]
            call("POST", url, 409, dict(request, mode="flows"), key)
            location = pair[0].json()["links"]["self"]
            call("GET", location + "/scene", 409)
            call("POST", location + "/cancel", 202)
            call("POST", location + "/cancel")
            original = api.json(api.request("GET", base + "/artifacts"))
            previous = None
            for mode in ("routes", "flows"):
                record = call("POST", url, 202, body(mode=mode), uuid4())
                loc = record["links"]["self"]
                worker.once()
                detail = call("GET", loc)
                print(mode, detail["status"], detail["error"], detail["counts"])
                assert detail["results_ready"]
                call("POST", loc + "/cancel", 409)
                scene = call("GET", loc + "/scene")
                assert scene["time_basis"]["observed_begin_s"] == 2
                counts = call("GET", loc + "/comparison")["counts"]
                assert counts["expected_vehicles"] == counts["arrived_vehicles"] == 2
                assert counts["comparable_travel_time_vehicles"] == 0
                page = call("GET", loc + "/vehicles?limit=1")
                assert page["items"][0]["initial_speed_mps"] == 0
                assert (
                    call("GET", loc + "/vehicles?limit=1&cursor=" + page["next_cursor"])["items"][0][
                        "vehicle_id"
                    ]
                    == "2"
                )
                query = "/trajectories?source=both&start_s=2&end_s=3&limit=1"
                p = call("GET", loc + query)
                if previous:
                    call("GET", loc + query + "&cursor=" + previous, 422)
                previous = p["next_cursor"]
                call("GET", loc + query + "&vehicle_id=2&cursor=" + previous, 422)
                call("GET", loc + query + "&vehicle_id=3", 404)
                assert (
                    call(
                        "GET",
                        loc + query.replace("start_s=2", "start_s=0").replace("end_s=3", "end_s=1"),
                    )["samples"]
                    == []
                )
                samples = p["samples"]
                while p["next_cursor"]:
                    p = call("GET", loc + query + "&cursor=" + p["next_cursor"])
                    samples.extend(p["samples"])
                assert (
                    p["complete"] and samples == call("GET", loc + query.split("&limit")[0])["samples"]
                )
                assert samples[0]["speed_mps"] is None and samples[0]["x_m"] == 10
                assert any(
                    x["source"] == "simulated" and x["x_m"] == 10 and x["y_m"] == 5 for x in samples
                )
                for f in call("GET", loc + "/artifacts")["items"]:
                    download = f["content_url"]
                    res = api.request("GET", download)
                    api.expect(res, 200)
                    assert res.headers["cache-control"] == "private, no-store"
                    assert digest(res.content) == f["checksum_sha256"]
            assert api.json(api.request("GET", base + "/artifacts")) == original
            page1 = call("GET", url + "?limit=1")
            page2 = call("GET", url + "?limit=1&cursor=" + page1["next_cursor"])
            assert page1["items"][0]["simulation_id"] != page2["items"][0]["simulation_id"]
            backend.app.dependency_overrides[backend.current_user] = lambda: dict(id=uuid4())
            call("GET", download, 404)
            call("GET", loc, 404)
            backend.app.dependency_overrides[backend.current_user] = actor
            # Fail only in this isolated database. Never submit mutations in the read-only branch.
            first = call("POST", url, 202, body(), uuid4())
            second = call("POST", url, 202, body(), uuid4())
            assert call("POST", url, 409, body(), uuid4())["detail"]["code"] == "active_limit"
            # Exercise the independent workspace limit by moving one queued fixture to a sibling Run.
            sibling = uuid4()
            db.execute(
                """INSERT INTO core.processing_run(id,project_id,calibration_id,status)
                         SELECT %s,project_id,calibration_id,status FROM core.processing_run WHERE id=%s""",
                (sibling, args.run_id),
            )
            db.execute(
                "UPDATE simulation.experiment SET run_id=%s WHERE simulation_id=%s",
                (sibling, second["simulation_id"]),
            )
            assert call("POST", url, 429, body(), uuid4())["detail"]["code"] == "queue_full"
            for rec in (first, second):
                call("POST", rec["links"]["self"] + "/cancel", 202)
            db.execute("DELETE FROM simulation.runtime")
            call("POST", url, 503, body(), uuid4())
            worker.beat(db)
            for field, code in [("wall_timeout_s", "timeout"), ("max_output_bytes", "output_limit")]:
                task = call("POST", url, 202, body(), uuid4())
                db.execute(
                    """UPDATE simulation.experiment SET policy=jsonb_set(policy,%s,'0')
                           WHERE simulation_id=%s""",
                    (["limits", field], task["simulation_id"]),
                )
                worker.once()
                failed = call("GET", task["links"]["self"])
                assert failed["error"]["code"] == code, failed["error"]
                call("GET", task["links"]["self"] + "/artifacts", 409)
            short = call("POST", url, 202, dict(body(), drain_time_s=0), uuid4())
            worker.once()
            short_counts = call("GET", short["links"]["self"] + "/comparison")["counts"]
            assert short_counts["unfinished_vehicles"] > 0
            assert short_counts["not_departed_vehicles"] > 0
            assert (
                short_counts["expected_vehicles"]
                == short_counts["departed_vehicles"] + short_counts["not_departed_vehicles"]
            )
            bad = call("POST", url, 202, body(), uuid4())
            db.execute("UPDATE tracking.carlist SET speed_mps=NULL WHERE flag=2")
            worker.once()
            assert call("GET", bad["links"]["self"])["error"]["code"] == "source_changed"
            db.execute("UPDATE tracking.carlist SET speed_mps=4 WHERE flag=2 AND frameid>0")
            stale = body()
            db.execute(
                "UPDATE core.processing_run SET parameters=jsonb_set(parameters,'{calibration_snapshot,grid_meters}','2') WHERE id=%s",
                (args.run_id,),
            )
            call("POST", url, 409, stale, uuid4())
            db.execute(
                "UPDATE core.processing_run SET parameters=jsonb_set(parameters,'{calibration_snapshot,grid_meters}','1') WHERE id=%s",
                (args.run_id,),
            )
            db.execute("UPDATE tracking.carlist SET speed_mps=1 WHERE speed_mps=0")
            call("POST", url, 409, stale, uuid4())
            db.execute("UPDATE tracking.carlist SET speed_mps=0 WHERE speed_mps=1")
            task = call("POST", url, 202, body(), uuid4())
            worker.claim(db)
            db.execute("UPDATE simulation.experiment SET lease_until=now() WHERE status='running'")
            worker.beat(db)
            assert call("GET", task["links"]["self"])["error"]["code"] == "worker_lost"
            task = call("POST", url, 202, body(), uuid4())
            # A claimed task must observe cancelling before the publication transaction.
            active = worker.claim(db)
            call("POST", task["links"]["self"] + "/cancel", 202)
            call("POST", task["links"]["self"] + "/cancel", 202)
            assert call("GET", task["links"]["self"])["status"] == "cancelling"
            with patch.object(worker, "claim", return_value=active):
                worker.once()
            assert call("GET", task["links"]["self"])["status"] == "cancelled"
            task = call("POST", url, 202, body(), uuid4())
            running = worker.claim(db)
            queued = call("POST", url, 202, body(), uuid4())
            db.execute("UPDATE core.project SET status='archived' WHERE id=%s", (pid,))
            call("GET", download, 404)
            call("GET", loc, 404)
            call("GET", cap, 404)
            assert (
                db.execute(
                    "SELECT status FROM simulation.experiment WHERE simulation_id=%s",
                    (queued["simulation_id"],),
                ).fetchone()["status"]
                == "cancelled"
            )
            from ssas_api.archived_projects import prepare, finish
            from fastapi import HTTPException

            hls = root / "hls"
            hls.mkdir()
            try:
                with db.transaction(), db.cursor() as cur:
                    prepare(cur, actor(), pid, hls)
            except HTTPException as e:
                assert e.status_code == 409
            else:
                raise AssertionError("Deleted while cancellation was pending")
            with patch.object(worker, "claim", return_value=running):
                worker.once()
            with db.transaction(), db.cursor() as cur:
                prepare(cur, actor(), pid, hls)
            with db.transaction(), db.cursor() as cur:
                assert finish(cur, actor(), pid, hls)
            assert not db.execute("SELECT 1 FROM simulation.experiment").fetchone()
            assert not list(root.rglob("samples.sqlite"))
        except Exception:
            traceback.print_exc()
            raise
    print("isolated HTTP passed")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--user", required=True)
    p.add_argument("--sitename", required=True)
    p.add_argument("--run-id", type=UUID, required=True)
    p.add_argument("--isolated", action="store_true")
    args = p.parse_args()
    if args.isolated:
        with disposable() as values:
            exercise(args, *values)
    else:
        backend = load_backend()
        with local_api_as_user(args.user) as api:
            with backend.pool.connection() as db:
                assert db.execute(
                    """SELECT 1 FROM core.processing_run r JOIN core.project p ON p.id=r.project_id
                    JOIN core.site s ON s.id=p.site_id WHERE r.id=%s AND s.name=%s""",
                    (args.run_id, args.sitename),
                ).fetchone()
            for name in ("sumo-capabilities", "sumo-simulations"):
                res = api.request("GET", f"/api/runs/{args.run_id}/" + name)
                api.expect(res, 200)
                assert res.headers["cache-control"] == "private, no-store"
                print(name, res.status_code)
