"""API for versioned road-section conflict results and manual QA review."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from .conflict_point import (
    DEFAULT_CONFLICT_POINT_TOLERANCE_M,
    observed_conflict_point,
)
from .conflict_description import refresh_qa_lines

CONFLICT_POINT_TOLERANCE_M = DEFAULT_CONFLICT_POINT_TOLERANCE_M
CONFLICT_POINT_WINDOW_SECONDS = 3.0
CONFLICT_ZONE_GEOMETRY_KINDS = {
    "transverse_conflict_zone",
    "shared_corridor_zone",
}
CONFLICT_ZONE_MEASUREMENT_STATUSES = {
    "stable",
    "boundary_sensitive",
    "precision_unvalidated",
}


class ConflictQaReviewRequest(BaseModel):
    qa_status: Literal["approved", "rejected", "needs_review"]
    note: str | None = Field(default=None, max_length=1000)


QA_DECISION = {
    "approved": "approved",
    "rejected": "rejected",
    "needs_review": "changes_requested",
}


def _qa_decision(qa_status: str) -> str:
    try:
        return QA_DECISION[qa_status]
    except KeyError:
        raise ValueError(f"unsupported conflict QA status: {qa_status}") from None


def _client_ip(request: Request) -> str | None:
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else None


def _load_qa_reviews(cur, event_id: UUID) -> list[dict]:
    cur.execute(
        """
        SELECT task.id AS task_id,task.status AS task_status,
               decision.id AS decision_id,decision.decision,decision.reason,
               decision.details,decision.reviewer_id,decision.reviewed_at,
               reviewer.display_name AS reviewer_name
        FROM review.review_task AS task
        JOIN review.review_decision AS decision ON decision.task_id=task.id
        LEFT JOIN iam.app_user AS reviewer ON reviewer.id=decision.reviewer_id
        WHERE task.object_type='conflict' AND task.object_id=%s
        ORDER BY decision.reviewed_at DESC,decision.id DESC
        """,
        (event_id,),
    )
    return cur.fetchall()


def _event_select() -> str:
    return """
        SELECT event.id,event.event_type,event.encounter_type,
               event.begin_time_seconds,event.critical_time_seconds,
               event.end_time_seconds,event.severity,event.qa_status,
               event.source_system,event.metadata,event.calculation_description,
               ST_X(event.aerial_position) AS aerial_x,
               ST_Y(event.aerial_position) AS aerial_y,
               ST_Y(event.geographic_position) AS latitude,
               ST_X(event.geographic_position) AS longitude,
               ego_state.class_id AS ego_class_id,
               ego_state.vx_mps AS ego_vx_mps,
               ego_state.vy_mps AS ego_vy_mps,
               COALESCE(participants.items,'[]'::jsonb) AS participants,
               COALESCE(metrics.items,'{}'::jsonb) AS metrics
        FROM analysis.conflict_event AS event
        LEFT JOIN LATERAL (
            SELECT track.class_id,kinematics.vx_mps,kinematics.vy_mps
            FROM analysis.conflict_participant AS ego
            JOIN analysis.conflict_analysis_run AS conflict
              ON conflict.id=event.conflict_analysis_run_id
            JOIN tracking.normalized_track AS track
              ON track.run_id=ego.run_id AND track.vehicle_id=ego.vehicle_id
            LEFT JOIN analysis.kinematics_sample AS kinematics
              ON kinematics.kinematics_run_id=conflict.kinematics_run_id
             AND kinematics.vehicle_id=ego.vehicle_id
             AND kinematics.frame_number=(event.metadata->>'critical_frame')::bigint
            WHERE ego.event_id=event.id AND ego.role='ego'
            ORDER BY ego.participant_order
            LIMIT 1
        ) AS ego_state ON true
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'vehicle_id',participant.vehicle_id,
                    'role',participant.role,
                    'participant_order',participant.participant_order
                ) ORDER BY participant.participant_order,participant.vehicle_id
            ) AS items
            FROM analysis.conflict_participant AS participant
            WHERE participant.event_id=event.id
        ) AS participants ON true
        LEFT JOIN LATERAL (
            SELECT jsonb_object_agg(
                latest.code,
                jsonb_build_object(
                    'value',latest.value,
                    'unit',latest.unit,
                    'aggregation',latest.aggregation,
                    'value_time_seconds',latest.value_time_seconds,
                    'quality_flags',latest.quality_flags,
                    'calculation_description',latest.calculation_description,
                    'calculation_inputs',latest.calculation_inputs
                )
            ) AS items
            FROM (
                SELECT DISTINCT ON (definition.code)
                       definition.code,definition.unit,metric.value,
                       metric.aggregation,metric.value_time_seconds,
                       metric.quality_flags,metric.calculation_description,
                       metric.calculation_inputs
                FROM analysis.conflict_metric_value AS metric
                JOIN analysis.metric_version AS version
                  ON version.id=metric.metric_version_id
                JOIN analysis.metric_definition AS definition
                  ON definition.id=version.metric_definition_id
                WHERE metric.event_id=event.id
                ORDER BY definition.code,version.effective_from DESC NULLS LAST,
                         version.id DESC
            ) AS latest
        ) AS metrics ON true
    """


def _normalise_event(row: dict) -> dict:
    metadata = row.get("metadata") or {}
    aerial_x, aerial_y = row.get("aerial_x"), row.get("aerial_y")
    return {
        "id": row["id"],
        "event_type": row["event_type"],
        "encounter_type": row["encounter_type"],
        "begin_time_seconds": row["begin_time_seconds"],
        "critical_time_seconds": row["critical_time_seconds"],
        "end_time_seconds": row["end_time_seconds"],
        "begin_frame": metadata.get("begin_frame"),
        "critical_frame": metadata.get("critical_frame"),
        "end_frame": metadata.get("end_frame"),
        "duration_seconds": metadata.get("duration_seconds"),
        "severity": row["severity"],
        "qa_status": row["qa_status"],
        "source_system": row["source_system"],
        "quality_flags": metadata.get("quality_flags") or [],
        "calculation_description": row.get("calculation_description"),
        "lane_ids": metadata.get("lane_ids") or [],
        "pet_applicability": metadata.get("pet_applicability"),
        "position": {
            "aerial": {"x": aerial_x, "y": aerial_y},
            "geographic": {"lat": row["latitude"], "lon": row["longitude"]},
        },
        "participants": row.get("participants") or [],
        "metrics": row.get("metrics") or {},
    }


def _validate_conflict_point(
    seed: dict,
    trajectories: dict,
    *,
    tolerance_m: float = CONFLICT_POINT_TOLERANCE_M,
) -> dict:
    x = seed.get("aerial_x")
    y = seed.get("aerial_y")
    if x is None or y is None or len(trajectories) < 2:
        return {
            "valid": False,
            "method": "observed_vehicle_center_shared_location_v4",
            "reason": "missing_seed_or_participant_trajectory",
            "tolerance_m": tolerance_m,
        }
    tracks = list(trajectories.values())
    return observed_conflict_point(
        (float(x), float(y)),
        tracks[0],
        tracks[1],
        tolerance_m=tolerance_m,
    )


def _event_filter_clauses(
    analysis_id: UUID,
    *,
    severity: str | None,
    qa_status: str | None,
    encounter_type: str | None,
) -> tuple[list[str], list[object]]:
    clauses = ["event.conflict_analysis_run_id=%s"]
    parameters: list[object] = [analysis_id]
    for column, value in (
        ("event.severity", severity),
        ("event.encounter_type", encounter_type),
    ):
        if value:
            clauses.append(f"{column}=%s")
            parameters.append(value)
    if qa_status:
        clauses.append("event.qa_status=%s")
        parameters.append(qa_status)
    else:
        clauses.append("event.qa_status<>'rejected'")
    return clauses, parameters


def _conflict_zone_filter_clauses(
    conflict_zone_run_id: UUID,
    *,
    zone_number: int | None,
    vehicle_id: int | None,
    geometry_kind: str | None,
    measurement_status: str | None,
) -> tuple[list[str], list[object]]:
    clauses = ["zone.conflict_zone_run_id=%s"]
    parameters: list[object] = [conflict_zone_run_id]
    for column, value in (
        ("zone.zone_number", zone_number),
        ("zone.geometry_kind", geometry_kind),
        ("zone.measurement_status", measurement_status),
    ):
        if value is not None:
            clauses.append(f"{column}=%s")
            parameters.append(value)
    if vehicle_id is not None:
        clauses.append(
            "EXISTS ("
            "SELECT 1 FROM analysis.conflict_zone_observation AS vehicle_observation "
            "WHERE vehicle_observation.conflict_zone_id=zone.id "
            "AND (vehicle_observation.vehicle_1_id=%s "
            "OR vehicle_observation.vehicle_2_id=%s))"
        )
        parameters.extend([vehicle_id, vehicle_id])
    return clauses, parameters


def _matches_event_filters(
    event: dict,
    *,
    severity: str | None,
    qa_status: str | None,
    encounter_type: str | None,
) -> bool:
    if severity and event.get("severity") != severity:
        return False
    if encounter_type and event.get("encounter_type") != encounter_type:
        return False
    if qa_status:
        return event.get("qa_status") == qa_status
    return event.get("qa_status") != "rejected"


def _conflict_totals(points: list[dict]) -> dict[str, int]:
    valid = [point for point in points if point.get("conflict_point", {}).get("valid")]
    rejected = [point for point in points if point.get("qa_status") == "rejected"]
    rejected_valid = [point for point in valid if point.get("qa_status") == "rejected"]
    return {
        "candidate_total": len(points),
        "geometry_valid_total": len(valid),
        "rejected_total": len(rejected),
        "rejected_valid_total": len(rejected_valid),
        "effective_total": len(valid) - len(rejected_valid),
    }


def _uses_predicted_collision_positions(analysis: dict) -> bool:
    parameters = analysis.get("parameters") or {}
    if parameters.get("conflict_point_method"):
        return False
    return parameters.get("position_semantics") == "predicted_collision_position"


def _predicted_collision_point(point: dict) -> dict:
    x, y = point.get("aerial_x"), point.get("aerial_y")
    return {
        "valid": None,
        "method": "fhwa_predicted_collision_position_v1",
        "reason": "predicted_position_is_not_an_observed_conflict_point",
        "x": x,
        "y": y,
    }


def _published_conflict_point(point: dict) -> dict | None:
    """Return the immutable geometry result stored by conflict publication."""
    metadata = point.get("metadata") or {}
    result = metadata.get("conflict_point_geometry")
    if not isinstance(result, dict) or "valid" not in result:
        return None
    return result


def _review_geometry_valid(
    event: dict,
    analysis: dict,
    trajectories: dict | None = None,
) -> bool:
    """Resolve QA geometry exclusively from the Conflict Point stage.

    PET has its own occupancy-applicability flag.  Even if a caller happens to
    attach a PET ``geometry_valid`` value to ``event``, it must never affect
    Conflict Point QA text or totals.
    """
    if _uses_predicted_collision_positions(analysis):
        return False
    published = _published_conflict_point(event)
    if published is not None:
        return published.get("valid") is True
    fallback = _validate_conflict_point(
        event,
        trajectories or {},
        tolerance_m=float(
            (analysis.get("parameters") or {}).get(
                "conflict_point_tolerance_m",
                CONFLICT_POINT_TOLERANCE_M,
            )
        ),
    )
    return fallback.get("valid") is True


def _physical_kinematics_run_id(analysis: dict) -> str | None:
    parameters = analysis.get("parameters") or {}
    value = parameters.get("physical_kinematics_run_id")
    return str(value) if value else None


def _load_conflict_point_trajectories(cur, analysis: dict, event_ids) -> dict:
    if not event_ids:
        return {}
    physical_run_id = _physical_kinematics_run_id(analysis)
    if physical_run_id:
        cur.execute(
            """
            SELECT event.id AS event_id,participant.vehicle_id,
                   participant.participant_order,
                   kinematics.physical_time_seconds AS time_seconds,
                   kinematics.center_x_m AS x,
                   kinematics.center_y_m AS y
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS participant
              ON participant.event_id=event.id
            JOIN tracking.physical_kinematics_sample AS kinematics
              ON kinematics.physical_kinematics_run_id=%s
             AND kinematics.vehicle_id=participant.vehicle_id
            WHERE event.id=ANY(%s)
              AND kinematics.physical_time_seconds BETWEEN
                  GREATEST(0.0,event.begin_time_seconds-%s)
                  AND event.end_time_seconds+%s
            ORDER BY event.id,participant.participant_order,
                     kinematics.physical_time_seconds,kinematics.frame_number
            """,
            (
                physical_run_id,
                list(event_ids),
                CONFLICT_POINT_WINDOW_SECONDS,
                CONFLICT_POINT_WINDOW_SECONDS,
            ),
        )
    else:
        cur.execute(
            """
            SELECT event.id AS event_id,participant.vehicle_id,
                   participant.participant_order,kinematics.time_seconds,
                   kinematics.x_smooth_m AS x,kinematics.y_smooth_m AS y
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS participant
              ON participant.event_id=event.id
            JOIN analysis.kinematics_sample AS kinematics
              ON kinematics.kinematics_run_id=%s
             AND kinematics.run_id=participant.run_id
             AND kinematics.vehicle_id=participant.vehicle_id
            WHERE event.id=ANY(%s)
              AND kinematics.time_seconds BETWEEN
                  GREATEST(0.0,event.begin_time_seconds-%s)
                  AND event.end_time_seconds+%s
            ORDER BY event.id,participant.participant_order,
                     kinematics.time_seconds,kinematics.frame_number
            """,
            (
                analysis.get("kinematics_run_id"),
                list(event_ids),
                CONFLICT_POINT_WINDOW_SECONDS,
                CONFLICT_POINT_WINDOW_SECONDS,
            ),
        )
    result: dict = {}
    for sample in cur.fetchall():
        event_tracks = result.setdefault(sample["event_id"], {})
        vehicle_samples = event_tracks.setdefault(str(sample["vehicle_id"]), [])
        vehicle_samples.append({
            "time_seconds": sample["time_seconds"],
            "x": sample["x"],
            "y": sample["y"],
        })
    return result


def register_conflict_routes(app, pool, current_user, authorized_run) -> None:
    @app.get("/api/runs/{run_id}/conflict-zones")
    def list_conflict_zones(
        run_id: UUID,
        user: dict = Depends(current_user),
        zone_number: int | None = Query(default=None, ge=1),
        vehicle_id: int | None = Query(default=None, ge=0),
        geometry_kind: str | None = Query(default=None, max_length=80),
        measurement_status: str | None = Query(default=None, max_length=80),
        limit: int = Query(default=10, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        if (
            geometry_kind is not None
            and geometry_kind not in CONFLICT_ZONE_GEOMETRY_KINDS
        ):
            raise HTTPException(status_code=422, detail="不支援的 Conflict Zone 類型")
        if (
            measurement_status is not None
            and measurement_status not in CONFLICT_ZONE_MEASUREMENT_STATUSES
        ):
            raise HTTPException(status_code=422, detail="不支援的 Conflict Zone 量測狀態")

        with pool.connection() as conn, conn.cursor() as cur:
            run = authorized_run(cur, user["id"], run_id)
            cur.execute(
                """
                SELECT zone_run.id,zone_run.run_id,zone_run.physical_track_run_id,
                       zone_run.physical_kinematics_run_id,zone_run.version,
                       zone_run.status,zone_run.method,zone_run.source_signature,
                       zone_run.parameters,zone_run.summary,zone_run.started_at,
                       zone_run.finished_at,
                       calibration.aerial_grid_width,calibration.aerial_grid_height,
                       calibration.grid_meters
                FROM analysis.conflict_zone_run AS zone_run
                JOIN core.processing_run AS processing ON processing.id=zone_run.run_id
                LEFT JOIN core.calibration_version AS calibration
                  ON calibration.id=processing.calibration_id
                WHERE zone_run.run_id=%s AND zone_run.status='succeeded'
                ORDER BY zone_run.finished_at DESC NULLS LAST,zone_run.id DESC
                LIMIT 1
                """,
                (run_id,),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(
                    status_code=404,
                    detail="此 Run 尚未建立 TTC 前置 Conflict Zones",
                )

            clauses, parameters = _conflict_zone_filter_clauses(
                analysis["id"],
                zone_number=zone_number,
                vehicle_id=vehicle_id,
                geometry_kind=geometry_kind,
                measurement_status=measurement_status,
            )
            where_sql = " AND ".join(clauses)

            cur.execute(
                """
                SELECT count(*)::integer AS conflict_zone_count,
                       count(*) FILTER (
                           WHERE geometry_kind='shared_corridor_zone'
                       )::integer AS shared_corridor_zone_count,
                       count(*) FILTER (
                           WHERE geometry_kind='transverse_conflict_zone'
                       )::integer AS transverse_conflict_zone_count,
                       count(*) FILTER (
                           WHERE measurement_status='stable'
                       )::integer AS stable_count,
                       count(*) FILTER (
                           WHERE measurement_status='boundary_sensitive'
                       )::integer AS boundary_sensitive_count,
                       count(*) FILTER (
                           WHERE measurement_status='precision_unvalidated'
                       )::integer AS precision_unvalidated_count
                FROM analysis.conflict_zone
                WHERE conflict_zone_run_id=%s
                """,
                (analysis["id"],),
            )
            totals = cur.fetchone()
            cur.execute(
                """
                SELECT count(*)::integer AS pair_observation_count
                FROM analysis.conflict_zone_observation AS observation
                JOIN analysis.conflict_zone AS zone
                  ON zone.id=observation.conflict_zone_id
                WHERE zone.conflict_zone_run_id=%s
                """,
                (analysis["id"],),
            )
            totals |= cur.fetchone()

            cur.execute(
                f"SELECT count(*)::integer AS total "
                f"FROM analysis.conflict_zone AS zone WHERE {where_sql}",
                parameters,
            )
            filtered_total = int(cur.fetchone()["total"] or 0)

            cur.execute(
                f"""
                SELECT zone.id,zone.zone_number,zone.geometry_kind,
                       ST_X(zone.representative_position) AS aerial_x,
                       ST_Y(zone.representative_position) AS aerial_y,
                       zone.precision_radius_m,zone.support_pair_count,
                       zone.measurement_status
                FROM analysis.conflict_zone AS zone
                WHERE {where_sql}
                ORDER BY zone.zone_number,zone.id
                """,
                parameters,
            )
            map_points = cur.fetchall()

            cur.execute(
                f"""
                SELECT zone.id,zone.zone_number,zone.geometry_kind,
                       ST_X(zone.representative_position) AS aerial_x,
                       ST_Y(zone.representative_position) AS aerial_y,
                       zone.precision_radius_m,zone.support_pair_count,
                       zone.measurement_status,zone.evidence,
                       COALESCE(observations.items,'[]'::jsonb) AS observations,
                       COALESCE(ttc_events.items,'[]'::jsonb) AS ttc_events
                FROM analysis.conflict_zone AS zone
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'id',observation.id,
                            'vehicle_1_id',observation.vehicle_1_id,
                            'vehicle_2_id',observation.vehicle_2_id,
                            'aerial_x',ST_X(observation.representative_position),
                            'aerial_y',ST_Y(observation.representative_position),
                            'path_separation_m',observation.path_separation_m,
                            'vehicle_1_arrival_time_seconds',
                                observation.vehicle_1_arrival_time_seconds,
                            'vehicle_2_arrival_time_seconds',
                                observation.vehicle_2_arrival_time_seconds,
                            'arrival_time_gap_seconds',
                                observation.arrival_time_gap_seconds,
                            'segment_angle_degrees',observation.segment_angle_degrees,
                            'exact_path_intersection',observation.exact_path_intersection,
                            'measurement_status',observation.measurement_status,
                            'evidence',observation.evidence
                        ) ORDER BY observation.arrival_time_gap_seconds,
                                   observation.vehicle_1_id,
                                   observation.vehicle_2_id
                    ) AS items
                    FROM analysis.conflict_zone_observation AS observation
                    WHERE observation.conflict_zone_id=zone.id
                ) AS observations ON true
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'id',event.id,
                            'critical_time_seconds',event.critical_time_seconds,
                            'severity',event.severity,
                            'qa_status',event.qa_status,
                            'ttc_seconds',ttc.value
                        ) ORDER BY event.critical_time_seconds,event.id
                    ) AS items
                    FROM analysis.conflict_event AS event
                    JOIN analysis.conflict_analysis_run AS conflict
                      ON conflict.id=event.conflict_analysis_run_id
                    LEFT JOIN LATERAL (
                        SELECT metric.value
                        FROM analysis.conflict_metric_value AS metric
                        JOIN analysis.metric_version AS version
                          ON version.id=metric.metric_version_id
                        JOIN analysis.metric_definition AS definition
                          ON definition.id=version.metric_definition_id
                        WHERE metric.event_id=event.id AND definition.code='TTC'
                        ORDER BY version.effective_from DESC NULLS LAST,
                                 version.id DESC
                        LIMIT 1
                    ) AS ttc ON true
                    WHERE conflict.run_id=%s AND conflict.status='succeeded'
                      AND event.metadata->'conflict_point_geometry'
                              ->>'conflict_zone_id'=zone.id::text
                ) AS ttc_events ON true
                WHERE {where_sql}
                ORDER BY zone.zone_number,zone.id
                LIMIT %s OFFSET %s
                """,
                [analysis["run_id"], *parameters, limit, offset],
            )
            items = cur.fetchall()

            width = analysis.pop("aerial_grid_width")
            height = analysis.pop("aerial_grid_height")
            grid = analysis.pop("grid_meters")
            analysis["coordinate_bounds"] = {
                "min_x": 0.0,
                "min_y": 0.0,
                "max_x": float(width * grid)
                if width is not None and grid is not None
                else None,
                "max_y": float(height * grid)
                if height is not None and grid is not None
                else None,
            }
            analysis["summary"] = {
                **(analysis.get("summary") or {}),
                **totals,
            }
            return {
                "run": run,
                "analysis": analysis,
                "summary": totals,
                "query": {
                    "zone_number": zone_number,
                    "vehicle_id": vehicle_id,
                    "geometry_kind": geometry_kind,
                    "measurement_status": measurement_status,
                },
                "items": items,
                "map_points": map_points,
                "total": filtered_total,
                "limit": limit,
                "offset": offset,
            }

    @app.get("/api/runs/{run_id}/conflicts")
    def list_conflicts(
        run_id: UUID,
        user: dict = Depends(current_user),
        severity: str | None = Query(default=None, max_length=40),
        qa_status: str | None = Query(default=None, max_length=40),
        encounter_type: str | None = Query(default=None, max_length=80),
        limit: int = Query(default=8, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        with pool.connection() as conn, conn.cursor() as cur:
            run = authorized_run(cur, user["id"], run_id)
            cur.execute(
                """
                SELECT conflict.id,conflict.run_id,conflict.sumo_run_id,
                       conflict.kinematics_run_id,conflict.version,conflict.status,
                       conflict.parameters,conflict.summary,conflict.source_signature,
                       conflict.started_at,conflict.finished_at,
                       calibration.aerial_grid_width,calibration.aerial_grid_height,
                       calibration.grid_meters
                FROM analysis.conflict_analysis_run AS conflict
                JOIN core.processing_run AS processing ON processing.id=conflict.run_id
                LEFT JOIN core.calibration_version AS calibration
                  ON calibration.id=processing.calibration_id
                WHERE conflict.run_id=%s AND conflict.status='succeeded'
                ORDER BY conflict.version DESC LIMIT 1
                """,
                (run_id,),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(status_code=404, detail="此 Run 尚未建立安全衝突分析")

            clauses, parameters = _event_filter_clauses(
                analysis["id"],
                severity=severity,
                qa_status=qa_status,
                encounter_type=encounter_type,
            )
            where_sql = " AND ".join(clauses)

            cur.execute(f"SELECT count(*)::integer AS total FROM analysis.conflict_event AS event WHERE {where_sql}", parameters)
            total = cur.fetchone()["total"]
            cur.execute(
                _event_select() + f" WHERE {where_sql} ORDER BY event.critical_time_seconds,event.id LIMIT %s OFFSET %s",
                [*parameters, limit, offset],
            )
            items = [_normalise_event(row) for row in cur.fetchall()]
            cur.execute(
                """
                SELECT event.id,event.critical_time_seconds,event.severity,event.qa_status,
                       event.encounter_type,event.metadata,
                       ST_X(event.aerial_position) AS aerial_x,
                       ST_Y(event.aerial_position) AS aerial_y
                FROM analysis.conflict_event AS event
                WHERE event.conflict_analysis_run_id=%s
                ORDER BY event.critical_time_seconds,event.id
                """,
                (analysis["id"],),
            )
            all_map_points = []
            raw_points = cur.fetchall()
            geometry_tolerance_m = float(
                (analysis.get("parameters") or {}).get(
                    "conflict_point_tolerance_m",
                    CONFLICT_POINT_TOLERANCE_M,
                )
            )
            predicted_positions = _uses_predicted_collision_positions(analysis)
            fallback_event_ids = [
                point["id"]
                for point in raw_points
                if not predicted_positions and _published_conflict_point(point) is None
            ]
            trajectories = _load_conflict_point_trajectories(
                cur,
                analysis,
                fallback_event_ids,
            )
            for point in raw_points:
                conflict_point = (
                    _predicted_collision_point(point)
                    if predicted_positions
                    else (
                        _published_conflict_point(point)
                        or _validate_conflict_point(
                            point,
                            trajectories.get(point["id"], {}),
                            tolerance_m=geometry_tolerance_m,
                        )
                    )
                )
                point["conflict_point"] = conflict_point
                if predicted_positions or conflict_point.get("valid"):
                    point["aerial_x"] = conflict_point["x"]
                    point["aerial_y"] = conflict_point["y"]
                else:
                    point["aerial_x"] = None
                    point["aerial_y"] = None
                all_map_points.append(point)

            totals = (
                {
                    "candidate_total": len(all_map_points),
                    "geometry_valid_total": 0,
                    "rejected_total": sum(point.get("qa_status") == "rejected" for point in all_map_points),
                    "rejected_valid_total": 0,
                    "effective_total": sum(point.get("qa_status") != "rejected" for point in all_map_points),
                }
                if predicted_positions
                else _conflict_totals(all_map_points)
            )
            map_points = [
                point
                for point in all_map_points
                if _matches_event_filters(
                    point,
                    severity=severity,
                    qa_status=qa_status,
                    encounter_type=encounter_type,
                )
            ]
            analysis["summary"] = {
                **(analysis.get("summary") or {}),
                **totals,
            }

            width = analysis.get("aerial_grid_width")
            height = analysis.get("aerial_grid_height")
            grid = analysis.get("grid_meters")
            analysis["coordinate_bounds"] = {
                "min_x": 0.0,
                "min_y": 0.0,
                "max_x": float(width * grid) if width is not None and grid is not None else None,
                "max_y": float(height * grid) if height is not None and grid is not None else None,
            }
            return {
                "run": run,
                "analysis": analysis,
                "items": items,
                "map_points": map_points,
                **totals,
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    @app.patch("/api/runs/{run_id}/conflicts/{event_id}/qa")
    def review_conflict(
        run_id: UUID,
        event_id: UUID,
        payload: ConflictQaReviewRequest,
        request: Request,
        user: dict = Depends(current_user),
    ) -> dict:
        note = payload.note.strip() if payload.note else None
        note = note or None
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            run = authorized_run(cur, user["id"], run_id)
            if run.get("membership_role") not in {
                "owner",
                "admin",
                "analyst",
                "reviewer",
            }:
                raise HTTPException(status_code=403, detail="您沒有審查安全衝突的權限")
            cur.execute(
                """
                SELECT id,kinematics_run_id,parameters
                FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (run_id,),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(status_code=404, detail="此 Run 尚未建立安全衝突分析")
            cur.execute(
                """
                SELECT event.id,event.qa_status,event.calculation_description,
                       event.metadata,
                       ST_X(event.aerial_position) AS aerial_x,
                       ST_Y(event.aerial_position) AS aerial_y
                FROM analysis.conflict_event AS event
                WHERE event.conflict_analysis_run_id=%s AND event.id=%s
                FOR UPDATE
                """,
                (analysis["id"], event_id),
            )
            event = cur.fetchone()
            if event is None:
                raise HTTPException(status_code=404, detail="找不到這筆安全衝突事件")
            trajectories = {}
            if (
                not _uses_predicted_collision_positions(analysis)
                and _published_conflict_point(event) is None
            ):
                trajectories = _load_conflict_point_trajectories(
                    cur,
                    analysis,
                    [event_id],
                ).get(event_id, {})
            geometry_valid = _review_geometry_valid(
                event,
                analysis,
                trajectories,
            )

            cur.execute(
                """
                INSERT INTO review.review_task
                    (workspace_id,object_type,object_id,status,assigned_to,
                     created_by,completed_at)
                VALUES (%s,'conflict',%s,'completed',%s,%s,now())
                RETURNING id
                """,
                (run["workspace_id"], event_id, user["id"], user["id"]),
            )
            task_id = cur.fetchone()["id"]
            decision = _qa_decision(payload.qa_status)
            cur.execute(
                """
                INSERT INTO review.review_decision
                    (task_id,decision,reason,details,reviewer_id)
                VALUES (%s,%s,%s,%s,%s)
                RETURNING id,decision,reason,details,reviewer_id,reviewed_at
                """,
                (
                    task_id,
                    decision,
                    note,
                    Jsonb({
                        "qa_status": payload.qa_status,
                        "prior_qa_status": event["qa_status"],
                        "conflict_analysis_run_id": str(analysis["id"]),
                    }),
                    user["id"],
                ),
            )
            review = cur.fetchone()
            review["task_id"] = task_id
            review["task_status"] = "completed"
            review["reviewer_name"] = user.get("display_name")

            calculation_description = refresh_qa_lines(
                event.get("calculation_description"),
                geometry_valid=geometry_valid,
                qa_status=payload.qa_status,
            )
            cur.execute(
                """
                UPDATE analysis.conflict_event
                SET qa_status=%s,calculation_description=%s
                WHERE id=%s
                """,
                (payload.qa_status, calculation_description, event_id),
            )
            cur.execute(
                """
                INSERT INTO audit.audit_event
                    (workspace_id,actor_user_id,action,object_type,object_id,
                     before_summary,after_summary,ip_address)
                VALUES (%s,%s,'conflict.qa_reviewed','conflict',%s,%s,%s,%s)
                """,
                (
                    run["workspace_id"],
                    user["id"],
                    str(event_id),
                    Jsonb({"qa_status": event["qa_status"]}),
                    Jsonb({
                        "qa_status": payload.qa_status,
                        "decision": decision,
                        "review_task_id": str(task_id),
                        "note": note,
                    }),
                    _client_ip(request),
                ),
            )
        return {
            "event_id": event_id,
            "qa_status": payload.qa_status,
            "calculation_description": calculation_description,
            "review": review,
        }

    @app.get("/api/runs/{run_id}/conflicts/{event_id}")
    def get_conflict(
        run_id: UUID,
        event_id: UUID,
        user: dict = Depends(current_user),
    ) -> dict:
        with pool.connection() as conn, conn.cursor() as cur:
            authorized_run(cur, user["id"], run_id)
            cur.execute(
                """
                SELECT id,kinematics_run_id,version,parameters,summary
                FROM analysis.conflict_analysis_run
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (run_id,),
            )
            analysis = cur.fetchone()
            if analysis is None:
                raise HTTPException(status_code=404, detail="此 Run 尚未建立安全衝突分析")
            cur.execute(
                _event_select() + " WHERE event.conflict_analysis_run_id=%s AND event.id=%s",
                (analysis["id"], event_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="找不到這筆安全衝突事件")
            published_conflict_point = _published_conflict_point(row)
            event = _normalise_event(row)

            cur.execute(
                """
                WITH latest AS (
                    SELECT DISTINCT ON (definition.code)
                           definition.code,version.id AS metric_version_id
                    FROM analysis.conflict_metric_value AS metric
                    JOIN analysis.metric_version AS version
                      ON version.id=metric.metric_version_id
                    JOIN analysis.metric_definition AS definition
                      ON definition.id=version.metric_definition_id
                    WHERE metric.event_id=%s
                    ORDER BY definition.code,version.effective_from DESC NULLS LAST,
                             version.id DESC
                )
                SELECT latest.code,sample.frame_number,sample.time_seconds,
                       sample.value,sample.quality_flags
                FROM analysis.conflict_metric_sample AS sample
                JOIN latest ON latest.metric_version_id=sample.metric_version_id
                WHERE sample.event_id=%s
                ORDER BY latest.code,sample.time_seconds,sample.frame_number
                """,
                (event_id, event_id),
            )
            metric_samples: dict[str, list[dict]] = {}
            for sample in cur.fetchall():
                code = sample.pop("code")
                metric_samples.setdefault(code, []).append(sample)

            cur.execute(
                """
                WITH latest AS (
                    SELECT DISTINCT ON (definition.code)
                           definition.code,version.id AS metric_version_id
                    FROM analysis.conflict_metric_value AS metric
                    JOIN analysis.metric_version AS version
                      ON version.id=metric.metric_version_id
                    JOIN analysis.metric_definition AS definition
                      ON definition.id=version.metric_definition_id
                    WHERE metric.event_id=%s
                    ORDER BY definition.code,version.effective_from DESC NULLS LAST,
                             version.id DESC
                )
                SELECT definition.code,definition.name,definition.unit,
                       definition.description,definition.danger_direction,
                       definition.validation_status,version.version,version.formula,
                       version.threshold,version.parameters,version.sumo_version
                FROM latest
                JOIN analysis.metric_version AS version
                  ON version.id=latest.metric_version_id
                JOIN analysis.metric_definition AS definition
                  ON definition.id=version.metric_definition_id
                ORDER BY definition.code
                """,
                (event_id,),
            )
            registry = {}
            for metric in cur.fetchall():
                code = metric.pop("code")
                registry[code] = metric

            cur.execute(
                """
                SELECT participant.vehicle_id,participant.role,
                       sample.frame_number,sample.time_seconds,
                       COALESCE(kinematics.x_smooth_m,sample.aerial_x_m) AS x,
                       COALESCE(kinematics.y_smooth_m,sample.aerial_y_m) AS y,
                       kinematics.speed_mps,kinematics.longitudinal_acceleration_mps2,
                       image.bbox_x1,image.bbox_y1,image.bbox_x2,image.bbox_y2
                FROM analysis.conflict_participant AS participant
                JOIN tracking.normalized_track_sample AS sample
                  ON sample.run_id=participant.run_id
                 AND sample.vehicle_id=participant.vehicle_id
                LEFT JOIN analysis.kinematics_sample AS kinematics
                  ON kinematics.kinematics_run_id=%s
                 AND kinematics.vehicle_id=sample.vehicle_id
                 AND kinematics.frame_number=sample.frame_number
                LEFT JOIN LATERAL (
                    SELECT raw.bbox_x1,raw.bbox_y1,raw.bbox_x2,raw.bbox_y2
                    FROM tracking.track_sample_source AS source
                    JOIN tracking.raw_track_sample AS raw
                      ON raw.run_id=source.run_id
                     AND raw.raw_track_id=source.raw_track_id
                     AND raw.frame_number=source.frame_number
                    WHERE source.run_id=sample.run_id
                      AND source.vehicle_id=sample.vehicle_id
                      AND source.frame_number=sample.frame_number
                    ORDER BY source.synthetic,source.contribution_weight DESC NULLS LAST
                    LIMIT 1
                ) AS image ON true
                WHERE participant.event_id=%s
                  AND sample.time_seconds BETWEEN %s AND %s
                ORDER BY participant.participant_order,sample.time_seconds,sample.frame_number
                """,
                (
                    analysis["kinematics_run_id"],
                    event_id,
                    max(0.0, event["begin_time_seconds"] - 3.0),
                    event["end_time_seconds"] + 3.0,
                ),
            )
            participant_samples: dict[str, list[dict]] = {}
            for sample in cur.fetchall():
                vehicle_id = str(sample["vehicle_id"])
                participant_samples.setdefault(vehicle_id, []).append(sample)

            seed = {
                "aerial_x": event["position"]["aerial"]["x"],
                "aerial_y": event["position"]["aerial"]["y"],
            }
            geometry_tolerance_m = float(
                (analysis.get("parameters") or {}).get(
                    "conflict_point_tolerance_m",
                    CONFLICT_POINT_TOLERANCE_M,
                )
            )
            conflict_point = (
                _predicted_collision_point(seed)
                if _uses_predicted_collision_positions(analysis)
                else (
                    published_conflict_point
                    or _validate_conflict_point(
                        seed,
                        participant_samples,
                        tolerance_m=geometry_tolerance_m,
                    )
                )
            )
            event["conflict_point"] = conflict_point
            event["position"]["aerial"] = {
                "x": conflict_point.get("x") if conflict_point.get("valid") is not False else None,
                "y": conflict_point.get("y") if conflict_point.get("valid") is not False else None,
            }

            return {
                "analysis": analysis,
                "event": event,
                "metric_samples": metric_samples,
                "metric_registry": registry,
                "participant_samples": participant_samples,
                "qa_reviews": _load_qa_reviews(cur, event_id),
            }
