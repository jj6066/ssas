from __future__ import annotations

import hmac
import hashlib
import asyncio
import json
import math
import mimetypes
import os
import re
import secrets
from dataclasses import dataclass
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode
from urllib.parse import urlparse
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, EmailStr, Field, StrictInt
from psycopg import OperationalError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from psycopg.types.json import Jsonb

from .analysis_jobs import (
    AnalysisNotReadyError,
    PhysicalTimeRequiredError,
    enqueue_project_reanalysis,
)
from .account_admin import DISABLED_DETAIL, reject_blocked_account, register_account_admin_routes
from .archived_projects import register_archived_project_routes
from .database_maintenance import PATH as MAINTENANCE_PATH, register_maintenance_routes
from .config import Settings
from .emailer import MailUnavailable, send_verification_code
from .origin import mutation_origin_is_allowed
from .security import (
    create_session_token,
    decode_session_token,
    digest_secret,
    generate_otp,
    generate_pkce,
    hash_password,
    verify_password,
)


settings = Settings.from_env()


def check_database_connection(conn):
    try:
        ConnectionPool.check_connection(conn)
    except OperationalError:
        # A database restart can invalidate every idle connection. Clear the
        # remaining stale connections before checkout backoff exhausts its timeout.
        # No application transaction has started and no request is replayed.
        pool.check()
        raise


