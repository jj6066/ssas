#!/usr/bin/env python3
"""Single resumable entry point for the complete post-upload analysis."""

from __future__ import annotations

import argparse
import csv
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Iterator, Mapping, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from rebuild_physical_safety import (
    export_physical_csv,
    load_source as load_physical_safety_source,
)
from safety_lineage import physical_lineage


PIPELINE_VERSION = "full-analysis-v4-physical-no-sumo"
METRIC_REGISTRY_VERSION = "2026-09-13-qualified-conflict-zones-v1"
ANALYSIS_PYTHON = Path("/home/eric/anaconda3/envs/earth/bin/python")
DEFAULT_ANALYSIS_ROOT = Path(__file__).resolve().parent
DEFAULT_HLS_ROOT = Path("/var/lib/nginx/hls")
COMMAND_TAIL_LIMIT = 8_000
MANIFEST_SCHEMA_VERSION = "1.0.0"
CONFLICT_POINT_METHOD = "observed_vehicle_center_conflict_point_v6"
CONFLICT_POINT_GEOMETRY_ORDER = "safety_track_then_ttc_then_observed_conflict_point"
SAFETY_ANALYSIS_METHODS = {
    "ttc": ("analysis.ttc_analysis_run", "fhwa-ssam-path-obb-ttc-v6"),
    "pet": (
        "analysis.pet_analysis_run",
        "fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3",
    ),
    "ppet": (
        "analysis.ppet_analysis_run",
        "physical-stable-vehicle-pose-path-obb-ppet-v3",
    ),
    "sgap": (
        "analysis.sgap_analysis_run",
        "physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5",
    ),
    "tgap": (
        "analysis.tgap_analysis_run",
        "physical-vehicle-center-space-gap-over-follower-speed-tgap-v3",
    ),
    "drac": (
        "analysis.drac_analysis_run",
        "physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3",
    ),
    "mdrac": (
        "analysis.mdrac_analysis_run",
        "physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3",
    ),
    "br": ("analysis.br_analysis_run", "physical-two-participant-central-speed-br-v3"),
}


def has_current_conflict_point_policy(parameters: Mapping[str, Any]) -> bool:
    """Validate the zone-independent Conflict Point publication contract."""
    return (
        parameters.get("conflict_point_method") == CONFLICT_POINT_METHOD
        and parameters.get("coordinate_reference") == "canonical_vehicle_pose_v3"
        and float(parameters.get("conflict_point_tolerance_m", -1)) == 1.0
        and parameters.get("conflict_zone_dependency") is False
        and parameters.get("geometry_calculation_order")
        == CONFLICT_POINT_GEOMETRY_ORDER
    )


@dataclass(frozen=True)
class PipelineContext:
    run_id: UUID
    project_id: UUID
    site_id: UUID
    calibration_id: UUID
    video_asset_id: UUID
    source_artifact_id: UUID
    created_by: UUID | None
    casename: str
    fps: float
    frame_count: int
    duration_seconds: float
    captured_at: datetime | None
    uploaded_at: datetime
    grid_meters: float
    requested_pipeline: str | None
    source_video: Path
    data_root: Path
    case_root: Path
    run_root: Path
    aerialmap: Path
    calibration_config: dict[str, Any]
    force_observation_window_recalculation: bool


def _worker_credentials() -> tuple[str, str | None]:
    explicit = os.environ.get("SSAS_WORKER_DATABASE_DSN", "").strip()
    password = os.environ.get("SSAS_LOCAL_POSTGRES_PASSWORD")
    if explicit:
        return explicit, password
    user = os.environ.get("SSAS_LOCAL_POSTGRES_USER", "postgres").strip()
    dsn = f"dbname=ssas host=127.0.0.1 user={user}"
    return dsn, password


def _subprocess_environment(dsn: str, password: str | None) -> dict[str, str]:
    environment = os.environ.copy()
    # Analysis children must use the configured interpreter's packages, not
    # a user-site torch combined with the environment's torchvision.
    environment["PYTHONNOUSERSITE"] = "1"
    environment["SSAS_DATABASE_DSN"] = dsn
    environment["AERIALDATA_POSTGRES_DSN"] = dsn
    if password:
        environment["PGPASSWORD"] = password
        environment.setdefault("SSAS_LOCAL_POSTGRES_PASSWORD", password)
    environment.setdefault("YOLO_CONFIG_DIR", "/tmp/ultralytics-config")
    return environment


def _connect(dsn: str, password: str | None):
    kwargs = {"password": password} if password else {}
    return psycopg.connect(dsn, row_factory=dict_row, **kwargs)


def _safe_child(root: Path, relative: str) -> Path:
    root = root.resolve()
    value = (root / relative).resolve()
    if value == root or root not in value.parents:
        raise ValueError(f"資料庫 Artifact 路徑超出 root_path: {relative}")
    return value


