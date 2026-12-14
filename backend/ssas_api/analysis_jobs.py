"""Create Projects using the camera-owned Calibration and durable analysis work."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb


PIPELINE_VERSION = "full-analysis-v4-physical-no-sumo"
METRIC_REGISTRY_VERSION = "2026-09-13-qualified-conflict-zones-v1"
DEFAULT_MODEL_NAME = "yolo26m.pt"
LOW_CAMERA = 1
HIGH_CAMERA = 2
TRACKER_CONFIGS = {LOW_CAMERA: "camera_tracking/low.json", HIGH_CAMERA: "camera_tracking/high.json"}


class AnalysisNotReadyError(RuntimeError):
    """The Project does not have the inputs required by the worker."""


class PhysicalTimeRequiredError(AnalysisNotReadyError):
    def __init__(self, state="input_required"):
        super().__init__("尚未取得可靠物理時間")
        self.state = state


def require_physical_time(cursor, video_id):
    cursor.execute("""
        SELECT b.id FROM core.video_time_basis b
        JOIN core.video_asset v ON v.id=b.video_asset_id
        WHERE b.video_asset_id=%s AND b.status='confirmed'
          AND b.source_kind IN ('burned_in_video_clock','user_supplied_capture_interval')
          AND b.video_checksum_sha256=v.checksum_sha256
        """, (video_id,))
    if not cursor.fetchone():
        cursor.execute("SELECT status FROM core.video_intake WHERE video_asset_id=%s", (video_id,))
        intake = cursor.fetchone()
        raise PhysicalTimeRequiredError(intake["status"] if intake else "input_required")


@dataclass(frozen=True)
class VideoMetadata:
    width: int
    height: int
    fps: float
    frame_count: int
    duration_seconds: float
    captured_at: datetime | None = None
    time_source: str = "container_metadata"


@dataclass(frozen=True)
class CreatedProject:
    project_id: UUID
    video_asset_id: UUID
    calibration_id: UUID
    calibration_etag: UUID
    calibration_status: str


@dataclass(frozen=True)
class EnqueuedAnalysis:
    project_id: UUID
    video_asset_id: UUID
    run_id: UUID
    job_id: UUID
    calibration_id: UUID


def _positive_int(value: Any, name: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"ffprobe 缺少有效的 {name}") from exc
    if result <= 0:
        raise ValueError(f"ffprobe 的 {name} 必須大於 0")
    return result


def _positive_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"ffprobe 缺少有效的 {name}") from exc
    if result <= 0:
        raise ValueError(f"ffprobe 的 {name} 必須大於 0")
    return result


def _fps(value: Any) -> float:
    try:
        numerator, denominator = str(value).split("/", 1)
        result = float(Fraction(int(numerator), int(denominator)))
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        raise ValueError("ffprobe 缺少有效的影片 FPS") from exc
    if result <= 0:
        raise ValueError("ffprobe 的影片 FPS 必須大於 0")
    return result


def _captured_at(tags: dict[str, Any]) -> datetime | None:
    raw = tags.get("creation_time")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_ffprobe(payload: dict[str, Any]) -> VideoMetadata:
    """Validate the one-video-stream ffprobe JSON used by Project creation."""
    streams = payload.get("streams")
    if not isinstance(streams, list):
        raise ValueError("ffprobe 沒有回傳影片串流")
    stream = next(
        (
            item
            for item in streams
            if isinstance(item, dict) and item.get("codec_type") == "video"
        ),
        None,
    )
    if stream is None:
        raise ValueError("上傳檔案沒有可分析的影片串流")
    format_row = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    fps = _fps(stream.get("avg_frame_rate") or stream.get("r_frame_rate"))
    duration = _positive_float(
        stream.get("duration") or format_row.get("duration"), "duration_seconds"
    )
    raw_frames = stream.get("nb_frames")
    frame_count = (
        _positive_int(raw_frames, "frame_count")
        if raw_frames not in (None, "N/A", "")
        else max(1, int(round(duration * fps)))
    )
    tags: dict[str, Any] = {}
    if isinstance(format_row.get("tags"), dict):
        tags.update(format_row["tags"])
    if isinstance(stream.get("tags"), dict):
        tags.update(stream["tags"])
    captured = _captured_at(tags)
    return VideoMetadata(
        width=_positive_int(stream.get("width"), "width"),
        height=_positive_int(stream.get("height"), "height"),
        fps=fps,
        frame_count=frame_count,
        duration_seconds=duration,
        captured_at=captured,
        time_source="container_creation_time" if captured else "video_duration_only",
    )


def create_project_upload(
    cursor: Any,
    *,
    site_id: UUID,
    video_artifact_id: UUID,
    original_filename: str,
    checksum_sha256: str,
    size_bytes: int,
    mime_type: str,
    video: VideoMetadata,
    created_by: UUID,
    allow_pending_calibration: bool = False,
) -> CreatedProject:
    """Create one Project and attach it to the Camera's sole Calibration.

    A new Camera has no Calibration yet.  Its first uploaded Project creates
    the Camera-owned draft v1 in the same transaction; later Projects may use
    that row only after it has become active.
    """
    cursor.execute(
        """
        SELECT camera.id,calibration.id AS calibration_id,calibration.etag,
               calibration.status AS calibration_status
        FROM core.camera
        LEFT JOIN core.calibration_version AS calibration
          ON calibration.camera_id=camera.id
        WHERE camera.site_id=%s AND camera.status='active'
        FOR UPDATE OF camera
        """,
        (site_id,),
    )
    camera = cursor.fetchone()
    if not camera:
        raise AnalysisNotReadyError("此調查地點尚未建立可用的攝影機")

    calibration_id = camera["calibration_id"]
    calibration_etag = camera["etag"]
    calibration_status = camera["calibration_status"]
    if calibration_id is None:
        cursor.execute(
            """
            INSERT INTO core.calibration_version (
                camera_id,version,status,created_by
            ) VALUES (%s,1,'draft',%s)
            RETURNING id,etag,status
            """,
            (camera["id"], created_by),
        )
        calibration = cursor.fetchone()
        calibration_id = calibration["id"]
        calibration_etag = calibration["etag"]
        calibration_status = calibration["status"]
        cursor.execute(
            """
            UPDATE core.camera
            SET active_calibration_id=%s,updated_at=now()
            WHERE id=%s
            """,
            (calibration_id, camera["id"]),
        )
    elif calibration_status != "active" and not allow_pending_calibration:
        raise AnalysisNotReadyError("此攝影機的 Calibration 尚未成功發布")

    project_id = uuid4()
    video_asset_id = uuid4()
    stem = Path(original_filename).stem.strip() or "video"
    project_name = f"{stem[:120]}-{project_id.hex[:8]}"

    cursor.execute(
        """
        INSERT INTO core.project (
            id,site_id,calibration_id,name,survey_date,status,analysis_stale,created_by
        ) VALUES (%s,%s,%s,%s,%s,'draft',false,%s)
        """,
        (
            project_id,
            site_id,
            calibration_id,
            project_name,
            video.captured_at.date() if video.captured_at else None,
            created_by,
        ),
    )
    cursor.execute(
        """
        INSERT INTO core.video_asset (
            id,project_id,artifact_id,checksum_sha256,size_bytes,mime_type,
            width,height,fps,frame_count,duration_seconds,captured_at,time_source,
            metadata
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            video_asset_id,
            project_id,
            video_artifact_id,
            checksum_sha256,
            size_bytes,
            mime_type,
            video.width,
            video.height,
            video.fps,
            video.frame_count,
            video.duration_seconds,
            video.captured_at,
            video.time_source,
            Jsonb(
                {
                    "original_filename": original_filename,
                    "source_artifact_id": str(video_artifact_id),
                    "probe": asdict(video)
                    | {
                        "captured_at": (
                            video.captured_at.isoformat() if video.captured_at else None
                        )
                    },
                }
            ),
        ),
    )
    return CreatedProject(
        project_id=project_id,
        video_asset_id=video_asset_id,
        calibration_id=calibration_id,
        calibration_etag=calibration_etag,
        calibration_status=calibration_status,
    )