pool = ConnectionPool(
    settings.database_dsn, min_size=1, max_size=10, open=False,
    kwargs={"row_factory": dict_row}, check=check_database_connection,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.open(wait=True)
    try:
        yield
    finally:
        pool.close()


app = FastAPI(title="AI-SSAS Application API", version="0.1.0", lifespan=lifespan)
HLS_ROOT = Path("/var/lib/nginx/hls")


@app.middleware("http")
async def same_origin_for_mutations(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin:
            forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            if not mutation_origin_is_allowed(
                origin,
                request_host=request.headers.get("host", ""),
                forwarded_proto=forwarded_proto,
                public_origin=settings.public_origin,
            ):
                if request.url.path.startswith("/api/admin/archived-projects/"):
                    return JSONResponse(status_code=403, content={"detail": "不允許跨來源刪除專案"})
                if request.url.path == MAINTENANCE_PATH:
                    return JSONResponse(status_code=403, content={"detail": "不允許跨來源維護資料庫"})
                if request.url.path == "/api/system/resources" or re.fullmatch(r"/api/sites/[^/]+/video-time-settings",request.url.path):
                    return JSONResponse(status_code=403,content={"detail":"不允許跨來源修改系統設定"})
                return Response("Cross-origin request rejected", status_code=403)
    if request.url.path == "/api/system/resources" or re.fullmatch(r"/api/sites/[^/]+/video-time-settings",request.url.path):
        try:
            return await call_next(request)
        except Exception:
            return JSONResponse(status_code=500,content={"detail":"系統工作與資源服務暫時無法使用"})
    return await call_next(request)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)


class VerifyRequest(BaseModel):
    email: EmailStr
    otpCode: str = Field(pattern=r"^\d{6}$")


class ResendRequest(BaseModel):
    email: EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class SiteCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    road: str | None = Field(default=None, max_length=200)
    road_type: str | None = Field(default=None, max_length=80)
    road_description: str | None = Field(default=None, max_length=2000)
    data_purpose: str | None = Field(default=None, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str = Field(default="Asia/Taipei", min_length=1, max_length=80)
    status: Literal["draft", "active"] = "draft"
    notes: str | None = Field(default=None, max_length=4000)
    camera_name: str | None = Field(default=None, max_length=160)
    camera_resolution_width: int | None = Field(default=None, gt=0, le=32768)
    camera_resolution_height: int | None = Field(default=None, gt=0, le=32768)
    camera_installation_position: str | None = Field(default=None, max_length=500)
    camera_view_direction: str | None = Field(default=None, max_length=200)
    camera_lens: str | None = Field(default=None, max_length=200)
    camera_mount_notes: str | None = Field(default=None, max_length=2000)


class SiteUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    road: str | None = Field(default=None, max_length=200)
    road_type: str | None = Field(default=None, max_length=80)
    road_description: str | None = Field(default=None, max_length=2000)
    data_purpose: str | None = Field(default=None, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = Field(default=None, min_length=1, max_length=80)
    status: Literal["draft", "active", "archived"] | None = None
    notes: str | None = Field(default=None, max_length=4000)
    camera_name: str | None = Field(default=None, max_length=160)
    camera_resolution_width: int | None = Field(default=None, gt=0, le=32768)
    camera_resolution_height: int | None = Field(default=None, gt=0, le=32768)
    camera_installation_position: str | None = Field(default=None, max_length=500)
    camera_view_direction: str | None = Field(default=None, max_length=200)
    camera_lens: str | None = Field(default=None, max_length=200)
    camera_mount_notes: str | None = Field(default=None, max_length=2000)


class ImageControlPointRequest(BaseModel):
    x: int = Field(ge=0, le=100_000)
    y: int = Field(ge=0, le=100_000)


class GeographicControlPointRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class CalibrationCreateRequest(BaseModel):
    reference_video_artifact_id: UUID
    lt: ImageControlPointRequest
    rt: ImageControlPointRequest
    lb: ImageControlPointRequest
    rb: ImageControlPointRequest
    lte: GeographicControlPointRequest
    rte: GeographicControlPointRequest
    lbe: GeographicControlPointRequest
    rbe: GeographicControlPointRequest


def normalized_email(email: str) -> str:
    return email.strip().lower()


def client_ip(request: Request) -> str | None:
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else None


def safe_return_to(value: str | None) -> str:
    if value and value.startswith("/") and not value.startswith("//"):
        if value.split("?", 1)[0] == "/account":
            return "/dashboard"
        return value
    return "/dashboard"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        "ssas_session",
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def create_default_workspace(cur, user_id: UUID, email: str) -> None:
    workspace_id = uuid4()
    cur.execute(
        "INSERT INTO iam.user_profile (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING",
        (user_id,),
    )
    cur.execute(
        """
        INSERT INTO iam.workspace (id, owner_user_id, name)
        VALUES (%s, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (workspace_id, user_id, f"{email} 的個人中心"),
    )
    cur.execute(
        """
        INSERT INTO iam.workspace_member (workspace_id, user_id, role)
        VALUES (%s, %s, 'owner')
        ON CONFLICT DO NOTHING
        """,
        (workspace_id, user_id),
    )


def issue_email_code(cur, user_id: UUID, email: str) -> str:
    cur.execute(
        """
        SELECT created_at FROM iam.email_verification_code
        WHERE user_id = %s ORDER BY created_at DESC LIMIT 1
        """,
        (user_id,),
    )
    latest = cur.fetchone()
    if latest and latest["created_at"] > datetime.now(timezone.utc) - timedelta(seconds=60):
        raise HTTPException(status_code=429, detail="請等待 60 秒後再重新寄送驗證碼")

    code = generate_otp()
    digest = digest_secret(settings.otp_secret, email, code)
    cur.execute(
        "UPDATE iam.email_verification_code SET consumed_at = now() WHERE user_id = %s AND consumed_at IS NULL",
        (user_id,),
    )
    cur.execute(
        """
        INSERT INTO iam.email_verification_code (user_id, sent_to, code_digest, expires_at)
        VALUES (%s, %s, %s, now() + (%s * interval '1 minute'))
        """,
        (user_id, email, digest, settings.otp_minutes),
    )
    return code


def issue_session(cur, user_id: UUID, request: Request) -> str:
    token, jti, expires_at = create_session_token(settings.jwt_secret, user_id, settings.session_hours)
    cur.execute(
        """
        INSERT INTO iam.auth_session (jti, user_id, expires_at, ip_address, user_agent)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (jti, user_id, expires_at, client_ip(request), request.headers.get("user-agent")),
    )
    return token


def public_user(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "email": row["email"],
        "full_name": row.get("display_name"),
        "role": "user",
        "is_system_admin": bool(row.get("is_system_admin", False)),
        "status": row["status"],
    }


def current_user(ssas_session: Annotated[str | None, Cookie()] = None) -> dict:
    if not ssas_session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        claims = decode_session_token(settings.jwt_secret, ssas_session)
        jti = UUID(claims["jti"])
        user_id = UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid session") from None

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.email, u.display_name, u.status, u.is_system_admin, s.revoked_at
            FROM iam.auth_session s
            JOIN iam.app_user u ON u.id = s.user_id
            WHERE s.jti = %s AND s.user_id = %s
              AND s.expires_at > now()
            """,
            (jti, user_id),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Session expired")
    reject_blocked_account(row)
    if row['revoked_at'] is not None or row['status'] != 'active':
        raise HTTPException(status_code=401, detail="Session expired")
    return row


@app.get("/api/health")
def health() -> dict:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database() AS database, now() AS time")
        result = cur.fetchone()
    return {"status": "ok", "database": result["database"], "time": result["time"]}


@app.get("/api/config/maps")
def maps_config(user: Annotated[dict, Depends(current_user)]) -> dict:
    if not settings.google_maps_api_key:
        raise HTTPException(status_code=503, detail="Google Maps API key 尚未設定")
    return {"api_key": settings.google_maps_api_key}


@app.get("/api/auth/providers")
def providers() -> dict:
    return {
        "email": True,
        "google": bool(settings.google_client_id and settings.google_client_secret),
        "github": bool(settings.github_client_id and settings.github_client_secret),
    }


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, response: Response) -> dict:
    email = normalized_email(str(payload.email))
    password_hash = hash_password(payload.password)

    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT id, email, display_name, status FROM iam.app_user WHERE lower(email) = %s FOR UPDATE",
            (email,),
        )
        existing = cur.fetchone()
        reject_blocked_account(existing)
        if existing and existing["status"] == "active":
            raise HTTPException(status_code=409, detail="此電子郵件已註冊")
        if existing:
            user_id = existing["id"]
            cur.execute(
                """
                UPDATE iam.app_user
                SET password_hash = %s, status = 'active', updated_at = now(), last_login_at = now()
                WHERE id = %s
                RETURNING id, email, display_name, status
                """,
                (password_hash, user_id),
            )
            user = cur.fetchone()
        else:
            user_id = uuid4()
            cur.execute(
                """
                INSERT INTO iam.app_user (id, email, password_hash, status, last_login_at)
                VALUES (%s, %s, %s, 'active', now())
                RETURNING id, email, display_name, status
                """,
                (user_id, email, password_hash),
            )
            user = cur.fetchone()
            create_default_workspace(cur, user_id, email)
        token = issue_session(cur, user_id, request)

    set_session_cookie(response, token)
    return public_user(user)


@app.post("/api/auth/resend-otp", status_code=status.HTTP_202_ACCEPTED)
async def resend_otp(payload: ResendRequest) -> dict:
    email = normalized_email(str(payload.email))
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT id, status FROM iam.app_user WHERE lower(email) = %s FOR UPDATE", (email,))
        user = cur.fetchone()
        reject_blocked_account(user)
        if not user or user["status"] == "active":
            return {"message": "若帳號尚待驗證，驗證碼將會寄出"}
        if settings.mail_mode not in {"smtp", "console"}:
            raise HTTPException(status_code=503, detail="電子郵件驗證服務尚未設定")
        code = issue_email_code(cur, user["id"], email)
    try:
        await send_verification_code(settings, email, code)
    except MailUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"message": "驗證碼已重新寄出"}


@app.post("/api/auth/verify-otp")
def verify_otp(payload: VerifyRequest, request: Request, response: Response) -> dict:
    email = normalized_email(str(payload.email))
    expected = digest_secret(settings.otp_secret, email, payload.otpCode)
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT id, email, display_name, status FROM iam.app_user WHERE lower(email) = %s FOR UPDATE",
            (email,),
        )
        user_row = cur.fetchone()
        reject_blocked_account(user_row)
        if not user_row:
            raise HTTPException(status_code=400, detail="驗證碼無效或已過期")
        cur.execute(
            """
            SELECT id AS code_id, code_digest, attempts, expires_at
            FROM iam.email_verification_code
            WHERE user_id = %s AND consumed_at IS NULL
            ORDER BY created_at DESC LIMIT 1 FOR UPDATE
            """,
            (user_row["id"],),
        )
        row = cur.fetchone()
        if not row or row["expires_at"] <= datetime.now(timezone.utc) or row["attempts"] >= 5:
            raise HTTPException(status_code=400, detail="驗證碼無效或已過期")
        if not settings.allow_any_otp and not hmac.compare_digest(bytes(row["code_digest"]), expected):
            cur.execute("UPDATE iam.email_verification_code SET attempts = attempts + 1 WHERE id = %s", (row["code_id"],))
            raise HTTPException(status_code=400, detail="驗證碼不正確")
        cur.execute("UPDATE iam.email_verification_code SET consumed_at = now() WHERE id = %s", (row["code_id"],))
        cur.execute(
            "UPDATE iam.app_user SET status = 'active', updated_at = now(), last_login_at = now() WHERE id = %s RETURNING id, email, display_name, status",
            (user_row["id"],),
        )
        user = cur.fetchone()
        token = issue_session(cur, user["id"], request)
    set_session_cookie(response, token)
    return public_user(user)


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict:
    email = normalized_email(str(payload.email))
    ip = client_ip(request)
    failure_detail = None
    token = None
    user = None
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) AS failures FROM iam.login_attempt
            WHERE successful = false AND created_at > now() - interval '15 minutes'
              AND (lower(email) = %s OR ip_address = %s)
            """,
            (email, ip),
        )
        if cur.fetchone()["failures"] >= 5:
            raise HTTPException(status_code=429, detail="登入失敗次數過多，請稍後再試")

        cur.execute(
            "SELECT id, email, password_hash, display_name, status, is_system_admin FROM iam.app_user WHERE lower(email) = %s FOR UPDATE",
            (email,),
        )
        user = cur.fetchone()
        valid = verify_password(user["password_hash"] if user else None, payload.password)
        cur.execute(
            "INSERT INTO iam.login_attempt (email, ip_address, successful) VALUES (%s, %s, %s)",
            (email, ip, bool(valid and user and user["status"] == "active")),
        )
        if not valid or not user:
            failure_detail = (401, "電子郵件或密碼不正確")
        elif user["status"] == "disabled":
            failure_detail = (403, DISABLED_DETAIL)
        elif user["status"] == "pending":
            failure_detail = (403, "請先完成電子郵件驗證")
        elif user["status"] != "active":
            failure_detail = (403, "帳號目前無法登入")
        else:
            cur.execute("UPDATE iam.app_user SET last_login_at = now() WHERE id = %s", (user["id"],))
            token = issue_session(cur, user["id"], request)
    if failure_detail:
        raise HTTPException(status_code=failure_detail[0], detail=failure_detail[1])
    assert user is not None and token is not None
    set_session_cookie(response, token)
    return public_user(user)


@app.get("/api/auth/me")
def me(user: Annotated[dict, Depends(current_user)]) -> dict:
    return public_user(user)


SITE_SUMMARY_SQL = """
    SELECT
        s.id, s.workspace_id, s.casename, s.name, s.address, s.city, s.district,
        s.road, s.road_type, s.road_description, s.data_purpose, s.timezone,
        s.status, s.notes, s.created_at, s.updated_at,
        ST_Y(s.location) AS latitude, ST_X(s.location) AS longitude,
        wm.role AS membership_role,
        c.id AS camera_id, c.name AS camera_name,
        c.resolution_width AS camera_resolution_width,
        c.resolution_height AS camera_resolution_height,
        c.installation_position AS camera_installation_position,
        c.view_direction AS camera_view_direction,
        c.lens AS camera_lens, c.mount_notes AS camera_mount_notes,
        cv.id AS calibration_id, cv.version AS calibration_version,
        COALESCE(cv.status, 'not_configured') AS calibration_status,
        cv.aerialmap_artifact_id AS calibration_aerialmap_artifact_id,
        cv.lt_image_x, cv.lt_image_y, cv.rt_image_x, cv.rt_image_y,
        cv.lb_image_x, cv.lb_image_y, cv.rb_image_x, cv.rb_image_y,
        cv.lte_latitude, cv.lte_longitude, cv.rte_latitude, cv.rte_longitude,
        cv.lbe_latitude, cv.lbe_longitude, cv.rbe_latitude, cv.rbe_longitude,
        COALESCE(stats.project_count, 0) AS project_count,
        COALESCE(stats.video_count, 0) AS video_count,
        COALESCE(stats.analysis_hours, 0) AS analysis_hours,
        COALESCE(tracks.trajectory_count, 0) AS trajectory_count,
        stats.last_analysis_date,
        reference_video.id AS reference_video_artifact_id,
        reference_video.original_filename AS reference_video_filename,
        reference_video.size_bytes AS reference_video_size_bytes,
        reference_video.thumbnail_artifact_id AS reference_video_thumbnail_artifact_id
    FROM core.site s
    JOIN iam.workspace_member wm ON wm.workspace_id = s.workspace_id
    LEFT JOIN core.camera c ON c.site_id = s.id
    LEFT JOIN LATERAL (
        SELECT calibration.id, calibration.version, calibration.status,
               calibration.lt_image_x, calibration.lt_image_y,
               calibration.rt_image_x, calibration.rt_image_y,
               calibration.lb_image_x, calibration.lb_image_y,
               calibration.rb_image_x, calibration.rb_image_y,
               calibration.lte_latitude, calibration.lte_longitude,
               calibration.rte_latitude, calibration.rte_longitude,
               calibration.lbe_latitude, calibration.lbe_longitude,
               calibration.rbe_latitude, calibration.rbe_longitude,
               (
                   SELECT artifact.id
                   FROM storage.artifact artifact
                   WHERE artifact.calibration_id = calibration.id
                     AND artifact.artifact_type = 'calibration_aerialmap'
                     AND artifact.available
                   ORDER BY artifact.created_at DESC
                   LIMIT 1
               ) AS aerialmap_artifact_id
        FROM core.calibration_version calibration
        WHERE calibration.camera_id = c.id
        ORDER BY (calibration.id = c.active_calibration_id) DESC, calibration.version DESC
        LIMIT 1
    ) cv ON true
    LEFT JOIN LATERAL (
        SELECT
            count(*) FILTER (WHERE project.status <> 'archived')::integer AS project_count,
            count(video.id) FILTER (WHERE project.status <> 'archived')::integer AS video_count,
            COALESCE(sum(video.duration_seconds) FILTER (WHERE project.status <> 'archived'), 0) / 3600.0 AS analysis_hours,
            (
                SELECT max(COALESCE(run.approved_at, run.finished_at, run.started_at, run.queued_at))
                FROM core.processing_run run
                JOIN core.project run_project ON run_project.id = run.project_id
                WHERE run_project.site_id = s.id AND run.status NOT IN ('failed', 'cancelled', 'superseded')
            ) AS last_analysis_date
        FROM core.project project
        LEFT JOIN core.video_asset video ON video.project_id = project.id
        WHERE project.site_id = s.id
    ) stats ON true
    LEFT JOIN LATERAL (
        SELECT count(*)::bigint AS trajectory_count
        FROM tracking.normalized_track track
        JOIN core.processing_run run
          ON run.id = track.run_id AND run.status IN ('approved', 'qa_required')
        JOIN core.project project ON project.id = run.project_id
        WHERE project.site_id = s.id
    ) tracks ON true
    LEFT JOIN LATERAL (
        SELECT artifact.id, artifact.size_bytes,
               (SELECT thumbnail.id FROM storage.artifact thumbnail
                WHERE thumbnail.site_id = s.id AND thumbnail.artifact_type = 'video_thumbnail'
                  AND thumbnail.metadata->>'source_artifact_id' = artifact.id::text AND thumbnail.available
                ORDER BY thumbnail.created_at DESC LIMIT 1) AS thumbnail_artifact_id,
               COALESCE(artifact.metadata->>'original_filename', '參考影片') AS original_filename
        FROM storage.artifact artifact
        WHERE artifact.site_id = s.id
          AND artifact.artifact_type = 'calibration_reference_video'
          AND artifact.available
        ORDER BY artifact.created_at DESC
        LIMIT 1
    ) reference_video ON true
    WHERE wm.user_id = %s
"""


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _site_casename(name: str) -> str:
    ascii_name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    prefix = ascii_name[:40] or "site"
    return f"{prefix}-{uuid4().hex[:8]}"


def _validate_coordinate_pair(latitude: float | None, longitude: float | None) -> None:
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="緯度與經度必須同時填寫或同時留空")


def _site_row(cur, user_id: UUID, site_id: UUID, *, lock: bool = False) -> dict:
    query = SITE_SUMMARY_SQL + " AND s.id = %s"
    if lock:
        query += " FOR UPDATE OF s"
    cur.execute(query, (user_id, site_id))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="找不到調查地點，或您沒有存取權限")
    return row


