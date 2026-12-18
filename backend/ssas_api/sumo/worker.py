"""Run with the API environment and PYTHONPATH=backend. Each claim runs once."""

from contextlib import suppress
import errno
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from zipfile import BadZipFile
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .common import (
    RUN,
    Failure,
    artifacts,
    digest,
    directory,
    encode,
    file_hash,
    fingerprint,
    issue,
    policy,
    require,
    signature,
    source_file,
)
from .source import validate
from .results import process
from . import replay_source

FILES = {
    "simulated.fcd.xml": ("simulation_fcd", "application/xml"),
    "tripinfo.xml": ("simulation_tripinfo", "application/xml"),
    "comparison.json": ("simulation_comparison", "application/json"),
}


def connect(dsn):
    return psycopg.connect(dsn, row_factory=dict_row, autocommit=True)


def size(path):
    return sum(p.stat().st_size for p in path.iterdir() if p.is_file())


def snapshot(db, run, artifact, config):
    return fingerprint(db, run, artifact, signature(db, run["run_id"]), config)


def check_sources(dsn, config):
    # Catalog checks never originate in a GET request.
    with connect(dsn) as db:
        runs = db.execute(
            RUN
            + """WHERE p.status<>'archived' AND s.status<>'archived'
            AND r.status IN ('approved','qa_required','superseded') AND EXISTS
            (SELECT FROM storage.artifact WHERE run_id=r.id AND available
             AND artifact_type='sumo_export_bundle')"""
        ).fetchall()
        for run in runs:
            for a in artifacts(db, run):
                fp = snapshot(db, run, a, config)
                if fp == a["fingerprint"]:
                    continue
                blockers = []
                try:
                    validate(db, source_file(db, run, a), run, a, config)
                except Failure as e:
                    blockers.append(issue(e.code, str(e), e.ids, config["issue_limit"]))
                except (
                    BadZipFile,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    OSError,
                    ArithmeticError,
                ):
                    blockers.append(issue("source_invalid", "無法解析匯出來源"))
                db.execute(
                    """INSERT INTO simulation.source_check(artifact_id,fingerprint,report)
                      VALUES(%s,%s,%s) ON CONFLICT(artifact_id) DO UPDATE SET
                      fingerprint=excluded.fingerprint,report=excluded.report,checked_at=now()""",
                    (a["id"], fp, Jsonb(dict(blockers=blockers))),
                )