def enqueue_project_reanalysis(
    cursor: Any,
    *,
    project_id: UUID,
    created_by: UUID,
    calibration_etag: UUID,
    calibration_snapshot: dict[str, Any],
) -> EnqueuedAnalysis:
    """Stage one replacement analysis while retaining the Project's current result."""
    cursor.execute(
        """
        SELECT project.id,project.calibration_id,project.current_run_id,site.tracking_mode_id,
               project.pending_run_id,video.id AS video_asset_id,
               video.artifact_id AS source_video_artifact_id,
               artifact.checksum_sha256 AS source_video_checksum,
               calibration.status AS calibration_status,
               calibration.etag AS calibration_etag
        FROM core.project AS project
        JOIN core.site AS site ON site.id=project.site_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        JOIN storage.artifact AS artifact
          ON artifact.id=video.artifact_id AND artifact.available
        JOIN core.calibration_version AS calibration
          ON calibration.id=project.calibration_id
         AND calibration.version=1
        WHERE project.id=%s
        FOR UPDATE OF project
        """,
        (project_id,),
    )
    project = cursor.fetchone()
    if not project:
        raise AnalysisNotReadyError("Project、來源影片或 Calibration v1 不存在")
    # Snapshot once for both new uploads and explicit reanalysis. A later Site
    # edit must not change the algorithm for a queued job or a retry.
    mode = project["tracking_mode_id"]
    if mode is None:
        mode = LOW_CAMERA
    if mode not in TRACKER_CONFIGS:
        raise AnalysisNotReadyError("此地點選擇的跟蹤模式尚未支援分析")
    require_physical_time(cursor, project["video_asset_id"])
    if project["calibration_status"] != "active":
        raise AnalysisNotReadyError("Calibration v1 尚未成功發布")
    if project["calibration_etag"] != calibration_etag:
        raise AnalysisNotReadyError("Calibration 已被其他工作更新，不能啟動過期的分析")

    if project["pending_run_id"]:
        cursor.execute(
            """
            SELECT run.status AS run_status,job.id AS job_id,job.status AS job_status
            FROM core.processing_run AS run
            LEFT JOIN core.analysis_job AS job ON job.run_id=run.id
            WHERE run.id=%s
            """,
            (project["pending_run_id"],),
        )
        pending = cursor.fetchone()
        if pending and (
            pending["run_status"] in {"queued", "processing"}
            or pending.get("job_status") in {"queued", "running"}
        ):
            raise AnalysisNotReadyError("此 Project 已有完整分析正在排隊或執行")
        cursor.execute(
            "UPDATE core.project SET pending_run_id=NULL WHERE id=%s",
            (project_id,),
        )

    cursor.execute(
        """
        SELECT 1
        FROM core.aerialdata_dataset
        WHERE calibration_id=%s AND status='ready' AND row_count>0
        """,
        (project["calibration_id"],),
    )
    if not cursor.fetchone():
        raise AnalysisNotReadyError("Calibration v1 尚無 ready aerialdata")

    run_id = uuid4()
    job_id = uuid4()
    parameters = {
        "pipeline": PIPELINE_VERSION,
        "tracking_mode_id": mode,
        "tracking_mode_defaulted": project["tracking_mode_id"] is None,
        "source_video_artifact_id": str(project["source_video_artifact_id"]),
        "source_video_checksum": project["source_video_checksum"],
        "calibration_etag": str(calibration_etag),
        "calibration_snapshot": calibration_snapshot,
        "conflict_point_method": "observed_vehicle_center_conflict_point_v6",
        "coordinate_reference": "canonical_vehicle_pose_v3",
        "conflict_point_tolerance_m": 1.0,
        "conflict_zone_dependency": False,
        "geometry_calculation_order": "safety_track_then_ttc_then_observed_conflict_point",
    }
    cursor.execute(
        """
        INSERT INTO core.processing_run (
            id,project_id,calibration_id,supersedes_run_id,status,
            model_name,model_version,tracker_name,tracker_version,
            metric_registry_version,parameters,created_by
        ) VALUES (
            %s,%s,%s,NULL,'queued',%s,'workspace',%s,'workspace',%s,%s,%s
        )
        """,
        (
            run_id,
            project_id,
            project["calibration_id"],
            DEFAULT_MODEL_NAME,
            TRACKER_CONFIGS[mode],
            METRIC_REGISTRY_VERSION,
            Jsonb(parameters),
            created_by,
        ),
    )
    cursor.execute(
        """
        INSERT INTO core.analysis_job (
            id,run_id,source_video_artifact_id,status,parameters
        ) VALUES (%s,%s,%s,'queued',%s)
        """,
        (job_id, run_id, project["source_video_artifact_id"], Jsonb(parameters)),
    )
    cursor.execute(
        """
        UPDATE core.project
        SET pending_run_id=%s,analysis_stale=true,
            status=CASE WHEN current_run_id IS NULL THEN 'ready' ELSE status END,
            updated_at=now()
        WHERE id=%s
        """,
        (run_id, project_id),
    )
    cursor.execute("SELECT pg_notify('ssas_analysis_jobs', %s)", (str(job_id),))
    return EnqueuedAnalysis(
        project_id=project_id,
        video_asset_id=project["video_asset_id"],
        run_id=run_id,
        job_id=job_id,
        calibration_id=project["calibration_id"],
    )