def _audit_site(cur, request: Request, user_id: UUID, workspace_id: UUID, action: str, site_id: UUID, summary: dict) -> None:
    cur.execute(
        """
        INSERT INTO audit.audit_event
            (workspace_id, actor_user_id, action, object_type, object_id, after_summary, ip_address)
        VALUES (%s, %s, %s, 'site', %s, %s, %s)
        """,
        (workspace_id, user_id, action, str(site_id), Jsonb(summary), client_ip(request)),
    )


@dataclass(frozen=True)
class _TrashedSiteDirectory:
    original: Path
    trash: Path


def _site_directory(root: Path, casename: str) -> Path:
    """Return one exact, non-traversing Site directory below *root*."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", casename):
        raise RuntimeError("Site casename is invalid for filesystem deletion")
    candidate = (root / casename).resolve()
    if candidate.parent != root.resolve():
        raise RuntimeError("Site directory escapes its configured root")
    return candidate


def _move_site_directories_to_trash(case_root: Path, hls_root: Path, casename: str, site_id: UUID) -> list[_TrashedSiteDirectory]:
    """Atomically hide only this Site's directories in per-root server Trash.

    The Trash remains on each source filesystem, so os.replace is atomic and
    can be reversed if the database transaction fails.
    """
    moved: list[_TrashedSiteDirectory] = []
    for root in (case_root, hls_root):
        original = _site_directory(root, casename)
        if not original.exists():
            continue
        trash_root = root / ".Trash-ssas"
        trash_root.mkdir(mode=0o700, exist_ok=True)
        trash = trash_root / f"{casename}-{site_id}"
        if trash.exists():
            raise RuntimeError("Site Trash already contains this deletion")
        os.replace(original, trash)
        moved.append(_TrashedSiteDirectory(original=original, trash=trash))
    return moved


def _restore_site_directories_from_trash(moved: list[_TrashedSiteDirectory]) -> None:
    for entry in reversed(moved):
        if entry.trash.exists() and not entry.original.exists():
            os.replace(entry.trash, entry.original)


def _authorized_run(cur, user_id: UUID, run_id: UUID) -> dict:
    cur.execute(
        """
        SELECT run.id, run.project_id, run.status, run.queued_at, run.started_at,
               run.finished_at, project.site_id, project.name AS project_name,
               site.workspace_id, member.role AS membership_role
        FROM core.processing_run run
        JOIN core.project project ON project.id = run.project_id
        JOIN core.site site ON site.id = project.site_id
        JOIN iam.workspace_member member ON member.workspace_id = site.workspace_id
        WHERE run.id = %s AND member.user_id = %s
        """,
        (run_id, user_id),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="找不到分析執行紀錄，或您沒有存取權限")
    return row


@app.get("/api/sites")
def list_sites(
    user: Annotated[dict, Depends(current_user)],
    sort: str = "updated_at",
    order: Literal["asc", "desc"] = "desc",
    limit: int = 200,
) -> list[dict]:
    order_columns = {
        "updated_at": "s.updated_at",
        "updated_date": "s.updated_at",
        "created_at": "s.created_at",
        "created_date": "s.created_at",
        "name": "s.name",
    }
    order_column = order_columns.get(sort, "s.updated_at")
    safe_limit = max(1, min(limit, 500))
    query = SITE_SUMMARY_SQL + f" ORDER BY {order_column} {order.upper()}, s.id LIMIT %s"
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(query, (user["id"], safe_limit))
        return cur.fetchall()


@app.get("/api/sites/{site_id}")
def get_site(site_id: UUID, user: Annotated[dict, Depends(current_user)]) -> dict:
    with pool.connection() as conn, conn.cursor() as cur:
        return _site_row(cur, user["id"], site_id)


class TrackingModeOption(BaseModel):
    id: int
    name: str


class SiteTrackingMode(BaseModel):
    tracking_mode_id: int | None
    modes: list[TrackingModeOption]


class SiteTrackingModeSelection(BaseModel, extra="forbid"):
    tracking_mode_id: StrictInt


@app.get("/api/sites/{site_id}/tracking-mode")
def get_site_tracking_mode(
    site_id: UUID, response: Response, user: Annotated[dict, Depends(current_user)],
) -> SiteTrackingMode:
    """Return the shared Site selection and the available tracking modes."""
    response.headers["Cache-Control"] = "no-store"
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.tracking_mode_id,
                   (SELECT COALESCE(jsonb_agg(jsonb_build_object('id', m.id, 'name', m.name)
                                              ORDER BY m.id), '[]'::jsonb)
                    FROM core.tracking_mode m) AS modes
            FROM core.site s
            JOIN iam.workspace_member wm ON wm.workspace_id = s.workspace_id
            WHERE s.id = %s AND wm.user_id = %s
            """,
            (site_id, user["id"]),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="找不到調查地點，或您沒有存取權限")
    return SiteTrackingMode(**row)


@app.put("/api/sites/{site_id}/tracking-mode")
def put_site_tracking_mode(
    site_id: UUID,
    payload: SiteTrackingModeSelection,
    request: Request,
    response: Response,
    user: Annotated[dict, Depends(current_user)],
) -> SiteTrackingModeSelection:
    """Save the Site's shared tracking mode and return the persisted selection."""
    response.headers["Cache-Control"] = "no-store"
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.workspace_id, s.tracking_mode_id, wm.role AS membership_role
            FROM core.site s
            JOIN iam.workspace_member wm ON wm.workspace_id = s.workspace_id
            WHERE s.id = %s AND wm.user_id = %s
            FOR UPDATE OF s
            """,
            (site_id, user["id"]),
        )
        site = cur.fetchone()
        if not site:
            raise HTTPException(status_code=404, detail="找不到調查地點，或您沒有存取權限")
        if site["membership_role"] not in {"owner", "admin", "analyst"}:
            raise HTTPException(status_code=403, detail="您沒有修改此調查地點的權限")
        if site["tracking_mode_id"] == payload.tracking_mode_id:
            return SiteTrackingModeSelection(tracking_mode_id=site["tracking_mode_id"])

        cur.execute(
            """
            UPDATE core.site AS s
            SET tracking_mode_id = m.id, updated_at = now()
            FROM (SELECT id FROM core.tracking_mode WHERE id = %s FOR KEY SHARE) AS m
            WHERE s.id = %s
            RETURNING s.tracking_mode_id
            """,
            (payload.tracking_mode_id, site_id),
        )
        saved = cur.fetchone()
        if not saved:
            raise HTTPException(status_code=422, detail="跟蹤模式不存在，請重新取得選項")
        _audit_site(
            cur, request, user["id"], site["workspace_id"], "site.tracking_mode.updated", site_id,
            {"previous_tracking_mode_id": site["tracking_mode_id"], "tracking_mode_id": saved["tracking_mode_id"]},
        )
        return SiteTrackingModeSelection(**saved)


@app.post("/api/sites/{site_id}/calibrations", status_code=status.HTTP_202_ACCEPTED)
def create_calibration(
    site_id: UUID,
    payload: CalibrationCreateRequest,
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> dict:
    raise HTTPException(
        status_code=410,
        detail=(
            "Site 共用 Calibration API 已停用；請先建立 Project，"
            "再以 PUT /api/projects/{project_id}/calibration 更新該 Project 唯一的 v1"
        ),
    )


@app.get("/api/calibration-jobs/{job_id}")
def get_calibration_job(job_id: UUID, user: Annotated[dict, Depends(current_user)]) -> dict:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT job.id, job.site_id, job.project_id,job.calibration_id,
                   job.output_artifact_id,job.analysis_job_id,job.run_id,
                   job.status, job.error_summary, job.queued_at, job.started_at,
                   job.finished_at,job.heartbeat_at,job.lease_expires_at,
                   calibration.version,calibration.etag AS calibration_etag
            FROM core.calibration_job job
            JOIN core.calibration_version calibration ON calibration.id = job.calibration_id
            JOIN core.site site ON site.id = job.site_id
            JOIN iam.workspace_member member ON member.workspace_id = site.workspace_id
            WHERE job.id = %s AND member.user_id = %s
            """,
            (job_id, user["id"]),
        )
        job = cur.fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="找不到 Calibration 工作，或您沒有存取權限")
        return job


@app.get("/api/analysis-jobs/{job_id}")
def get_analysis_job(job_id: UUID, user: Annotated[dict, Depends(current_user)]) -> dict:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT job.id,job.run_id,job.source_video_artifact_id,job.status,
                   job.attempt,job.max_attempts,job.queued_at,job.started_at,
                   job.finished_at,job.heartbeat_at,job.error_summary,
                   job.result_summary,run.status AS run_status,
                   project.id AS project_id,project.name AS project_name
            FROM core.analysis_job AS job
            JOIN core.processing_run AS run ON run.id=job.run_id
            JOIN core.project AS project ON project.id=run.project_id
            JOIN core.site AS site ON site.id=project.site_id
            JOIN iam.workspace_member AS member
              ON member.workspace_id=site.workspace_id
            WHERE job.id=%s AND member.user_id=%s
            """,
            (job_id, user["id"]),
        )
        job = cur.fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="找不到完整分析工作，或您沒有存取權限")
        return job


@app.post("/api/projects/{project_id}/analysis", status_code=status.HTTP_202_ACCEPTED)
def start_project_analysis(project_id: UUID, user: Annotated[dict, Depends(current_user)]) -> dict:
    """Queue one complete local analysis only when the frontend requests it."""
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT member.role AS membership_role,
                   calibration.etag,calibration.image_control_points,
                   calibration.geographic_control_points,
                   calibration.homography_matrix AS homography_image_to_ground,
                   calibration.aerial_grid_width,calibration.aerial_grid_height,
                   calibration.grid_meters
            FROM core.project AS project
            JOIN core.site AS site ON site.id=project.site_id
            JOIN iam.workspace_member AS member
              ON member.workspace_id=site.workspace_id AND member.user_id=%s
            JOIN core.calibration_version AS calibration ON calibration.id=project.calibration_id
            WHERE project.id=%s
            """,
            (user["id"], project_id),
        )
        calibration = cur.fetchone()
        if not calibration:
            raise HTTPException(status_code=404, detail="找不到 Project，或您沒有存取權限")
        if calibration["membership_role"] not in {"owner", "admin", "analyst"}:
            raise HTTPException(status_code=403, detail="您沒有啟動此 Project 分析的權限")
        snapshot = {
            key: calibration[key]
            for key in (
                "image_control_points", "geographic_control_points",
                "homography_image_to_ground", "aerial_grid_width",
                "aerial_grid_height", "grid_meters",
            )
        }
        try:
            queued = enqueue_project_reanalysis(
                cur, project_id=project_id, created_by=user["id"],
                calibration_etag=calibration["etag"], calibration_snapshot=snapshot,
            )
        except PhysicalTimeRequiredError as exc:
            raise problem("physical_time_required", str(exc), fields={"physical_time_status": exc.state}) from exc
        except AnalysisNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"project_id": queued.project_id, "run_id": queued.run_id,
                "analysis_job_id": queued.job_id, "status": "queued"}


