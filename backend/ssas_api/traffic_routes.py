"""Traffic-operation geometry and result routes.

Routes are registered from ``main.py`` so this module can reuse the existing
authentication, workspace authorization, connection pool, and audit helpers.
"""

from __future__ import annotations

import json
import math
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb


KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")


class AerialPoint(BaseModel):
    x: float = Field(ge=0, le=100_000)
    y: float = Field(ge=0, le=100_000)


class TrafficLaneRequest(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    direction: str | None = Field(default=None, max_length=80)
    sumo_lane_id: str | None = Field(default=None, max_length=160)
    polygon: list[AerialPoint] = Field(default_factory=list, max_length=100)
    centerline: list[AerialPoint] = Field(default_factory=list, max_length=100)
    sort_order: int = Field(default=0, ge=0, le=1000)


class TrafficDetectionLineRequest(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    type: Literal["counting", "entry", "exit", "stop"]
    direction: Literal["both", "up", "down"] = "both"
    points: list[AerialPoint] = Field(min_length=2, max_length=50)


class TrafficAreaRequest(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    type: Literal["observation", "spatial", "queue"]
    polygon: list[AerialPoint] = Field(min_length=3, max_length=100)


class TrafficAnalysisParametersRequest(BaseModel):
    hard_braking_threshold_mps2: float = Field(default=-3.0, lt=0)
    hard_acceleration_threshold_mps2: float = Field(default=3.0, gt=0)
    stop_speed_mps: float | None = Field(default=None, ge=0, le=10)
    resume_speed_mps: float | None = Field(default=None, ge=0, le=20)
    stop_maximum_gap_seconds: float | None = Field(default=None, gt=0, le=10)
    minimum_resume_seconds: float | None = Field(default=None, ge=0, le=600)
    event_maximum_gap_seconds: float = Field(default=0.75, gt=0, le=10)
    event_minimum_duration_seconds: float = Field(default=0.5, ge=0, le=30)
    minimum_stop_seconds: float | None = Field(default=None, ge=0, le=600)
    lane_change_minimum_duration_seconds: float = Field(default=1.0, ge=0, le=30)
    spatial_cell_size_m: float = Field(default=5.0, gt=0, le=100)
    free_flow_speed_kmh: float | None = Field(default=None, gt=0, le=300)
    hard_braking_class_overrides_mps2: dict[str, float] = Field(default_factory=dict)
    hard_acceleration_class_overrides_mps2: dict[str, float] = Field(default_factory=dict)


class TrafficGeometryRequest(BaseModel):
    calibration_id: UUID | None = None
    name: str = Field(default="交通觀測窗口", min_length=1, max_length=160)
    direction_labels: dict[str, str] = Field(default_factory=lambda: {
        "up": "上行",
        "down": "下行",
    })
    lanes: list[TrafficLaneRequest] = Field(default_factory=list, max_length=24)
    detection_lines: list[TrafficDetectionLineRequest] = Field(default_factory=list, max_length=24)
    areas: list[TrafficAreaRequest] = Field(default_factory=list, max_length=24)
    parameters: TrafficAnalysisParametersRequest = Field(default_factory=TrafficAnalysisParametersRequest)


def _key(value: str) -> str:
    cleaned = value.strip()
    if not KEY_PATTERN.fullmatch(cleaned):
        raise HTTPException(status_code=422, detail=f"幾何 key 格式不合法：{value}")
    return cleaned


def _unique_keys(items, label: str) -> None:
    keys = [_key(item.key) for item in items]
    if len(keys) != len(set(keys)):
        raise HTTPException(status_code=422, detail=f"{label} key 不可重複")


def _check_points(points: list[AerialPoint], width_m: float, height_m: float, label: str) -> None:
    for point in points:
        if not math.isfinite(point.x) or not math.isfinite(point.y):
            raise HTTPException(status_code=422, detail=f"{label} 含非有限座標")
        if point.x > width_m or point.y > height_m:
            raise HTTPException(
                status_code=422,
                detail=f"{label} 座標超出鳥瞰圖範圍 0..{width_m:.2f} m × 0..{height_m:.2f} m",
            )


def _coords(points: list[AerialPoint], *, close: bool = False) -> list[tuple[float, float]]:
    result = [(float(point.x), float(point.y)) for point in points]
    if close and result and result[0] != result[-1]:
        result.append(result[0])
    return result


def _wkt(kind: str, points: list[AerialPoint]) -> str:
    values = _coords(points, close=kind == "POLYGON")
    body = ",".join(f"{x:.9f} {y:.9f}" for x, y in values)
    return f"POLYGON(({body}))" if kind == "POLYGON" else f"LINESTRING({body})"


def _coordinates(geometry: dict | str | None) -> list[list[float]]:
    if not geometry:
        return []
    value = json.loads(geometry) if isinstance(geometry, str) else geometry
    coordinates = value.get("coordinates", [])
    if value.get("type") == "Polygon":
        coordinates = coordinates[0] if coordinates else []
        if len(coordinates) > 1 and coordinates[0] == coordinates[-1]:
            coordinates = coordinates[:-1]
    return [[float(point[0]), float(point[1])] for point in coordinates]


def _road_lanes(cur, calibration_id: UUID) -> list[dict]:
    cur.execute(
        """
        SELECT lane_key,name,direction_key,sumo_lane_id,sort_order,
               ST_AsGeoJSON(polygon)::jsonb AS polygon,
               ST_AsGeoJSON(centerline)::jsonb AS centerline
        FROM core.road_lane_geometry
        WHERE calibration_id=%s ORDER BY sort_order,lane_key
        """,
        (calibration_id,),
    )
    return [
        {
            "key": row["lane_key"],
            "name": row["name"],
            "direction": row["direction_key"],
            "sumo_lane_id": row["sumo_lane_id"],
            "sort_order": row["sort_order"],
            "polygon": _coordinates(row["polygon"]),
            "centerline": _coordinates(row["centerline"]),
        }
        for row in cur.fetchall()
    ]


def _geometry_response(cur, geometry: dict) -> dict:
    lanes = _road_lanes(cur, geometry["calibration_id"])
    cur.execute(
        """
        SELECT id,line_key,name,line_type,direction_mode,ST_AsGeoJSON(line)::jsonb AS line
        FROM analysis.traffic_detection_line
        WHERE geometry_version_id=%s ORDER BY line_type,line_key
        """,
        (geometry["id"],),
    )
    lines = [
        {
            "id": row["id"],
            "key": row["line_key"],
            "name": row["name"],
            "type": row["line_type"],
            "direction": row["direction_mode"],
            "points": _coordinates(row["line"]),
        }
        for row in cur.fetchall()
    ]
    cur.execute(
        """
        SELECT id,area_key,name,area_type,ST_AsGeoJSON(polygon)::jsonb AS polygon
        FROM analysis.traffic_analysis_area
        WHERE geometry_version_id=%s ORDER BY area_type,area_key
        """,
        (geometry["id"],),
    )
    areas = [
        {
            "id": row["id"],
            "key": row["area_key"],
            "name": row["name"],
            "type": row["area_type"],
            "polygon": _coordinates(row["polygon"]),
        }
        for row in cur.fetchall()
    ]
    return {
        **geometry,
        "lanes": lanes,
        "detection_lines": lines,
        "areas": areas,
        "availability": {
            "formal_volume": any(line["type"] == "counting" for line in lines),
            "travel_time": any(line["type"] == "entry" for line in lines) and any(line["type"] == "exit" for line in lines),
            "queue": any(line["type"] == "stop" for line in lines) and any(area["type"] == "queue" for area in areas),
            "lane_flow": bool(lanes),
        },
    }


def _queue_observation_recalculation(
    cur,
    *,
    site_id: UUID,
    calibration_id: UUID,
    geometry_id: UUID,
) -> list[UUID]:
    cur.execute(
        """
        SELECT DISTINCT ON (run.id)
               run.id AS run_id,video.artifact_id AS source_video_artifact_id
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        WHERE project.site_id=%s
          AND run.calibration_id=%s
          AND run.status<>'approved'
          AND EXISTS (
              SELECT 1 FROM analysis.traffic_analysis_run AS traffic
              WHERE traffic.run_id=run.id AND traffic.status='succeeded'
          )
        ORDER BY run.id,video.id
        """,
        (site_id, calibration_id),
    )
    jobs = []
    for row in cur.fetchall():
        job_id = uuid4()
        cur.execute(
            """
            UPDATE core.processing_run
            SET status='processing',error_summary=NULL,finished_at=NULL,
                parameters=parameters || %s
            WHERE id=%s
            """,
            (
                Jsonb({
                    "force_observation_window_recalculation": True,
                    "observation_window_id": str(geometry_id),
                }),
                row["run_id"],
            ),
        )
        cur.execute(
            """
            INSERT INTO core.analysis_job (
                id,run_id,source_video_artifact_id,status,attempt,max_attempts,
                parameters,queued_at,started_at,finished_at,heartbeat_at,
                lease_expires_at,worker_id,error_summary,result_summary,updated_at
            ) VALUES (
                %s,%s,%s,'queued',0,3,%s,now(),NULL,NULL,NULL,NULL,NULL,NULL,'{}'::jsonb,now()
            )
            ON CONFLICT (run_id) DO UPDATE
            SET status='queued',attempt=0,max_attempts=3,
                parameters=excluded.parameters,queued_at=now(),started_at=NULL,
                finished_at=NULL,heartbeat_at=NULL,lease_expires_at=NULL,
                worker_id=NULL,error_summary=NULL,result_summary='{}'::jsonb,
                updated_at=now()
            WHERE core.analysis_job.status NOT IN ('queued','running')
            RETURNING id
            """,
            (
                job_id,
                row["run_id"],
                row["source_video_artifact_id"],
                Jsonb({
                    "mode": "observation_window_recalculation",
                    "observation_window_id": str(geometry_id),
                }),
            ),
        )
        queued = cur.fetchone()
        if queued:
            jobs.append(queued["id"])
            cur.execute("SELECT pg_notify('ssas_analysis_jobs', %s)", (str(queued["id"]),))
    return jobs


def register_traffic_routes(app, pool, current_user, site_row, audit_site) -> None:
    @app.get("/api/sites/{site_id}/traffic-geometry")
    def get_traffic_geometry(
        site_id: UUID,
        calibration_id: UUID | None = None,
        user: dict = Depends(current_user),
    ) -> dict:
        with pool.connection() as conn, conn.cursor() as cur:
            site = site_row(cur, user["id"], site_id)
            selected_calibration = calibration_id or site.get("calibration_id")
            if selected_calibration is None:
                return {"configured": False, "reason": "尚未建立座標轉換版本"}
            cur.execute(
                """
                SELECT aerial_grid_width,aerial_grid_height,grid_meters
                FROM core.calibration_version
                WHERE id=%s
                """,
                (selected_calibration,),
            )
            calibration = cur.fetchone() or {}
            cur.execute(
                """
                SELECT geometry.id,geometry.site_id,geometry.calibration_id,geometry.version,
                       geometry.name,geometry.status,geometry.coordinate_system,
                       geometry.direction_labels,geometry.parameters,geometry.created_at,
                       calibration.aerial_grid_width,calibration.aerial_grid_height,
                       calibration.grid_meters
                FROM analysis.traffic_geometry_version AS geometry
                JOIN core.calibration_version AS calibration ON calibration.id=geometry.calibration_id
                WHERE geometry.site_id=%s AND geometry.calibration_id=%s
                ORDER BY (geometry.status='active') DESC,geometry.version DESC LIMIT 1
                """,
                (site_id, selected_calibration),
            )
            geometry = cur.fetchone()
            if geometry is None:
                return {
                    "configured": False,
                    "calibration_id": selected_calibration,
                    "aerial_grid_width": calibration.get("aerial_grid_width"),
                    "aerial_grid_height": calibration.get("aerial_grid_height"),
                    "grid_meters": calibration.get("grid_meters"),
                    "lanes": _road_lanes(cur, selected_calibration),
                    "detection_lines": [],
                    "areas": [],
                    "parameters": {},
                    "reason": "尚未設定觀測窗口",
                }
            return {"configured": True, **_geometry_response(cur, geometry)}

    @app.put("/api/sites/{site_id}/traffic-geometry")
    def put_traffic_geometry(
        site_id: UUID,
        payload: TrafficGeometryRequest,
        request: Request,
        user: dict = Depends(current_user),
    ) -> dict:
        _unique_keys(payload.detection_lines, "偵測線")
        _unique_keys(payload.areas, "分析區域")
        direction_labels = {"up": "上行", "down": "下行"}
        if any(value >= 0 for value in payload.parameters.hard_braking_class_overrides_mps2.values()):
            raise HTTPException(status_code=422, detail="各車種急減速門檻必須小於 0")
        if any(value <= 0 for value in payload.parameters.hard_acceleration_class_overrides_mps2.values()):
            raise HTTPException(status_code=422, detail="各車種急加速門檻必須大於 0")
        counting_modes = [line.direction for line in payload.detection_lines if line.type == "counting"]
        if len(counting_modes) != len(set(counting_modes)):
            raise HTTPException(status_code=422, detail="同一計數方向只能有一條正式偵測線")

        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            site = site_row(cur, user["id"], site_id, lock=True)
            if site["membership_role"] not in {"owner", "admin", "analyst"}:
                raise HTTPException(status_code=403, detail="只有擁有者、管理員或分析人員可以設定分析幾何")
            calibration_id = payload.calibration_id or site.get("calibration_id")
            if calibration_id is None:
                raise HTTPException(status_code=422, detail="請先完成座標轉換")
            cur.execute(
                """
                SELECT calibration.aerial_grid_width,calibration.aerial_grid_height,
                       calibration.grid_meters
                FROM core.calibration_version AS calibration
                JOIN core.camera AS camera ON camera.id=calibration.camera_id
                WHERE calibration.id=%s AND camera.site_id=%s
                """,
                (calibration_id, site_id),
            )
            calibration = cur.fetchone()
            if not calibration or not calibration["aerial_grid_width"] or not calibration["aerial_grid_height"] or not calibration["grid_meters"]:
                raise HTTPException(status_code=422, detail="座標轉換缺少鳥瞰圖尺寸或比例")
            width_m = float(calibration["aerial_grid_width"]) * float(calibration["grid_meters"])
            height_m = float(calibration["aerial_grid_height"]) * float(calibration["grid_meters"])
            for line in payload.detection_lines:
                _check_points(line.points, width_m, height_m, line.name)
            for area in payload.areas:
                _check_points(area.polygon, width_m, height_m, area.name)

            cur.execute(
                """
                SELECT id
                FROM analysis.traffic_geometry_version
                WHERE site_id=%s AND calibration_id=%s
                ORDER BY (status='active') DESC,version DESC
                LIMIT 1 FOR UPDATE
                """,
                (site_id, calibration_id),
            )
            current_geometry = cur.fetchone()
            geometry_id = current_geometry["id"] if current_geometry else None
            cur.execute(
                "SELECT count(*)::integer AS lane_count FROM core.road_lane_geometry WHERE calibration_id=%s",
                (calibration_id,),
            )
            lane_count = cur.fetchone()["lane_count"]
            parameters = {
                **payload.parameters.model_dump(),
                "lane_count": lane_count,
                "detection_line_count": len(payload.detection_lines),
                "area_count": len(payload.areas),
            }
            if geometry_id:
                cur.execute(
                    """
                    UPDATE analysis.traffic_geometry_version
                    SET name=%s,status='active',direction_labels=%s,parameters=%s,activated_at=now()
                    WHERE id=%s
                    """,
                    (payload.name.strip(), Jsonb(direction_labels), Jsonb(parameters), geometry_id),
                )
                cur.execute("DELETE FROM analysis.traffic_detection_line WHERE geometry_version_id=%s", (geometry_id,))
                cur.execute("DELETE FROM analysis.traffic_analysis_area WHERE geometry_version_id=%s", (geometry_id,))
            else:
                cur.execute(
                    """
                    INSERT INTO analysis.traffic_geometry_version (
                        site_id,calibration_id,version,name,status,direction_labels,
                        parameters,created_by,activated_at
                    ) VALUES (%s,%s,1,%s,'active',%s,%s,%s,now())
                    RETURNING id
                    """,
                    (site_id,calibration_id,payload.name.strip(),Jsonb(direction_labels),Jsonb(parameters),user["id"]),
                )
                geometry_id = cur.fetchone()["id"]
            for line in payload.detection_lines:
                cur.execute(
                    """
                    INSERT INTO analysis.traffic_detection_line (
                        geometry_version_id,line_key,name,line_type,direction_mode,line
                    ) VALUES (%s,%s,%s,%s,%s,ST_GeomFromText(%s,0))
                    """,
                    (geometry_id, _key(line.key), line.name.strip(), line.type, line.direction, _wkt("LINESTRING", line.points)),
                )
            for area in payload.areas:
                cur.execute(
                    """
                    INSERT INTO analysis.traffic_analysis_area (
                        geometry_version_id,area_key,name,area_type,polygon
                    ) VALUES (%s,%s,%s,%s,ST_GeomFromText(%s,0))
                    """,
                    (geometry_id, _key(area.key), area.name.strip(), area.type, _wkt("POLYGON", area.polygon)),
                )
            stop_parameter_keys = (
                "stop_speed_mps",
                "minimum_stop_seconds",
                "stop_maximum_gap_seconds",
                "resume_speed_mps",
                "minimum_resume_seconds",
            )
            stop_parameters_complete = all(
                parameters.get(key) is not None for key in stop_parameter_keys
            )
            recalculation_jobs = (
                _queue_observation_recalculation(
                    cur,
                    site_id=site_id,
                    calibration_id=calibration_id,
                    geometry_id=geometry_id,
                )
                if stop_parameters_complete
                else []
            )
            audit_site(
                cur,
                request,
                user["id"],
                site["workspace_id"],
                "traffic.observation_window_saved",
                site_id,
                {
                    "geometry_version_id": str(geometry_id),
                    "calibration_id": str(calibration_id),
                    "lane_count": lane_count,
                    "detection_line_count": len(payload.detection_lines),
                    "area_count": len(payload.areas),
                    "recalculation_job_ids": [str(job_id) for job_id in recalculation_jobs],
                },
            )
            cur.execute(
                """
                SELECT geometry.id,geometry.site_id,geometry.calibration_id,geometry.version,
                       geometry.name,geometry.status,geometry.coordinate_system,
                       geometry.direction_labels,geometry.parameters,geometry.created_at,
                       calibration.aerial_grid_width,calibration.aerial_grid_height,
                       calibration.grid_meters
                FROM analysis.traffic_geometry_version AS geometry
                JOIN core.calibration_version AS calibration ON calibration.id=geometry.calibration_id
                WHERE geometry.id=%s
                """,
                (geometry_id,),
            )
            return {
                "configured": True,
                **_geometry_response(cur, cur.fetchone()),
                "recalculation": {
                    "status": "queued" if recalculation_jobs else (
                        "not_required" if stop_parameters_complete else "waiting_for_stop_parameters"
                    ),
                    "run_count": len(recalculation_jobs),
                    "job_ids": recalculation_jobs,
                },
            }

    @app.get("/api/runs/{run_id}/traffic-analysis")
    def get_traffic_analysis(
        run_id: UUID,
        bucket_seconds: int = Query(default=300),
        user: dict = Depends(current_user),
    ) -> dict:
        if bucket_seconds not in {60, 300, 900}:
            raise HTTPException(status_code=422, detail="bucket_seconds 必須是 60、300 或 900")
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT traffic.id,traffic.run_id,traffic.kinematics_run_id,
                       traffic.physical_kinematics_run_id,traffic.sumo_run_id,
                       traffic.geometry_version_id,traffic.version,traffic.status,
                       traffic.source_signature,traffic.parameters,traffic.availability,
                       traffic.summary,traffic.started_at,traffic.finished_at,
                       processing.status AS processing_status,processing.calibration_id,
                       project.id AS project_id,
                       project.name AS project_name,site.id AS site_id,site.name AS site_name
                FROM analysis.traffic_analysis_run AS traffic
                JOIN core.processing_run AS processing ON processing.id=traffic.run_id
                JOIN core.project AS project ON project.id=processing.project_id
                JOIN core.site AS site ON site.id=project.site_id
                JOIN iam.workspace_member AS member ON member.workspace_id=site.workspace_id
                WHERE traffic.run_id=%s AND traffic.status='succeeded' AND member.user_id=%s
                ORDER BY traffic.version DESC LIMIT 1
                """,
                (run_id, user["id"]),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(status_code=404, detail="此 Run 尚未建立交通運行彙總")
            cur.execute(
                """
                SELECT parameters
                FROM analysis.traffic_geometry_version
                WHERE site_id=%s AND calibration_id=%s
                LIMIT 1
                """,
                (analysis["site_id"], analysis["calibration_id"]),
            )
            current_window = cur.fetchone() or {}
            current_parameters = current_window.get("parameters") or {}
            required_stop_parameters = (
                "stop_speed_mps",
                "minimum_stop_seconds",
                "stop_maximum_gap_seconds",
                "resume_speed_mps",
                "minimum_resume_seconds",
            )
            stop_configuration_complete = all(
                current_parameters.get(key) is not None for key in required_stop_parameters
            )
            result_parameters = analysis.get("parameters") or {}
            stop_result_is_current = stop_configuration_complete and all(
                result_parameters.get(key) == current_parameters.get(key)
                for key in required_stop_parameters
            )
            availability = dict(analysis.get("availability") or {})
            availability["stop_and_go"] = stop_result_is_current
            summary = dict(analysis.get("summary") or {})
            if not stop_result_is_current:
                unavailable_reason = (
                    "尚未設定完整停走判定參數"
                    if not stop_configuration_complete
                    else "停走判定參數已更新，尚未重新分析"
                )
                summary["stops"] = {
                    "configured": False,
                    "unavailable_reason": unavailable_reason,
                    "stop_speed_mps": None,
                    "minimum_stop_seconds": None,
                    "stop_maximum_gap_seconds": None,
                    "resume_speed_mps": None,
                    "minimum_resume_seconds": None,
                    "moving_time_seconds": None,
                    "stopped_time_seconds": None,
                    "stop_episode_count": None,
                    "stop_go_count": None,
                    "classified_trip_stop_count": None,
                    "long_dwell_non_traffic_count": None,
                }
            analysis = {
                **analysis,
                "availability": availability,
                "summary": summary,
                "stop_configuration": {
                    "configured": stop_configuration_complete,
                    "result_is_current": stop_result_is_current,
                    "required_parameters": list(required_stop_parameters),
                },
            }
            cur.execute(
                """
                SELECT interval_start_seconds,interval_end_seconds,observed_vehicle_count,
                       crossing_count,cumulative_crossing_count,mean_speed_mps,median_speed_mps,
                       p85_speed_mps,min_speed_mps,max_speed_mps,mean_acceleration_mps2,
                       hard_braking_event_count,hard_acceleration_event_count
                FROM analysis.traffic_interval_summary
                WHERE traffic_analysis_run_id=%s AND bucket_seconds=%s
                  AND direction_key IS NULL AND class_id IS NULL AND lane_id IS NULL
                ORDER BY interval_start_seconds
                """,
                (analysis["id"], bucket_seconds),
            )
            intervals = cur.fetchall()
            cur.execute(
                """
                SELECT interval_start_seconds,interval_end_seconds,class_id,
                       observed_vehicle_count,crossing_count
                FROM analysis.traffic_interval_summary
                WHERE traffic_analysis_run_id=%s AND bucket_seconds=%s
                  AND direction_key IS NULL AND class_id IS NOT NULL AND lane_id IS NULL
                ORDER BY interval_start_seconds,class_id
                """,
                (analysis["id"], bucket_seconds),
            )
            class_intervals = cur.fetchall()
            cur.execute(
                """
                SELECT cell_size_m,cell_x,cell_y,sample_count,exposure_seconds,
                       distance_traveled_m,mean_speed_time_weighted_mps,
                       mean_speed_distance_weighted_mps,mean_acceleration_time_weighted_mps2,
                       stopped_exposure_seconds
                FROM analysis.traffic_spatial_cell
                WHERE traffic_analysis_run_id=%s AND class_id=-1 AND direction_key=''
                ORDER BY cell_y,cell_x
                """,
                (analysis["id"],),
            )
            cells = cur.fetchall()
            event_details = {}
            for event_type, table_name, peak_column in (
                ("hard_braking", "hard_braking_event", "minimum_acceleration_mps2"),
                ("hard_acceleration", "hard_acceleration_event", "maximum_acceleration_mps2"),
            ):
                cur.execute(
                    f"""
                    SELECT event.id,event.vehicle_id,event.class_id,
                           event.begin_frame,event.critical_frame,event.end_frame,
                           event.begin_time_seconds,event.critical_time_seconds,
                           event.end_time_seconds,event.duration_seconds,
                           event.threshold_mps2,event.{peak_column} AS peak_acceleration_mps2,
                           event.mean_acceleration_mps2,event.aerial_x_m,event.aerial_y_m,
                           event.direction_key,event.lane_id,event.quality_flags,
                           COALESCE(physical.speed_mps,legacy.speed_mps) AS critical_speed_mps,
                           COALESCE(physical.derivative_valid,legacy.speed_valid,false) AS speed_valid
                    FROM analysis.{table_name} AS event
                    LEFT JOIN tracking.physical_kinematics_sample AS physical
                      ON physical.physical_kinematics_run_id=%s
                     AND physical.vehicle_id=event.vehicle_id
                     AND physical.frame_number=event.critical_frame
                    LEFT JOIN analysis.kinematics_sample AS legacy
                      ON legacy.kinematics_run_id=%s
                     AND legacy.vehicle_id=event.vehicle_id
                     AND legacy.frame_number=event.critical_frame
                    WHERE event.traffic_analysis_run_id=%s
                    ORDER BY event.critical_time_seconds,event.vehicle_id,event.id
                    """,
                    (
                        analysis["physical_kinematics_run_id"],
                        analysis["kinematics_run_id"],
                        analysis["id"],
                    ),
                )
                event_details[event_type] = cur.fetchall()
            return {
                "analysis": analysis,
                "bucket_seconds": bucket_seconds,
                "intervals": intervals,
                "class_intervals": class_intervals,
                "spatial_cells": cells,
                "event_details": event_details,
            }
