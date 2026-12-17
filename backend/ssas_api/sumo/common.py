import hashlib
import json
import math
from pathlib import Path


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False
    ).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def issue(code, message, ids=(), limit=None, count=None):
    return dict(
        code=code,
        message=message,
        vehicle_ids=list(map(str, ids[:limit])),
        count=len(ids) if ids else count,
    )


class Failure(Exception):
    def __init__(self, code, message, ids=()):
        super().__init__(message)
        self.code, self.ids = code, ids


def require(condition, code="source_invalid", message="來源資料不完整或不一致"):
    if not condition:
        raise Failure(code, message)


def policy(path):
    config = json.loads(Path(path).read_text())
    for name in ("seed", "step_length_s", "drain_time_s"):
        spec = config["parameter_policy"][name]
        for key in ("min", "max", "default"):
            value = spec[key]
            require(type(value) in (int, float) and math.isfinite(value))
            if name == "seed":
                require(type(value) is int)
        require(0 <= spec["min"] <= spec["default"] <= spec["max"])
    require(config["parameter_policy"]["step_length_s"]["min"] > 0)
    limits = config["limits"]
    for key in (
        "max_active_per_run",
        "max_queued_per_workspace",
        "wall_timeout_s",
        "max_output_bytes",
        "max_window_s",
        "max_points_per_page",
        "max_list_limit",
        "default_list_limit",
        "poll_after_ms",
        "source_token_ttl_s",
    ):
        require(type(limits[key]) is int and limits[key] > 0)
    require(limits["default_list_limit"] <= limits["max_list_limit"])
    for key in ("lease_s", "heartbeat_s", "cpu_s", "memory_bytes", "max_input_bytes", "issue_limit"):
        require(type(config[key]) is int and config[key] > 0)
    require(config["heartbeat_s"] < config["lease_s"])
    cmp = config["comparison_policy"]
    require(cmp["id"] and cmp["version"])
    for key in ("max_observed_gap_s", "max_simulated_gap_s"):
        require(math.isfinite(cmp[key]) and cmp[key] > 0)
    return config


def directory(conn, run):
    settings = {
        r["config_key"]: r["value"]
        for r in conn.execute(
            """SELECT config_key,config_value #>> '{}' AS value FROM public._systeminfo
           WHERE config_key IN ('root_path','trans_directory')"""
        )
    }
    root, trans = Path(settings["root_path"]), Path(settings["trans_directory"])
    case = run["casename"]
    require(
        root.is_absolute()
        and trans.parts
        and not trans.is_absolute()
        and ".." not in trans.parts
        and case
        and Path(case).name == case
        and case != ".."
    )
    root = root.resolve(strict=True)
    base = root / trans / case / "projects" / "runs" / str(run["run_id"])
    require(base.resolve() == base)
    return root, base


RUN_COLUMNS = """r.id AS run_id,r.project_id,r.status AS run_status,r.calibration_id,
  r.parameters->'calibration_snapshot' AS calibration,p.site_id,s.workspace_id,s.casename,
  p.current_run_id,p.status AS project_status,r.finished_at"""
RUN_JOIN = """ FROM core.processing_run r JOIN core.project p ON p.id=r.project_id
  JOIN core.site s ON s.id=p.site_id """


RUN = "SELECT " + RUN_COLUMNS + RUN_JOIN


def observed_query():
    return """SELECT flag,frameid,classid,physical_time_seconds,bottom_center_x_m,bottom_center_y_m,
      center_x_m,center_y_m,safety_heading_rad,speed_mps,acceleration_mps2
      FROM tracking.carlist WHERE run_id=%s AND flag>=0 AND classid IS NOT NULL
      ORDER BY physical_time_seconds,flag,frameid"""


def signature(conn, run_id):
    # The digest binds the exact selected columns, including nulls, in a fixed order.
    return conn.execute(
        """SELECT encode(sha256(convert_to(string_agg(row_to_json(o)::text,
        E'\\n' ORDER BY physical_time_seconds,flag,frameid),'UTF8')),'hex') AS sig,
        count(*) AS samples,count(distinct flag) AS vehicles FROM ("""
        + observed_query()
        + ") o",
        (run_id,),
    ).fetchone()


def artifacts(conn, run):
    return conn.execute(
        """SELECT a.id,a.checksum_sha256,a.size_bytes,a.relative_path,a.storage_key,
        c.fingerprint,c.report FROM storage.artifact a LEFT JOIN simulation.source_check c
        ON c.artifact_id=a.id WHERE a.run_id=%s AND a.project_id=%s AND a.site_id=%s
        AND a.artifact_type='sumo_export_bundle' AND a.available AND a.storage_backend='local'
        ORDER BY a.created_at DESC,a.id""",
        (run["run_id"], run["project_id"], run["site_id"]),
    ).fetchall()


def source_file(conn, run, artifact):
    root, base = directory(conn, run)
    require(artifact["relative_path"] or artifact["storage_key"])
    path = root / (artifact["relative_path"] or artifact["storage_key"])
    require(
        path.resolve() == path and path.is_relative_to(base) and path.is_file(),
        "source_changed",
        "找不到此分析的來源檔案",
    )
    return path


def fingerprint(conn, run, artifact, sig, config):
    try:
        stat = source_file(conn, run, artifact).stat()
        file_state = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    except (Failure, OSError):
        file_state = None
    return digest(
        encode(
            [
                run["run_id"],
                run["calibration_id"],
                run["calibration"],
                artifact["id"],
                artifact["checksum_sha256"],
                artifact["size_bytes"],
                file_state,
                sig,
                config["comparison_policy"],
                "first_valid_nonnegative",
            ]
        )
    )