@app.put("/api/sites/{site_id}/project-video", status_code=status.HTTP_202_ACCEPTED)
@app.put("/api/sites/{site_id}/calibration/reference-video", status_code=status.HTTP_201_CREATED)
async def upload_calibration_reference_video(
    site_id: UUID,
    filename: str,
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> dict:
    is_project_video = request.url.path.endswith("/project-video")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name).strip("._") or "reference-video.mp4"
    extension = Path(safe_name).suffix.lower()
    if extension not in {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".3gp"}:
        if is_project_video:
            raise problem("unsupported_video_format", "只允許上傳影片檔案", 415)
        raise HTTPException(status_code=415, detail="只允許上傳影片檔案")
    content_type = request.headers.get("content-type", "application/octet-stream").split(";", 1)[0]
    if content_type != "application/octet-stream" and not content_type.startswith("video/"):
        if is_project_video:
            raise problem("unsupported_video_format", "檔案類型不是影片", 415)
        raise HTTPException(status_code=415, detail="檔案類型不是影片")

    with pool.connection() as conn, conn.cursor() as cur:
        site = _site_row(cur, user["id"], site_id)
        if site["membership_role"] not in {"owner", "admin", "analyst"}:
            raise HTTPException(status_code=403, detail="您沒有上傳此調查地點影片的權限")
        cur.execute("SELECT config_key, config_value #>> '{}' AS value FROM public._systeminfo WHERE config_key IN ('root_path', 'trans_directory')")
        system_config = {row["config_key"]: row["value"] for row in cur.fetchall()}

    if not system_config.get("root_path") or not system_config.get("trans_directory"):
        raise HTTPException(status_code=500, detail="影片儲存路徑尚未設定")
    root_path = Path(system_config["root_path"]).resolve()
    relative_directory = (Path(system_config["trans_directory"]) / site["casename"] /
                          (Path("projects/uploads") if is_project_video else Path("calibration/reference-video")))
    destination_directory = (root_path / relative_directory).resolve()
    if root_path not in destination_directory.parents:
        raise HTTPException(status_code=500, detail="影片儲存路徑設定無效")
    destination_directory.mkdir(parents=True, exist_ok=True)
    artifact_id = uuid4()
    destination = destination_directory / f"{artifact_id}-{safe_name}"
    temporary = destination.with_suffix(destination.suffix + ".part")
    thumbnail_id = uuid4()
    thumbnail = destination_directory / f"{thumbnail_id}-frame-000000.jpg"
    digest = hashlib.sha256()
    size_bytes = 0
    committed = False
    try:
        with temporary.open("wb") as output:
            async for chunk in request.stream():
                if chunk:
                    size_bytes += len(chunk)
                    digest.update(chunk)
                    output.write(chunk)
        if size_bytes == 0:
            if is_project_video:
                raise problem("empty_video", "影片檔案是空的", 400)
            raise HTTPException(status_code=400, detail="影片檔案是空的")
        if is_project_video:
            raw_size = request.headers.get("x-upload-size")
            if raw_size is None:
                raise problem("upload_size_required", "請提供原始檔案大小 X-Upload-Size", 422)
            try:
                expected_size = int(raw_size)
                if expected_size <= 0:
                    raise ValueError()
            except ValueError:
                raise problem("invalid_upload_size", "原始檔案大小必須是正整數", 422)
            if expected_size != size_bytes:
                raise problem("upload_size_mismatch", "收到的檔案大小與原始檔案不一致", 400)
            expected_digest = request.headers.get("x-upload-sha256")
            if expected_digest is not None:
                if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_digest):
                    raise problem("invalid_upload_checksum", "SHA-256 格式無效", 422)
                if not hmac.compare_digest(expected_digest.lower(), digest.hexdigest()):
                    raise problem("upload_checksum_mismatch", "收到的檔案 SHA-256 與原始檔案不一致", 400)
        os.replace(temporary, destination)
        relative_path = str(destination.relative_to(root_path))
        stored_mime_type = content_type
        if stored_mime_type == "application/octet-stream":
            stored_mime_type = mimetypes.guess_type(safe_name)[0] or "video/mp4"
        if is_project_video:
            with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO storage.artifact (
                        id,site_id,artifact_type,stage,storage_backend,relative_path,
                        checksum_sha256,size_bytes,mime_type,access_level,retention_class,metadata,created_by)
                    VALUES (%s,%s,'project_source_video','project_upload','local',%s,%s,%s,%s,
                            'workspace','source',%s,%s)
                    """, (artifact_id,site_id,relative_path,digest.hexdigest(),size_bytes,stored_mime_type,
                          Jsonb({"original_filename": filename,"purpose":"project_analysis"}),user["id"]))
                intake = create_intake(cur,site_id=site_id,artifact_id=artifact_id,user_id=user["id"],
                    metadata={"expected_size":expected_size,"client_checksum_verified":expected_digest is not None})
                result = upload_view(cur,intake)
                _audit_site(cur,request,user["id"],site["workspace_id"],"video.intake_received",
                            site_id,{"upload_id":str(intake["id"]),"artifact_id":str(artifact_id)})
            committed = True
            return JSONResponse(status_code=202, content=jsonable_encoder(result))
        thumbnail_error = None
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-ss", "0.04", "-i", str(destination),
            "-frames:v", "1", "-q:v", "2", str(thumbnail),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        if process.returncode != 0 or not thumbnail.is_file():
            thumbnail_error = stderr.decode("utf-8", "replace")[-1000:] or "FFmpeg 無法產生第一幀"
            thumbnail.unlink(missing_ok=True)
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO storage.artifact (
                    id, site_id, artifact_type, stage, storage_backend, relative_path,
                    checksum_sha256, size_bytes, mime_type, access_level, retention_class,
                    metadata, created_by
                ) VALUES (%s, %s, %s, %s, 'local', %s,
                          %s, %s, %s, 'workspace', 'source', %s, %s)
                """,
                (artifact_id, site_id,
                 "calibration_reference_video", "calibration",
                 relative_path, digest.hexdigest(), size_bytes, stored_mime_type,
                 Jsonb({"original_filename": filename, "purpose": "frame_zero_control_points"}), user["id"]),
            )
            if thumbnail_error is None:
                thumbnail_bytes = thumbnail.read_bytes()
                cur.execute(
                    """
                    INSERT INTO storage.artifact (
                        id, site_id, artifact_type, stage, storage_backend, relative_path,
                        checksum_sha256, size_bytes, mime_type, access_level, retention_class,
                        metadata, created_by
                    ) VALUES (%s, %s, 'video_thumbnail', %s, 'local', %s, %s, %s,
                              'image/jpeg', 'workspace', 'derived', %s, %s)
                    """,
                    (thumbnail_id, site_id, "calibration",
                     str(thumbnail.relative_to(root_path)), hashlib.sha256(thumbnail_bytes).hexdigest(), len(thumbnail_bytes),
                     Jsonb({"source_artifact_id": str(artifact_id), "frame_number": 0}), user["id"]),
                )
            _audit_site(cur, request, user["id"], site["workspace_id"],
                        "calibration.reference_video_uploaded", site_id,
                        {"artifact_id": str(artifact_id), "size_bytes": size_bytes})
        response = {"artifact_id": artifact_id, "filename": safe_name, "relative_path": relative_path,
                    "size_bytes": size_bytes, "checksum_sha256": digest.hexdigest(),
                    "thumbnail_artifact_id": thumbnail_id if thumbnail_error is None else None,
                    "thumbnail_error": thumbnail_error}
        committed = True
        return response
    except BaseException:
        if committed:
            raise
        temporary.unlink(missing_ok=True)
        if destination.exists():
            destination.unlink(missing_ok=True)
        thumbnail.unlink(missing_ok=True)
        raise


@app.get("/api/sites/{site_id}/project-videos")
def list_project_videos(site_id: UUID, user: Annotated[dict, Depends(current_user)]) -> list[dict]:
    with pool.connection() as conn, conn.cursor() as cur:
        _site_row(cur, user["id"], site_id)
        cur.execute(
            """
            SELECT video.id AS artifact_id,asset.project_id,asset.id AS video_id,
                   project.calibration_id,project.analysis_stale,
                   calibration.status AS calibration_status,
                   calibration.etag AS calibration_etag,
                   video.metadata->>'original_filename' AS filename,
                   video.size_bytes, video.mime_type, video.created_at,
                   (SELECT thumbnail.id FROM storage.artifact thumbnail
                    WHERE thumbnail.site_id = video.site_id AND thumbnail.artifact_type = 'video_thumbnail'
                      AND thumbnail.metadata->>'source_artifact_id' = video.id::text AND thumbnail.available
                    ORDER BY thumbnail.created_at DESC LIMIT 1) AS thumbnail_artifact_id
            FROM storage.artifact video
            LEFT JOIN core.video_asset asset ON asset.artifact_id=video.id
            LEFT JOIN core.project project ON project.id=asset.project_id
            LEFT JOIN core.calibration_version calibration
              ON calibration.id=project.calibration_id
            WHERE video.site_id = %s AND video.artifact_type = 'project_source_video' AND video.available
              AND project.status <> 'archived'
            ORDER BY video.created_at DESC
            """,
            (site_id,),
    )
        rows = cur.fetchall()
        cur.execute("SELECT timezone FROM core.site WHERE id=%s", (site_id,))
        timezone_name = cur.fetchone()["timezone"]
        for row in rows:
            row["physical_time"] = time_status(cur,row["video_id"],timezone_name)
        return rows


