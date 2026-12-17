"""Copy one verified source snapshot into an isolated DB. All POSTs target the disposable DB."""

import argparse
import os
from uuid import UUID, uuid4
import shutil
import time
from psycopg.types.json import Jsonb
from api_sumo_simulations import disposable, fixture, local_api_as_user, running_api_environment
from ssas_api.sumo.worker import Worker, connect, check_sources
from ssas_api.sumo.common import RUN, observed_query, source_file, policy, directory, file_hash

p = argparse.ArgumentParser()
p.add_argument("--run-id", type=UUID, required=True)
args = p.parse_args()
args.user = args.sitename = uuid4().hex
with connect(running_api_environment()["SSAS_DATABASE_DSN"]) as source:
    source.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
    run = source.execute(RUN + " WHERE r.id=%s", (args.run_id,)).fetchone()
    artifact = source.execute(
        """SELECT * FROM storage.artifact WHERE run_id=%s AND artifact_type='sumo_export_bundle'
    AND available""",
        (args.run_id,),
    ).fetchone()
    f = source_file(source, run, artifact)
    rows = source.execute(observed_query(), (args.run_id,)).fetchall()
    with disposable() as (db, root, dsn):
        _, aid, old = fixture(db, root, args)
        fake = db.execute(RUN + " WHERE r.id=%s", (args.run_id,)).fetchone()
        _, base = directory(db, fake)
        db.execute("DELETE FROM storage.artifact WHERE id=%s", (old,))
        db.execute("UPDATE core.project SET current_run_id=NULL")
        db.execute("DELETE FROM tracking.carlist")
        db.execute("DELETE FROM storage.artifact WHERE id=%s", (aid,))
        db.execute("DELETE FROM core.processing_run")
        db.execute("DELETE FROM core.project")
        db.execute("DELETE FROM core.calibration_version")
        db.execute("UPDATE core.site SET casename=%s", (run["casename"],))
        db.execute(
            "INSERT INTO core.calibration_version(id,camera_id,version) SELECT %s,id,1 FROM core.camera",
            (run["calibration_id"],),
        )
        db.execute(
            """INSERT INTO core.project(id,site_id,calibration_id,name,status) VALUES(%s,%s,%s,%s,'ready')""",
            (run["project_id"], fake["site_id"], run["calibration_id"], uuid4().hex),
        )
        db.execute(
            """INSERT INTO core.processing_run(id,project_id,calibration_id,status,finished_at,parameters)
           VALUES(%s,%s,%s,'qa_required',now(),%s)""",
            (
                args.run_id,
                run["project_id"],
                run["calibration_id"],
                Jsonb(dict(calibration_snapshot=run["calibration"])),
            ),
        )
        dest = directory(db, run)[1] / "sumo" / "sumo-export.zip"
        dest.parent.mkdir(parents=True)
        shutil.copyfile(f, dest)
        db.execute(
            """INSERT INTO storage.artifact(site_id,project_id,run_id,artifact_type,relative_path,checksum_sha256,size_bytes)
               VALUES(%s,%s,%s,'sumo_export_bundle',%s,%s,%s)""",
            (
                fake["site_id"],
                run["project_id"],
                args.run_id,
                str(dest.relative_to(root)),
                artifact["checksum_sha256"],
                artifact["size_bytes"],
            ),
        )
        with db.cursor().copy(
            "COPY tracking.carlist (run_id,image_time_seconds,bottom_center_x_px,bottom_center_y_px,"
            + ",".join(rows[0])
            + ") FROM STDIN"
        ) as copy:
            for row in rows:
                copy.write_row((args.run_id, row["physical_time_seconds"], 1, 1, *row.values()))
        cfg = policy(os.environ["SSAS_SUMO_POLICY"])
        worker = Worker(dsn, cfg)
        check_sources(dsn, cfg)
        with local_api_as_user(args.user) as api:
            url = f"/api/runs/{args.run_id}/sumo-"
            for mode in ("routes", "flows"):
                worker.beat(db)
                caps = api.request("GET", url + "capabilities").json()
                assert caps["available"], caps["blockers"]
                opt = caps["source_options"][0]
                body = dict(
                    source_artifact_id=opt["source_artifact_id"],
                    source_token=opt["source_token"],
                    mode=mode,
                    **{k: v["default"] for k, v in cfg["parameter_policy"].items()},
                )
                task = api.http.post(
                    url + "simulations",
                    json=body,
                    headers={"Origin": api.base_url, "Idempotency-Key": str(uuid4())},
                )
                assert task.status_code == 202
                start = time.monotonic()
                worker.once()
                loc = task.headers["Location"]
                info = api.request("GET", loc).json()
                print(
                    mode,
                    time.monotonic() - start,
                    info["status"],
                    info["counts"],
                    info["error"],
                    flush=True,
                )
                assert info["results_ready"]
                counts = api.request("GET", loc + "/comparison").json()["counts"]
                print(counts, flush=True)
                assert (
                    counts["expected_vehicles"]
                    == opt["observed_vehicle_count"]
                    == counts["departed_vehicles"] + counts["not_departed_vehicles"]
                )
                assert (
                    counts["departed_vehicles"]
                    == counts["arrived_vehicles"]
                    + counts["removed_vehicles"]
                    + counts["unfinished_vehicles"]
                )
                assert file_hash(f) == file_hash(dest)
