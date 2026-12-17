"""Read-only geographic map of an accessible site or project."""
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response

RENDERER = Path(__file__).resolve().parents[2] / "map2svg"


def project_location(cursor, user_id, project_id):
    cursor.execute("""
        SELECT p.name AS project_name, ST_X(s.location) AS longitude, ST_Y(s.location) AS latitude,
               c.status AS calibration_status, c.lte_longitude, c.lte_latitude,
               c.rte_longitude, c.rte_latitude, c.rbe_longitude, c.rbe_latitude,
               c.lbe_longitude, c.lbe_latitude
        FROM core.project p
        JOIN core.site s ON s.id=p.site_id
        JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id AND m.user_id=%s
        LEFT JOIN core.calibration_version c ON c.id=p.calibration_id AND c.version=1
          AND EXISTS (SELECT 1 FROM core.camera cam WHERE cam.id=c.camera_id AND cam.site_id=s.id)
        WHERE p.id=%s AND p.status <> 'archived' AND s.status <> 'archived'
    """, (user_id, project_id))
    row = cursor.fetchone()
    if not row:
        raise HTTPException(404, "找不到專案，或您沒有存取權限")
    return row


def site_location(cursor, user_id, site_id):
    # Match SITE_SUMMARY_SQL's camera-local selection, without any project,
    # video or run joins. An unpublished camera calibration has no outline.
    cursor.execute("""
        SELECT s.name AS site_name, ST_X(s.location) AS longitude, ST_Y(s.location) AS latitude,
               cv.id AS calibration_id, cv.status AS calibration_status,
               cv.lte_longitude, cv.lte_latitude, cv.rte_longitude, cv.rte_latitude,
               cv.rbe_longitude, cv.rbe_latitude, cv.lbe_longitude, cv.lbe_latitude
        FROM core.site s
        JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id AND m.user_id=%s
        LEFT JOIN core.camera c ON c.site_id=s.id AND c.status='active'
        LEFT JOIN LATERAL (
            SELECT calibration.* FROM core.calibration_version calibration
            WHERE calibration.camera_id=c.id
            ORDER BY (calibration.id=c.active_calibration_id) DESC, calibration.version DESC
            LIMIT 1
        ) cv ON true
        WHERE s.id=%s AND s.status <> 'archived'
    """, (user_id, site_id))
    row = cursor.fetchone()
    if not row:
        raise HTTPException(404, "找不到調查地點，或您沒有存取權限")
    return row


def calibration_corners(row):
    corners = []
    for key in ("lte", "rte", "rbe", "lbe"):
        x, y = row[key + "_longitude"], row[key + "_latitude"]
        if x is None or y is None:
            raise HTTPException(422, "校正地理點不完整")
        corners.append((float(x), float(y)))
    return corners


def render_map(row, *, site=False):
    field = "site_name" if site else "project_name"
    if not (row[field] or "").strip():
        raise HTTPException(422, "缺少正式地點名稱" if site else "缺少正式專案名稱")
    if row["latitude"] is None or row["longitude"] is None:
        raise HTTPException(422, "地點尚未設定經緯度")
    if row["calibration_status"] == "active":
        corners = calibration_corners(row)
    elif site:
        corners = None
    else:
        raise HTTPException(422, "專案尚未完成此地點的有效校正")
    # The API venv has no GIS dependencies. Run only the local offline renderer
    # with its own Python and an allowlisted environment, after releasing the DB.
    try:
        cfg = json.loads((RENDERER / "runtime.json").read_text())
        payload = dict(latitude=row["latitude"],
                       longitude=row["longitude"], corners=corners,
                       minimum_radius_m=cfg["minimum_radius_m"])
        payload[field] = row[field]
        process = subprocess.run(
            [cfg["python"], "-Es", str(RENDERER / "project_map.py")],
            input=json.dumps(payload), capture_output=True, encoding="utf-8", check=True,
            env={"PATH": os.environ.get("PATH", os.defpath), "PROJ_NETWORK": "OFF",
                 "MAP2SVG_OSM_DB": cfg["roads"], "MAP2SVG_OSM_FEATURES_DB": cfg["features"]},
            timeout=60,
        )
        result = json.loads(process.stdout)
        if not isinstance(result, dict):
            raise ValueError("Invalid renderer response")
        if result.get("timeout"):
            raise HTTPException(504, "本地地圖產生逾時")
        if "error" not in result and (not isinstance(result.get("svg"), str)
                                     or not isinstance(result.get("warnings"), list)):
            raise ValueError("Missing renderer output")
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "本地地圖產生逾時") from exc
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(503, "本地 OSM 圖資或產圖程式無法使用") from exc
    if "error" in result:
        raise HTTPException(422, result["error"])
    return result


def register_geographic_map_routes(app, pool, current_user):
    @app.get("/api/projects/{project_id}/geographic-map")
    def geographic_map(project_id: UUID, request: Request, response: Response, user: dict = Depends(current_user)):
        with pool.connection() as connection, connection.cursor() as cursor:
            row = project_location(cursor, user["id"], project_id)
        result = render_map(row)
        response.headers["Cache-Control"] = "private, no-store"
        return dict(project_id=request.path_params["project_id"], project_name=row["project_name"],
                    orientation="north-up", svg=result["svg"], warnings=result["warnings"])

    @app.get("/api/sites/{site_id}/geographic-map")
    def site_geographic_map(site_id: str, request: Request, response: Response,
                            user: dict = Depends(current_user)):
        try:
            key = UUID(site_id)
        except ValueError as exc:
            raise HTTPException(422, "地點 ID 必須是有效的 UUID") from exc
        if (request.query_params or request.headers.get("content-length", "0") != "0"
                or "transfer-encoding" in request.headers):
            raise HTTPException(422, "地理位置圖僅接受路徑中的地點 ID")
        with pool.connection() as connection, connection.cursor() as cursor:
            row = site_location(cursor, user["id"], key)
        result = render_map(row, site=True)
        response.headers["Cache-Control"] = "private, no-store"
        return dict(site_id=site_id, site_name=row["site_name"],
                    calibration_id=row["calibration_id"] if row["calibration_status"] == "active" else None,
                    orientation="north-up", svg=result["svg"], warnings=result["warnings"])