@app.get("/api/sites/{site_id}/project-results/{video_artifact_id}")
def get_project_result(
    site_id: UUID,
    video_artifact_id: UUID,
    user: Annotated[dict, Depends(current_user)],
) -> dict:
    with pool.connection() as conn, conn.cursor() as cur:
        site = _site_row(cur, user["id"], site_id)
        cur.execute(
            """
            SELECT project.id AS project_id, project.name AS project_name,
                   project.status AS project_status, video.id AS video_asset_id,
                   project.calibration_id,project.current_run_id,
                   project.pending_run_id,project.analysis_stale,
                   video.artifact_id, video.width, video.height, video.fps,
                   video.frame_count, video.duration_seconds,
                   artifact.size_bytes, artifact.mime_type,
                   calibration.status AS calibration_status,
                   calibration.etag AS calibration_etag,
                   COALESCE(artifact.metadata->>'original_filename',
                            video.metadata->>'original_filename', project.name) AS filename
            FROM core.project project
            JOIN core.video_asset video ON video.project_id = project.id
            JOIN storage.artifact artifact ON artifact.id = video.artifact_id
            JOIN core.calibration_version calibration ON calibration.id=project.calibration_id
            WHERE project.site_id = %s AND artifact.available
              AND (artifact.id = %s OR artifact.metadata->>'source_artifact_id' = %s)
            -- A legacy source artifact can be linked to several imported
            -- project versions. Keep an already usable analysis visible while
            -- a newer, empty processing run is being prepared.
            ORDER BY EXISTS (
                SELECT 1
                FROM core.processing_run candidate_run
                JOIN tracking.normalized_track candidate_track
                  ON candidate_track.run_id = candidate_run.id
                WHERE candidate_run.project_id = project.id
            ) DESC,
            video.created_at DESC
            LIMIT 1
            """,
            (site_id, video_artifact_id, str(video_artifact_id)),
        )
        project = cur.fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="找不到這支影片的分析專案")
        cur.execute(
            """
            SELECT processing_run.id, processing_run.status,
                   processing_run.queued_at, processing_run.started_at,
                   processing_run.finished_at, processing_run.approved_at,
                   processing_run.model_name, processing_run.model_version,
                   processing_run.tracker_name, processing_run.tracker_version,
                   processing_run.calibration_id,
                   (
                       SELECT artifact.id
                       FROM storage.artifact artifact
                       WHERE artifact.calibration_id = processing_run.calibration_id
                         AND artifact.artifact_type = 'calibration_aerialmap'
                         AND artifact.available
                       ORDER BY artifact.created_at DESC
                       LIMIT 1
                   ) AS aerialmap_artifact_id
            FROM core.processing_run processing_run
            WHERE processing_run.id = %s
            """,
            (project["current_run_id"],),
        )
        run = cur.fetchone()
        stages: list[dict] = []
        analysis_job = None
        track_count = 0
        observation_count = 0
        if run:
            cur.execute(
                """
                SELECT id,status,attempt,max_attempts,queued_at,started_at,
                       finished_at,heartbeat_at,error_summary,result_summary
                FROM core.analysis_job
                WHERE run_id=%s
                """,
                (run["id"],),
            )
            analysis_job = cur.fetchone()
            stages = fetch_run_stages(cur, run["id"])
            cur.execute(
                """
                SELECT count(*)::integer AS track_count,
                       COALESCE(sum(observation_count), 0)::bigint AS observation_count
                FROM tracking.normalized_track
                WHERE run_id = %s AND unusable_reason IS NULL
                """,
                (run["id"],),
            )
            counts = cur.fetchone()
            track_count = counts["track_count"]
            observation_count = counts["observation_count"]
        pending_run = None
        pending_analysis_job = None
        if project["pending_run_id"]:
            cur.execute(
                """
                SELECT id,status,queued_at,started_at,finished_at,calibration_id
                FROM core.processing_run
                WHERE id=%s AND project_id=%s
                """,
                (project["pending_run_id"], project["project_id"]),
            )
            pending_run = cur.fetchone()
            if pending_run:
                cur.execute(
                    """
                    SELECT id,status,attempt,max_attempts,queued_at,started_at,
                           finished_at,heartbeat_at,error_summary,result_summary
                    FROM core.analysis_job
                    WHERE run_id=%s
                    """,
                    (pending_run["id"],),
                )
                pending_analysis_job = cur.fetchone()
        cur.execute(
            """
            SELECT id,status,error_summary,queued_at,started_at,finished_at,
                   output_artifact_id,analysis_job_id,run_id
            FROM core.calibration_job
            WHERE project_id=%s
            ORDER BY queued_at DESC,id DESC
            LIMIT 1
            """,
            (project["project_id"],),
        )
        calibration_job = cur.fetchone()
        return {
            "site": {"id": site["id"], "name": site["name"]},
            "project": project,
            "physical_time": time_status(cur,project["video_asset_id"],site["timezone"]),
            "run": run,
            "analysis_job": analysis_job,
            "pending_run": pending_run,
            "pending_analysis_job": pending_analysis_job,
            "calibration_job": calibration_job,
            "stages": stages,
            "track_count": track_count,
            "observation_count": observation_count,
        }