def execute_job(dsn, sid, path, executable):
    with connect(dsn) as db:
        job = db.execute("SELECT * FROM simulation.experiment WHERE simulation_id=%s", (sid,)).fetchone()
        cfg = job["policy"]
        params = job["parameters"]
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            run = db.execute(RUN + " WHERE r.id=%s", (job["run_id"],)).fetchone()
            a = next(
                (a for a in artifacts(db, run) if str(a["id"]) == job["source"]["artifact_id"]), None
            )
            require(
                a
                and snapshot(db, run, a, cfg) == job["fingerprint"]
                and run["run_status"] in ("approved", "qa_required", "superseded"),
                "source_changed",
                "來源快照已改變",
            )
            is_replay = params['mode'] == replay_source.MODE
            data = validate(db, source_file(db, run, a), run, a, cfg, path,
                            'routes' if is_replay else params['mode'])
            if is_replay:
                require(replay_source.snapshot(db, run, cfg) == job['source']['replay_snapshot'],
                        'source_changed', '重播尺寸來源已改變')
        current = db.execute(RUN + " WHERE r.id=%s", (job["run_id"],)).fetchone()
        version = next((row for row in artifacts(db, current) if row["id"] == a["id"]), None)
        require(
            version and snapshot(db, current, version, cfg) == job["fingerprint"],
            "source_changed",
            "快照完成前來源已改變",
        )
        job["end"] = (
            max(v[-1]["physical_time_seconds"] for v in data[0].values()) + params["drain_time_s"]
        )
        require(
            db.execute(
                """UPDATE simulation.experiment SET phase='simulating',updated_at=now(),
              source=source||jsonb_build_object('snapshot_at',now()),
              progress=jsonb_build_object('simulation_end_s',%s::double precision)
              WHERE simulation_id=%s AND status='running'""",
                (job["end"], sid),
            ).rowcount,
            "cancelled",
            "實驗已取消",
        )
        if is_replay:
            from .replay import execute
            report = execute(path, job, run, data, executable)
            require(size(path) <= cfg['limits']['max_output_bytes'], 'output_limit', '重播檔案超出配額')
            require(db.execute("""UPDATE simulation.experiment SET phase='processing',updated_at=now()
                WHERE simulation_id=%s AND status='running'""", (sid,)).rowcount,
                'cancelled', '實驗已取消')
            (path / 'result.json').write_bytes(encode(report))
            return
        cmd = [
            executable,
            "--net-file",
            "net.xml",
            "--route-files",
            "demand.xml",
            "--begin",
            "0",
            "--end",
            str(job["end"]),
            "--seed",
            str(params["seed"]),
            "--step-length",
            str(params["step_length_s"]),
            "--fcd-output",
            "simulated.fcd.xml",
            "--tripinfo-output",
            "tripinfo.xml",
            "--tripinfo-output.write-unfinished",
            "--tripinfo-output.write-undeparted",
            "--summary-output",
            "summary.xml",
            "--collision-output",
            "collisions.xml",
            "--no-step-log",
            "--precision",
            str(sys.float_info.dig),
            "--xml-validation",
            "never",
            "--xml-validation.net",
            "never",
        ]
        with (path / "warnings.log").open("wb") as log:
            result = subprocess.run(
                cmd,
                cwd=path,
                env={"LANG": "C"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
            )
        require(size(path) <= cfg["limits"]["max_output_bytes"], "output_limit", "模擬檔案超出配額")
        require(result.returncode == 0, "sumo_failed", "SUMO 程序失敗")
        require(
            all(
                (path / n).is_file()
                for n in ("summary.xml", "simulated.fcd.xml", "tripinfo.xml", "collisions.xml")
            ),
            "output_missing",
            "缺少必要模擬輸出",
        )
        require(
            db.execute(
                """UPDATE simulation.experiment SET phase='processing',updated_at=now()
                              WHERE simulation_id=%s AND status='running'""",
                (sid,),
            ).rowcount,
            "cancelled",
            "實驗已取消",
        )
        try:
            report = process(path, job, run, data)
            (path / "result.json").write_bytes(encode(report))
        except (ET.ParseError, KeyError, TypeError, ValueError, ArithmeticError):
            raise Failure("parse_failed", "無法解析 SUMO 輸出") from None


def publish(db, job, path, root):
    sid = job["simulation_id"]
    report = json.loads((path / "result.json").read_bytes())
    # Publication and archive lock the project first, then the same experiment.
    with db.transaction():
        run = db.execute(RUN + " WHERE r.id=%s FOR SHARE OF p", (job["run_id"],)).fetchone()
        lock = db.execute(
            """SELECT status FROM simulation.experiment WHERE simulation_id=%s
            AND worker_id=%s AND lease_until>clock_timestamp() FOR UPDATE""",
            (sid, job["worker_id"]),
        ).fetchone()
        require(
            lock and lock["status"] == "running" and run["project_status"] != "archived",
            "cancelled",
            "實驗已取消",
        )
        if job['parameters']['mode'] == replay_source.MODE:
            artifact = next((a for a in artifacts(db, run)
                             if str(a['id']) == job['source']['artifact_id']), None)
            require(artifact and snapshot(db, run, artifact, job['policy']) == job['fingerprint']
                    and replay_source.snapshot(db, run, job['policy']) == job['source']['replay_snapshot'],
                    'source_changed', '重播發布前來源已改變')
        dest = path.parent / str(sid)
        path.rename(dest)
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO simulation.vehicle VALUES(%s,%s,%s)",
                [(sid, int(row["vehicle_id"]), Jsonb(row)) for row in report["rows"]],
            )
        for filename, (kind, mime) in FILES.items():
            f = dest / filename
            relative = str(f.relative_to(root))
            aid = db.execute(
                """INSERT INTO storage.artifact(site_id,project_id,run_id,stage,
                artifact_type,storage_key,relative_path,checksum_sha256,size_bytes,mime_type)
                VALUES(%s,%s,%s,'sumo_simulation',%s,%s,%s,%s,%s,%s) RETURNING id""",
                (
                    run["site_id"],
                    run["project_id"],
                    run["run_id"],
                    kind,
                    relative,
                    relative,
                    file_hash(f),
                    f.stat().st_size,
                    mime,
                ),
            ).fetchone()["id"]
            db.execute("INSERT INTO simulation.file VALUES(%s,%s,%s)", (aid, sid, filename))
        db.execute(
            """UPDATE simulation.experiment SET status='succeeded',phase='completed',
            updated_at=now(),finished_at=now(),lease_until=NULL,progress=%s,
            runtime=runtime||%s,counts=counts||%s,warnings=%s,scene=%s,comparison=%s WHERE simulation_id=%s""",
            (
                Jsonb(report["progress"]),
                Jsonb(dict(step_length_s=report["step_length_s"])),
                Jsonb(dict(simulated_samples=report["simulated_samples"])),
                Jsonb(report["comparison"]["warnings"]),
                Jsonb(report["scene"]),
                Jsonb(report["comparison"]),
                sid,
            ),
        )


