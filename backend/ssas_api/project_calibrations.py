"""Project-owned Calibration v1 API with optimistic concurrency control."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb


class ImageControlPoint(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class GeographicControlPoint(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ProjectCalibrationRequest(BaseModel):
    lt: ImageControlPoint
    rt: ImageControlPoint
    lb: ImageControlPoint
    rb: ImageControlPoint
    lte: GeographicControlPoint
    rte: GeographicControlPoint
    lbe: GeographicControlPoint
    rbe: GeographicControlPoint


def format_etag(value: UUID | str) -> str:
    return f'"{value}"'


def parse_if_match(value: str | None) -> UUID:
    if value is None or not value.strip():
        raise HTTPException(
            status_code=428,
            detail="更新 Calibration 必須提供 If-Match ETag",
        )
    candidate = value.strip()
    if candidate.startswith("W/"):
        candidate = candidate[2:].strip()
    if candidate.startswith('"') and candidate.endswith('"'):
        candidate = candidate[1:-1]
    if "," in candidate or candidate == "*":
        raise HTTPException(status_code=400, detail="If-Match 必須是單一 Calibration ETag")
    try:
        return UUID(candidate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="If-Match ETag 格式無效") from exc


def calibration_snapshot(payload: ProjectCalibrationRequest) -> dict[str, Any]:
    image_points = {
        key: {"x": getattr(payload, key).x, "y": getattr(payload, key).y}
        for key in ("lt", "rt", "lb", "rb")
    }
    geographic_points = {
        key: {
            "latitude": getattr(payload, key).latitude,
            "longitude": getattr(payload, key).longitude,
        }
        for key in ("lte", "rte", "lbe", "rbe")
    }
    if len({(point["x"], point["y"]) for point in image_points.values()}) != 4:
        raise HTTPException(status_code=422, detail="LT／RT／LB／RB 不可重合")
    if len(
        {
            (point["latitude"], point["longitude"])
            for point in geographic_points.values()
        }
    ) != 4:
        raise HTTPException(status_code=422, detail="LTE／RTE／LBE／RBE 不可重合")
    return {
        "image_control_points": image_points,
        "geographic_control_points": geographic_points,
        **{
            f"{corner}_image_{axis}": getattr(getattr(payload, corner), axis)
            for corner in ("lt", "rt", "lb", "rb")
            for axis in ("x", "y")
        },
        **{
            f"{corner}_{axis}": getattr(getattr(payload, corner), axis)
            for corner in ("lte", "rte", "lbe", "rbe")
            for axis in ("latitude", "longitude")
        },
    }


def _project_calibration(cursor: Any, user_id: UUID, project_id: UUID, *, lock: bool) -> dict:
    suffix = " FOR UPDATE OF project,calibration" if lock else ""
    cursor.execute(
        """
        SELECT project.id AS project_id,project.site_id,project.status AS project_status,
               project.current_run_id,project.pending_run_id,project.analysis_stale,
               project.calibration_id,project.name AS project_name,
               site.workspace_id,member.role AS membership_role,
               calibration.camera_id,calibration.project_id AS calibration_project_id,
               calibration.version,calibration.status AS calibration_status,
               calibration.image_control_points,calibration.geographic_control_points,
               calibration.lt_image_x,calibration.lt_image_y,
               calibration.rt_image_x,calibration.rt_image_y,
               calibration.lb_image_x,calibration.lb_image_y,
               calibration.rb_image_x,calibration.rb_image_y,
               calibration.lte_latitude,calibration.lte_longitude,
               calibration.rte_latitude,calibration.rte_longitude,
               calibration.lbe_latitude,calibration.lbe_longitude,
               calibration.rbe_latitude,calibration.rbe_longitude,
               calibration.aerial_grid_width,calibration.aerial_grid_height,
               calibration.grid_meters,calibration.warnings,
               calibration.etag,calibration.updated_at,calibration.validated_at,
               video.id AS video_asset_id,video.artifact_id AS source_video_artifact_id,
               video.width AS video_width,video.height AS video_height,
               artifact.relative_path AS source_video_relative_path
        FROM core.project AS project
        JOIN core.site AS site ON site.id=project.site_id
        JOIN iam.workspace_member AS member
          ON member.workspace_id=site.workspace_id AND member.user_id=%s
        JOIN core.calibration_version AS calibration
          ON calibration.id=project.calibration_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        JOIN storage.artifact AS artifact
          ON artifact.id=video.artifact_id AND artifact.available
        WHERE project.id=%s
        """
        + suffix,
        (user_id, project_id),
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="找不到 Project，或您沒有存取權限")
    if row["calibration_project_id"] != project_id or row["version"] != 1:
        raise HTTPException(status_code=409, detail="Project 尚未完成唯一 Calibration v1 遷移")
    return row


def _calibration_response(cursor: Any, row: dict) -> dict:
    cursor.execute(
        """
        SELECT id,status,output_artifact_id,analysis_job_id,run_id,error_summary,
               queued_at,started_at,finished_at,heartbeat_at
        FROM core.calibration_job
        WHERE project_id=%s
        ORDER BY queued_at DESC,id DESC
        LIMIT 1
        """,
        (row["project_id"],),
    )
    latest_job = cursor.fetchone()
    cursor.execute(
        """
        SELECT id,relative_path,checksum_sha256,size_bytes,mime_type,updated_at
        FROM storage.artifact
        WHERE calibration_id=%s
          AND artifact_type='calibration_aerialmap' AND available
        ORDER BY created_at DESC,id DESC
        LIMIT 1
        """,
        (row["calibration_id"],),
    )
    artifact = cursor.fetchone()
    return {
        "project_id": row["project_id"],
        "project_name": row["project_name"],
        "project_status": row["project_status"],
        "analysis_stale": row["analysis_stale"],
        "current_run_id": row["current_run_id"],
        "pending_run_id": row["pending_run_id"],
        "source_video_artifact_id": row["source_video_artifact_id"],
        "source_video": {
            "width": row["video_width"],
            "height": row["video_height"],
        },
        "calibration_id": row["calibration_id"],
        "version": 1,
        "status": row["calibration_status"],
        "etag": str(row["etag"]),
        "updated_at": row["updated_at"],
        "validated_at": row["validated_at"],
        "image_control_points": row["image_control_points"],
        "geographic_control_points": row["geographic_control_points"],
        "aerial_grid_width": row["aerial_grid_width"],
        "aerial_grid_height": row["aerial_grid_height"],
        "grid_meters": row["grid_meters"],
        "warnings": row["warnings"],
        "aerialmap_artifact": artifact,
        "latest_job": latest_job,
    }


def register_project_calibration_routes(
    app,
    pool,
    current_user,
    audit_site,
) -> None:
    @app.get("/api/projects/{project_id}/calibration")
    def get_project_calibration(
        project_id: UUID,
        response: Response,
        user: dict = Depends(current_user),
    ) -> dict:
        with pool.connection() as connection, connection.cursor() as cursor:
            row = _project_calibration(cursor, user["id"], project_id, lock=False)
            response.headers["ETag"] = format_etag(row["etag"])
            return _calibration_response(cursor, row)

    @app.put(
        "/api/projects/{project_id}/calibration",
        status_code=status.HTTP_202_ACCEPTED,
    )
    def replace_project_calibration(
        project_id: UUID,
        payload: ProjectCalibrationRequest,
        request: Request,
        response: Response,
        user: dict = Depends(current_user),
    ) -> dict:
        expected_etag = parse_if_match(request.headers.get("if-match"))
        snapshot = calibration_snapshot(payload)
        job_id = uuid4()
        with (
            pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            row = _project_calibration(cursor, user["id"], project_id, lock=True)
            if row["membership_role"] not in {"owner", "admin", "analyst"}:
                raise HTTPException(status_code=403, detail="您沒有修改 Calibration 的權限")
            if row["etag"] != expected_etag:
                response.headers["ETag"] = format_etag(row["etag"])
                raise HTTPException(
                    status_code=status.HTTP_412_PRECONDITION_FAILED,
                    detail={
                        "message": "Calibration 已被其他使用者更新，請重新載入後再調整",
                        "current_etag": str(row["etag"]),
                    },
                    headers={"ETag": format_etag(row["etag"])},
                )
            cursor.execute(
                """
                SELECT id,status,queued_at,started_at,heartbeat_at,lease_expires_at
                FROM core.calibration_job
                WHERE project_id=%s AND status IN ('queued','processing')
                ORDER BY queued_at DESC
                LIMIT 1
                """,
                (project_id,),
            )
            active_calibration_job = cursor.fetchone()
            if active_calibration_job:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "此 Project 的 Calibration 正在轉換中",
                        "job": jsonable_encoder(active_calibration_job),
                    },
                )
            cursor.execute(
                """
                SELECT job.id,job.status,job.run_id
                FROM core.analysis_job AS job
                JOIN core.processing_run AS run ON run.id=job.run_id
                WHERE run.project_id=%s AND job.status IN ('queued','running')
                ORDER BY job.queued_at DESC
                LIMIT 1
                """,
                (project_id,),
            )
            active_analysis_job = cursor.fetchone()
            if active_analysis_job:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "此 Project 正在執行完整分析；完成後才能調整 Calibration",
                        "job": jsonable_encoder(active_analysis_job),
                    },
                )
            snapshot.update(
                {
                    "project_id": str(project_id),
                    "calibration_id": str(row["calibration_id"]),
                    "base_etag": str(expected_etag),
                    "source_video_artifact_id": str(row["source_video_artifact_id"]),
                }
            )
            operation = "replace" if row["calibration_status"] == "active" else "new"
            cursor.execute(
                """
                INSERT INTO core.calibration_job (
                    id,site_id,camera_id,project_id,calibration_id,
                    reference_video_artifact_id,operation,previous_calibration,
                    base_etag,input_snapshot,created_by
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s)
                """,
                (
                    job_id,
                    row["site_id"],
                    row["camera_id"],
                    project_id,
                    row["calibration_id"],
                    row["source_video_artifact_id"],
                    operation,
                    expected_etag,
                    Jsonb(snapshot),
                    user["id"],
                ),
            )
            cursor.execute("SELECT pg_notify('ssas_calibration_jobs', %s)", (str(job_id),))
            audit_site(
                cursor,
                request,
                user["id"],
                row["workspace_id"],
                "project.calibration_queued",
                row["site_id"],
                {
                    "project_id": str(project_id),
                    "calibration_id": str(row["calibration_id"]),
                    "job_id": str(job_id),
                    "base_etag": str(expected_etag),
                },
            )
        response.headers["ETag"] = format_etag(expected_etag)
        return {
            "project_id": project_id,
            "calibration_id": row["calibration_id"],
            "version": 1,
            "job_id": job_id,
            "status": "queued",
            "etag": str(expected_etag),
        }