@app.get("/api/runs/{run_id}/tracks")
def list_run_tracks(
    run_id: UUID,
    user: Annotated[dict, Depends(current_user)],
    search: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    numeric_search = search.strip()
    vehicle_id = int(numeric_search) if numeric_search.isdigit() else None
    with pool.connection() as conn, conn.cursor() as cur:
        run = _authorized_run(cur, user["id"], run_id)
        cur.execute(
            """
            SELECT physical.id AS physical_track_run_id,
                   kinematics.id AS physical_kinematics_run_id
            FROM tracking.physical_track_run physical
            LEFT JOIN LATERAL (
                SELECT candidate.id
                FROM tracking.physical_kinematics_run candidate
                WHERE candidate.physical_track_run_id = physical.id
                  AND candidate.status = 'succeeded'
                ORDER BY candidate.version DESC
                LIMIT 1
            ) kinematics ON true
            WHERE physical.run_id = %s AND physical.status = 'succeeded'
            ORDER BY physical.version DESC
            LIMIT 1
            """,
            (run_id,),
        )
        physical_context = cur.fetchone()
        page_ids = None
        if physical_context and vehicle_id is None:
            # A new run absent from the statistics can be estimated at one
            # sample. An uncorrelated scalar run key gives PostgreSQL an
            # InitPlan parameter instead, so it can cost the (run_id, flag)
            # probe using average cardinality. Stop at the first timed sample.
            # Share the eligible IDs between total and slice, even past EOF.
            cur.execute(
                """
                WITH eligible AS MATERIALIZED (
                    SELECT track.vehicle_id
                    FROM tracking.normalized_track track
                    WHERE track.run_id = %s AND (
                        SELECT true FROM tracking.carlist physical_sample
                        WHERE physical_sample.run_id = (SELECT %s::uuid)
                          AND physical_sample.flag = track.vehicle_id
                          AND physical_sample.physical_time_seconds IS NOT NULL
                        LIMIT 1
                    )
                )
                SELECT count(*)::integer AS total,
                       ARRAY(SELECT vehicle_id FROM eligible
                             ORDER BY vehicle_id LIMIT %s OFFSET %s) AS page_ids
                FROM eligible
                """,
                (run_id, run_id, limit, offset),
            )
            page = cur.fetchone()
            total, page_ids = page["total"], page["page_ids"]
            if not page_ids:
                return {"run": run, "items": [], "total": total, "limit": limit, "offset": offset}
            track_filter = "AND track.vehicle_id = ANY(%s::bigint[])"
            pagination = ""
            list_parameters = [run_id, page_ids]
        else:
            # A numeric search addresses a single (run, vehicle) key. Older
            # runs without physical timing use normalized-track eligibility.
            track_filter = "AND track.unusable_reason IS NULL"
            if physical_context:
                track_filter = """
                    AND EXISTS (
                        SELECT 1
                        FROM tracking.carlist physical_sample
                        WHERE physical_sample.run_id = track.run_id
                          AND physical_sample.flag = track.vehicle_id
                          AND physical_sample.physical_time_seconds IS NOT NULL
                    )
                """
            parameters = [run_id]
            if vehicle_id is not None:
                track_filter += " AND track.vehicle_id = %s"
                parameters.append(vehicle_id)
            cur.execute(
                f"""
                SELECT count(*)::integer AS total
                FROM tracking.normalized_track track
                WHERE track.run_id = %s {track_filter}
                """,
                parameters,
            )
            total = cur.fetchone()["total"]
            pagination = "LIMIT %s OFFSET %s"
            list_parameters = [*parameters, limit, offset]

        if physical_context and physical_context["physical_kinematics_run_id"]:
            # Restrict the aggregate to the requested IDs before computing
            # percentiles. For a single search, the join key is already fixed.
            sample_filter = "AND sample.flag = ANY(%s::bigint[])" if page_ids is not None else ""
            # Compute each page summary only once even with a nested-loop
            # join. Let Postgres push the single-ID predicate into a search.
            materialization = "MATERIALIZED" if page_ids is not None else "NOT MATERIALIZED"
            motion_cte = f"""
                WITH summary AS {materialization} (
                    SELECT sample.flag,
                           avg(sample.speed_mps) FILTER (
                               WHERE sample.derivative_valid AND sample.speed_mps IS NOT NULL
                           ) AS mean_speed_mps,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY sample.speed_mps)
                               FILTER (WHERE sample.derivative_valid AND sample.speed_mps IS NOT NULL)
                               AS median_speed_mps,
                           percentile_cont(0.85) WITHIN GROUP (ORDER BY sample.speed_mps)
                               FILTER (WHERE sample.derivative_valid AND sample.speed_mps IS NOT NULL)
                               AS p85_speed_mps,
                           max(sample.speed_mps) FILTER (
                               WHERE sample.derivative_valid
                           ) AS max_speed_mps,
                           avg(sample.acceleration_mps2) FILTER (
                               WHERE sample.derivative_valid
                           ) AS mean_acceleration_mps2,
                           max(sample.acceleration_mps2) FILTER (
                               WHERE sample.derivative_valid
                           ) AS max_acceleration_mps2,
                           min(sample.acceleration_mps2) FILTER (
                               WHERE sample.derivative_valid
                           ) AS min_longitudinal_acceleration_mps2
                    FROM tracking.carlist sample
                    WHERE sample.run_id = (SELECT %s::uuid)
                      AND sample.physical_time_seconds IS NOT NULL
                      {sample_filter}
                    GROUP BY sample.flag
                )
            """
            motion_join = "LEFT JOIN summary ON summary.flag = track.vehicle_id"
            motion_source_sql = "'physical_kinematics'"
            sample_parameters = [run_id, page_ids] if page_ids is not None else [run_id]
            list_parameters = [*sample_parameters, *list_parameters]
        else:
            motion_cte = ""
            motion_join = """
                LEFT JOIN LATERAL (
                    SELECT summary.*
                    FROM analysis.vehicle_kinematics_summary summary
                    JOIN analysis.kinematics_run kr ON kr.id = summary.kinematics_run_id
                    WHERE summary.run_id = track.run_id AND summary.vehicle_id = track.vehicle_id
                    ORDER BY kr.version DESC
                    LIMIT 1
                ) summary ON true
            """
            motion_source_sql = "CASE WHEN summary.mean_speed_mps IS NULL THEN 'trajectory_derived' ELSE 'kinematics' END"
        cur.execute(
            f"""
            {motion_cte}
            SELECT track.vehicle_id, track.class_id, track.first_frame, track.last_frame,
                   track.observation_count, track.detected_observations,
                   track.interpolated_observations, track.duration_seconds,
                   track.displacement_meters, track.path_length_meters,
                   track.quality_score, track.quality_flags,
                   summary.mean_speed_mps,
                   summary.median_speed_mps, summary.p85_speed_mps, summary.max_speed_mps,
                   summary.mean_acceleration_mps2, summary.max_acceleration_mps2,
                   summary.min_longitudinal_acceleration_mps2,
                   {motion_source_sql} AS motion_source
            FROM tracking.normalized_track track
            {motion_join}
            WHERE track.run_id = %s {track_filter}
            ORDER BY track.vehicle_id
            {pagination}
            """,
            list_parameters,
        )
        return {"run": run, "items": cur.fetchall(), "total": total, "limit": limit, "offset": offset}


@app.get("/api/runs/{run_id}/tracks/{vehicle_id}/samples")
def get_track_samples(
    run_id: UUID,
    vehicle_id: int,
    user: Annotated[dict, Depends(current_user)],
    max_points: int = 1600,
) -> dict:
    max_points = max(100, min(max_points, 5000))
    with pool.connection() as conn, conn.cursor() as cur:
        _authorized_run(cur, user["id"], run_id)
        cur.execute(
            """
            SELECT physical.id AS physical_track_run_id,
                   kinematics.id AS physical_kinematics_run_id
            FROM tracking.physical_track_run physical
            LEFT JOIN LATERAL (
                SELECT candidate.id
                FROM tracking.physical_kinematics_run candidate
                WHERE candidate.physical_track_run_id = physical.id
                  AND candidate.status = 'succeeded'
                ORDER BY candidate.version DESC
                LIMIT 1
            ) kinematics ON true
            WHERE physical.run_id = %s AND physical.status = 'succeeded'
            ORDER BY physical.version DESC
            LIMIT 1
            """,
            (run_id,),
        )
        physical_context = cur.fetchone()
        track_eligibility_sql = "AND unusable_reason IS NULL"
        track_parameters: list = [run_id, vehicle_id]
        if physical_context:
            track_eligibility_sql = """
                AND EXISTS (
                    SELECT 1
                    FROM tracking.carlist physical_sample
                    WHERE physical_sample.run_id = normalized_track.run_id
                      AND physical_sample.flag = normalized_track.vehicle_id
                      AND physical_sample.physical_time_seconds IS NOT NULL
                )
            """
        cur.execute(
            f"""
            SELECT * FROM tracking.normalized_track normalized_track
            WHERE run_id = %s AND vehicle_id = %s {track_eligibility_sql}
            """,
            track_parameters,
        )
        track = cur.fetchone()
        if not track:
            raise HTTPException(status_code=404, detail="找不到這輛車的軌跡")
        cur.execute(
            """
            SELECT 0.0::double precision AS min_x,
                   0.0::double precision AS min_y,
                   COALESCE(calibration.aerial_grid_width * calibration.grid_meters,
                            bounds.max_x) AS max_x,
                   COALESCE(calibration.aerial_grid_height * calibration.grid_meters,
                            bounds.max_y) AS max_y
            FROM core.processing_run run
            JOIN core.calibration_version calibration ON calibration.id = run.calibration_id
            LEFT JOIN LATERAL (
                SELECT max(bottom_center_x_m) AS max_x, max(bottom_center_y_m) AS max_y
                FROM tracking.carlist sample
                WHERE sample.run_id = run.id AND sample.flag >= 0
            ) bounds ON true
            WHERE run.id = %s
            """,
            (run_id,),
        )
        coordinate_bounds = cur.fetchone()
        physical_kinematics_run_id = (
            physical_context["physical_kinematics_run_id"] if physical_context else None
        )
        if physical_kinematics_run_id:
            motion_source = "physical_kinematics"
            cur.execute(
                """
                SELECT sample.frameid AS frame_number,
                       sample.image_time_seconds AS time_seconds,
                       sample.physical_time_seconds,
                       basis.actual_start_at + sample.physical_time_seconds
                           * interval '1 second' AS physical_timestamp,
                       sample.bottom_center_x_m AS x, sample.bottom_center_y_m AS y,
                       sample.speed_mps,
                       sample.acceleration_mps2,
                       sample.source_kind,
                       sample.derivative_valid AS speed_valid,
                       sample.derivative_valid AS acceleration_valid,
                       sample.bbox_left AS bbox_x1, sample.bbox_top AS bbox_y1,
                       sample.bbox_left + sample.bbox_width AS bbox_x2,
                       sample.bbox_top + sample.bbox_height AS bbox_y2
                FROM tracking.physical_kinematics_run kinematics
                JOIN tracking.physical_track_run physical
                  ON physical.id = kinematics.physical_track_run_id
                JOIN core.video_time_basis basis ON basis.id = physical.time_basis_id
                JOIN tracking.carlist sample ON sample.run_id = physical.run_id
                WHERE kinematics.id = %s AND kinematics.status = 'succeeded'
                  AND sample.flag = %s
                  AND sample.physical_time_seconds IS NOT NULL
                ORDER BY sample.frameid
                """,
                (physical_kinematics_run_id, vehicle_id),
            )
            samples = cur.fetchall()
        else:
            cur.execute(
                """
                SELECT id FROM analysis.kinematics_run
                WHERE run_id = %s ORDER BY version DESC LIMIT 1
                """,
                (run_id,),
            )
            kinematics_run = cur.fetchone()
            motion_source = "kinematics" if kinematics_run else "trajectory_derived"
        if not physical_kinematics_run_id and kinematics_run:
            cur.execute(
                """
                SELECT sample.frameid AS frame_number,
                       sample.image_time_seconds AS time_seconds,
                       sample.bottom_center_x_m AS x, sample.bottom_center_y_m AS y,
                       sample.speed_mps, sample.acceleration_mps2, sample.source_kind,
                       COALESCE(sample.derivative_valid,false) AS speed_valid,
                       COALESCE(sample.derivative_valid,false) AS acceleration_valid,
                       sample.bbox_left AS bbox_x1, sample.bbox_top AS bbox_y1,
                       sample.bbox_left + sample.bbox_width AS bbox_x2,
                       sample.bbox_top + sample.bbox_height AS bbox_y2
                FROM tracking.carlist sample
                WHERE sample.run_id = %s AND sample.flag = %s
                ORDER BY sample.frameid
                """,
                (run_id, vehicle_id),
            )
            samples = cur.fetchall()
        elif not physical_kinematics_run_id:
            cur.execute(
                """
                SELECT sample.frameid AS frame_number,
                       sample.image_time_seconds AS time_seconds,
                       sample.bottom_center_x_m AS x, sample.bottom_center_y_m AS y,
                       sample.source_kind,
                       sample.bbox_left AS bbox_x1, sample.bbox_top AS bbox_y1,
                       sample.bbox_left + sample.bbox_width AS bbox_x2,
                       sample.bbox_top + sample.bbox_height AS bbox_y2
                FROM tracking.carlist sample
                WHERE sample.run_id = %s AND sample.flag = %s
                ORDER BY sample.frameid
                """,
                (run_id, vehicle_id),
            )
            samples = cur.fetchall()
            speeds: list[float | None] = []
            for index, sample in enumerate(samples):
                left = samples[max(0, index - 1)]
                right = samples[min(len(samples) - 1, index + 1)]
                delta_t = right["time_seconds"] - left["time_seconds"]
                if delta_t > 0 and None not in (left["x"], left["y"], right["x"], right["y"]):
                    speeds.append(math.hypot(right["x"] - left["x"], right["y"] - left["y"]) / delta_t)
                else:
                    speeds.append(None)
            for index, sample in enumerate(samples):
                left_index = max(0, index - 1)
                right_index = min(len(samples) - 1, index + 1)
                delta_t = samples[right_index]["time_seconds"] - samples[left_index]["time_seconds"]
                left_speed = speeds[left_index]
                right_speed = speeds[right_index]
                acceleration = ((right_speed - left_speed) / delta_t
                                if delta_t > 0 and left_speed is not None and right_speed is not None else None)
                sample["speed_mps"] = speeds[index]
                sample["acceleration_mps2"] = acceleration
                sample["speed_valid"] = speeds[index] is not None
                sample["acceleration_valid"] = acceleration is not None

        valid_speeds = [row["speed_mps"] for row in samples if row.get("speed_valid") and row.get("speed_mps") is not None]
        valid_accelerations = [row["acceleration_mps2"] for row in samples if row.get("acceleration_valid") and row.get("acceleration_mps2") is not None]
        sample_count = len(samples)
        if sample_count > max_points:
            indexes = {round(index * (sample_count - 1) / (max_points - 1)) for index in range(max_points)}
            samples = [sample for index, sample in enumerate(samples) if index in indexes]
        return {
            "track": track,
            "motion_source": motion_source,
            "coordinate_bounds": coordinate_bounds,
            "sample_count": sample_count,
            "samples": samples,
            "motion_summary": {
                "mean_speed_mps": sum(valid_speeds) / len(valid_speeds) if valid_speeds else None,
                "max_speed_mps": max(valid_speeds) if valid_speeds else None,
                "mean_acceleration_mps2": sum(valid_accelerations) / len(valid_accelerations) if valid_accelerations else None,
                "max_acceleration_mps2": max(valid_accelerations) if valid_accelerations else None,
                "min_acceleration_mps2": min(valid_accelerations) if valid_accelerations else None,
            },
        }


@app.post("/api/sites", status_code=status.HTTP_201_CREATED)
def create_site(payload: SiteCreateRequest, request: Request, user: Annotated[dict, Depends(current_user)]) -> dict:
    _validate_coordinate_pair(payload.latitude, payload.longitude)
    name = payload.name.strip()
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT workspace_id, role
            FROM iam.workspace_member
            WHERE user_id = %s AND role IN ('owner', 'admin', 'analyst')
            ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, joined_at
            LIMIT 1
            """,
            (user["id"],),
        )
        membership = cur.fetchone()
        if not membership:
            raise HTTPException(status_code=403, detail="您的個人中心沒有建立調查地點的權限")

        site_id = uuid4()
        location = None
        if payload.latitude is not None and payload.longitude is not None:
            location = f"SRID=4326;POINT({payload.longitude} {payload.latitude})"
        cur.execute(
            """
            INSERT INTO core.site (
                id, workspace_id, casename, name, address, city, district, road,
                road_type, road_description, data_purpose, location, timezone,
                status, notes, created_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    CASE WHEN %s::text IS NULL THEN NULL ELSE ST_GeomFromEWKT(%s::text) END,
                    %s, %s, %s, %s)
            """,
            (
                site_id, membership["workspace_id"], _site_casename(name), name,
                _clean_text(payload.address), _clean_text(payload.city), _clean_text(payload.district),
                _clean_text(payload.road), _clean_text(payload.road_type),
                _clean_text(payload.road_description), _clean_text(payload.data_purpose),
                location, location, payload.timezone, payload.status, _clean_text(payload.notes), user["id"],
            ),
        )
        cur.execute(
            """
            INSERT INTO core.camera (
                site_id, name, resolution_width, resolution_height, installation_position,
                view_direction, lens, mount_notes
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                site_id, _clean_text(payload.camera_name) or "主要相機",
                payload.camera_resolution_width, payload.camera_resolution_height,
                _clean_text(payload.camera_installation_position), _clean_text(payload.camera_view_direction),
                _clean_text(payload.camera_lens), _clean_text(payload.camera_mount_notes),
            ),
        )
        _audit_site(cur, request, user["id"], membership["workspace_id"], "site.created", site_id, {"name": name})
        return _site_row(cur, user["id"], site_id)