def error(code, message):
    return Jsonb(
        dict(
            code=code,
            message=message,
            retryable=code in ("worker_lost", "timeout", "worker_error"),
            diagnostic_artifact_id=None,
        )
    )


class Worker:
    def __init__(self, dsn, config):
        self.dsn, self.config, self.id = dsn, config, uuid4()
        self.executable = shutil.which("sumo")
        require(
            self.executable and shutil.which("prlimit"), "worker_unavailable", "缺少 SUMO 或資源限制工具"
        )
        self.version = subprocess.check_output([self.executable, "--version"], text=True).splitlines()[0]

    def beat(self, db):
        require(
            os.access(self.executable, os.X_OK) and shutil.which("prlimit"),
            "worker_unavailable",
            "執行環境已失效",
        )
        db.execute(
            """INSERT INTO simulation.runtime(worker_id,sumo_version,policy_hash) VALUES(%s,%s,%s)
            ON CONFLICT(worker_id) DO UPDATE SET heartbeat_at=clock_timestamp()""",
            (self.id, self.version, digest(encode(self.config))),
        )
        db.execute(
            """UPDATE simulation.experiment SET status='failed',phase='failed',error=%s,
            updated_at=now(),finished_at=now(),lease_until=NULL WHERE status IN ('running','cancelling')
            AND lease_until<clock_timestamp()""",
            (error("worker_lost", "模擬 worker 租約已失效"),),
        )

    def claim(self, db):
        self.beat(db)
        cp = self.config["comparison_policy"]
        runtime = dict(
            sumo_version=self.version,
            worker_version="v2-observed-replay",
            comparison_policy_id=cp["id"],
            comparison_policy_version=cp["version"],
        )
        return db.execute(
            """UPDATE simulation.experiment SET status='running',phase='validating',
            started_at=now(),updated_at=now(),worker_id=%s,heartbeat_at=now(),runtime=%s,
            lease_until=now()+make_interval(secs=>%s) WHERE simulation_id=(
            SELECT simulation_id FROM simulation.experiment WHERE status='queued'
            ORDER BY created_at,simulation_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *""",
            (self.id, Jsonb(runtime), self.config["lease_s"]),
        ).fetchone()

    def supervise(self, db, job, path):
        cfg = job["policy"]
        limits = cfg["limits"]
        cmd = [
            "prlimit",
            f"--cpu={cfg['cpu_s']}",
            f"--as={cfg['memory_bytes']}",
            f"--fsize={limits['max_output_bytes']}",
            "--",
            sys.executable,
            "-m",
            __spec__.name,
            "--child",
            str(job["simulation_id"]),
            str(path),
            self.executable,
        ]
        start = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                k: os.environ[k]
                for k in ("PATH", "PYTHONPATH", "PYTHONNOUSERSITE", "LANG")
                if k in os.environ
            },
        )
        offset = 0
        try:
            proc.stdin.write(encode(self.dsn))
            proc.stdin.close()
            while True:
                self.beat(db)
                require(
                    db.execute(
                        """UPDATE simulation.experiment SET heartbeat_at=now(),updated_at=now(),
                    lease_until=now()+make_interval(secs=>%s) WHERE simulation_id=%s AND worker_id=%s
                    AND status='running' AND lease_until>clock_timestamp()""",
                        (cfg["lease_s"], job["simulation_id"], self.id),
                    ).rowcount,
                    "cancelled",
                    "實驗已取消",
                )
                require(time.monotonic() - start <= limits["wall_timeout_s"], "timeout", "實驗執行逾時")
                require(size(path) <= limits["max_output_bytes"], "output_limit", "模擬檔案超出配額")
                summary = path / "summary.xml"
                if summary.is_file():
                    with summary.open("rb") as stream:
                        stream.seek(offset)
                        latest = None
                        for line in stream:
                            if not line.endswith(b"\n"):
                                break
                            offset = stream.tell()
                            if line.strip().startswith(b"<step "):
                                latest = ET.fromstring(line)
                        if latest is not None:
                            progress = {
                                k: int(latest.get(k))
                                for k in ("loaded", "arrived", "running", "waiting")
                            }
                            progress.update(
                                simulation_time_s=float(latest.get("time")),
                                departed=int(latest.get("inserted")),
                            )
                            db.execute(
                                "UPDATE simulation.experiment SET progress=progress||%s WHERE simulation_id=%s AND status='running'",
                                (Jsonb(progress), job["simulation_id"]),
                            )
                if proc.poll() is not None:
                    if proc.returncode:
                        detail = json.loads(proc.stdout.read() or b"{}")
                        raise Failure(
                            detail.get("code", "worker_error"), detail.get("message", "背景處理失敗")
                        )
                    require((path / "result.json").is_file(), "output_missing", "缺少比較結果")
                    return
                try:
                    proc.wait(timeout=cfg["heartbeat_s"])
                except subprocess.TimeoutExpired:
                    continue
        finally:
            # The group can still contain SUMO if the processing child hit a resource limit.
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            proc.stdout.close()

    def once(self):
        with connect(self.dsn) as db:
            job = self.claim(db)
            if not job:
                return False
            try:
                run = db.execute(RUN + " WHERE r.id=%s", (job["run_id"],)).fetchone()
                root, base = directory(db, run)
                parent = base / "simulations"
                require(parent.resolve() == parent)
                parent.mkdir(exist_ok=True)
                if job['parameters']['mode'] == replay_source.MODE:
                    # Failed/cancelled replay diagnostics remain private and are never
                    # advertised as completed results. No automatic retry or source writes.
                    tmp = Path(tempfile.mkdtemp(dir=parent,prefix='.'+str(job['simulation_id'])))
                    try:
                        self.supervise(db, job, tmp)
                        publish(db, job, tmp, root)
                    finally:
                        if tmp.exists():
                            failed = parent / str(job['simulation_id'])
                            if not failed.exists():tmp.rename(failed)
                else:
                    with tempfile.TemporaryDirectory(
                        dir=parent, prefix="." + str(job["simulation_id"])
                    ) as tmp:
                        self.supervise(db, job, Path(tmp))
                        publish(db, job, Path(tmp), root)
            except Exception as e:
                failure = e if isinstance(e, Failure) else Failure("worker_error", "背景處理失敗")
                db.execute(
                    """UPDATE simulation.experiment SET updated_at=now(),finished_at=now(),lease_until=NULL,
                    status=CASE WHEN status='cancelling' THEN 'cancelled' ELSE 'failed' END,
                    phase=CASE WHEN status='cancelling' THEN 'cancelled' ELSE 'failed' END,
                    error=CASE WHEN status='cancelling' THEN NULL ELSE %s::jsonb END
                    WHERE simulation_id=%s AND worker_id=%s AND status IN ('running','cancelling')""",
                    (error(failure.code, str(failure)), job["simulation_id"], self.id),
                )
            return True


