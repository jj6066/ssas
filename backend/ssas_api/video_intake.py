"""Durable upload/physical-clock contract shared by API and background worker."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, field_validator
from psycopg.types.json import Jsonb

from .analysis_jobs import AnalysisNotReadyError, enqueue_project_reanalysis


def problem(code, message, status=409, fields=None):
    return HTTPException(status, detail={"code": code, "message": message, "fields": fields or {}})


def reliable_basis(cur, video_id):
    cur.execute("""
        SELECT basis.* FROM core.video_time_basis basis
        JOIN core.video_asset video ON video.id=basis.video_asset_id
        WHERE basis.video_asset_id=%s AND basis.status='confirmed'
          AND basis.source_kind IN ('burned_in_video_clock','user_supplied_capture_interval')
          AND basis.video_checksum_sha256=video.checksum_sha256
        """, (video_id,))
    return cur.fetchone()


def time_status(cur, video_id, timezone, intake=None):
    basis = reliable_basis(cur, video_id)
    if intake is None:
        cur.execute("SELECT * FROM core.video_intake WHERE video_asset_id=%s", (video_id,))
        intake = cur.fetchone()
    state = "time_confirmed" if basis else (intake["status"] if intake else "input_required")
    reason = None
    if not basis:
        if not intake:
            reason = {"code": "video_validation_required", "message": "請重新上傳影片完成驗證與時間辨識"}
        elif state in {"input_required","time_recognition_failed"}:
            reason = intake["metadata"].get("time_reason")
    return {
        "auto_recognize_time": intake.get("auto_recognize_time") if intake else None,
        "status": state, "acquisition_mode": intake.get("time_acquisition_mode") if intake else None, "source": (
            "ocr" if basis["source_kind"] == "burned_in_video_clock" else "manual"
        ) if basis else None,
        "time_basis_id": basis["id"] if basis else None,
        **{key: basis[key] if basis else None for key in (
            "actual_start_at", "actual_end_at", "actual_elapsed_seconds", "seconds_per_frame")},
        "timezone": timezone, "reason": reason,
    }


def analysis_status(cur, video_id, intake=None):
    cur.execute("""
        SELECT p.id,p.calibration_id,p.current_run_id,p.pending_run_id,c.status,
               EXISTS (SELECT 1 FROM core.aerialdata_dataset d
                       WHERE d.calibration_id=c.id AND d.status='ready' AND d.row_count>0) AS ready
        FROM core.video_asset v JOIN core.project p ON p.id=v.project_id
        JOIN core.calibration_version c ON c.id=p.calibration_id WHERE v.id=%s
        """, (video_id,))
    project = cur.fetchone()
    if intake and intake.get("analysis_job_id"):
        cur.execute("SELECT id,run_id,status FROM core.analysis_job WHERE id=%s",
                    (intake["analysis_job_id"],))
        job = cur.fetchone()
        if job:
            return {"status": job["status"], "job_id": job["id"], "run_id": job["run_id"],
                    "missing_requirements": []}
    missing = []
    if not reliable_basis(cur, video_id):
        missing.append("physical_time")
    if not project or project["status"] != "active" or not project["ready"]:
        missing.append("calibration")
    return {"status": "waiting", "job_id": None, "run_id": None, "missing_requirements": missing}


def continue_analysis(cur, intake):
    """Project row lock serializes intake auto-start with the existing explicit API."""
    if intake.get("analysis_job_id") or not intake.get("video_asset_id"):
        return
    video_id = intake["video_asset_id"]
    if not reliable_basis(cur, video_id):
        return
    cur.execute("""
        SELECT p.id AS project_id,p.pending_run_id,p.current_run_id,p.status AS project_status,
               c.id,c.status,c.etag,c.image_control_points,c.geographic_control_points,
               c.aerial_grid_width,c.aerial_grid_height,c.grid_meters,
               c.homography_matrix AS homography_image_to_ground
        FROM core.video_asset v JOIN core.project p ON p.id=v.project_id
        JOIN core.calibration_version c ON c.id=p.calibration_id
        WHERE v.id=%s FOR UPDATE OF p
        """, (video_id,))
    project = cur.fetchone()
    if not project or project["project_status"] == "archived":
        return
    project_id = project["project_id"]
    if project["pending_run_id"] or project["current_run_id"]:
        cur.execute("SELECT id FROM core.analysis_job WHERE run_id=%s",
                    (project["pending_run_id"] or project["current_run_id"],))
        existing = cur.fetchone()
        if existing:
            cur.execute("UPDATE core.video_intake SET analysis_job_id=%s,updated_at=now() WHERE id=%s",
                        (existing["id"], intake["id"]))
        return
    if project["status"] != "active":
        return
    cur.execute("SELECT 1 FROM core.aerialdata_dataset WHERE calibration_id=%s AND status='ready' AND row_count>0",
                (project["id"],))
    if not cur.fetchone():
        return
    snapshot = {k: project[k] for k in ("image_control_points", "geographic_control_points",
                "homography_image_to_ground", "aerial_grid_width", "aerial_grid_height", "grid_meters")}
    queued = enqueue_project_reanalysis(cur, project_id=project_id, created_by=intake["created_by"],
                                         calibration_etag=project["etag"], calibration_snapshot=snapshot)
    cur.execute("UPDATE core.video_intake SET analysis_job_id=%s,updated_at=now() WHERE id=%s",
                (queued.job_id, intake["id"]))


def publish_basis(cur, intake, start, end, actor, *, anchors=None, evidence=None):
    """First confirmation only. Never overwrite a basis used by existing results."""
    video_id = intake["video_asset_id"]
    cur.execute("SELECT * FROM core.video_asset WHERE id=%s FOR UPDATE", (video_id,))
    video = cur.fetchone()
    cur.execute("SELECT id FROM core.video_time_basis WHERE video_asset_id=%s AND status='confirmed'", (video_id,))
    if cur.fetchone():
        raise problem("physical_time_already_confirmed", "此影片已有已確認的時間基準")
    count = int(intake["metadata"]["decoded_frame_count"])
    elapsed = (end-start).total_seconds()
    cur.execute("""
        INSERT INTO core.video_time_basis (
            video_asset_id,version,status,source_kind,mapping_kind,video_checksum_sha256,
            actual_start_at,actual_end_at,actual_elapsed_seconds,decoded_frame_count,
            seconds_per_frame,container_duration_seconds,video_declared_fps,time_scale_ratio,
            uncertainty_seconds,ocr_evidence,confirmed_by,confirmed_at)
        VALUES (%s,1,'confirmed',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
        RETURNING id
        """, (video_id, "burned_in_video_clock" if anchors else "user_supplied_capture_interval",
              "piecewise_clock_anchors" if anchors else "linear_interval", video["checksum_sha256"],
              start,end,elapsed,count,elapsed/(count-1),video["duration_seconds"],video["fps"],
              elapsed/float(video["duration_seconds"]), 1.0 if anchors else 0.0,
              Jsonb(evidence or {"reference_id": str(intake["reference_id"])}), actor))
    basis_id = cur.fetchone()["id"]
    for frame, timestamp in anchors or []:
        cur.execute("""INSERT INTO core.video_time_anchor(time_basis_id,frame_number,physical_timestamp,evidence)
                       VALUES (%s,%s,%s,%s)""",
                    (basis_id,frame,timestamp,Jsonb({"method":(evidence or {}).get("method","tesseract_full_frame_consensus")})))
    cur.execute("UPDATE core.video_intake SET status='time_confirmed',error=NULL,updated_at=now() WHERE id=%s",
                (intake["id"],))
    intake["status"] = "time_confirmed"
    continue_analysis(cur, intake)


def upload_view(cur, intake):
    cur.execute("""SELECT a.metadata->>'original_filename' AS filename,s.timezone,v.project_id
                   FROM storage.artifact a JOIN core.site s ON s.id=a.site_id
                   LEFT JOIN core.video_asset v ON v.id=%s WHERE a.id=%s""",
                (intake["video_asset_id"], intake["artifact_id"]))
    info = cur.fetchone()
    video_id = intake["video_asset_id"]
    return {
        "upload_id": intake["id"], "site_id": intake["site_id"], "artifact_id": intake["artifact_id"],
        "filename": info["filename"], "status": intake["status"], "project_id": info["project_id"],
        "video_id": video_id, "created_at": intake["created_at"], "updated_at": intake["updated_at"],
        "error": intake["error"],
        "physical_time": time_status(cur, video_id, info["timezone"], intake) if video_id else None,
        "analysis": analysis_status(cur, video_id, intake) if video_id else None,
    }


def video_view(cur, video):
    cur.execute("SELECT * FROM core.video_intake WHERE video_asset_id=%s", (video["id"],))
    intake = cur.fetchone()
    reference = None
    if intake and intake["metadata"].get("frames"):
        meta = intake["metadata"]
        prefix = f"/api/videos/{video['id']}/physical-time/frames"
        reference = {"reference_id": intake["reference_id"], "timezone": video["timezone"],
                     "decoded_frame_count": meta["decoded_frame_count"]}
        for key in ("start", "end"):
            reference[key] = {
                "frame_number": meta["frames"][key]["frame_number"],
                "image_url": f"{prefix}/{key}?reference_id={intake['reference_id']}",
            }
    return {"video_id": video["id"], "project_id": video["project_id"],
            "physical_time": time_status(cur, video["id"], video["timezone"], intake),
            "reference": reference, "analysis": analysis_status(cur, video["id"], intake)}


class ManualTimeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference_id: UUID
    actual_start_at: datetime
    actual_end_at: datetime

    @field_validator("actual_start_at", "actual_end_at", mode="before")
    @classmethod
    def datetime_string(cls, value):
        if not isinstance(value, str):
            raise ValueError("Use an RFC 3339 datetime string with timezone")
        return value


def validate_interval(start, end):
    for key, value in (("actual_start_at", start), ("actual_end_at", end)):
        if value.tzinfo is None or value.utcoffset() is None:
            raise problem("invalid_physical_time", "實際日期時間必須包含時區", 422, {key:"timezone_required"})
    if end <= start:
        raise problem("invalid_physical_time", "實際結束時間必須晚於開始時間", 422,
                      {"actual_end_at": "must_be_after_start"})


def register_video_intake_routes(app, pool, current_user, site_row):
    def authorized_video(cur, user_id, video_id):
        cur.execute("""
            SELECT v.id,v.project_id,s.timezone,m.role AS membership_role
            FROM core.video_asset v JOIN core.project p ON p.id=v.project_id
            JOIN core.site s ON s.id=p.site_id
            JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id AND m.user_id=%s
            WHERE v.id=%s AND p.status<>'archived'
            """, (user_id,video_id))
        row = cur.fetchone()
        if not row:
            raise problem("video_not_found", "找不到影片或沒有存取權限", 404)
        return row

    @app.get("/api/sites/{site_id}/video-uploads")
    def list_uploads(site_id: UUID, user: Annotated[dict, Depends(current_user)],
                     limit: int=50, offset: int=0):
        if not 1 <= limit <= 200 or offset < 0:
            raise problem("invalid_pagination", "分頁參數無效", 422)
        with pool.connection() as conn, conn.cursor() as cur:
            site_row(cur, user["id"], site_id)
            cur.execute("SELECT count(*) AS total FROM core.video_intake WHERE site_id=%s", (site_id,))
            total = cur.fetchone()["total"]
            cur.execute("SELECT * FROM core.video_intake WHERE site_id=%s ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s",
                        (site_id,limit,offset))
            rows = cur.fetchall()
            return {"items":[upload_view(cur,row) for row in rows], "limit":limit,"offset":offset,"total":total}

    @app.get("/api/video-uploads/{upload_id}")
    def get_upload(upload_id: UUID, user: Annotated[dict, Depends(current_user)]):
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT i.* FROM core.video_intake i JOIN core.site s ON s.id=i.site_id
                           JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id AND m.user_id=%s
                           WHERE i.id=%s""", (user["id"],upload_id))
            row = cur.fetchone()
            if not row:
                raise problem("upload_not_found", "找不到上傳紀錄或沒有存取權限",404)
            return upload_view(cur,row)

    @app.get("/api/videos/{video_id}/physical-time")
    def get_time(video_id: UUID, user: Annotated[dict, Depends(current_user)]):
        with pool.connection() as conn, conn.cursor() as cur:
            return video_view(cur,authorized_video(cur,user["id"],video_id))

    @app.get("/api/videos/{video_id}/physical-time/frames/{position}")
    def get_frame(video_id: UUID, position: Literal["start","end"], reference_id: UUID,
                  user: Annotated[dict, Depends(current_user)]):
        with pool.connection() as conn, conn.cursor() as cur:
            authorized_video(cur,user["id"],video_id)
            cur.execute("SELECT * FROM core.video_intake WHERE video_asset_id=%s",(video_id,))
            intake = cur.fetchone()
            if not intake:
                raise problem("video_validation_required", "影片尚未完成驗證")
            if intake["reference_id"] != reference_id:
                raise problem("reference_changed","參考影格已更新，請重新核對")
            frames = intake["metadata"].get("frames")
            if not frames:
                raise problem("physical_time_not_ready","參考影格尚未就緒")
            cur.execute("SELECT config_value #>> '{}' AS value FROM public._systeminfo WHERE config_key='root_path'")
            root = Path(cur.fetchone()["value"]).resolve()
            path = (root/frames[position]["relative_path"]).resolve()
            if root not in path.parents or not path.is_file():
                raise problem("frame_unavailable","參考影格目前無法讀取",503)
            return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control":"private, no-store"})

    @app.put("/api/videos/{video_id}/physical-time")
    def put_time(video_id: UUID, payload: ManualTimeRequest,
                 user: Annotated[dict, Depends(current_user)]):
        validate_interval(payload.actual_start_at,payload.actual_end_at)
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            video = authorized_video(cur,user["id"],video_id)
            if video["membership_role"] not in {"owner","admin","analyst"}:
                raise problem("physical_time_forbidden","沒有輸入物理時間的權限",403)
            cur.execute("SELECT * FROM core.video_intake WHERE video_asset_id=%s FOR UPDATE",(video_id,))
            intake = cur.fetchone()
            if not intake:
                raise problem("video_validation_required","請重新上傳影片完成驗證")
            if intake.get("time_acquisition_mode") == "ocr_only":
                raise HTTPException(403, "此影片設定為僅 OCR，不允許人工輸入時間")
            if intake["reference_id"] != payload.reference_id:
                raise problem("reference_changed","參考影格已更新，請重新核對")
            basis = reliable_basis(cur,video_id)
            if basis:
                if basis["actual_start_at"] != payload.actual_start_at or basis["actual_end_at"] != payload.actual_end_at:
                    raise problem("physical_time_already_confirmed","物理時間已確認，不能覆寫")
                continue_analysis(cur,intake)
            else:
                if intake["status"] != "input_required":
                    raise problem("physical_time_not_ready","請等待影片驗證與 OCR 完成")
                publish_basis(cur,intake,payload.actual_start_at,payload.actual_end_at,user["id"])
            return video_view(cur,video)