@app.patch("/api/sites/{site_id}")
def update_site(
    site_id: UUID,
    payload: SiteUpdateRequest,
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> dict:
    changes = payload.model_dump(exclude_unset=True)
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        current = _site_row(cur, user["id"], site_id, lock=True)
        if current["membership_role"] not in {"owner", "admin", "analyst"}:
            raise HTTPException(status_code=403, detail="您沒有修改此調查地點的權限")

        camera_changes = {key.removeprefix("camera_"): changes.pop(key) for key in list(changes) if key.startswith("camera_")}
        latitude_set = "latitude" in changes
        longitude_set = "longitude" in changes
        if latitude_set or longitude_set:
            latitude = changes.pop("latitude", current["latitude"])
            longitude = changes.pop("longitude", current["longitude"])
            _validate_coordinate_pair(latitude, longitude)
            if latitude is None:
                changes["location"] = None
            else:
                changes["location"] = f"SRID=4326;POINT({longitude} {latitude})"

        allowed_columns = {
            "name", "address", "city", "district", "road", "road_type",
            "road_description", "data_purpose", "timezone", "status", "notes", "location",
        }
        assignments = []
        values = []
        for column, value in changes.items():
            if column not in allowed_columns:
                continue
            if column == "location":
                assignments.append("location = CASE WHEN %s::text IS NULL THEN NULL ELSE ST_GeomFromEWKT(%s::text) END")
                values.extend((value, value))
            else:
                assignments.append(f"{column} = %s")
                values.append(_clean_text(value) if isinstance(value, str) else value)
        if assignments:
            assignments.append("updated_at = now()")
            cur.execute(f"UPDATE core.site SET {', '.join(assignments)} WHERE id = %s", (*values, site_id))

        if camera_changes:
            camera_columns = {
                "name": "name", "resolution_width": "resolution_width", "resolution_height": "resolution_height",
                "installation_position": "installation_position", "view_direction": "view_direction",
                "lens": "lens", "mount_notes": "mount_notes",
            }
            cur.execute("SELECT id FROM core.camera WHERE site_id = %s FOR UPDATE", (site_id,))
            camera = cur.fetchone()
            if not camera:
                cur.execute("INSERT INTO core.camera (site_id, name) VALUES (%s, '主要相機') RETURNING id", (site_id,))
                camera = cur.fetchone()
            camera_assignments = []
            camera_values = []
            for key, value in camera_changes.items():
                column = camera_columns.get(key)
                if not column:
                    continue
                camera_assignments.append(f"{column} = %s")
                camera_values.append(_clean_text(value) if isinstance(value, str) else value)
            if camera_assignments:
                camera_assignments.append("updated_at = now()")
                cur.execute(
                    f"UPDATE core.camera SET {', '.join(camera_assignments)} WHERE id = %s",
                    (*camera_values, camera["id"]),
                )

        _audit_site(cur, request, user["id"], current["workspace_id"], "site.updated", site_id, {"fields": sorted(payload.model_fields_set)})
        return _site_row(cur, user["id"], site_id)


@app.delete("/api/projects/{project_id}", status_code=204)
def archive_project(project_id: UUID, request: Request, user: Annotated[dict, Depends(current_user)]) -> None:
    """Remove a Project from the active product while retaining audit data."""
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT project.id,project.site_id,project.name,site.workspace_id,member.role
            FROM core.project AS project
            JOIN core.site AS site ON site.id=project.site_id
            JOIN iam.workspace_member AS member
              ON member.workspace_id=site.workspace_id AND member.user_id=%s
            WHERE project.id=%s
            FOR UPDATE OF project
            """,
            (user["id"], project_id),
        )
        project = cur.fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="找不到 Project，或您沒有存取權限")
        if project["role"] not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="只有擁有者或管理員可以刪除 Project")
        cur.execute(
            """
            UPDATE core.analysis_job AS job
            SET status='cancelled',finished_at=now(),error_summary='Project 已刪除',updated_at=now()
            FROM core.processing_run AS run
            WHERE run.id=job.run_id AND run.project_id=%s
              AND job.status IN ('queued','running')
            """,
            (project_id,),
        )
        cur.execute(
            """
            UPDATE core.processing_run
            SET status='cancelled',finished_at=now(),error_summary='Project 已刪除'
            WHERE project_id=%s AND status IN ('queued','processing')
            """,
            (project_id,),
        )
        cur.execute(
            """
            UPDATE core.project
            SET status='archived',pending_run_id=NULL,analysis_stale=false,updated_at=now()
            WHERE id=%s
            """,
            (project_id,),
        )
        _audit_site(cur, request, user["id"], project["workspace_id"], "project.archived", project["site_id"], {"project_id": str(project_id), "name": project["name"]})


@app.delete("/api/sites/{site_id}", status_code=204)
def delete_site(site_id: UUID, request: Request, user: Annotated[dict, Depends(current_user)]) -> None:
    """Permanently delete one Site after moving only its owned media to Trash."""
    moved: list[_TrashedSiteDirectory] = []
    try:
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            current = _site_row(cur, user["id"], site_id, lock=True)
            if current["membership_role"] not in {"owner", "admin"}:
                raise HTTPException(status_code=403, detail="只有擁有者或管理員可以刪除調查地點")

            # A cancelled row cannot be claimed. Running Workers also lose
            # their lease at their next heartbeat and must not publish again.
            cur.execute(
                """
                UPDATE core.analysis_job AS job
                SET status='cancelled',finished_at=now(),lease_expires_at=NULL,
                    error_summary='Site 正在永久刪除',updated_at=now()
                FROM core.processing_run AS run
                JOIN core.project AS project ON project.id=run.project_id
                WHERE job.run_id=run.id AND project.site_id=%s
                  AND job.status IN ('queued','running')
                """,
                (site_id,),
            )
            cur.execute(
                """
                UPDATE core.calibration_job
                SET status='cancelled',finished_at=now(),lease_expires_at=NULL,
                    error_summary='Site 正在永久刪除',updated_at=now()
                WHERE site_id=%s AND status IN ('queued','processing')
                """,
                (site_id,),
            )
            cur.execute(
                """
                UPDATE core.processing_run AS run
                SET status='cancelled',finished_at=now(),error_summary='Site 正在永久刪除'
                FROM core.project AS project
                WHERE run.project_id=project.id AND project.site_id=%s
                  AND run.status IN ('queued','processing')
                """,
                (site_id,),
            )
            cur.execute(
                """
                SELECT config_key,config_value #>> '{}' AS value
                FROM public._systeminfo
                WHERE config_key IN ('root_path','trans_directory')
                """
            )
            config = {row["config_key"]: row["value"] for row in cur.fetchall()}
            root_path = Path(config.get("root_path") or "/home/eric/data").resolve()
            trans_directory = Path(config.get("trans_directory") or "trans")
            case_root = (root_path / trans_directory).resolve()
            if root_path not in case_root.parents and case_root != root_path:
                raise RuntimeError("Configured transaction directory escapes root_path")
            moved = _move_site_directories_to_trash(
                case_root, HLS_ROOT.resolve(), current["casename"], site_id
            )
            if any(entry.original.exists() or not entry.trash.is_dir() for entry in moved):
                raise RuntimeError("Site media could not be moved to Trash")
            cur.execute("SELECT core.delete_site_owned_data(%s) AS summary", (site_id,))
            summary = cur.fetchone()["summary"]
            _audit_site(
                cur, request, user["id"], current["workspace_id"], "site.deleted", site_id,
                {"name": current["name"], "casename": current["casename"], "deleted": summary},
            )
    except BaseException:
        _restore_site_directories_from_trash(moved)
        raise


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response, ssas_session: Annotated[str | None, Cookie()] = None):
    if ssas_session:
        try:
            claims = decode_session_token(settings.jwt_secret, ssas_session)
            with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
                cur.execute("UPDATE iam.auth_session SET revoked_at = now() WHERE jti = %s", (UUID(claims["jti"]),))
        except (jwt.PyJWTError, KeyError, ValueError):
            pass
    response.delete_cookie("ssas_session", path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")


@app.post("/api/auth/forgot-password", status_code=202)
def forgot_password(_: ResendRequest) -> dict:
    return {"message": "若帳號存在，密碼重設說明將寄至該信箱"}


@app.post("/api/auth/reset-password", status_code=501)
def reset_password() -> dict:
    raise HTTPException(status_code=501, detail="密碼重設流程將於下一階段啟用")


def oauth_config(provider: str) -> tuple[str, str, str, str, str]:
    if provider == "google":
        if not settings.google_client_id or not settings.google_client_secret:
            raise HTTPException(status_code=503, detail="Google 登入尚未設定")
        return (
            settings.google_client_id,
            settings.google_client_secret,
            "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token",
            "openid email profile",
        )
    if provider == "github":
        if not settings.github_client_id or not settings.github_client_secret:
            raise HTTPException(status_code=503, detail="GitHub 登入尚未設定")
        return (
            settings.github_client_id,
            settings.github_client_secret,
            "https://github.com/login/oauth/authorize",
            "https://github.com/login/oauth/access_token",
            "read:user user:email",
        )
    raise HTTPException(status_code=404, detail="Unsupported OAuth provider")


@app.get("/api/auth/oauth/{provider}")
def oauth_start(provider: str, return_to: str = "/dashboard"):
    client_id, _, authorization_url, _, scope = oauth_config(provider)
    state = secrets.token_urlsafe(32)
    verifier, challenge = generate_pkce()
    callback = f"{settings.public_base_url}/api/auth/oauth/{provider}/callback"
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO iam.oauth_state (state_digest, provider, code_verifier, return_to, expires_at)
            VALUES (%s, %s, %s, %s, now() + interval '10 minutes')
            """,
            (digest_secret(settings.otp_secret, state), provider, verifier, safe_return_to(return_to)),
        )
    query = {
        "client_id": client_id,
        "redirect_uri": callback,
        "response_type": "code",
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if provider == "google":
        query["prompt"] = "select_account"
    return RedirectResponse(f"{authorization_url}?{urlencode(query)}", status_code=302)


async def fetch_oauth_identity(provider: str, code: str, verifier: str) -> tuple[str, str, str | None]:
    client_id, client_secret, _, token_url, _ = oauth_config(provider)
    callback = f"{settings.public_base_url}/api/auth/oauth/{provider}/callback"
    async with httpx.AsyncClient(timeout=20) as client:
        token_response = await client.post(
            token_url,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": callback,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
        )
        token_response.raise_for_status()
        access_token = token_response.json().get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="OAuth token exchange failed")
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        if provider == "google":
            profile_response = await client.get("https://openidconnect.googleapis.com/v1/userinfo", headers=headers)
            profile_response.raise_for_status()
            profile = profile_response.json()
            if not profile.get("email_verified"):
                raise HTTPException(status_code=400, detail="Google email is not verified")
            return str(profile["sub"]), normalized_email(profile["email"]), profile.get("name")

        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        profile_response = await client.get("https://api.github.com/user", headers=headers)
        profile_response.raise_for_status()
        profile = profile_response.json()
        emails_response = await client.get("https://api.github.com/user/emails", headers=headers)
        emails_response.raise_for_status()
        verified = [item for item in emails_response.json() if item.get("verified")]
        primary = next((item for item in verified if item.get("primary")), verified[0] if verified else None)
        if not primary:
            raise HTTPException(status_code=400, detail="GitHub account has no verified email")
        return str(profile["id"]), normalized_email(primary["email"]), profile.get("name") or profile.get("login")