def database_dsn():
    """A user service can share the local API's existing DSN without persisting a second copy."""
    if os.environ.get("SSAS_DATABASE_DSN"):
        return os.environ["SSAS_DATABASE_DSN"]
    unit = os.environ["SSAS_SUMO_API_UNIT"]
    pid = int(subprocess.check_output(
        ["systemctl", "show", "--property=MainPID", "--value", unit], text=True
    ))
    proc = Path("/proc") / str(pid)
    if pid > 0 and proc.stat().st_uid == os.getuid() and (
        proc / "cwd"
    ).resolve() == Path(__file__).resolve().parents[2]:
        with (proc / "environ").open("rb") as environ:
            for item in environ.read().split(b"\0"):
                key, _, value = item.partition(b"=")
                if key == b"SSAS_DATABASE_DSN" and value:
                    return value.decode()
    raise RuntimeError("Local SSAS API connection unavailable")


def main():
    if sys.argv[1:2] == ["--child"]:
        try:
            execute_job(json.load(sys.stdin), sys.argv[2], Path(sys.argv[3]), sys.argv[4])
        except (BadZipFile, ValueError, KeyError, AttributeError, TypeError, ArithmeticError):
            print(json.dumps(dict(code="source_invalid", message="來源資料無法解析")))
            sys.exit(1)
        except OSError as e:
            if e.errno != errno.EFBIG:
                raise
            print(json.dumps(dict(code="output_limit", message="模擬檔案超出配額")))
            sys.exit(1)
        except Failure as e:
            print(json.dumps(dict(code=e.code, message=str(e))))
            sys.exit(1)
        return
    config = policy(os.environ["SSAS_SUMO_POLICY"])
    worker = Worker(database_dsn(), config)
    stop = threading.Event()

    def catalog():
        while not stop.is_set():
            try:
                check_sources(worker.dsn, config)
            except Exception as e:
                print("SUMO source check:", type(e).__name__, file=sys.stderr)
            stop.wait(config["lease_s"])

    threading.Thread(target=catalog, daemon=True).start()
    try:
        while True:
            if not worker.once():
                stop.wait(config["heartbeat_s"])
    finally:
        stop.set()
        with connect(worker.dsn) as db:
            db.execute("DELETE FROM simulation.runtime WHERE worker_id=%s", (worker.id,))


if __name__ == "__main__":
    main()
