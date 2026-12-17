"""Subprocess smoke test with the service interpreter and only the disposable DSN."""

from argparse import Namespace
import os
import sys
import subprocess
import time
from uuid import uuid4
from api_sumo_simulations import disposable, fixture, local_api_as_user, ROOT

args = Namespace(user=uuid4().hex, sitename=uuid4().hex, run_id=uuid4())
with disposable() as (db, root, dsn):
    assert db.info.dbname.startswith("simulation_test_")
    fixture(db, root, args)
    worker = subprocess.Popen(
        [sys.argv[1], "-m", "ssas_api.sumo.worker"],
        cwd=ROOT / "backend",
        env={k: os.environ[k] for k in ("SSAS_SUMO_POLICY", "SSAS_DATABASE_DSN", "PATH")},
    )
    try:
        with local_api_as_user(args.user) as api:
            url = f"/api/runs/{args.run_id}/sumo-"
            until = time.monotonic() + 30
            while True:
                cap = api.request("GET", url + "capabilities").json()
                if cap["available"]:
                    break
                assert worker.poll() is None and time.monotonic() < until, cap["blockers"]
                time.sleep(0.1)
            opt = next(x for x in cap["source_options"] if x["ready"])
            request = dict(
                source_artifact_id=opt["source_artifact_id"],
                source_token=opt["source_token"],
                mode="flows",
                **{k: p["default"] for k, p in cap["parameter_policy"].items()},
            )
            result = api.http.post(
                url + "simulations",
                json=request,
                headers={"Idempotency-Key": str(uuid4()), "Origin": api.base_url},
            )
            api.expect(result, 202)
            while True:
                data = api.request("GET", result.headers["Location"]).json()
                if data["poll_after_ms"] is None:
                    break
                assert worker.poll() is None and time.monotonic() < until
                time.sleep(data["poll_after_ms"] / 1000)
            assert data["results_ready"], data["error"]
            print(data["status"], data["runtime"], data["counts"])
    finally:
        worker.terminate()
        worker.wait()