@app.get("/api/auth/oauth/{provider}/callback")
async def oauth_callback(provider: str, request: Request, code: str, state: str):
    state_digest = digest_secret(settings.otp_secret, state)
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT code_verifier, return_to FROM iam.oauth_state
            WHERE state_digest = %s AND provider = %s AND consumed_at IS NULL AND expires_at > now()
            FOR UPDATE
            """,
            (state_digest, provider),
        )
        state_row = cur.fetchone()
        if not state_row:
            raise HTTPException(status_code=400, detail="OAuth state is invalid or expired")
        cur.execute("UPDATE iam.oauth_state SET consumed_at = now() WHERE state_digest = %s", (state_digest,))

    provider_user_id, email, display_name = await fetch_oauth_identity(provider, code, state_row["code_verifier"])

    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.email, u.display_name, u.status, u.is_system_admin
            FROM iam.external_identity e JOIN iam.app_user u ON u.id = e.user_id
            WHERE e.provider = %s AND e.provider_user_id = %s
            FOR UPDATE OF u
            """,
            (provider, provider_user_id),
        )
        user = cur.fetchone()
        reject_blocked_account(user)
        if not user:
            cur.execute("SELECT id, email, display_name, status FROM iam.app_user WHERE lower(email) = %s FOR UPDATE", (email,))
            user = cur.fetchone()
            reject_blocked_account(user)
            if user:
                cur.execute(
                    "UPDATE iam.app_user SET status = 'active', display_name = COALESCE(display_name, %s), updated_at = now() WHERE id = %s RETURNING id, email, display_name, status",
                    (display_name, user["id"]),
                )
                user = cur.fetchone()
            else:
                user_id = uuid4()
                cur.execute(
                    "INSERT INTO iam.app_user (id, email, display_name, status) VALUES (%s, %s, %s, 'active') RETURNING id, email, display_name, status",
                    (user_id, email, display_name),
                )
                user = cur.fetchone()
                create_default_workspace(cur, user_id, email)
            cur.execute(
                """
                INSERT INTO iam.external_identity (user_id, provider, provider_user_id, provider_email, last_login_at)
                VALUES (%s, %s, %s, %s, now())
                ON CONFLICT (provider, provider_user_id)
                DO UPDATE SET provider_email = EXCLUDED.provider_email, last_login_at = now()
                """,
                (user["id"], provider, provider_user_id, email),
            )
        else:
            cur.execute(
                "UPDATE iam.external_identity SET provider_email = %s, last_login_at = now() WHERE provider = %s AND provider_user_id = %s",
                (email, provider, provider_user_id),
            )
        cur.execute("UPDATE iam.app_user SET last_login_at = now() WHERE id = %s", (user["id"],))
        token = issue_session(cur, user["id"], request)

    response = RedirectResponse(safe_return_to(state_row["return_to"]), status_code=302)
    set_session_cookie(response, token)
    return response


from .conflict_routes import register_conflict_routes
from .project_calibrations import register_project_calibration_routes
from .geographic_map import register_geographic_map_routes
from .run_artifacts import fetch_run_stages, register_run_artifact_routes
from .surrogate_routes import register_surrogate_routes
from .traffic_routes import register_traffic_routes

register_traffic_routes(app, pool, current_user, _site_row, _audit_site)
register_project_calibration_routes(app, pool, current_user, _audit_site)
register_geographic_map_routes(app, pool, current_user)
register_conflict_routes(app, pool, current_user, _authorized_run)
register_surrogate_routes(app, pool, current_user, _authorized_run)
register_run_artifact_routes(app, pool, current_user, _authorized_run)

from .video_intake import register_video_intake_routes, problem, upload_view, time_status
register_video_intake_routes(app, pool, current_user, _site_row)

from .system_resources import register_system_resources_routes
register_system_resources_routes(app,pool,current_user)

from .site_video_time_settings import create_intake, register_site_video_time_settings
register_site_video_time_settings(app,pool,current_user,_site_row)


from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler


@app.exception_handler(RequestValidationError)
async def physical_time_request_validation(request, exc):
    if re.fullmatch(r"/api/sites/[^/]+/video-time-settings",request.url.path):
        return JSONResponse(status_code=422,content={"detail":"輸入格式錯誤：site_id 須為 UUID，auto_recognize_time 須為布林值且不可含額外欄位"})
    if request.url.path == "/api/system/resources":
        return JSONResponse(status_code=422,content={"detail":"輸入格式錯誤：並行上限須為正整數，時間取得方式須為允許值，且不可含額外欄位"})
    if request.method == "PUT" and re.fullmatch(r"/api/videos/[^/]+/physical-time", request.url.path):
        fields = {".".join(str(part) for part in error["loc"]): error["type"] for error in exc.errors()}
        return JSONResponse(status_code=422, content={"detail": {
            "code":"invalid_physical_time","message":"物理時間輸入格式無效","fields":fields}})
    return await request_validation_exception_handler(request, exc)

register_account_admin_routes(app, pool, current_user)
register_archived_project_routes(app, pool, current_user, HLS_ROOT)
register_maintenance_routes(app, pool, current_user)

# Enabled only after the simulation migration and an explicit deployment policy.
_sumo_policy_file = Path(os.environ["SSAS_SUMO_POLICY"]) if os.environ.get("SSAS_SUMO_POLICY") else (
    Path(__file__).resolve().parents[2] / "deploy" / "sumo-policy.json"
)
if os.environ.get("SSAS_SUMO_POLICY") or _sumo_policy_file.is_file():
    from .sumo.common import policy as simulation_policy
    from .sumo.routes import register as register_simulations

    register_simulations(app, pool, current_user, settings.jwt_secret,
                         simulation_policy(_sumo_policy_file))

    @app.middleware("http")
    async def private_simulation_responses(request: Request, call_next):
        response = await call_next(request)
        if re.match(r"^/api/(?:runs/[^/]+/sumo-(?:capabilities|simulations)|sumo-simulations)(?:/|$)",
                    request.url.path):
            response.headers["Cache-Control"] = "private, no-store"
        return response