def load_pipeline_context(
    connection: Any,
    run_id: UUID,
    *,
    analysis_root: Path,
) -> PipelineContext:
    row = connection.execute(
        """
        SELECT run.id AS run_id,run.project_id,run.calibration_id,run.created_by,
               run.status,project.site_id,project.calibration_id AS project_calibration_id,
               site.casename,video.id AS video_asset_id,video.fps,video.frame_count,
               video.duration_seconds,video.captured_at,artifact.created_at AS uploaded_at,
               calibration.grid_meters,
               run.parameters->>'pipeline' AS requested_pipeline,
               COALESCE(
                   (run.parameters->>'force_observation_window_recalculation')::boolean,
                   false
               ) AS force_observation_window_recalculation,
               artifact.id AS source_artifact_id,
               artifact.relative_path AS source_relative_path,
               calibration.lt_image_x,calibration.lt_image_y,
               calibration.rt_image_x,calibration.rt_image_y,
               calibration.lb_image_x,calibration.lb_image_y,
               calibration.rb_image_x,calibration.rb_image_y,
               calibration.lte_latitude,calibration.lte_longitude,
               calibration.rte_latitude,calibration.rte_longitude,
               calibration.lbe_latitude,calibration.lbe_longitude,
               calibration.rbe_latitude,calibration.rbe_longitude,
               (
                   SELECT aerial.relative_path
                   FROM storage.artifact AS aerial
                   WHERE aerial.calibration_id=run.calibration_id
                     AND aerial.artifact_type='calibration_aerialmap'
                     AND aerial.available
                   ORDER BY aerial.created_at DESC LIMIT 1
               ) AS aerialmap_relative_path
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.site AS site ON site.id=project.site_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        JOIN storage.artifact AS artifact ON artifact.id=video.artifact_id
        JOIN core.calibration_version AS calibration ON calibration.id=run.calibration_id
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"找不到完整分析所需的 processing run: {run_id}")
    if row["project_calibration_id"] != row["calibration_id"]:
        raise ValueError("Project 與 Processing Run 的 Calibration 不一致")
    if not row["aerialmap_relative_path"]:
        raise ValueError("active Calibration 缺少 calibration_aerialmap Artifact")
    config_rows = connection.execute(
        """
        SELECT config_key,config_value #>> '{}' AS value
        FROM public._systeminfo
        WHERE config_key IN ('root_path','trans_directory')
        """
    ).fetchall()
    system = {item["config_key"]: item["value"] for item in config_rows}
    missing_paths = [key for key in ("root_path", "trans_directory")
                     if not system.get(key) or not system[key].strip()]
    if missing_paths:
        raise ValueError(f"_systeminfo 缺少資料目錄設定: {', '.join(missing_paths)}")
    data_root = Path(system["root_path"]).resolve()
    trans = Path(system["trans_directory"])
    casename = str(row["casename"]).strip()
    if not casename or Path(casename).name != casename:
        raise ValueError(f"site.casename 無效: {casename!r}")
    case_root = _safe_child(data_root, str(trans / casename))
    source_video = _safe_child(data_root, row["source_relative_path"])
    aerialmap = _safe_child(data_root, row["aerialmap_relative_path"])
    if not source_video.is_file():
        raise FileNotFoundError(f"來源影片不存在: {source_video}")
    if not aerialmap.is_file():
        raise FileNotFoundError(f"Calibration aerialmap 不存在: {aerialmap}")
    calibration_config = {
        "root_path": str(data_root),
        "casename": casename,
        "lt": [row["lt_image_x"], row["lt_image_y"]],
        "rt": [row["rt_image_x"], row["rt_image_y"]],
        "lb": [row["lb_image_x"], row["lb_image_y"]],
        "rb": [row["rb_image_x"], row["rb_image_y"]],
        "lte": [row["lte_latitude"], row["lte_longitude"]],
        "rte": [row["rte_latitude"], row["rte_longitude"]],
        "lbe": [row["lbe_latitude"], row["lbe_longitude"]],
        "rbe": [row["rbe_latitude"], row["rbe_longitude"]],
    }
    if any(value is None for key, pair in calibration_config.items() if key not in {"root_path", "casename"} for value in pair):
        raise ValueError("active Calibration 控制點不完整")
    run_root = case_root / "projects" / "runs" / str(run_id)
    return PipelineContext(
        run_id=run_id,
        project_id=row["project_id"],
        site_id=row["site_id"],
        calibration_id=row["calibration_id"],
        video_asset_id=row["video_asset_id"],
        source_artifact_id=row["source_artifact_id"],
        created_by=row["created_by"],
        casename=casename,
        fps=float(row["fps"]),
        frame_count=int(row["frame_count"]),
        duration_seconds=float(row["duration_seconds"]),
        captured_at=row["captured_at"],
        uploaded_at=row["uploaded_at"],
        grid_meters=float(row["grid_meters"]),
        requested_pipeline=row["requested_pipeline"],
        source_video=source_video,
        data_root=data_root,
        case_root=case_root,
        run_root=run_root,
        aerialmap=aerialmap,
        calibration_config=calibration_config,
        force_observation_window_recalculation=bool(
            row["force_observation_window_recalculation"]
        ),
    )


class Pipeline:
    def __init__(
        self,
        run_id: UUID,
        *,
        analysis_root: Path = DEFAULT_ANALYSIS_ROOT,
        python: Path = ANALYSIS_PYTHON,
        hls_root: Path = DEFAULT_HLS_ROOT,
        heartbeat: Callable[[], None] | None = None,
    ) -> None:
        self.run_id = run_id
        self.analysis_root = analysis_root.resolve()
        self.python = python.resolve()
        self.hls_root = hls_root.resolve()
        self.heartbeat = heartbeat or (lambda: None)
        self.dsn, self.password = _worker_credentials()
        self.environment = _subprocess_environment(self.dsn, self.password)
        with _connect(self.dsn, self.password) as connection:
            self.context = load_pipeline_context(
                connection, run_id, analysis_root=self.analysis_root
            )
        self.context.run_root.mkdir(parents=True, exist_ok=True)
        self.config_path = self.context.run_root / "analysis-config.json"
        self.config_path.write_text(
            json.dumps(self.context.calibration_config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.tracking_video = self.context.run_root / "videos" / "tracking.mp4"
        self.aerial_replay_video = (
            self.context.run_root / "videos" / "aerial-replay.mp4"
        )
        self.report_directory = self.context.run_root / "report"
        self.safety_directory = self.context.run_root / "safety" / "fhwa-video-obb-v1"
        self.normalized_csv = self.safety_directory / "normalized-tracks.csv"
        self.physical_kinematics_csv = (
            self.safety_directory / "physical-kinematics.csv"
        )
        self.conflict_zone_directory = self.safety_directory / "conflict-zones"
        self.force_new_safety_versions = (
            self.context.requested_pipeline != PIPELINE_VERSION
        )
        self.force_observation_window_recalculation = (
            self.context.force_observation_window_recalculation
        )

    def stage_complete(self, name: str) -> bool:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT status FROM core.run_stage
                WHERE run_id=%s AND name=%s
                ORDER BY attempt DESC LIMIT 1
                """,
                (self.run_id, name),
            ).fetchone()
        return bool(row and row["status"] in {"succeeded", "skipped"})

    def run_command(
        self,
        command: Sequence[str | Path],
        *,
        stdout_file: Path | None = None,
    ) -> dict[str, Any]:
        display = [str(value) for value in command]
        captured_stdout = tempfile.TemporaryFile()
        captured_stderr = tempfile.TemporaryFile()
        stdout_target: Any = captured_stdout
        output_stream = None
        if stdout_file is not None:
            stdout_file.parent.mkdir(parents=True, exist_ok=True)
            output_stream = stdout_file.open("wb")
            stdout_target = output_stream
        process = subprocess.Popen(
            display,
            cwd=self.analysis_root,
            env=self.environment,
            stdout=stdout_target,
            stderr=captured_stderr,
            start_new_session=True,
        )
        started = time.monotonic()
        try:
            while process.poll() is None:
                self.heartbeat()
                time.sleep(2.0)
            if output_stream:
                stdout = b""
            else:
                captured_stdout.seek(0)
                stdout = captured_stdout.read()
            captured_stderr.seek(0)
            stderr = captured_stderr.read()
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            raise
        finally:
            if output_stream:
                output_stream.close()
            captured_stdout.close()
            captured_stderr.close()
        elapsed = time.monotonic() - started
        stdout_text = stdout.decode("utf-8", "replace")[-COMMAND_TAIL_LIMIT:]
        stderr_text = stderr.decode("utf-8", "replace")[-COMMAND_TAIL_LIMIT:]
        if process.returncode != 0:
            detail = stderr_text.strip() or stdout_text.strip() or "no command output"
            raise RuntimeError(
                f"command failed ({process.returncode}): {Path(display[0]).name}: {detail}"
            )
        return {
            "returncode": process.returncode,
            "elapsed_seconds": elapsed,
            "stdout_tail": stdout_text,
            "stderr_tail": stderr_text,
        }

    def python_command(self, script: str, *arguments: str | Path) -> dict[str, Any]:
        path = self.analysis_root / script
        if not path.is_file():
            raise FileNotFoundError(f"分析程式不存在: {path}")
        return self.run_command([self.python, path, *arguments])

    def _begin_stage(self, name: str, sequence: int) -> int:
        with _connect(self.dsn, self.password) as connection:
            with connection.transaction(), connection.cursor() as cursor:
                attempt = int(
                    cursor.execute(
                        "SELECT COALESCE(max(attempt),0)+1 AS value FROM core.run_stage WHERE run_id=%s AND name=%s",
                        (self.run_id, name),
                    ).fetchone()["value"]
                )
                cursor.execute(
                    """
                    INSERT INTO core.run_stage
                        (run_id,name,sequence,attempt,status,started_at)
                    VALUES (%s,%s,%s,%s,'running',now())
                    """,
                    (self.run_id, name, sequence, attempt),
                )
        return attempt

    def _finish_stage(
        self,
        name: str,
        attempt: int,
        *,
        status: str,
        summary: dict[str, Any] | None = None,
        error: BaseException | None = None,
    ) -> None:
        with _connect(self.dsn, self.password) as connection:
            with connection.transaction(), connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE core.run_stage
                    SET status=%s,finished_at=now(),quality_summary=%s,error=%s
                    WHERE run_id=%s AND name=%s AND attempt=%s
                      AND status='running'
                    """,
                    (
                        status,
                        Jsonb(summary or {}),
                        Jsonb(
                            {
                                "type": type(error).__name__,
                                "message": str(error)[:2000],
                            }
                        )
                        if error
                        else None,
                        self.run_id,
                        name,
                        attempt,
                    ),
                )

    @contextmanager
    def managed_stage(
        self, name: str, sequence: int, *, force: bool = False
    ) -> Iterator[dict[str, Any]]:
        if not force and self.stage_complete(name):
            yield {"already_complete": True}
            return
        attempt = self._begin_stage(name, sequence)
        summary: dict[str, Any] = {}
        try:
            yield summary
        except BaseException as exc:
            self._finish_stage(name, attempt, status="failed", error=exc)
            raise
        else:
            self._finish_stage(name, attempt, status="succeeded", summary=summary)

    def skip_stage(self, name: str, sequence: int, reason: str) -> None:
        if self.stage_complete(name):
            return
        attempt = self._begin_stage(name, sequence)
        self._finish_stage(
            name,
            attempt,
            status="skipped",
            summary={"reason": reason},
        )

    def preflight(self) -> None:
        time_basis = self._require_physical_time_basis()
        with self.managed_stage("pipeline_preflight", 0) as summary:
            if summary.get("already_complete"):
                return
            required = [
                self.python,
                self.context.source_video,
                self.context.aerialmap,
                self.analysis_root / "yolo26m.pt",
                self.analysis_root / "road_ocsort.yaml",
                *(
                    self.analysis_root / name
                    for name in (
                        "track_oc.py", "verify.py",
                        "physical_time.py", "physical_kinematics.py",
                        "traffic_analysis.py", "conflict_zones.py", "fhwa_ttc.py", "conflict_geometry.py",
                        "fhwa_pet.py", "fhwa_ppet.py", "video_sgap.py",
                        "video_tgap.py", "fhwa_drac.py", "fhwa_mdrac.py",
                        "video_br.py", "publish_safety_result.py",
                        "rebuild_physical_safety.py", "safety_lineage.py",
                        "safety_track_qualification.py",
                        "vehicle_pose.py",
                        "publish_fhwa_ttc.py", "publish_fhwa_pet.py",
                        "publish_fhwa_ppet.py", "publish_video_sgap.py",
                        "publish_video_tgap.py", "publish_fhwa_drac.py",
                        "publish_fhwa_mdrac.py", "publish_video_br.py",
                        "video_hls.py", "aerial_replay.py", "report_artifacts.py",
                        "validate_run_manifest.py",
                    )
                ),
            ]
            missing = [str(path) for path in required if not path.is_file()]
            commands = [name for name in ("ffmpeg", "ffprobe", "libreoffice", "pdfinfo", "pdftoppm") if shutil.which(name) is None]
            if missing or commands:
                detail = []
                if missing:
                    detail.append("missing files: " + ", ".join(missing))
                if commands:
                    detail.append("missing commands: " + ", ".join(commands))
                raise FileNotFoundError("; ".join(detail))
            with _connect(self.dsn, self.password) as connection:
                row = connection.execute(
                    """
                    SELECT run.status,calibration.status AS calibration_status,
                           dataset.status AS dataset_status,dataset.row_count,
                           basis.id AS time_basis_id
                    FROM core.processing_run AS run
                    JOIN core.calibration_version AS calibration
                      ON calibration.id=run.calibration_id
                    JOIN core.aerialdata_dataset AS dataset
                      ON dataset.calibration_id=calibration.id
                    LEFT JOIN LATERAL (
                        SELECT candidate.id
                        FROM core.video_time_basis AS candidate
                        WHERE candidate.video_asset_id=%s
                          AND candidate.status='confirmed'
                        ORDER BY candidate.version DESC,candidate.confirmed_at DESC NULLS LAST
                        LIMIT 1
                    ) AS basis ON true
                    WHERE run.id=%s
                    """,
                    (self.context.video_asset_id, self.run_id),
                ).fetchone()
            if not row or row["calibration_status"] != "active" or row["dataset_status"] != "ready" or int(row["row_count"]) <= 0:
                raise ValueError("Calibration/aerialdata 尚未達到完整分析條件")
            if not row["time_basis_id"]:
                raise RuntimeError("physical_time_required: 來源影片尚未有可靠物理時間")
            summary.update({
                "pipeline": PIPELINE_VERSION,
                "inputs_ready": True,
                "time_basis_id": str(row["time_basis_id"]),
                "time_basis_source": time_basis["source_kind"],
                "sumo_dependency": False,
            })

    def _require_physical_time_basis(self) -> dict[str, Any]:
        """Never derive physical time from the container or upload timestamp."""
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute("""
                SELECT b.id,b.source_kind,b.mapping_kind
                FROM core.video_time_basis b
                JOIN core.video_asset v ON v.id=b.video_asset_id
                WHERE b.video_asset_id=%s AND b.status='confirmed'
                  AND b.source_kind IN ('burned_in_video_clock','user_supplied_capture_interval')
                  AND b.video_checksum_sha256=v.checksum_sha256
                """, (self.context.video_asset_id,)).fetchone()
        if not row:
            raise RuntimeError("physical_time_required: 來源影片尚未有可靠物理時間")
        return dict(row)

    def tracking(self) -> None:
        if self.stage_complete("track_oc"):
            return
        self.tracking_video.parent.mkdir(parents=True, exist_ok=True)
        hls = self.hls_root / self.context.casename / str(self.run_id) / "tracking" / "index.m3u8"
        self.python_command(
            "track_oc.py",
            "--json",
            self.config_path,
            "--video",
            self.context.source_video,
            "--run-id",
            str(self.run_id),
            "--output",
            self.tracking_video,
            "--model",
            self.analysis_root / "yolo26m.pt",
            "--hls-output",
            hls,
        )

    def aerial_replay(self) -> None:
        """Render calibrated tracks, publish HLS, then register both outputs."""
        with self.managed_stage("aerial_replay", 2) as summary:
            if summary.get("already_complete"):
                return
            playlist = (
                self.hls_root / self.context.casename / str(self.run_id)
                / "aerial" / "index.m3u8"
            )
            self.python_command(
                "aerial_replay.py",
                "--run-id", str(self.run_id),
                "--aerialmap", self.context.aerialmap,
                "--output", self.aerial_replay_video,
                "--grid-meters", str(self.context.grid_meters),
                "--fps", str(self.context.fps),
                "--frame-count", str(self.context.frame_count),
                "--force",
            )
            self.python_command(
                "video_hls.py", "--input", self.aerial_replay_video,
                "--output", playlist, "--force",
            )
            if not playlist.is_file():
                raise RuntimeError("aerial replay HLS playlist 沒有產生")
            try:
                relative = playlist.resolve().relative_to(self.hls_root)
            except ValueError as exc:
                raise RuntimeError("aerial replay HLS playlist 不在 managed HLS root") from exc
            path_url = "/hls/" + relative.as_posix()
            with _connect(self.dsn, self.password) as connection:
                with connection.transaction():
                    self._register_artifact(
                        connection, self.aerial_replay_video, "aerial_replay_video",
                        "aerial_replay",
                        metadata={
                            "coordinate_source": "tracking.carlist",
                            "calibration_id": str(self.context.calibration_id),
                            "fps": self.context.fps,
                            "frame_count": self.context.frame_count,
                        },
                    )
                    self._register_artifact(
                        connection, playlist, "aerial_replay_hls", "aerial_replay",
                        metadata={
                            "path_url": path_url,
                            "source_artifact_type": "aerial_replay_video",
                            "coordinate_source": "tracking.carlist",
                            "calibration_id": str(self.context.calibration_id),
                        },
                    )
            summary.update({"mp4": str(self.aerial_replay_video),
                            "playlist": str(playlist), "path_url": path_url})

    def verify_tracks(self) -> None:
        if not self.stage_complete("verify"):
            self.python_command("verify.py", "--run-id", str(self.run_id))
        self.verified_tracking_video()

    def verified_tracking_video(self) -> None:
        """Replace the tracking preview with final, valid carlist vehicle IDs."""
        with self.managed_stage("verified_tracking_video", 3) as summary:
            if summary.get("already_complete"):
                return
            figures = self.report_directory / "figures"
            audit_path = self.tracking_video.with_name("tracking-summary.json")
            self.python_command(
                "verified_tracking_video.py", "--run-id", str(self.run_id),
                "--source", self.context.source_video,
                "--output", self.tracking_video,
                "--fps", str(self.context.fps),
                "--frame-count", str(self.context.frame_count),
                "--snapshots", figures, "--summary", audit_path, "--force",
            )
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            playlist = (self.hls_root / self.context.casename / str(self.run_id)
                        / "tracking" / "index.m3u8")
            self.python_command("video_hls.py", "--input", self.tracking_video,
                                "--output", playlist, "--force")
            metadata = {
                "coordinate_source": "tracking.carlist", "id_source": "flag",
                "valid_only": True, "vehicle_count": len(audit["vehicle_ids"]),
                "observations": audit["observations"],
                "fps": self.context.fps, "frame_count": audit["frames"],
            }
            with _connect(self.dsn, self.password) as connection:
                with connection.transaction():
                    self._register_artifact(
                        connection, self.tracking_video, "tracking_overlay_video",
                        "track_oc", metadata=metadata, replace_current=True,
                    )
                    self._register_artifact(
                        connection, playlist, "tracking_overlay_hls", "track_oc",
                        metadata={**metadata, "path_url": "/hls/"+
                                  playlist.relative_to(self.hls_root).as_posix()},
                        replace_current=True,
                    )
                    for image in audit["snapshots"]:
                        self._register_artifact(
                            connection, figures / image["name"],
                            "analysis_report_figure", "track_oc",
                            metadata={**metadata, "frame_number": image["frame"],
                                      "vehicle_ids": image["vehicle_ids"]},
                            replace_current=True,
                        )
            summary.update(metadata)

    def _confirmed_time_basis_id(self) -> UUID:
        return self._require_physical_time_basis()["id"]

    def _physical_track_run_id(self, time_basis_id: UUID | None = None) -> UUID | None:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT id FROM tracking.physical_track_run
                WHERE run_id=%s AND status='succeeded'
                  AND (%s::uuid IS NULL OR time_basis_id=%s)
                ORDER BY version DESC,finished_at DESC NULLS LAST
                LIMIT 1
                """,
                (self.run_id, time_basis_id, time_basis_id),
            ).fetchone()
        return row["id"] if row else None

    def physical_time(self) -> None:
        with self.managed_stage("physical_time", 3) as summary:
            if summary.get("already_complete"):
                return
            time_basis_id = self._confirmed_time_basis_id()
            physical_track_run_id = self._physical_track_run_id(time_basis_id)
            if physical_track_run_id is None:
                self.python_command(
                    "physical_time.py",
                    "publish",
                    "--run-id",
                    str(self.run_id),
                    "--time-basis-id",
                    str(time_basis_id),
                )
                physical_track_run_id = self._physical_track_run_id(time_basis_id)
            if physical_track_run_id is None:
                raise RuntimeError("physical time publication 未產生成功結果")
            summary.update({
                "time_basis_id": str(time_basis_id),
                "physical_track_run_id": str(physical_track_run_id),
            })

    def physical_kinematics(self) -> None:
        with self.managed_stage("physical_kinematics", 4) as summary:
            if summary.get("already_complete"):
                return
            physical_track_run_id = self._physical_track_run_id()
            if physical_track_run_id is None:
                raise RuntimeError("processing run 缺少成功的 physical-track publication")
            with _connect(self.dsn, self.password) as connection:
                row = connection.execute(
                    """
                    SELECT id FROM tracking.physical_kinematics_run
                    WHERE physical_track_run_id=%s AND status='succeeded'
                    ORDER BY version DESC,finished_at DESC NULLS LAST
                    LIMIT 1
                    """,
                    (physical_track_run_id,),
                ).fetchone()
            if not row:
                self.python_command(
                    "physical_kinematics.py",
                    "--physical-track-run-id",
                    str(physical_track_run_id),
                )
                with _connect(self.dsn, self.password) as connection:
                    row = connection.execute(
                        """
                        SELECT id FROM tracking.physical_kinematics_run
                        WHERE physical_track_run_id=%s AND status='succeeded'
                        ORDER BY version DESC,finished_at DESC NULLS LAST
                        LIMIT 1
                        """,
                        (physical_track_run_id,),
                    ).fetchone()
            if not row:
                raise RuntimeError("physical kinematics publication 未產生成功結果")
            summary.update({
                "physical_track_run_id": str(physical_track_run_id),
                "physical_kinematics_run_id": str(row["id"]),
                "sumo_dependency": False,
            })

    def traffic(self) -> None:
        with self.managed_stage(
            "traffic_analysis", 5,
            force=self.force_observation_window_recalculation,
        ) as summary:
            if summary.get("already_complete"):
                return
            result = self.python_command(
                "traffic_analysis.py", "--run-id", str(self.run_id)
            )
            summary.update(
                {"elapsed_seconds": result["elapsed_seconds"], "completed": True}
            )

    def _export_normalized_tracks(self) -> None:
        if self.normalized_csv.is_file():
            return
        self.normalized_csv.parent.mkdir(parents=True, exist_ok=True)
        partial = self.normalized_csv.with_suffix(".csv.partial")
        partial.unlink(missing_ok=True)
        row_count = 0
        try:
            with (
                _connect(self.dsn, self.password) as connection,
                connection.cursor(name="fhwa_normalized_track_export") as cursor,
                partial.open("w", newline="", encoding="utf-8") as stream,
            ):
                cursor.execute(
                    """
                    SELECT flag AS vehicle_id,frameid AS frame_number,image_time_seconds AS time_seconds,
                           classid AS class_id,bottom_center_x_m AS aerial_x_m,
                           bottom_center_y_m AS aerial_y_m,source_kind
                    FROM tracking.carlist
                    WHERE run_id=%s AND flag>=0 AND classid IS NOT NULL
                      AND bottom_center_x_m IS NOT NULL AND bottom_center_y_m IS NOT NULL
                    ORDER BY flag,frameid
                    """,
                    (self.run_id,),
                )
                writer = csv.writer(stream)
                writer.writerow(
                    (
                        "vehicle_id", "frame_number", "time_seconds", "class_id",
                        "aerial_x_m", "aerial_y_m", "source_kind",
                    )
                )
                for row in cursor:
                    writer.writerow(
                        (
                            row["vehicle_id"], row["frame_number"], row["time_seconds"],
                            row["class_id"], row["aerial_x_m"], row["aerial_y_m"],
                            row["source_kind"],
                        )
                    )
                    row_count += 1
            if row_count == 0:
                raise ValueError("processing run 沒有可供 FHWA/video-OBB 使用的 normalized tracks")
            os.replace(partial, self.normalized_csv)
        finally:
            partial.unlink(missing_ok=True)

    def _export_physical_kinematics(self) -> dict[str, Any]:
        """Atomically export the persisted canonical vehicle-pose lineage."""
        self.physical_kinematics_csv.parent.mkdir(parents=True, exist_ok=True)
        partial = self.physical_kinematics_csv.with_suffix(".csv.partial")
        partial.unlink(missing_ok=True)
        try:
            with _connect(self.dsn, self.password) as connection:
                source = load_physical_safety_source(connection, self.run_id)
                export_physical_csv(connection, self.run_id, source, partial)
            os.replace(partial, self.physical_kinematics_csv)
            return source
        finally:
            partial.unlink(missing_ok=True)

    def _ensure_safety_audit_inputs(self) -> None:
        """Restore durable audit inputs when a completed stage is resumed."""
        self._export_normalized_tracks()
        self._export_physical_kinematics()

    @staticmethod
    def _ttc_result_matches_physical_source(
        directory: Path,
        source: dict[str, Any],
    ) -> bool:
        try:
            summary = json.loads(
                (directory / "summary.json").read_text(encoding="utf-8")
            )
            lineage = physical_lineage(summary)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return False
        if lineage is None:
            return False
        return all(
            str(lineage[key]) == str(source[key])
            for key in (
                "time_basis_id",
                "physical_track_run_id",
                "physical_kinematics_run_id",
            )
        )

    @staticmethod
    def _archive_result_directory(directory: Path) -> None:
        if not directory.exists():
            return
        suffix = int(time.time())
        interrupted = directory.with_name(f"{directory.name}.interrupted-{suffix}")
        while interrupted.exists():
            suffix += 1
            interrupted = directory.with_name(
                f"{directory.name}.interrupted-{suffix}"
            )
        directory.rename(interrupted)

    def _current_conflict_matches_physical_source(
        self,
        source: dict[str, Any],
    ) -> bool:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT parameters
                FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (self.run_id,),
            ).fetchone()
        if not row:
            return False
        try:
            lineage = physical_lineage({"parameters": row["parameters"] or {}})
        except (ValueError, TypeError):
            return False
        if lineage is None:
            return False
        return all(
            str(lineage[key]) == str(source[key])
            for key in (
                "time_basis_id",
                "physical_track_run_id",
                "physical_kinematics_run_id",
            )
        )

    def _current_zone_matches_physical_source(
        self,
        source: dict[str, Any],
    ) -> bool:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT physical_track_run_id,physical_kinematics_run_id
                FROM analysis.conflict_zone_run
                WHERE run_id=%s AND status='succeeded'
                """,
                (self.run_id,),
            ).fetchone()
        return bool(
            row
            and str(row["physical_track_run_id"])
            == str(source["physical_track_run_id"])
            and str(row["physical_kinematics_run_id"])
            == str(source["physical_kinematics_run_id"])
        )

    @staticmethod
    def _result_ready(directory: Path, filenames: Sequence[str]) -> bool:
        return all((directory / filename).is_file() for filename in filenames)

    def _compute_safety_result(
        self,
        script: str,
        directory: Path,
        filenames: Sequence[str],
        *arguments: str | Path,
        force: bool = False,
    ) -> None:
        if not force and self._result_ready(directory, filenames):
            return
        if directory.exists():
            suffix = int(time.time())
            interrupted = directory.with_name(f"{directory.name}.interrupted-{suffix}")
            while interrupted.exists():
                suffix += 1
                interrupted = directory.with_name(f"{directory.name}.interrupted-{suffix}")
            directory.rename(interrupted)
        self.python_command(script, *arguments, "--output-dir", directory)
        if not self._result_ready(directory, filenames):
            raise RuntimeError(f"{script} 沒有產生完整結果: {directory}")

    def _publish_safety_result(self, metric: str, result_dir: Path) -> None:
        self.python_command(
            "publish_safety_result.py",
            "--metric", metric,
            "--run-id", str(self.run_id),
            "--result-dir", result_dir,
        )

    def _latest_conflict_version(self) -> int:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT version FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (self.run_id,),
            ).fetchone()
        if not row:
            raise RuntimeError("processing run 沒有成功的 conflict analysis version")
        return int(row["version"])

    def _current_metric_available(self, metric: str) -> bool:
        table, method = SAFETY_ANALYSIS_METHODS[metric]
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                f"SELECT 1 FROM {table} WHERE run_id=%s AND status='succeeded' "
                "AND method=%s",
                (self.run_id, method),
            ).fetchone()
        return bool(row)

    def _current_conflict_policy_available(self) -> bool:
        with _connect(self.dsn, self.password) as connection:
            row = connection.execute(
                """
                SELECT parameters FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (self.run_id,),
            ).fetchone()
        return bool(row and has_current_conflict_point_policy(row["parameters"] or {}))

    def ttc_and_geometry(self) -> int:
        physical_source = self._export_physical_kinematics()
        zone_outputs = (
            "summary.json",
            "zones.json",
            "observations.json",
            "allowed-pairs.json",
        )
        zone_matches_source = False
        if self._result_ready(self.conflict_zone_directory, zone_outputs):
            try:
                zone_summary = json.loads(
                    (self.conflict_zone_directory / "summary.json").read_text(
                        encoding="utf-8"
                    )
                )
                zone_matches_source = all(
                    str(zone_summary.get(key)) == str(physical_source[key])
                    for key in (
                        "physical_track_run_id",
                        "physical_kinematics_run_id",
                    )
                )
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                zone_matches_source = False
        needs_zones = (
            self.force_new_safety_versions
            or not zone_matches_source
            or not self._current_zone_matches_physical_source(physical_source)
        )
        if needs_zones:
            if self.conflict_zone_directory.exists():
                self._archive_result_directory(self.conflict_zone_directory)
            self.python_command(
                "conflict_zones.py",
                "--run-id",
                str(self.run_id),
                "--output-dir",
                self.conflict_zone_directory,
                "--spatial-tolerance",
                "1.0",
            )
        needs_ttc = needs_zones or self.force_new_safety_versions or not (
            self.stage_complete("ttc") and self.stage_complete("conflicts")
        ) or not self._current_conflict_matches_physical_source(physical_source)
        if needs_ttc:
            ttc_dir = self.safety_directory / "ttc"
            ttc_outputs = ("summary.json", "events.json", "samples.json")
            if self._result_ready(ttc_dir, ttc_outputs) and not (
                self._ttc_result_matches_physical_source(ttc_dir, physical_source)
            ):
                self._archive_result_directory(ttc_dir)
            self._compute_safety_result(
                "fhwa_ttc.py",
                ttc_dir,
                ttc_outputs,
                "--normalized-csv", self.physical_kinematics_csv,
                "--fps", str(self.context.fps),
                "--grid-meters", str(self.context.grid_meters),
            )
            self._publish_safety_result("ttc", ttc_dir)
        if (
            self.force_new_safety_versions
            or not self.stage_complete("conflict_geometry")
            or not self._current_conflict_policy_available()
        ):
            self.python_command(
                "conflict_geometry.py",
                "--run-id",
                str(self.run_id),
                "--tolerance",
                "1.0",
            )
        with _connect(self.dsn, self.password) as connection:
            return int(
                connection.execute(
                    """
                    SELECT count(*) AS total
                    FROM analysis.conflict_event AS event
                    JOIN LATERAL (
                        SELECT id FROM analysis.conflict_analysis_run
                        WHERE run_id=%s AND status='succeeded'
                        ORDER BY version DESC LIMIT 1
                    ) AS latest ON latest.id=event.conflict_analysis_run_id
                    """,
                    (self.run_id,),
                ).fetchone()["total"]
            )

    def pet_and_ppet(self, candidate_total: int) -> None:
        if candidate_total == 0:
            self.skip_stage("pet", 7, "沒有 TTC 候選事件")
            self.skip_stage("ppet", 8, "沒有 TTC 候選事件")
            return
        self._export_physical_kinematics()
        conflict_version = self._latest_conflict_version()
        ttc_dir = self.safety_directory / "ttc"
        pet_dir = self.safety_directory / "pet"
        pet_missing = not self._current_metric_available("pet")
        if self.force_new_safety_versions or not self.stage_complete("pet") or pet_missing:
            self._compute_safety_result(
                "fhwa_pet.py", pet_dir, ("summary.json", "results.json"),
                "--normalized-csv", self.physical_kinematics_csv,
                "--ttc-result-dir", ttc_dir,
                "--fps", str(self.context.fps),
                "--grid-meters", str(self.context.grid_meters),
                "--source-conflict-version", str(conflict_version),
                "--qa-status-snapshot", "needs_review",
                force=pet_missing,
            )
            self._publish_safety_result("pet", pet_dir)
        ppet_dir = self.safety_directory / "ppet"
        ppet_missing = not self._current_metric_available("ppet")
        if self.force_new_safety_versions or not self.stage_complete("ppet") or ppet_missing:
            self._compute_safety_result(
                "fhwa_ppet.py", ppet_dir,
                ("summary.json", "results.json", "samples.json"),
                "--normalized-csv", self.physical_kinematics_csv,
                "--pet-result-dir", pet_dir,
                "--fps", str(self.context.fps),
                "--grid-meters", str(self.context.grid_meters),
                force=ppet_missing,
            )
            self._publish_safety_result("ppet", ppet_dir)

    def remaining_metrics(self) -> None:
        self._export_physical_kinematics()
        conflict_version = self._latest_conflict_version()
        ttc_dir = self.safety_directory / "ttc"
        specifications = (
            ("sgap", "video_sgap.py", ("summary.json", "results.json", "samples.json"),
             self.physical_kinematics_csv,
             ("--ttc-result-dir", ttc_dir, "--source-conflict-version", str(conflict_version))),
            ("tgap", "video_tgap.py", ("summary.json", "results.json", "samples.json"),
             self.physical_kinematics_csv,
             ("--sgap-result-dir", self.safety_directory / "sgap")),
            ("drac", "fhwa_drac.py", ("summary.json", "results.json", "samples.json"),
             self.physical_kinematics_csv,
             ("--ttc-result-dir", ttc_dir,
              "--sgap-result-dir", self.safety_directory / "sgap",
              "--source-conflict-version", str(conflict_version))),
            ("mdrac", "fhwa_mdrac.py", ("summary.json", "results.json", "samples.json"),
             self.physical_kinematics_csv,
             ("--ttc-result-dir", ttc_dir,
              "--sgap-result-dir", self.safety_directory / "sgap",
              "--drac-result-dir", self.safety_directory / "drac",
              "--source-conflict-version", str(conflict_version))),
            ("br", "video_br.py", ("summary.json", "results.json", "samples.json"),
             self.physical_kinematics_csv,
             ("--ttc-result-dir", ttc_dir, "--source-conflict-version", str(conflict_version))),
        )
        for stage, script, outputs, source_csv, extra in specifications:
            metric_missing = not self._current_metric_available(stage)
            if self.force_new_safety_versions or not self.stage_complete(stage) or metric_missing:
                result_dir = self.safety_directory / stage
                self._compute_safety_result(
                    script, result_dir, outputs,
                    "--normalized-csv", source_csv,
                    "--fps", str(self.context.fps),
                    "--grid-meters", str(self.context.grid_meters),
                    *extra,
                    force=metric_missing,
                )
                self._publish_safety_result(stage, result_dir)

    def descriptions(self) -> None:
        with self.managed_stage(
            "candidate_descriptions", 14, force=self.force_new_safety_versions
        ) as summary:
            if summary.get("already_complete"):
                return
            self._ensure_safety_audit_inputs()
            files = [self.normalized_csv, self.physical_kinematics_csv]
            files.extend(sorted(self.safety_directory.glob("*/*.json")))
            missing = [str(path) for path in files if not path.is_file()]
            if missing:
                raise FileNotFoundError("缺少安全分析稽核檔案: " + ", ".join(missing))
            with _connect(self.dsn, self.password) as connection:
                with connection.transaction():
                    for path in files:
                        self._register_artifact(
                            connection,
                            path,
                            "safety_analysis_input"
                            if path in {self.normalized_csv, self.physical_kinematics_csv}
                            else "safety_analysis_result",
                            "candidate_descriptions",
                            metadata={
                                "pipeline": PIPELINE_VERSION,
                                "method_family": "fhwa-video-obb-v1",
                                "relative_name": str(path.relative_to(self.safety_directory)),
                            },
                        )
            summary.update(
                {
                    "calculation_descriptions": "written by current-result metric publishers",
                    "registered_audit_files": len(files),
                }
            )

    def _register_artifact(
        self,
        connection: Any,
        path: Path,
        artifact_type: str,
        stage: str,
        *,
        metadata: dict[str, Any] | None = None,
        replace_current: bool = False,
    ) -> UUID:
        path = path.resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        try:
            key = str(path.relative_to(self.context.data_root))
        except ValueError:
            try:
                hls_relative = path.relative_to(self.hls_root)
                key = str(Path("hls") / hls_relative)
            except ValueError as exc:
                raise ValueError(f"Artifact 路徑不在 data/HLS root 內: {path}") from exc
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if replace_current:
            current = connection.execute(
                """SELECT id FROM storage.artifact
                   WHERE run_id=%s AND artifact_type=%s AND storage_key=%s
                     AND available ORDER BY version DESC,created_at DESC
                   LIMIT 1 FOR UPDATE""", (self.run_id, artifact_type, key),
            ).fetchone()
            if current:
                connection.execute(
                    """UPDATE storage.artifact
                       SET checksum_sha256=%s,size_bytes=%s,mime_type=%s,
                           metadata=metadata || %s,updated_at=now()
                       WHERE id=%s""",
                    (digest, path.stat().st_size, mime_type,
                     Jsonb(metadata or {}), current["id"]),
                )
                return current["id"]
        inserted = connection.execute(
            """
            INSERT INTO storage.artifact (
                site_id,project_id,run_id,calibration_id,artifact_type,stage,
                storage_backend,storage_key,relative_path,checksum_sha256,
                size_bytes,mime_type,version,access_level,retention_class,
                metadata,created_by
            )
            SELECT %s,%s,%s,%s,%s,%s,'local',%s,%s,%s,%s,%s,
                   COALESCE((SELECT max(version)+1 FROM storage.artifact
                             WHERE storage_backend='local' AND storage_key=%s),1),
                   'workspace','derived',%s,%s
            WHERE NOT EXISTS (
                SELECT 1 FROM storage.artifact
                WHERE run_id=%s AND artifact_type=%s
                  AND storage_key=%s AND checksum_sha256=%s AND available
            )
            RETURNING id
            """,
            (
                self.context.site_id,
                self.context.project_id,
                self.run_id,
                self.context.calibration_id,
                artifact_type,
                stage,
                key,
                key,
                digest,
                path.stat().st_size,
                mime_type,
                key,
                Jsonb(metadata or {}),
                self.context.created_by,
                self.run_id,
                artifact_type,
                key,
                digest,
            ),
        ).fetchone()
        if inserted:
            return inserted["id"]
        existing = connection.execute(
            """
            SELECT id FROM storage.artifact
            WHERE run_id=%s AND artifact_type=%s
              AND storage_key=%s AND checksum_sha256=%s AND available
            ORDER BY version DESC LIMIT 1
            """,
            (self.run_id, artifact_type, key, digest),
        ).fetchone()
        if not existing:
            raise RuntimeError(f"Artifact 註冊失敗: {artifact_type}: {path}")
        return existing["id"]

    def report(self) -> None:
        with self.managed_stage(
            "report_artifacts", 16,
            force=self.force_observation_window_recalculation,
        ) as summary:
            if summary.get("already_complete"):
                return
            result = self.python_command(
                "report_artifacts.py",
                "--run-id",
                str(self.run_id),
                "--output-dir",
                self.report_directory,
            )
            files = [
                path
                for path in self.report_directory.rglob("*")
                if path.is_file() and ".document-qa" not in path.parts
            ]
            type_by_name = {
                ".json": "analysis_report_data",
                ".html": "analysis_report_html",
                ".docx": "analysis_report_docx",
                ".pdf": "analysis_report_pdf",
                ".png": "analysis_report_figure",
            }
            with _connect(self.dsn, self.password) as connection:
                with connection.transaction():
                    for path in files:
                        self._register_artifact(
                            connection,
                            path,
                            type_by_name.get(path.suffix.lower(), "analysis_report_file"),
                            "report_artifacts",
                            metadata={"report_version": PIPELINE_VERSION},
                        )
            summary.update(
                {
                    "elapsed_seconds": result["elapsed_seconds"],
                    "registered_files": len(files),
                }
            )

    @staticmethod
    def _manifest_time(value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()

    def _source_revision(self) -> str:
        """Return an auditable source-bundle hash when no Git checkout exists."""
        digest = hashlib.sha256()
        for name in (
            "full_analysis.py",
            "track_oc.py",
            *(str(p.relative_to(self.analysis_root)) for p in
              sorted((self.analysis_root / "camera_tracking").iterdir())
              if p.suffix in {".py", ".json"}),
            "verify.py",
            "traffic_analysis.py",
            "physical_time.py",
            "physical_kinematics.py",
            "fhwa_ttc.py",
            "conflict_zones.py",
            "publish_fhwa_ttc.py",
            "rebuild_physical_safety.py",
            "safety_lineage.py",
            "safety_track_qualification.py",
            "vehicle_pose.py",
            "conflict_geometry.py",
            "conflict_point.py",
            "fhwa_pet.py",
            "publish_fhwa_pet.py",
            "fhwa_ppet.py",
            "publish_fhwa_ppet.py",
            "video_sgap.py",
            "publish_video_sgap.py",
            "video_tgap.py",
            "publish_video_tgap.py",
            "fhwa_drac.py",
            "publish_fhwa_drac.py",
            "fhwa_mdrac.py",
            "publish_fhwa_mdrac.py",
            "video_br.py",
            "publish_video_br.py",
            "rebuild_br.py",
            "publish_safety_result.py",
            "metric_descriptions.py",
            "aerial_replay.py",
            "report_artifacts.py",
            "video_hls.py",
            "validate_run_manifest.py",
        ):
            path = self.analysis_root / name
            digest.update(name.encode("utf-8"))
            digest.update(path.read_bytes())
        return digest.hexdigest()

    @staticmethod
    def _manifest_artifact_type(artifact_type: str) -> str:
        if artifact_type == "project_source_video":
            return "source_video"
        if artifact_type == "tracking_overlay_video":
            return "tracking_video"
        if artifact_type == "aerial_replay_video":
            return "aerial_replay_video"
        if artifact_type == "analysis_report_pdf":
            return "report_pdf"
        if artifact_type == "analysis_report_data":
            return "report_data"
        return "other"

    @staticmethod
    def _manifest_artifact_stage(stage: str | None) -> str:
        if stage in {"project_upload", "upload"}:
            return "upload"
        if stage in {"geocord", "calibration"}:
            return "geocord"
        if stage == "track_oc":
            return "track_oc"
        if stage == "aerial_replay":
            return "aerial_replay"
        if stage == "verify":
            return "verify"
        if stage in {"physical_time", "physical_kinematics", "traffic_analysis"}:
            return "kinematics"
        if stage in {
            "ttc", "conflicts", "conflict_geometry", "pet", "ppet",
            "sgap", "tgap", "drac", "mdrac", "br",
            "candidate_descriptions",
        }:
            return "conflicts"
        return "report"

    def _canonical_manifest_stage(
        self,
        connection: Any,
        name: str,
        sequence: int,
        source_names: Sequence[str],
        *,
        fallback_time: datetime | None = None,
    ) -> dict[str, Any]:
        if not source_names:
            return {
                "name": name,
                "sequence": sequence,
                "attempt": 1,
                "status": "succeeded",
                "started_at": self._manifest_time(fallback_time),
                "finished_at": self._manifest_time(fallback_time),
                "warnings": [],
                "errors": [],
                "quality_summary": {
                    "calibration_id": str(self.context.calibration_id),
                    "active_calibration_bound": True,
                },
            }
        rows = connection.execute(
            """
            SELECT DISTINCT ON (name)
                   name,attempt,status,started_at,finished_at,quality_summary,error
            FROM core.run_stage
            WHERE run_id=%s AND name=ANY(%s)
            ORDER BY name,attempt DESC
            """,
            (self.run_id, list(source_names)),
        ).fetchall()
        by_name = {row["name"]: row for row in rows}
        missing = [source for source in source_names if source not in by_name]
        if missing:
            raise RuntimeError(
                f"Manifest 缺少 {name} 來源 stages: {', '.join(missing)}"
            )
        statuses = [by_name[source]["status"] for source in source_names]
        if any(status == "failed" for status in statuses):
            status = "failed"
        elif any(status == "running" for status in statuses):
            status = "running"
        elif any(status in {"pending", "queued"} for status in statuses):
            status = "queued"
        elif any(status == "cancelled" for status in statuses):
            status = "cancelled"
        elif all(status == "skipped" for status in statuses):
            status = "skipped"
        else:
            status = "succeeded"
        started = [row["started_at"] for row in rows if row["started_at"]]
        finished = [row["finished_at"] for row in rows if row["finished_at"]]
        return {
            "name": name,
            "sequence": sequence,
            "attempt": max(int(row["attempt"]) for row in rows),
            "status": status,
            "started_at": self._manifest_time(min(started) if started else None),
            "finished_at": self._manifest_time(max(finished) if finished else None),
            "warnings": [],
            "errors": [],
            "quality_summary": {
                "component_status": {
                    source: by_name[source]["status"] for source in source_names
                },
                "component_quality": {
                    source: by_name[source]["quality_summary"] or {}
                    for source in source_names
                },
            },
        }

    def _build_manifest(self, connection: Any) -> dict[str, Any]:
        run = connection.execute(
            """
            SELECT run.project_id,run.calibration_id,run.model_name,run.model_version,
                   run.tracker_name,run.tracker_version,run.metric_registry_version,
                   run.parameters,run.queued_at,project.site_id,
                   calibration.created_at AS calibration_created_at,
                   video.id AS video_asset_id,video.width,video.height,video.fps,
                   video.frame_count,video.duration_seconds,video.captured_at,
                   video.time_source,artifact.storage_key,artifact.relative_path,
                   artifact.checksum_sha256,artifact.size_bytes,artifact.mime_type
            FROM core.processing_run AS run
            JOIN core.project AS project ON project.id=run.project_id
            JOIN core.calibration_version AS calibration ON calibration.id=run.calibration_id
            JOIN core.video_asset AS video ON video.project_id=project.id
            JOIN storage.artifact AS artifact ON artifact.id=video.artifact_id
            WHERE run.id=%s
            """,
            (self.run_id,),
        ).fetchone()
        if not run:
            raise RuntimeError("Manifest 無法讀取 Processing Run")
        artifact_rows = connection.execute(
            """
            SELECT id,artifact_type,stage,COALESCE(storage_key,relative_path) AS storage_key,
                   checksum_sha256,size_bytes,mime_type,access_level,version,metadata
            FROM storage.artifact
            WHERE run_id=%s AND available AND artifact_type<>'run_manifest'
            ORDER BY artifact_type,version,id
            """,
            (self.run_id,),
        ).fetchall()
        artifacts = []
        for row in artifact_rows:
            storage_key = str(row["storage_key"] or "").lstrip("/")
            if not storage_key or ".." in Path(storage_key).parts:
                raise RuntimeError(f"Manifest Artifact storage_key 無效: {row['id']}")
            if not row["checksum_sha256"]:
                raise RuntimeError(f"Manifest Artifact 缺少 checksum: {row['id']}")
            artifacts.append(
                {
                    "artifact_id": str(row["id"]),
                    "type": self._manifest_artifact_type(row["artifact_type"]),
                    "stage": self._manifest_artifact_stage(row["stage"]),
                    "storage_key": storage_key,
                    "checksum": {"algorithm": "sha256", "value": row["checksum_sha256"]},
                    "size_bytes": int(row["size_bytes"] or 0),
                    "mime": row["mime_type"] or "application/octet-stream",
                    "access": {
                        "private": "private",
                        "workspace": "project",
                        "public": "downloadable",
                    }.get(row["access_level"], "project"),
                    "version": int(row["version"]),
                    "metadata": row["metadata"] or {},
                }
            )
        record_counts = connection.execute(
            """
            WITH latest_kinematics AS (
                SELECT kinematics.id
                FROM tracking.physical_kinematics_run AS kinematics
                JOIN tracking.physical_track_run AS track
                  ON track.id=kinematics.physical_track_run_id
                WHERE track.run_id=%s AND kinematics.status='succeeded'
                ORDER BY track.version DESC,kinematics.version DESC LIMIT 1
            ), latest_conflicts AS (
                SELECT id FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
            )
            SELECT
              (SELECT count(*) FROM tracking.carlist WHERE run_id=%s) AS raw_rows,
              (SELECT count(DISTINCT raw_track_id) FROM tracking.carlist WHERE run_id=%s) AS raw_ids,
              (SELECT count(*) FROM tracking.carlist WHERE run_id=%s AND flag>=0) AS normalized_rows,
              (SELECT count(*) FROM tracking.normalized_track WHERE run_id=%s) AS normalized_ids,
              (SELECT count(*) FROM tracking.carlist WHERE run_id=%s AND flag>=0 AND source_kind='interpolated') AS normalized_interpolated,
              (SELECT count(*) FROM tracking.carlist AS sample
                JOIN latest_kinematics ON true
                JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=latest_kinematics.id
                JOIN tracking.physical_track_run AS track ON track.id=kinematics.physical_track_run_id AND track.run_id=sample.run_id
                WHERE sample.derivative_valid) AS kinematics_rows,
              (SELECT count(DISTINCT sample.flag) FROM tracking.carlist AS sample
                JOIN latest_kinematics ON true
                JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=latest_kinematics.id
                JOIN tracking.physical_track_run AS track ON track.id=kinematics.physical_track_run_id AND track.run_id=sample.run_id
                WHERE sample.derivative_valid) AS kinematics_ids,
              (SELECT count(*)
                 FROM tracking.carlist AS sample
                 JOIN latest_kinematics ON true
                 JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=latest_kinematics.id
                 JOIN tracking.physical_track_run AS track ON track.id=kinematics.physical_track_run_id AND track.run_id=sample.run_id
                WHERE sample.derivative_valid AND sample.source_kind='interpolated') AS kinematics_interpolated,
              (SELECT count(*) FROM analysis.conflict_event WHERE run_id=%s AND conflict_analysis_run_id=(SELECT id FROM latest_conflicts)) AS conflict_rows,
              (SELECT count(DISTINCT participant.vehicle_id)
                 FROM analysis.conflict_participant AS participant
                 JOIN analysis.conflict_event AS event ON event.id=participant.event_id
                WHERE event.run_id=%s AND event.conflict_analysis_run_id=(SELECT id FROM latest_conflicts)) AS conflict_ids
            """,
            (self.run_id,) * 9,
        ).fetchone()

        def ratio(numerator: int, denominator: int) -> float:
            return float(numerator) / float(denominator) if denominator else 0.0

        source_key = str(run["storage_key"] or run["relative_path"] or "").lstrip("/")
        source_mime = run["mime_type"] or "video/mp4"
        if not source_mime.startswith("video/"):
            source_mime = "video/mp4"
        code_revision = self._source_revision()
        model_path = self.analysis_root / "yolo26m.pt"
        model_checksum = hashlib.sha256(model_path.read_bytes()).hexdigest()
        stage_definitions = (
            ("geocord", 1, ()),
            ("track_oc", 2, ("track_oc", "verified_tracking_video")),
            ("verify", 3, ("verify",)),
            ("aerial_replay", 4, ("aerial_replay",)),
            ("kinematics", 5, ("physical_time", "physical_kinematics", "traffic_analysis")),
            ("conflicts", 6, (
                "ttc", "conflicts", "conflict_geometry", "pet", "ppet",
                "sgap", "tgap", "drac", "mdrac", "br",
                "candidate_descriptions",
            )),
            ("report", 7, ("report_artifacts",)),
        )
        stages = [
            self._canonical_manifest_stage(
                connection, name, sequence, source_names,
                fallback_time=run["calibration_created_at"],
            )
            for name, sequence, source_names in stage_definitions
        ]
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "run_id": str(self.run_id),
            "project_id": str(run["project_id"]),
            "site_id": str(run["site_id"]),
            "calibration_id": str(run["calibration_id"]),
            "status": "qa_required",
            "generated_at": stages[-1]["finished_at"] or self._manifest_time(run["queued_at"]),
            "source_video": {
                "asset_id": str(run["video_asset_id"]),
                "storage_key": source_key,
                "checksum": {"algorithm": "sha256", "value": run["checksum_sha256"]},
                "mime": source_mime,
                "size_bytes": int(run["size_bytes"]),
                "width_px": int(run["width"]),
                "height_px": int(run["height"]),
                "fps": float(run["fps"]),
                "frame_count": int(run["frame_count"]),
                "duration_seconds": float(run["duration_seconds"]),
                "captured_at": self._manifest_time(run["captured_at"]),
                "time_source": {
                    "method": "container_fps",
                    "notes": f"upload metadata source: {run['time_source'] or 'unknown'}",
                },
            },
            "software": {
                "git_commit": code_revision,
                "repository": "SSAS integrated backend source bundle",
                "runtime": {
                    "python": sys.version.split()[0],
                    "cuda": os.environ.get("CUDA_VERSION"),
                    "worker_image": None,
                    "revision_method": "sha256_source_bundle",
                },
            },
            "analysis": {
                "model": {
                    "name": run["model_name"] or "yolo26m.pt",
                    "version": run["model_version"] or "workspace",
                    "checksum": {"algorithm": "sha256", "value": model_checksum},
                },
                "tracker": {
                    "name": run["tracker_name"] or "road_ocsort.yaml",
                    "version": run["tracker_version"] or "workspace",
                    "configuration": {"config_file": run["tracker_name"] or "road_ocsort.yaml"},
                },
                "parameters": run["parameters"] or {},
                "metric_registry_version": run["metric_registry_version"],
            },
            "stages": stages,
            "artifacts": artifacts,
            "record_sets": [
                {
                    "name": "carlist", "row_count": int(record_counts["raw_rows"]),
                    "id_count": int(record_counts["raw_ids"]), "synthetic_ratio": 0.0,
                    "interpolation_ratio": 0.0, "thresholds": {}, "quality_summary": {},
                },
                {
                    "name": "carlist1", "row_count": int(record_counts["normalized_rows"]),
                    "id_count": int(record_counts["normalized_ids"]), "synthetic_ratio": 0.0,
                    "interpolation_ratio": ratio(record_counts["normalized_interpolated"], record_counts["normalized_rows"]),
                    "thresholds": {}, "quality_summary": {},
                },
                {
                    "name": "kinematics", "row_count": int(record_counts["kinematics_rows"]),
                    "id_count": int(record_counts["kinematics_ids"]), "synthetic_ratio": 0.0,
                    "interpolation_ratio": ratio(record_counts["kinematics_interpolated"], record_counts["kinematics_rows"]),
                    "thresholds": {}, "quality_summary": {},
                },
                {
                    "name": "conflicts", "row_count": int(record_counts["conflict_rows"]),
                    "id_count": int(record_counts["conflict_ids"]), "synthetic_ratio": 0.0,
                    "interpolation_ratio": 0.0,
                    "thresholds": {},
                    "quality_summary": {"qa_required": True},
                },
            ],
            "registration": {
                "status": "not_available", "matches": 0, "inliers": 0,
                "inlier_ratio": 0.0, "rmse_px": None, "thresholds": {},
                "warnings": [{
                    "code": "REGISTRATION_METRICS_NOT_RECORDED",
                    "message": "The active calibration is bound, but feature-registration metrics are not stored for this run.",
                }],
            },
            "qa": {"status": "pending", "reviewer": None, "reviewed_at": None, "reason": None},
        }

    def manifest(self) -> None:
        with self.managed_stage("run_manifest", 17) as summary:
            if summary.get("already_complete"):
                return
            with _connect(self.dsn, self.password) as connection:
                manifest = self._build_manifest(connection)
            path = self.context.run_root / "manifest.json"
            path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            self.python_command("validate_run_manifest.py", path)
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            with _connect(self.dsn, self.password) as connection:
                with connection.transaction():
                    artifact_id = self._register_artifact(
                        connection, path, "run_manifest", "run_manifest",
                        metadata={"schema_version": MANIFEST_SCHEMA_VERSION},
                    )
                    inserted = connection.execute(
                        """
                        INSERT INTO storage.run_manifest (
                            run_id,artifact_id,schema_version,manifest,checksum_sha256
                        ) VALUES (%s,%s,%s,%s,%s)
                        ON CONFLICT (run_id) DO NOTHING
                        RETURNING id
                        """,
                        (self.run_id, artifact_id, MANIFEST_SCHEMA_VERSION, Jsonb(manifest), checksum),
                    ).fetchone()
                    if inserted:
                        manifest_id = inserted["id"]
                    else:
                        existing = connection.execute(
                            "SELECT id,checksum_sha256 FROM storage.run_manifest WHERE run_id=%s",
                            (self.run_id,),
                        ).fetchone()
                        if not existing or existing["checksum_sha256"] != checksum:
                            raise RuntimeError("既有 Run Manifest 與本次不可變內容不一致")
                        manifest_id = existing["id"]
                    connection.execute(
                        """
                        UPDATE core.processing_run
                        SET manifest_id=%s,git_commit=COALESCE(git_commit,%s)
                        WHERE id=%s
                        """,
                        (manifest_id, self._source_revision(), self.run_id),
                    )
            summary.update({
                "schema_version": MANIFEST_SCHEMA_VERSION,
                "checksum_sha256": checksum,
                "artifact_total": len(manifest["artifacts"]),
            })

    def audit(self, candidate_total: int) -> dict[str, Any]:
        audit_summary: dict[str, Any] = {}
        with self.managed_stage(
            "pipeline_audit", 18,
            force=self.force_observation_window_recalculation,
        ) as summary:
            if summary.get("already_complete"):
                return summary
            with _connect(self.dsn, self.password) as connection:
                expected = {
                    "pipeline_preflight",
                    "track_oc",
                    "verify",
                    "aerial_replay",
                    "physical_time",
                    "physical_kinematics",
                    "traffic_analysis",
                    "ttc",
                    "conflicts",
                    "conflict_geometry",
                    "pet",
                    "ppet",
                    "sgap",
                    "tgap",
                    "drac",
                    "mdrac",
                    "br",
                    "candidate_descriptions",
                    "report_artifacts",
                    "run_manifest",
                }
                stage_rows = connection.execute(
                    """
                    SELECT DISTINCT ON (name) name,status
                    FROM core.run_stage WHERE run_id=%s
                    ORDER BY name,attempt DESC
                    """,
                    (self.run_id,),
                ).fetchall()
                statuses = {row["name"]: row["status"] for row in stage_rows}
                incomplete = sorted(
                    name
                    for name in expected
                    if statuses.get(name) not in {"succeeded", "skipped"}
                )
                if incomplete:
                    raise RuntimeError("尚未完成的 pipeline stages: " + ", ".join(incomplete))
                descriptions = int(
                    connection.execute(
                        """
                        SELECT count(*) FILTER (
                            WHERE event.calculation_description IS NOT NULL
                              AND btrim(event.calculation_description)<>''
                        ) AS total
                        FROM analysis.conflict_event AS event
                        JOIN LATERAL (
                            SELECT id FROM analysis.conflict_analysis_run
                            WHERE run_id=%s AND status='succeeded'
                            ORDER BY version DESC LIMIT 1
                        ) AS latest ON latest.id=event.conflict_analysis_run_id
                        """,
                        (self.run_id,),
                    ).fetchone()["total"]
                )
                if descriptions != candidate_total:
                    raise RuntimeError(
                        f"候選事件說明數不符: expected={candidate_total}, actual={descriptions}"
                    )
                published_methods: dict[str, str] = {}
                for metric, (table, expected_method) in SAFETY_ANALYSIS_METHODS.items():
                    if candidate_total == 0 and metric != "ttc":
                        continue
                    result = connection.execute(
                        f"""
                        SELECT method FROM {table}
                        WHERE run_id=%s AND status='succeeded'
                        ORDER BY version DESC LIMIT 1
                        """,
                        (self.run_id,),
                    ).fetchone()
                    if not result or result["method"] != expected_method:
                        actual = result["method"] if result else None
                        raise RuntimeError(
                            f"{metric.upper()} 方法不符: expected={expected_method}, actual={actual}"
                        )
                    published_methods[metric.upper()] = expected_method
                conflict = connection.execute(
                    """
                    SELECT parameters FROM analysis.conflict_analysis_run
                    WHERE run_id=%s AND status='succeeded'
                    ORDER BY version DESC LIMIT 1
                    """,
                    (self.run_id,),
                ).fetchone()
                conflict_parameters = (conflict or {}).get("parameters") or {}
                if not has_current_conflict_point_policy(conflict_parameters):
                    raise RuntimeError("目前 conflict analysis 未套用 canonical vehicle-center geometry policy")
                artifacts = connection.execute(
                    """
                    SELECT artifact_type,relative_path,checksum_sha256
                    FROM storage.artifact
                    WHERE run_id=%s AND available
                      AND stage IN ('track_oc','aerial_replay','candidate_descriptions',
                                    'report_artifacts','run_manifest')
                    """,
                    (self.run_id,),
                ).fetchall()
                required_types = {
                    "tracking_overlay_video",
                    "aerial_replay_hls",
                    "analysis_report_data",
                    "analysis_report_docx",
                    "analysis_report_pdf",
                    "run_manifest",
                    "safety_analysis_input",
                    "safety_analysis_result",
                }
                found = {row["artifact_type"] for row in artifacts}
                missing_types = sorted(required_types - found)
                if missing_types:
                    raise RuntimeError("缺少輸出 Artifacts: " + ", ".join(missing_types))
                audit_summary = {
                    "candidate_total": candidate_total,
                    "description_total": descriptions,
                    "artifact_total": len(artifacts),
                    "required_artifact_types": sorted(required_types),
                    "current_result_policy": True,
                    "conflict_point_method": CONFLICT_POINT_METHOD,
                    "coordinate_reference": "canonical_vehicle_pose_v3",
                    "conflict_zone_dependency": False,
                    "geometry_calculation_order": CONFLICT_POINT_GEOMETRY_ORDER,
                    "safety_methods": published_methods,
                }
                summary.update(audit_summary)
        return audit_summary

    def finalize(self, audit_summary: dict[str, Any]) -> None:
        with _connect(self.dsn, self.password) as connection:
            with connection.transaction(), connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE core.processing_run
                    SET status='qa_required',finished_at=now(),error_summary=NULL,
                        parameters=(parameters || %s)
                            - 'force_observation_window_recalculation'
                    WHERE id=%s AND status IN ('processing','qa_required')
                    """,
                    (
                        Jsonb(
                            {
                                "pipeline": PIPELINE_VERSION,
                                "pipeline_completed": True,
                                "pipeline_audit": audit_summary,
                            }
                        ),
                        self.run_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError("無法將 processing_run 完成於 qa_required")

    def sumo_display_export(self) -> dict[str, Any]:
        """Append a separate display variant after finalization; preserve analysis outcomes."""
        output = self.context.run_root / "sumo"
        playlist = self.hls_root / self.context.casename / str(self.run_id) / "sumo" / "index.m3u8"
        try:
            with self.managed_stage("sumo_display_export", 19) as summary:
                if summary.get("already_complete"):
                    return {"status": "succeeded", "already_complete": True}
                manifest_path = output / "display-manifest.json"
                if not manifest_path.is_file():
                    self.python_command(
                        "sumo_display_export.py", "--run-id", str(self.run_id),
                        "--output", output, "--playlist", playlist,
                    )
                manifest = json.loads(manifest_path.read_text())
                if manifest["run_id"] != str(self.run_id):
                    raise ValueError("SUMO display belongs to a different Run")
                if any(str(manifest[key]) != str(getattr(self.context, key)) for key in (
                    "project_id", "calibration_id", "fps", "frame_count", "grid_meters",
                )):
                    raise ValueError("SUMO display metadata differs from the target Run")
                # A retry may register a previously generated complete set, but cannot
                # silently overwrite a file or reuse a partial/modified export.
                checksums = {**manifest["files"], "sumo-export.zip": manifest["bundle_sha256"]}
                for name, expected in checksums.items():
                    path = (_safe_child(playlist.parent, name[4:]) if name.startswith("hls/")
                            else _safe_child(output, name))
                    digest = hashlib.sha256()
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    if digest.hexdigest() != expected:
                        raise ValueError(f"SUMO display checksum mismatch: {name}")
                path_url = "/hls/" + playlist.resolve().relative_to(self.hls_root).as_posix()
                common = {key: manifest[key] for key in (
                    "variant", "paired_variant", "calibration_id", "fps", "frame_count",
                    "width", "height", "grid_meters", "coordinate_source",
                )}
                with _connect(self.dsn, self.password) as connection:
                    with connection.transaction():
                        for path, kind in (
                            (output / "network.png", "sumo_network_image"),
                            (output / "sumo-replay.mp4", "sumo_replay_video"),
                            (output / "sumo-export.zip", "sumo_export_bundle"),
                            (manifest_path, "sumo_display_manifest"),
                        ):
                            self._register_artifact(connection, path, kind, "sumo_display_export",
                                                    metadata=common)
                        self._register_artifact(
                            connection, playlist, "sumo_replay_hls", "sumo_display_export",
                            metadata={**common, "path_url": path_url,
                                      "source_artifact_type": "sumo_replay_video"},
                        )
                summary.update({"status": "succeeded", "path_url": path_url,
                                "output": str(output)})
                return dict(summary)
        except (OSError, ValueError, KeyError, RuntimeError, psycopg.Error) as exc:
            # managed_stage records the failure. Existing analysis/media remain valid;
            # the caller can report the supplementary export failure independently.
            return {"status": "failed", "error": str(exc)}

    def vissim_export(self) -> dict[str, Any]:
        """Publish downloadable inputs; success does not imply native Vissim QA."""
        from zipfile import BadZipFile
        from vissim_export import BUNDLES, verify_export
        output = self.context.run_root / "vissim"
        source = self.context.run_root / "sumo"
        try:
            with self.managed_stage("vissim_export", 20) as summary:
                if not (output / "manifest.json").is_file():
                    self.python_command("vissim_export.py", "--run-id", str(self.run_id),
                                        "--sumo-export", source, "--output", output)
                manifest = verify_export(output, run_id=self.run_id,
                                         project_id=self.context.project_id,
                                         calibration_id=self.context.calibration_id, source=source)
                metadata = {"validation_status": manifest["status"],
                            "native_validation": manifest["native_validation"],
                            "target_versions": manifest["target_versions"],
                            "format_scope": "input_data_only"}
                with _connect(self.dsn, self.password) as connection:
                    with connection.transaction():
                        for name, kind in {**BUNDLES, "manifest.json": "vissim_export_manifest"}.items():
                            self._register_artifact(connection, output / name, kind,
                                                    "vissim_export", metadata=metadata)
                summary.update({"status": "succeeded", "output": str(output), **metadata})
                return dict(summary)
        except (OSError, ValueError, KeyError, RuntimeError, BadZipFile, psycopg.Error) as exc:
            return {"status": "failed", "error": str(exc)}

    def run(self) -> dict[str, Any]:
        with _connect(self.dsn, self.password) as connection:
            with connection.transaction():
                connection.execute(
                    """
                    UPDATE core.project
                    SET status=CASE
                            WHEN current_run_id IS NULL THEN 'processing'
                            ELSE status
                        END,
                        updated_at=now()
                    WHERE id=%s
                    """,
                    (self.context.project_id,),
                )
                connection.execute(
                    """
                    UPDATE core.processing_run
                    SET metric_registry_version=%s,
                        parameters=parameters || %s
                    WHERE id=%s AND status<>'approved'
                    """,
                    (
                        METRIC_REGISTRY_VERSION,
                        Jsonb(
                            {
                                "pipeline": PIPELINE_VERSION,
                                "safety_method_family": "fhwa-video-obb-v1",
                            }
                        ),
                        self.run_id,
                    ),
                )
        self.preflight()
        self.tracking()
        self.verify_tracks()
        self.aerial_replay()
        self.physical_time()
        self.physical_kinematics()
        self.traffic()
        candidate_total = self.ttc_and_geometry()
        self.pet_and_ppet(candidate_total)
        self.remaining_metrics()
        self.descriptions()
        self.report()
        self.manifest()
        audit_summary = self.audit(candidate_total)
        self.finalize(audit_summary)
        sumo_export = self.sumo_display_export()
        vissim_export = self.vissim_export()
        return {
            "run_id": str(self.run_id),
            "project_id": str(self.context.project_id),
            "status": "qa_required",
            "candidate_total": candidate_total,
            "audit": audit_summary,
            "run_root": str(self.context.run_root),
            "sumo_export": sumo_export,
            "vissim_export": vissim_export,
        }


def run_full_analysis(
    run_id: UUID,
    *,
    analysis_root: Path = DEFAULT_ANALYSIS_ROOT,
    python: Path = ANALYSIS_PYTHON,
    hls_root: Path = DEFAULT_HLS_ROOT,
    heartbeat: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Run or resume every analysis and artifact stage for one processing run."""
    return Pipeline(
        run_id,
        analysis_root=analysis_root,
        python=python,
        hls_root=hls_root,
        heartbeat=heartbeat,
    ).run()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--analysis-root", type=Path, default=DEFAULT_ANALYSIS_ROOT)
    parser.add_argument("--python", type=Path, default=ANALYSIS_PYTHON)
    parser.add_argument("--hls-root", type=Path, default=DEFAULT_HLS_ROOT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        result = run_full_analysis(
            arguments.run_id,
            analysis_root=arguments.analysis_root,
            python=arguments.python,
            hls_root=arguments.hls_root,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"full analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
