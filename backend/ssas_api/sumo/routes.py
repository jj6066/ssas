"""Authenticated, bounded queries for immutable baseline simulations."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import sqlite3
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictInt, StrictFloat
from psycopg.types.json import Jsonb

from .common import (
    RUN_COLUMNS,
    RUN_JOIN,
    artifacts,
    digest,
    directory,
    encode,
    fingerprint,
    issue,
    signature,
    Failure,
)
from .source import MODES
from . import replay_source


class ReplayOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    interpolation: Literal['linear_consecutive_frames']
    max_gap_s: StrictFloat
    endpoint_policy: Literal['inside_observed_interval']
    missing_speed_policy: Literal['preserve_null']
    assessment: Literal['measurements_only']

WRITE = {"owner", "admin", "analyst"}
ACTIVE = ("queued", "running", "cancelling")
BASE = "/api/sumo-simulations"
RUN_PATH = "/api/runs/{run_id}/sumo-simulations"
ITEM = BASE + "/{simulation_id}"
COLUMNS = """simulation_id,run_id,status,phase,created_at,updated_at,started_at,finished_at,
heartbeat_at,parameters,source,runtime,progress,counts,warnings,error"""


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source_artifact_id: UUID
    source_token: str
    mode: Literal["routes", "flows", "observed_replay"]
    seed: StrictInt
    step_length_s: StrictFloat
    drain_time_s: StrictFloat
    replay: ReplayOptions | None = None


def fail(status, code, message, fields=None, headers=None):
    raise HTTPException(status, dict(code=code, message=message, fields=fields or {}), headers=headers)


def missing():
    fail(404, "not_found", "找不到資源或無權存取")


def access(db, user, run_id, write=False):
    row = db.execute(
        "SELECT m.role,"
        + RUN_COLUMNS
        + RUN_JOIN
        + """JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id
        WHERE r.id=%s AND m.user_id=%s AND p.status<>'archived' AND s.status<>'archived'"""
        + (" FOR SHARE OF p,r,m" if write else ""),
        (run_id, user["id"]),
    ).fetchone()
    if not row:
        missing()
    row["can_write"] = row["role"] in WRITE
    if write and not row["can_write"]:
        fail(403, "forbidden", "需要工作區寫入權限")
    return row


def experiment(db, user, sid, *, write=False, result=False):
    ref = db.execute(
        "SELECT run_id FROM simulation.experiment WHERE simulation_id=%s", (sid,)
    ).fetchone()
    if not ref:
        missing()
    run = access(db, user, ref["run_id"], write)
    item = db.execute(
        f"SELECT {COLUMNS} FROM simulation.experiment WHERE simulation_id=%s"
        + (" FOR UPDATE" if write else ""),
        (sid,),
    ).fetchone()
    if not item:
        missing()
    if result and item["status"] != "succeeded":
        fail(409, "results_not_ready", "實驗結果尚未完整發布")
    return run, item


def present(run, row, limits):
    obj = dict(row)
    ready = row["status"] == "succeeded"
    url = f"{BASE}/{row['simulation_id']}"
    obj.update(
        project_id=run["project_id"],
        site_id=run["site_id"],
        results_ready=ready,
        poll_after_ms=limits["poll_after_ms"] if row["status"] in ACTIVE else None,
        links={
            "self": url,
            **{
                k: url + "/" + k if ready else None
                for k in ("scene", "trajectories", "comparison", "vehicles", "artifacts")
            },
        },
    )
    for key, names in [
        (
            "runtime",
            "sumo_version worker_version comparison_policy_id comparison_policy_version step_length_s",
        ),
        ("progress", "simulation_time_s simulation_end_s loaded departed arrived running waiting"),
    ]:
        obj[key] = {k: row[key].get(k) for k in names.split()}
    return obj


def register(app, pool, current_user, secret, config):
    router = APIRouter()
    authenticated = Depends(current_user)
    key_header = Header(alias="Idempotency-Key")
    limits = config["limits"]
    key = hmac.digest(secret.encode(), b"ssas.sumo.v1", "sha256")

    def token(scope, value):
        data = encode([scope, value])
        return base64.urlsafe_b64encode(hmac.digest(key, data, "sha256") + data).decode()

    def unpack(scope, value):
        try:
            raw = base64.b64decode(value, altchars=b"-_", validate=True)
            mac, body = raw[: hashlib.sha256().digest_size], raw[hashlib.sha256().digest_size :]
            if hmac.compare_digest(mac, hmac.digest(key, body, "sha256")):
                kind, result = json.loads(body)
                if kind == scope:
                    return result
        except (ValueError, TypeError):
            pass
        if scope in ("source", "replay_source"):
            fail(409, "source_changed", "來源版本憑證失效，請重新讀取")
        fail(422, "invalid_cursor", "分頁游標與查詢不符")

    def pagination(scope, query, limit, cursor, points=False):
        maximum = limits["max_points_per_page" if points else "max_list_limit"]
        n = limit if limit is not None else maximum if points else limits["default_list_limit"]
        if not 0 < n <= maximum:
            fail(422, "invalid_limit", "分頁筆數超出範圍")
        binding = digest(encode([scope, query, n]))
        return n, unpack(binding, cursor) if cursor is not None else None, lambda k: token(binding, k)

    def runtime(db):
        worker = db.execute(
            """SELECT sumo_version FROM simulation.runtime WHERE
          heartbeat_at>clock_timestamp()-make_interval(secs=>%s) AND policy_hash=%s
          ORDER BY heartbeat_at DESC LIMIT 1""",
            (config["lease_s"], digest(encode(config))),
        ).fetchone()
        return dict(worker_available=bool(worker), sumo_version=worker and worker["sumo_version"])

    def sources(db, run, actor):
        warnings = [issue("estimated_network", "路網為影像推估")]
        if run["current_run_id"] != run["run_id"]:
            warnings.append(issue("non_current_run", "所選分析並非目前版本"))
        options = []
        blockers = []
        if run["run_status"] not in ("approved", "qa_required", "superseded") or not run["finished_at"]:
            blockers.append(issue("source_not_ready", "來源分析尚未完成"))
            return options, blockers, warnings, None
        available = artifacts(db, run)
        if not available:
            blockers.append(issue("source_not_ready", "沒有可用的 SUMO 匯出包"))
            return options, blockers, warnings, None
        sig = signature(db, run["run_id"])
        expires = datetime.now(timezone.utc) + timedelta(seconds=limits["source_token_ttl_s"])
        replay_snapshot = None
        replay_blockers = []
        try:
            replay_snapshot = replay_source.snapshot(db, run, config)
        except (Failure, OSError) as exc:
            replay_blockers = [issue(getattr(exc, 'code', 'replay_dimensions_unavailable'),
                                    str(exc) if isinstance(exc, Failure) else '重播尺寸來源無法讀取')]
        for a in available:
            fp = fingerprint(db, run, a, sig, config)
            problems = (
                a["report"]["blockers"]
                if a["fingerprint"] == fp
                else [issue("source_not_ready", "等待背景檢查來源版本")]
            )
            options.append(
                dict(
                    source_artifact_id=a["id"],
                    checksum_sha256=a["checksum_sha256"],
                    source_token=token(
                        "source", [actor, run["run_id"], a["id"], fp, expires.timestamp()]
                    ),
                    expires_at=expires,
                    modes=list(MODES) + ([replay_source.MODE] if not problems and replay_snapshot else []),
                    replay=dict(
                        ready=not problems and replay_snapshot is not None,
                        blockers=problems + replay_blockers,
                        source_token=token('replay_source', [actor, run['run_id'], a['id'], fp,
                            replay_snapshot['revision'], expires.timestamp()]) if replay_snapshot else None,
                        source_snapshot=replay_snapshot,
                        assessment='measurements_only',
                        metrics_available=[],
                    ),
                    ready=not problems,
                    observed_vehicle_count=sig["vehicles"],
                    observed_sample_count=sig["samples"],
                    initial_speed_policy="first_valid_nonnegative",
                    blockers=problems,
                    warnings=warnings,
                )
            )
        if not any(x["ready"] for x in options):
            blockers.extend(p for x in options for p in x["blockers"])
        return options, blockers, warnings, sig

    @router.get("/api/runs/{run_id}/sumo-capabilities")
    def capabilities(run_id: UUID, user=authenticated):
        with pool.connection() as db:
            run = access(db, user, run_id)
            options, blockers, warnings, _ = sources(db, run, user["id"])
            env = runtime(db)
            if not env["worker_available"]:
                blockers.append(issue("worker_unavailable", "模擬服務未就緒"))
            return dict(
                run_id=run_id,
                project_id=run["project_id"],
                site_id=run["site_id"],
                available=not blockers,
                permissions=dict(
                    can_read=True, can_create=run["can_write"], can_cancel=run["can_write"]
                ),
                source_options=options,
                runtime=env,
                limits=limits,
                parameter_policy=config["parameter_policy"],
                comparison_policy=config["comparison_policy"],
                blockers=blockers,
                warnings=warnings,
            )

    @router.post(RUN_PATH, status_code=202)
    def create(
        run_id: UUID,
        body: Create,
        response: Response,
        request_key: UUID = key_header,
        user=authenticated,
    ):
        with pool.connection() as db:
            run = access(db, user, run_id, True)
            actor = user["id"]
            workspace = run["workspace_id"]
            db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("simulation:" + str(workspace),))
            payload = body.model_dump(exclude_none=True)
            request_hash = digest(encode(payload))
            old = db.execute(
                f"""SELECT {COLUMNS},request_hash FROM simulation.experiment
                WHERE actor=%s AND run_id=%s AND request_key=%s""",
                (actor, run_id, request_key),
            ).fetchone()
            if old:
                if old.pop("request_hash") != request_hash:
                    fail(409, "idempotency_conflict", "同一請求鍵已用於其他參數")
                response.status_code = 200
                return present(run, old, limits)
            is_replay = body.mode == replay_source.MODE
            if is_replay:
                from decimal import Decimal
                milliseconds = Decimal(str(body.step_length_s)) * 1000
                if (body.replay is None or body.replay.max_gap_s <= 0 or body.drain_time_s != 0
                    or milliseconds < 1 or milliseconds != milliseconds.to_integral_value()
                    or body.step_length_s > config['parameter_policy']['step_length_s']['max']):
                    fail(422, 'invalid_replay_parameter', '重播須明列插值／缺口規則、整毫秒步長及零延伸時間')
            elif body.replay is not None:
                fail(422, 'invalid_replay_parameter', '自由模擬不得攜帶重播設定')
            for field, spec in config["parameter_policy"].items():
                if is_replay and field in ('step_length_s', 'drain_time_s'):
                    continue
                if not spec["min"] <= payload[field] <= spec["max"]:
                    fail(422, "invalid_parameter", "參數超出限制", {field: spec})
            if (
                run["run_status"] not in ("approved", "qa_required", "superseded")
                or not run["finished_at"]
            ):
                fail(409, "source_not_ready", "來源分析尚未完成")
            options, _, warnings, sig = sources(db, run, actor)
            aid = payload.pop("source_artifact_id")
            scope = 'replay_source' if is_replay else 'source'
            binding = unpack(scope, payload.pop("source_token"))
            option = next((o for o in options if o["source_artifact_id"] == aid), None)
            current_token = (option['replay']['source_token'] if is_replay else option['source_token']) if option else None
            if (
                not current_token
                or binding[:-1] != unpack(scope, current_token)[:-1]
                or binding[-1] <= datetime.now(timezone.utc).timestamp()
            ):
                fail(409, "source_changed", "來源已更新或憑證過期")
            selected = option['replay'] if is_replay else option
            if not selected["ready"]:
                problem = selected["blockers"][0]
                code = problem["code"]
                fail(
                    409 if code in ("source_export_needs_refresh", "source_not_ready") else 422,
                    code,
                    problem["message"],
                    {"issues": selected["blockers"]},
                )
            if not runtime(db)["worker_available"]:
                fail(503, "worker_unavailable", "模擬服務未就緒")
            usage = db.execute(
                """SELECT count(*) FILTER(WHERE run_id=%s) AS active,
                count(*) FILTER(WHERE status='queued') AS queued FROM simulation.experiment
                WHERE workspace_id=%s AND status IN ('queued','running','cancelling')""",
                (run_id, workspace),
            ).fetchone()
            if usage["active"] >= limits["max_active_per_run"]:
                fail(409, "active_limit", "此分析的進行中實驗已滿")
            if usage["queued"] >= limits["max_queued_per_workspace"]:
                fail(
                    429,
                    "queue_full",
                    "工作區佇列已滿",
                    headers={"Retry-After": str(math.ceil(limits["poll_after_ms"] / 1000))},
                )
            source = dict(
                artifact_id=str(aid),
                checksum_sha256=option["checksum_sha256"],
                observation_signature=sig["sig"],
                calibration_id=str(run["calibration_id"]),
                exporter_version="first_valid_nonnegative",
                snapshot_at=None,
            )
            if is_replay:
                source['replay_snapshot'] = option['replay']['source_snapshot']
                warnings.append(issue('measurement_only', '觀測重播只報差異；容差與安全指標等價性未核定'))
            counts = dict(
                expected_vehicles=sig["vehicles"],
                observed_samples=sig["samples"],
                simulated_samples=None,
            )
            row = db.execute(
                f"""INSERT INTO simulation.experiment(run_id,workspace_id,actor,request_key,
                request_hash,parameters,policy,fingerprint,source,counts,warnings)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {COLUMNS}""",
                (
                    run_id,
                    workspace,
                    actor,
                    request_key,
                    request_hash,
                    Jsonb(payload),
                    Jsonb(config),
                    binding[3],
                    Jsonb(source),
                    Jsonb(counts),
                    Jsonb(warnings),
                ),
            ).fetchone()
            response.headers["Location"] = f"{BASE}/{row['simulation_id']}"
            return present(run, row, limits)

    @router.get(RUN_PATH)
    def history(run_id: UUID, limit: int | None = None, cursor: str | None = None, user=authenticated):
        with pool.connection() as db:
            run = access(db, user, run_id)
            n, last, sign = pagination("list", [user["id"], run_id], limit, cursor)
            clause = " AND (created_at,simulation_id)<(%s,%s)" if last else ""
            rows = db.execute(
                f"""SELECT {COLUMNS} FROM simulation.experiment WHERE run_id=%s
                {clause} ORDER BY created_at DESC,simulation_id DESC LIMIT %s""",
                [run_id, *(last or []), n + 1],
            ).fetchall()
            return dict(
                items=[present(run, r, limits) for r in rows[:n]],
                next_cursor=sign([rows[n - 1]["created_at"], rows[n - 1]["simulation_id"]])
                if len(rows) > n
                else None,
            )

    @router.get(ITEM)
    def detail(simulation_id: UUID, user=authenticated):
        with pool.connection() as db:
            return present(*experiment(db, user, simulation_id), limits)

    @router.post(ITEM + "/cancel", status_code=202)
    def cancel(simulation_id: UUID, response: Response, user=authenticated):
        with pool.connection() as db:
            run, row = experiment(db, user, simulation_id, write=True)
            if row["status"] == "cancelled":
                response.status_code = 200
            elif row["status"] not in ACTIVE:
                fail(409, "already_finished", "實驗已結束")
            else:
                row = db.execute(
                    f"""UPDATE simulation.experiment SET updated_at=now(),
                    status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,
                    phase=CASE WHEN status='queued' THEN 'cancelled' ELSE phase END,
                    finished_at=CASE WHEN status='queued' THEN now() END
                    WHERE simulation_id=%s RETURNING {COLUMNS}""",
                    (simulation_id,),
                ).fetchone()
            return present(run, row, limits)

    def document(sid, user, key):
        with pool.connection() as db:
            experiment(db, user, sid, result=True)
            return db.execute(
                f"SELECT {key} FROM simulation.experiment WHERE simulation_id=%s", (sid,)
            ).fetchone()[key]

    @router.get(ITEM + "/scene")
    def scene(simulation_id: UUID, user=authenticated):
        return document(simulation_id, user, "scene")

    @router.get(ITEM + "/comparison")
    def comparison(simulation_id: UUID, user=authenticated):
        return document(simulation_id, user, "comparison")

    @router.get(ITEM + "/artifacts")
    def files(simulation_id: UUID, user=authenticated):
        with pool.connection() as db:
            experiment(db, user, simulation_id, result=True)
            items = db.execute(
                """SELECT a.id,f.simulation_id,a.artifact_type,f.filename,a.mime_type,
                a.size_bytes,a.checksum_sha256 FROM simulation.file f JOIN storage.artifact a
                ON a.id=f.artifact_id WHERE f.simulation_id=%s AND a.available ORDER BY f.filename""",
                (simulation_id,),
            ).fetchall()
            for item in items:
                item["content_url"] = f"/api/artifacts/{item['id']}/content"
            return dict(simulation_id=simulation_id, items=items)

    @router.get(ITEM + "/vehicles")
    def vehicles(
        simulation_id: UUID,
        limit: int | None = None,
        cursor: str | None = None,
        user=authenticated,
    ):
        with pool.connection() as db:
            experiment(db, user, simulation_id, result=True)
            n, last, sign = pagination("vehicles", [user["id"], simulation_id], limit, cursor)
            rows = db.execute(
                """SELECT vehicle_id,detail FROM simulation.vehicle
                WHERE simulation_id=%s AND vehicle_id>%s ORDER BY vehicle_id LIMIT %s""",
                (simulation_id, last if last is not None else -1, n + 1),
            ).fetchall()
            return dict(
                items=[r["detail"] for r in rows[:n]],
                next_cursor=sign(rows[n - 1]["vehicle_id"]) if len(rows) > n else None,
            )

    @router.get(ITEM + "/trajectories")
    def points(
        simulation_id: UUID,
        source: Literal["observed", "simulated", "both"],
        start_s: float,
        end_s: float,
        vehicle_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        user=authenticated,
    ):
        with pool.connection() as db:
            run, _ = experiment(db, user, simulation_id, result=True)
            if not (
                math.isfinite(start_s)
                and math.isfinite(end_s)
                and 0 < end_s - start_s <= limits["max_window_s"]
            ):
                fail(422, "invalid_window", "物理時間區間無效")
            n, last, sign = pagination(
                "samples",
                [user["id"], simulation_id, source, start_s, end_s, vehicle_id],
                limit,
                cursor,
                True,
            )
            _, base = directory(db, run)
            path = base / "simulations" / str(simulation_id) / "samples.sqlite"
            if not path.is_file() or path.resolve() != path:
                fail(409, "results_not_ready", "回放檔案不存在")
            where = ["t>=?", "t<?"]
            args = [start_s, end_s]
            if vehicle_id is not None:
                if not vehicle_id.isascii() or not vehicle_id.isdecimal():
                    fail(422, "invalid_vehicle", "車號須為十進位字串")
                if not db.execute(
                    """SELECT 1 FROM simulation.vehicle WHERE simulation_id=%s
                    AND vehicle_id::text=%s""",
                    (simulation_id, vehicle_id),
                ).fetchone():
                    missing()
                where.append("vid=?")
                args.append(int(vehicle_id))
            if source != "both":
                where.append("src=?")
                args.append(source)
            if last:
                where.append("(t,src,vid)>(?,?,?)")
                args.extend(last)
            index = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
            try:
                rows = index.execute(
                    "SELECT t,src,vid,data FROM point WHERE "
                    + " AND ".join(where)
                    + " ORDER BY t,src,vid LIMIT ?",
                    args + [n + 1],
                ).fetchall()
            finally:
                index.close()
            return dict(
                simulation_id=simulation_id,
                source=source,
                start_s=start_s,
                end_s=end_s,
                samples=[json.loads(r[-1]) for r in rows[:n]],
                complete=len(rows) <= n,
                next_cursor=sign(rows[n - 1][:3]) if len(rows) > n else None,
            )

    app.state.simulation_download = download
    app.include_router(router)


def download(db, user, artifact_id):
    from ..run_artifacts import artifact_file_response

    row = db.execute(
        """SELECT a.*,f.simulation_id,f.filename FROM simulation.file f
        JOIN storage.artifact a ON a.id=f.artifact_id JOIN simulation.experiment x
        ON x.simulation_id=f.simulation_id AND a.run_id=x.run_id
        WHERE a.id=%s AND a.available AND a.stage='sumo_simulation' AND a.storage_backend='local'
        AND x.status='succeeded' AND a.artifact_type IN
        ('simulation_fcd','simulation_tripinfo','simulation_comparison')""",
        (artifact_id,),
    ).fetchone()
    if not row:
        missing()
    try:
        run = access(db, user, row["run_id"])
    except HTTPException as exc:
        exc.headers = {"Cache-Control": "private, no-store"}
        raise
    root, base = directory(db, run)
    path = base / "simulations" / str(row["simulation_id"]) / row["filename"]
    if (
        row["site_id"] != run["site_id"]
        or row["project_id"] != run["project_id"]
        or path.name != row["filename"]
        or path.resolve() != path
        or not path.is_file()
        or path != root / row["relative_path"]
    ):
        missing()
    response = artifact_file_response(path, row)
    response.headers["Cache-Control"] = "private, no-store"
    return response
