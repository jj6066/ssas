#!/usr/bin/env python3
"""Generate generic per-run figures, report data, HTML, Word, and PDF."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Sequence
from urllib.parse import unquote, urlparse
from uuid import UUID, uuid4
import xml.etree.ElementTree as ET
import zipfile

os.environ.setdefault("MPLCONFIGDIR", "/tmp/ssas-matplotlib")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from report_template_20260908 import (  # noqa: E402
    REPORT_VERSION,
    build_html as build_technical_analysis_html,
    generate_figures as generate_technical_analysis_figures,
)
from conflict_point import observed_conflict_point  # noqa: E402


CLASS_LABELS = {2: "Passenger car", 3: "Motorcycle", 5: "Bus", 7: "Truck"}
WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WORDPROCESSING_DRAWING_NAMESPACE = (
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
)
DRAWING_NAMESPACE = "http://schemas.openxmlformats.org/drawingml/2006/main"
PICTURE_NAMESPACE = "http://schemas.openxmlformats.org/drawingml/2006/picture"
OFFICE_RELATIONSHIP_NAMESPACE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
)
PACKAGE_RELATIONSHIP_NAMESPACE = (
    "http://schemas.openxmlformats.org/package/2006/relationships"
)
CONTENT_TYPES_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/content-types"
MARKUP_COMPATIBILITY_NAMESPACE = (
    "http://schemas.openxmlformats.org/markup-compatibility/2006"
)
W = f"{{{WORD_NAMESPACE}}}"
WP = f"{{{WORDPROCESSING_DRAWING_NAMESPACE}}}"
A = f"{{{DRAWING_NAMESPACE}}}"
R = f"{{{OFFICE_RELATIONSHIP_NAMESPACE}}}"
PR = f"{{{PACKAGE_RELATIONSHIP_NAMESPACE}}}"
CT = f"{{{CONTENT_TYPES_NAMESPACE}}}"


def _scalar(connection: Any, query: str, parameters: tuple[Any, ...]) -> Any:
    row = connection.execute(query, parameters).fetchone()
    if row is None:
        return None
    return next(iter(row.values())) if isinstance(row, dict) else row[0]


def _serializable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _serializable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serializable(item) for item in value]
    return value


def _resolve_local_artifact_path(connection: Any, artifact: dict[str, Any] | None) -> str | None:
    if not artifact or artifact.get("storage_backend") != "local":
        return None
    config_rows = connection.execute(
        "SELECT config_key,config_value #>> '{}' AS value FROM public._systeminfo "
        "WHERE config_key IN ('root_path','trans_directory')"
    ).fetchall()
    config = {row["config_key"]: row["value"] for row in config_rows}
    root = Path(config.get("root_path") or "/home/eric/data").resolve()
    candidates = []
    for field in ("storage_key", "relative_path"):
        raw = artifact.get(field)
        if not raw:
            continue
        value = Path(str(raw))
        candidates.extend([value, root / value] if value.is_absolute() else [root / value])
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file() and (resolved == root or root in resolved.parents):
            return str(resolved)
    return None


def collect_report_data(connection: Any, run_id: UUID) -> dict[str, Any]:
    context = connection.execute(
        """
        SELECT run.id AS run_id,run.status AS run_status,run.queued_at,
               run.started_at,run.finished_at,run.model_name,run.model_version,
               run.tracker_name,run.tracker_version,run.parameters,
               run.calibration_id,
               project.id AS project_id,project.name AS project_name,
               project.survey_date,project.period,project.weather,
               project.road_condition,site.id AS site_id,site.name AS site_name,
               site.casename,site.address,site.road_type,site.timezone,
               site.city,site.district,site.road,site.road_description,
               site.data_purpose,
               video.width,video.height,video.fps,video.frame_count,
               video.duration_seconds,video.captured_at,video.time_source,
               video.size_bytes,video.mime_type,video.metadata AS video_metadata,
               COALESCE(artifact.metadata->>'original_filename',project.name) AS source_filename
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.site AS site ON site.id=project.site_id
        LEFT JOIN LATERAL (
            SELECT candidate.* FROM core.video_asset AS candidate
            WHERE candidate.project_id=project.id
            ORDER BY candidate.created_at DESC LIMIT 1
        ) AS video ON true
        LEFT JOIN storage.artifact AS artifact ON artifact.id=video.artifact_id
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if not context:
        raise ValueError(f"找不到 processing run: {run_id}")

    latest_queries = {
        "traffic": "SELECT * FROM analysis.traffic_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "conflicts": """
            SELECT * FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
        """,
        "pet": "SELECT * FROM analysis.pet_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "ppet": "SELECT * FROM analysis.ppet_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "sgap": "SELECT * FROM analysis.sgap_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "tgap": "SELECT * FROM analysis.tgap_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "drac": "SELECT * FROM analysis.drac_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "mdrac": "SELECT * FROM analysis.mdrac_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "br": "SELECT * FROM analysis.br_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
        "ttc": "SELECT * FROM analysis.ttc_analysis_run WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1",
    }
    analysis_runs = {key: (connection.execute(query, (run_id,)).fetchone() or {}) for key, query in latest_queries.items()}
    selected_conflict = analysis_runs.get("conflicts") or {}
    selected_conflict_id = selected_conflict.get("id")
    if selected_conflict_id:
        for key, table in {
            "pet": "pet_analysis_run",
            "ppet": "ppet_analysis_run",
            "sgap": "sgap_analysis_run",
            "tgap": "tgap_analysis_run",
            "drac": "drac_analysis_run",
            "mdrac": "mdrac_analysis_run",
            "br": "br_analysis_run",
        }.items():
            linked_run = connection.execute(
                f"SELECT * FROM analysis.{table} "
                "WHERE run_id=%s AND source_conflict_analysis_run_id=%s "
                "AND status='succeeded' ORDER BY version DESC LIMIT 1",
                (run_id, selected_conflict_id),
            ).fetchone()
            analysis_runs[key] = linked_run or {}
    selected_ttc_id = (selected_conflict.get("parameters") or {}).get("ttc_analysis_run_id")
    if selected_ttc_id:
        linked_ttc = connection.execute(
            "SELECT * FROM analysis.ttc_analysis_run WHERE id=%s AND run_id=%s AND status='succeeded'",
            (selected_ttc_id, run_id),
        ).fetchone()
        if linked_ttc:
            analysis_runs["ttc"] = linked_ttc
    analyses = {key: dict(row.get("summary") or {}) | {"version": row.get("version")} if row else {} for key, row in analysis_runs.items()}
    class_rows = connection.execute(
        """
        SELECT class_id,count(*)::integer AS total
        FROM tracking.normalized_track WHERE run_id=%s
        GROUP BY class_id ORDER BY class_id
        """,
        (run_id,),
    ).fetchall()
    speed_rows = connection.execute(
        """
        WITH latest AS (
            SELECT kinematics.id
            FROM tracking.physical_kinematics_run AS kinematics
            JOIN tracking.physical_track_run AS track
              ON track.id=kinematics.physical_track_run_id
            WHERE track.run_id=%s AND kinematics.status='succeeded'
            ORDER BY track.version DESC,kinematics.version DESC LIMIT 1
        )
        SELECT width_bucket(speed_mps*3.6,0,120,24) AS bucket,
               count(*)::integer AS total
        FROM tracking.carlist AS sample
        JOIN latest ON true
        JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=latest.id
        JOIN tracking.physical_track_run AS track
          ON track.id=kinematics.physical_track_run_id AND track.run_id=sample.run_id
        WHERE sample.derivative_valid
          AND sample.speed_mps IS NOT NULL AND sample.speed_mps>=0 AND sample.speed_mps*3.6<=120
        GROUP BY bucket ORDER BY bucket
        """,
        (run_id,),
    ).fetchall()
    metric_values: dict[str, list[float]] = {
        code: [] for code in ("TTC", "PET", "PPET", "SGAP", "TGAP", "DRAC", "MDRAC", "BR")
    }
    selected_conflict_id = (analysis_runs.get("conflicts") or {}).get("id")
    if selected_conflict_id:
        version_ids = [
            row.get("metric_version_id")
            for key, row in analysis_runs.items()
            if key in {"ttc", "sgap", "tgap", "drac", "mdrac", "br"}
            and row
            and row.get("metric_version_id")
        ]
        ttc_metric_version_id = (
            (analyses.get("conflicts") or {}).get("metric_version_ids") or {}
        ).get("TTC")
        if ttc_metric_version_id:
            version_ids.append(UUID(str(ttc_metric_version_id)))
        if version_ids:
            rows = connection.execute(
                """
                SELECT definition.code,value.value
                FROM analysis.conflict_metric_value AS value
                JOIN analysis.conflict_event AS event ON event.id=value.event_id
                JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
                JOIN analysis.metric_definition AS definition
                  ON definition.id=version.metric_definition_id
                WHERE event.conflict_analysis_run_id=%s
                  AND value.metric_version_id=ANY(%s)
                  AND value.value IS NOT NULL
                ORDER BY definition.code,event.critical_time_seconds,event.id
                """,
                (selected_conflict_id, version_ids),
            ).fetchall()
            for row in rows:
                code = str(row["code"])
                if code in metric_values:
                    metric_values[code].append(float(row["value"]))

        pet_run_id = (analysis_runs.get("pet") or {}).get("id")
        if pet_run_id:
            rows = connection.execute(
                """
                SELECT pet_seconds AS value
                FROM analysis.conflict_pet_result
                WHERE pet_analysis_run_id=%s AND pet_seconds IS NOT NULL
                ORDER BY source_event_id
                """,
                (pet_run_id,),
            ).fetchall()
            metric_values["PET"] = [float(row["value"]) for row in rows]

        ppet_run_id = (analysis_runs.get("ppet") or {}).get("id")
        if ppet_run_id:
            rows = connection.execute(
                """
                SELECT minimum_ppet_seconds AS value
                FROM analysis.conflict_ppet_result
                WHERE ppet_analysis_run_id=%s AND minimum_ppet_seconds IS NOT NULL
                ORDER BY source_event_id
                """,
                (ppet_run_id,),
            ).fetchall()
            metric_values["PPET"] = [float(row["value"]) for row in rows]
    metric_rows = [
        {"code": code, "total": len(values)}
        for code, values in sorted(metric_values.items())
    ]
    stages = connection.execute(
        """
        SELECT name,sequence,attempt,status,started_at,finished_at,
               quality_summary,error
        FROM core.run_stage WHERE run_id=%s
        ORDER BY sequence,name,attempt
        """,
        (run_id,),
    ).fetchall()

    traffic_run = analysis_runs.get("traffic") or {}
    conflict_run = analysis_runs.get("conflicts") or {}
    intervals = []
    lanes = []
    detection_lines = []
    spatial_cells = []
    if traffic_run:
        intervals = connection.execute(
            """
            SELECT interval_start_seconds,interval_end_seconds,
                   observed_vehicle_count,crossing_count,cumulative_crossing_count,
                   mean_speed_mps,hard_braking_event_count,hard_acceleration_event_count
            FROM analysis.traffic_interval_summary
            WHERE traffic_analysis_run_id=%s AND bucket_seconds=300
              AND direction_key IS NULL AND class_id IS NULL AND lane_id IS NULL
            ORDER BY interval_start_seconds
            """,
            (traffic_run["id"],),
        ).fetchall()
        geometry_id = traffic_run.get("geometry_version_id")
        if geometry_id:
            lanes = connection.execute(
                """
                SELECT lane.lane_key,lane.name,lane.direction_key,
                       ST_AsGeoJSON(lane.polygon)::json AS polygon,
                       ST_AsGeoJSON(lane.centerline)::json AS centerline,lane.sort_order
                FROM core.road_lane_geometry AS lane
                JOIN analysis.traffic_geometry_version AS geometry
                  ON geometry.calibration_id=lane.calibration_id
                WHERE geometry.id=%s ORDER BY lane.sort_order
                """,
                (geometry_id,),
            ).fetchall()
            detection_lines = connection.execute(
                """
                SELECT line_key,name,line_type,direction_mode,
                       ST_AsGeoJSON(line)::json AS line
                FROM analysis.traffic_detection_line
                WHERE geometry_version_id=%s ORDER BY line_type,name
                """,
                (geometry_id,),
            ).fetchall()
        spatial_cells = connection.execute(
            """
            SELECT cell_x,cell_y,sample_count,exposure_seconds,
                   distance_traveled_m,mean_speed_distance_weighted_mps
            FROM analysis.traffic_spatial_cell
            WHERE traffic_analysis_run_id=%s AND class_id=-1
              AND COALESCE(direction_key,'')=''
            ORDER BY cell_y,cell_x
            """,
            (traffic_run["id"],),
        ).fetchall()

    trajectory_samples = connection.execute(
        """
        SELECT flag AS vehicle_id,classid AS class_id,frameid AS frame_number,
               image_time_seconds AS time_seconds,bottom_center_x_m AS aerial_x_m,
               bottom_center_y_m AS aerial_y_m
        FROM tracking.carlist
        WHERE run_id=%s AND flag>=0 ORDER BY flag,frameid
        """,
        (run_id,),
    ).fetchall()

    events = []
    participant_tracks: dict[Any, dict[str, list[dict[str, float]]]] = defaultdict(lambda: defaultdict(list))
    if conflict_run:
        events = connection.execute(
            """
            SELECT event.id,event.begin_time_seconds,event.critical_time_seconds,
                   event.end_time_seconds,event.severity,event.qa_status,event.metadata,
                   ST_X(event.aerial_position) AS conflict_x,
                   ST_Y(event.aerial_position) AS conflict_y,
                   metric.value AS ttc_seconds,
                   COALESCE(participants.vehicle_ids,'{}'::bigint[]) AS vehicle_ids,
                   review.note AS review_note
            FROM analysis.conflict_event AS event
            LEFT JOIN LATERAL (
                SELECT value.value
                FROM analysis.conflict_metric_value AS value
                JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
                JOIN analysis.metric_definition AS definition ON definition.id=version.metric_definition_id
                WHERE value.event_id=event.id AND definition.code='TTC'
                ORDER BY version.version DESC LIMIT 1
            ) AS metric ON true
            LEFT JOIN LATERAL (
                SELECT array_agg(participant.vehicle_id ORDER BY participant.participant_order) AS vehicle_ids
                FROM analysis.conflict_participant AS participant
                WHERE participant.event_id=event.id
            ) AS participants ON true
            LEFT JOIN LATERAL (
                SELECT decision.reason AS note
                FROM review.review_task AS task
                JOIN review.review_decision AS decision ON decision.task_id=task.id
                WHERE task.object_type='conflict' AND task.object_id=event.id
                ORDER BY decision.reviewed_at DESC LIMIT 1
            ) AS review ON true
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.critical_time_seconds,event.id
            """,
            (conflict_run["id"],),
        ).fetchall()
        physical_kinematics_id = (conflict_run.get("parameters") or {}).get(
            "physical_kinematics_run_id"
        )
        if not physical_kinematics_id:
            physical = connection.execute(
                """
                SELECT kinematics.id
                FROM tracking.physical_kinematics_run AS kinematics
                JOIN tracking.physical_track_run AS track
                  ON track.id=kinematics.physical_track_run_id
                WHERE track.run_id=%s AND kinematics.status='succeeded'
                ORDER BY track.version DESC,kinematics.version DESC LIMIT 1
                """,
                (run_id,),
            ).fetchone()
            physical_kinematics_id = physical["id"] if physical else None
        if physical_kinematics_id and events:
            event_ids = [row["id"] for row in events]
            rows = connection.execute(
                """
                SELECT event.id AS event_id,participant.vehicle_id,
                       sample.physical_time_seconds AS time_seconds,
                       sample.center_x_m AS x,sample.center_y_m AS y
                FROM analysis.conflict_event AS event
                JOIN analysis.conflict_participant AS participant ON participant.event_id=event.id
                JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=%s
                JOIN tracking.physical_track_run AS track
                  ON track.id=kinematics.physical_track_run_id
                JOIN tracking.carlist AS sample
                  ON sample.run_id=track.run_id AND sample.flag=participant.vehicle_id
                WHERE event.id=ANY(%s)
                  AND sample.physical_time_seconds BETWEEN GREATEST(0,event.begin_time_seconds-3.0)
                                                       AND event.end_time_seconds+3.0
                ORDER BY event.id,participant.participant_order,
                         sample.physical_time_seconds,sample.frameid
                """,
                (physical_kinematics_id, event_ids),
            ).fetchall()
            for row in rows:
                participant_tracks[row["event_id"]][str(row["vehicle_id"])].append(
                    {"time_seconds": float(row["time_seconds"]), "x": float(row["x"]), "y": float(row["y"])}
                )
        elif events:
            event_ids = [row["id"] for row in events]
            rows = connection.execute(
                """
                SELECT event.id AS event_id,participant.vehicle_id,
                       sample.image_time_seconds AS time_seconds,sample.bottom_center_x_m AS x,
                       sample.bottom_center_y_m AS y
                FROM analysis.conflict_event AS event
                JOIN analysis.conflict_participant AS participant
                  ON participant.event_id=event.id
                JOIN tracking.carlist AS sample
                  ON sample.run_id=participant.run_id AND sample.flag=participant.vehicle_id
                WHERE event.id=ANY(%s)
                  AND sample.image_time_seconds BETWEEN GREATEST(0,event.begin_time_seconds-3.0)
                                              AND event.end_time_seconds+3.0
                ORDER BY event.id,participant.participant_order,
                         sample.image_time_seconds,sample.frameid
                """,
                (event_ids,),
            ).fetchall()
            for row in rows:
                participant_tracks[row["event_id"]][str(row["vehicle_id"])].append(
                    {"time_seconds": float(row["time_seconds"]), "x": float(row["x"]), "y": float(row["y"])}
                )

    event_rows = []
    valid_rows = []
    conflict_parameters = conflict_run.get("parameters") or {}
    tolerance_m = float(conflict_parameters.get("conflict_point_tolerance_m", 1.0))
    position_semantics = conflict_parameters.get("position_semantics")
    uses_predicted_collision_position = position_semantics == "predicted_collision_position"
    for event in events:
        metadata = dict(event.get("metadata") or {})
        stored_geometry = metadata.get("conflict_point_geometry") or metadata.get("conflict_point") or {}
        tracks = list(participant_tracks.get(event["id"], {}).values())
        seed_x, seed_y = event.get("conflict_x"), event.get("conflict_y")
        if (
            conflict_parameters.get("conflict_point_method")
            and isinstance(stored_geometry, dict)
            and "valid" in stored_geometry
        ):
            point = dict(stored_geometry)
        elif uses_predicted_collision_position and seed_x is not None and seed_y is not None:
            # The video/OBB conflict analysis publishes the predicted first
            # contact position directly.  Re-running observed-polyline closest
            # approach here would move that point behind the critical vehicle
            # position and would misrepresent the versioned analysis result.
            point = {
                "valid": True,
                "x": float(seed_x),
                "y": float(seed_y),
                "method": conflict_parameters.get("analysis_method")
                or "fhwa-ssam-trajectory-path-obb-ttc-v1",
                "position_semantics": position_semantics,
            }
        elif seed_x is not None and seed_y is not None and len(tracks) >= 2:
            point = observed_conflict_point(
                (float(seed_x), float(seed_y)),
                tracks[0],
                tracks[1],
                tolerance_m=tolerance_m,
            )
        elif seed_x is not None and seed_y is not None:
            point = dict(stored_geometry) | {
                "valid": True,
                "x": float(seed_x),
                "y": float(seed_y),
                "tolerance_m": tolerance_m,
            }
        else:
            point = dict(stored_geometry) | {
                "valid": False,
                "reason": stored_geometry.get("reason") or "geometry_not_published",
                "tolerance_m": tolerance_m,
            }
        row = {
            "id": str(event["id"]),
            "short_id": "CF-" + str(event["id"]).split("-")[0].upper(),
            "begin_time_seconds": event.get("begin_time_seconds"),
            "critical_time_seconds": event.get("critical_time_seconds"),
            "end_time_seconds": event.get("end_time_seconds"),
            "severity": event.get("severity"),
            "qa_status": event.get("qa_status"),
            "ttc_seconds": event.get("ttc_seconds"),
            "vehicle_ids": list(event.get("vehicle_ids") or []),
            "review_note": event.get("review_note"),
            "conflict_point": point,
            "participant_tracks": participant_tracks.get(event["id"], {}),
        }
        event_rows.append(row)
        if point.get("valid"):
            valid_rows.append(row)
    effective_rows = [row for row in valid_rows if row.get("qa_status") != "rejected"]
    main_rows = sorted(
        effective_rows,
        key=lambda row: (
            row.get("ttc_seconds") is None,
            float(row.get("ttc_seconds") or 0),
            float(row.get("critical_time_seconds") or 0),
        ),
    )[:13]

    calibration = connection.execute(
        """
        SELECT id,version,aerial_grid_width,aerial_grid_height,grid_meters
        FROM core.calibration_version WHERE id=%s
        """,
        (context["calibration_id"],),
    ).fetchone() or {}
    aerial_artifact = connection.execute(
        """
        SELECT storage_backend,storage_key,relative_path
        FROM storage.artifact
        WHERE calibration_id=%s AND artifact_type='calibration_aerialmap' AND available
        ORDER BY version DESC,created_at DESC LIMIT 1
        """,
        (context["calibration_id"],),
    ).fetchone()

    result = {
        "report_version": REPORT_VERSION,
        "generated_at": datetime.now().astimezone(),
        "context": dict(context),
        "analyses": analyses,
        "traffic_run": dict(traffic_run),
        "conflict_run": dict(conflict_run),
        "ttc_run": dict(analysis_runs.get("ttc") or {}),
        "vehicle_classes": [dict(row) for row in class_rows],
        "speed_histogram": [dict(row) for row in speed_rows],
        "metric_value_counts": [dict(row) for row in metric_rows],
        "metric_values": metric_values,
        "stages": [dict(row) for row in stages],
        "calibration": dict(calibration),
        "aerial_image_path": _resolve_local_artifact_path(connection, aerial_artifact),
        "intervals": [dict(row) for row in intervals],
        "lanes": [dict(row) for row in lanes],
        "detection_lines": [dict(row) for row in detection_lines],
        "spatial_cells": [dict(row) for row in spatial_cells],
        "trajectory_samples": [dict(row) for row in trajectory_samples],
        "events": event_rows,
        "valid_events": valid_rows,
        "effective_events": effective_rows,
        "main_events": main_rows,
        "conflict_point_mode": (
            "predicted_collision_position"
            if uses_predicted_collision_position
            else "observed_common_position"
        ),
        "conflict_totals": {
            "candidate_total": len(event_rows),
            "geometry_valid_total": len(valid_rows),
            "rejected_total": sum(row.get("qa_status") == "rejected" for row in event_rows),
            "rejected_valid_total": sum(row.get("qa_status") == "rejected" for row in valid_rows),
            "effective_total": len(effective_rows),
            "candidate_severity": dict(Counter(row.get("severity") or "unknown" for row in event_rows)),
            "effective_severity": dict(Counter(row.get("severity") or "unknown" for row in effective_rows)),
            "candidate_qa": dict(Counter(row.get("qa_status") or "unknown" for row in event_rows)),
            "effective_qa": dict(Counter(row.get("qa_status") or "unknown" for row in effective_rows)),
        },
    }
    return _serializable(result)


def _save_bar(
    labels: list[str],
    values: list[float],
    *,
    title: str,
    ylabel: str,
    output: Path,
) -> None:
    figure, axis = plt.subplots(figsize=(6.25, 3.25), dpi=96)
    colors = ["#0f766e", "#0891b2", "#2563eb", "#7c3aed", "#dc2626"]
    bars = axis.bar(labels, values, color=[colors[i % len(colors)] for i in range(len(labels))])
    axis.set_title(title, color="#000000", fontsize=13, weight="bold")
    axis.set_ylabel(ylabel)
    axis.grid(axis="y", color="#d9d9d9", linewidth=0.7, alpha=0.8)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    for bar, value in zip(bars, values):
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f"{value:g}",
            ha="center",
            va="bottom",
            fontsize=8,
        )
    figure.tight_layout()
    figure.savefig(output, dpi=96, bbox_inches="tight")
    plt.close(figure)


def generate_figures(data: dict[str, Any], output_directory: Path) -> list[Path]:
    return generate_technical_analysis_figures(data, output_directory)

    # Retained below only as a readable record of the superseded generic-v1
    # charts.  The active template returns above.
    figures = output_directory / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    class_rows = data["vehicle_classes"]
    if class_rows:
        output = figures / "vehicle-classes.png"
        _save_bar(
            [CLASS_LABELS.get(row["class_id"], str(row["class_id"])) for row in class_rows],
            [float(row["total"]) for row in class_rows],
            title="Validated vehicle tracks by class",
            ylabel="Tracks",
            output=output,
        )
        paths.append(output)
    speed_rows = data["speed_histogram"]
    if speed_rows:
        output = figures / "speed-distribution.png"
        _save_bar(
            [f"{(int(row['bucket']) - 1) * 5}-{int(row['bucket']) * 5}" for row in speed_rows],
            [float(row["total"]) for row in speed_rows],
            title="Valid kinematics sample speed distribution",
            ylabel="Samples",
            output=output,
        )
        paths.append(output)
    metric_rows = data["metric_value_counts"]
    if metric_rows:
        output = figures / "safety-metric-coverage.png"
        _save_bar(
            [str(row["code"]) for row in metric_rows],
            [float(row["total"]) for row in metric_rows],
            title="Published event metric coverage",
            ylabel="Event values",
            output=output,
        )
        paths.append(output)
    return paths


def _number(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}".rstrip("0").rstrip(".")
    return str(value)


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    current: Any = mapping
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def build_html(data: dict[str, Any], figures: Sequence[Path], output: Path) -> None:
    build_technical_analysis_html(data, figures, output)
    return

    # Retained below only as a readable record of the superseded generic-v1
    # HTML.  The active template returns above.
    context = data["context"]
    analyses = data["analyses"]
    traffic = analyses["traffic"]
    conflict = analyses["conflicts"]
    rows = [
        ("來源影片", context.get("source_filename") or "-"),
        ("解析度", f"{context['width']} x {context['height']}"),
        ("影格率", f"{_number(context['fps'])} FPS"),
        ("影片長度", f"{_number(context['duration_seconds'])} 秒"),
        ("驗證軌跡", sum(int(row["total"]) for row in data["vehicle_classes"])),
        ("TTC 候選事件", conflict.get("candidate_total", 0)),
        ("1 m 幾何通過", conflict.get("geometry_valid_total", 0)),
        ("最終狀態", "待人工 QA"),
    ]
    metric_rows = []
    for code in ("TTC", "PET", "PPET", "SGAP", "TGAP", "DRAC", "MDRAC", "BR"):
        key = code.lower()
        summary = analyses.get(key) or {}
        metric_rows.append(
            (
                code,
                "已產生" if summary else "不適用或無候選事件",
                summary.get("version", "-"),
                summary.get("source_signature", "-")[:16]
                if summary.get("source_signature")
                else "-",
            )
        )
    figure_html = "".join(
        f'<figure class="{"figure-break" if index else ""}"><img width="590" src="figures/{html.escape(path.name)}" alt="{html.escape(path.stem)}"></figure>'
        for index, path in enumerate(figures)
    )
    stage_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(row['sequence']))}</td>"
        f"<td>{html.escape(str(row['name']))}</td>"
        f"<td>{html.escape(str(row['status']))}</td>"
        "</tr>"
        for row in data["stages"]
    )
    summary_rows = "".join(
        f"<tr><th>{html.escape(str(label))}</th><td>{html.escape(_number(value))}</td></tr>"
        for label, value in rows
    )
    metric_html = "".join(
        f"<tr><td>{code}</td><td>{state}</td><td>{version}</td><td>{signature}</td></tr>"
        for code, state, version, signature in metric_rows
    )
    title = f"{context['site_name']} 交通與安全替代指標分析報告"
    opening = (
        "本報告彙整上傳影片的車輛偵測與追蹤、軌跡驗證、交通運行分析、"
        "TTC 候選事件、1 公尺共同位置幾何驗證及各安全替代指標。"
        "自動流程只將結果推進至待人工 QA，不代表結果已核准。"
    )
    document = f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
@page {{ size: Letter; margin: 0.7in; }}
body {{ font-family: "Noto Sans CJK TC", "Microsoft JhengHei", sans-serif; color:#111827; font-size:11pt; line-height:1.55; }}
h1,h2 {{ color:#000; page-break-after:avoid; }} h1 {{ font-size:23pt; margin:0 0 14pt; }} h2 {{ font-size:15pt; margin:22pt 0 8pt; }}
p {{ margin:0 0 10pt; }} .meta {{ color:#374151; margin-bottom:18pt; }}
table {{ border-collapse:collapse; width:100%; table-layout:fixed; margin:8pt 0 16pt; page-break-inside:avoid; }}
th,td {{ border:1px solid #d9d9d9; padding:7pt 8pt; vertical-align:middle; }}
th {{ background:#dbeafe; color:#000; text-align:left; }} thead th {{ background:#1e3a8a; color:#fff; }}
tbody tr:nth-child(even) td {{ background:#f8fafc; }}
figure {{ margin:12pt 0 18pt; page-break-inside:avoid; text-align:center; }}
.figure-break {{ page-break-before:always; }} .page-start {{ page-break-before:always; }}
img {{ width:590px; height:auto; }}
.footer {{ border-top:1px solid #d9d9d9; margin-top:24pt; padding-top:8pt; color:#6b7280; font-size:9pt; }}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p class="meta">Project {html.escape(str(context['project_name']))}<br>Run {html.escape(str(context['run_id']))}</p>
<p>{html.escape(opening)}</p>
<h2>分析摘要</h2><table>{summary_rows}</table>
<h2 class="page-start">交通運行結果</h2>
<p>正式流量、速度、旅行時間與延滯值依現有交通幾何和有效軌跡計算。若場址未設定偵測線，軌跡數不會冒充正式流量。</p>
<table><tr><th>車流計數</th><td>{html.escape(_number(_first(traffic, 'volume', 'crossing_count')))}</td></tr>
<tr><th>有效速度樣本</th><td>{html.escape(_number(_first(traffic, 'speed', 'sample_count')))}</td></tr>
<tr><th>分析版本</th><td>{html.escape(_number(traffic.get('version')))}</td></tr></table>
{figure_html}
<h2 class="page-start">安全替代指標版本</h2>
<table><thead><tr><th>指標</th><th>狀態</th><th>版本</th><th>來源簽章</th></tr></thead><tbody>{metric_html}</tbody></table>
<h2>處理階段與稽核</h2>
<table><thead><tr><th>順序</th><th>階段</th><th>狀態</th></tr></thead><tbody>{stage_rows}</tbody></table>
<p>所有既有分析版本均保留。衝突點只有在兩條觀測軌跡於 1 公尺容許值內到達同一位置時才列為幾何通過；TTC 與 conflict-point 幾何分開驗證。</p>
<p class="footer">由 SSAS 本機分析流程產生。報告內容必須經人工 QA 後才能核准。</p>
</body></html>"""
    output.write_text(document, encoding="utf-8")


def _libreoffice_convert(source: Path, output_directory: Path, target: str) -> Path:
    executable = shutil.which("libreoffice") or shutil.which("soffice")
    if not executable:
        raise RuntimeError("找不到 LibreOffice，無法產生 Word/PDF")
    profile = output_directory / f".libreoffice-{uuid4().hex}"
    profile.mkdir()
    home = profile / "home"
    runtime = profile / "runtime"
    config = profile / "config"
    cache = profile / "cache"
    for directory in (home, runtime, config, cache):
        directory.mkdir()
    runtime.chmod(0o700)
    environment = os.environ.copy()
    # ``gen`` is LibreOffice's generic X11 VCL plugin.  Selecting it in a
    # systemd worker makes an otherwise headless conversion require DISPLAY.
    # ``svp`` is the headless VCL backend and must not inherit a desktop
    # session's display socket.
    environment.pop("DISPLAY", None)
    environment.update(
        {
            "HOME": str(home),
            "XDG_RUNTIME_DIR": str(runtime),
            "XDG_CONFIG_HOME": str(config),
            "XDG_CACHE_HOME": str(cache),
            "SAL_USE_VCLPLUGIN": "svp",
        }
    )
    try:
        export_filter = {
            # LibreOffice otherwise treats ``docx`` as an import-capable
            # alias for HTML input and can exit successfully without writing
            # an output file.  Select the Writer exporter explicitly.
            "docx": "docx:Office Open XML Text",
            "pdf": "pdf:writer_pdf_Export",
        }.get(target, target)
        command = [
            executable,
            "--headless",
            f"-env:UserInstallation={profile.resolve().as_uri()}",
            "--convert-to",
            export_filter,
            "--outdir",
            str(output_directory),
            str(source),
        ]
        extension = target.split(":", 1)[0]
        result = output_directory / f"{source.stem}.{extension}"
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
            env=environment,
        )
        if completed.returncode != 0 or not result.is_file():
            detail = (completed.stderr or completed.stdout).strip()
            raise RuntimeError(f"LibreOffice 轉換 {extension} 失敗: {detail}")
        return result
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def normalize_docx(docx: Path, *, header_title: str) -> None:
    """Apply deterministic title and table rules LibreOffice HTML import omits."""
    ET.register_namespace("w", WORD_NAMESPACE)
    ET.register_namespace("wp", WORDPROCESSING_DRAWING_NAMESPACE)
    ET.register_namespace("a", DRAWING_NAMESPACE)
    ET.register_namespace("pic", PICTURE_NAMESPACE)
    ET.register_namespace("r", OFFICE_RELATIONSHIP_NAMESPACE)
    ET.register_namespace("mc", MARKUP_COMPATIBILITY_NAMESPACE)
    with zipfile.ZipFile(docx) as source:
        entries = {name: source.read(name) for name in source.namelist()}
    root = ET.fromstring(entries["word/document.xml"])
    # ElementTree removes unused namespace declarations while preserving the
    # LibreOffice ``mc:Ignorable`` prefix list.  That leaves dangling w14/wp14/
    # w15 prefixes and causes Word/LibreOffice to reject the package.  The
    # compatibility hint is optional for this report, so remove it before
    # serialising the normalized document.
    root.attrib.pop(f"{{{MARKUP_COMPATIBILITY_NAMESPACE}}}Ignorable", None)
    first_paragraph = root.find(f".//{W}body/{W}p")
    if first_paragraph is not None:
        paragraph_properties = first_paragraph.find(f"{W}pPr")
        if paragraph_properties is None:
            paragraph_properties = ET.Element(f"{W}pPr")
            first_paragraph.insert(0, paragraph_properties)
        style = paragraph_properties.find(f"{W}pStyle")
        if style is None:
            style = ET.SubElement(paragraph_properties, f"{W}pStyle")
        style.set(f"{W}val", "Title")
        for run in first_paragraph.findall(f"{W}r"):
            properties = run.find(f"{W}rPr")
            if properties is None:
                properties = ET.Element(f"{W}rPr")
                run.insert(0, properties)
            color = properties.find(f"{W}color")
            if color is None:
                color = ET.SubElement(properties, f"{W}color")
            color.set(f"{W}val", "000000")
    page_start_headings = {
        "報告摘要",
        "1 地點資料",
        "3 觀測時段",
        "5 交通量",
        "方向別交通運行",
        "6 車種",
        "7 車輛軌跡",
        "速度空間分布",
        "8 安全衝突",
        "衝突時段分布",
        "鳥瞰衝突分布",
        "9 替代安全指標",
        "Conflict point 容許值敏感度",
        "Conflict point 點位可用性",
        "10 安全指標適用性",
        "TTC 計算",
        "替代安全指標分布",
        "10 安全指標適用性與計算依據",
        "11 主要衝突事件",
        "人工排除事件",
        "12 限制與結論",
        "參考資料",
    }
    body = root.find(f".//{W}body")
    if body is not None:
        for paragraph in body.findall(f"{W}p"):
            paragraph_text = "".join(
                node.text or "" for node in paragraph.findall(f".//{W}t")
            ).strip()
            if paragraph_text not in page_start_headings:
                continue
            run = ET.Element(f"{W}r")
            page_break = ET.SubElement(run, f"{W}br")
            page_break.set(f"{W}type", "page")
            paragraph_properties = paragraph.find(f"{W}pPr")
            paragraph.insert(1 if paragraph_properties is not None else 0, run)
    for table in root.findall(f".//{W}tbl"):
        properties = table.find(f"{W}tblPr")
        if properties is None:
            properties = ET.Element(f"{W}tblPr")
            table.insert(0, properties)
        width = properties.find(f"{W}tblW")
        if width is None:
            width = ET.SubElement(properties, f"{W}tblW")
        width.set(f"{W}type", "pct")
        width.set(f"{W}w", "5000")
        borders = properties.find(f"{W}tblBorders")
        if borders is not None:
            properties.remove(borders)
        borders = ET.SubElement(properties, f"{W}tblBorders")
        for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
            border = ET.SubElement(borders, f"{W}{name}")
            border.set(f"{W}val", "single")
            border.set(f"{W}sz", "4")
            border.set(f"{W}space", "0")
            border.set(f"{W}color", "D9D9D9")
        margins = properties.find(f"{W}tblCellMar")
        if margins is None:
            margins = ET.SubElement(properties, f"{W}tblCellMar")
        for name, value in (("top", "90"), ("left", "100"), ("bottom", "90"), ("right", "100")):
            margin = margins.find(f"{W}{name}")
            if margin is None:
                margin = ET.SubElement(margins, f"{W}{name}")
            margin.set(f"{W}w", value)
            margin.set(f"{W}type", "dxa")
    # LibreOffice's HTML importer ignores CSS/HTML width constraints for local
    # images and writes their pixel dimensions as physical dimensions. Match
    # the retained 20-page report's figure widths while preserving aspect ratio.
    emu_per_inch = 914_400
    figure_widths = (1.95, 6.45, 6.45, 6.45, 6.45, 2.35, 3.25, 6.45, 6.45, 3.20, 6.45, 6.45)
    for drawing, desired_width_inches in zip(
        root.findall(f".//{W}drawing"), figure_widths
    ):
        extent = drawing.find(f".//{WP}extent")
        if extent is None:
            continue
        width = int(extent.get("cx", "0"))
        height = int(extent.get("cy", "0"))
        if width <= 0 or height <= 0:
            continue
        resized_width_value = round(desired_width_inches * emu_per_inch)
        resized_height_value = round(height * resized_width_value / width)
        resized_width = str(resized_width_value)
        resized_height = str(resized_height_value)
        extent.set("cx", resized_width)
        extent.set("cy", resized_height)
        for transform_extent in drawing.findall(f".//{A}xfrm/{A}ext"):
            transform_extent.set("cx", resized_width)
            transform_extent.set("cy", resized_height)

    # LibreOffice imports an HTML <figure> as one paragraph containing an
    # inline image followed immediately by its caption.  Narrow portrait
    # figures otherwise leave the caption beside the image.  Force the caption
    # onto the next line to match the selected reference document.
    for paragraph in root.findall(f".//{W}p"):
        children = list(paragraph)
        for index, child in enumerate(children):
            if child.tag != f"{W}r" or child.find(f".//{W}drawing") is None:
                continue
            if not any(
                "".join(text.text or "" for text in later.findall(f".//{W}t")).strip()
                for later in children[index + 1 :]
                if later.tag == f"{W}r"
            ):
                break
            break_run = ET.Element(f"{W}r")
            ET.SubElement(break_run, f"{W}br")
            paragraph.insert(index + 1, break_run)
            break

    section_properties = root.find(f".//{W}body/{W}sectPr")
    if section_properties is not None:
        page_size = section_properties.find(f"{W}pgSz")
        if page_size is None:
            page_size = ET.SubElement(section_properties, f"{W}pgSz")
        page_size.set(f"{W}w", "12240")
        page_size.set(f"{W}h", "15840")
        page_margins = section_properties.find(f"{W}pgMar")
        if page_margins is None:
            page_margins = ET.SubElement(section_properties, f"{W}pgMar")
        for name, value in {
            "left": round(0.72 * 1440),
            "right": round(0.72 * 1440),
            "top": round(0.68 * 1440),
            "bottom": round(0.62 * 1440),
            "header": round(0.28 * 1440),
            "footer": round(0.28 * 1440),
            "gutter": 0,
        }.items():
            page_margins.set(f"{W}{name}", str(value))

    relationships = ET.fromstring(entries["word/_rels/document.xml.rels"])
    relationship_ids = {
        relationship.get("Id") for relationship in relationships.findall(f"{PR}Relationship")
    }
    next_relationship = 1
    while f"rId{next_relationship}" in relationship_ids:
        next_relationship += 1
    header_relationship_id = f"rId{next_relationship}"
    next_relationship += 1
    while f"rId{next_relationship}" in relationship_ids:
        next_relationship += 1
    footer_relationship_id = f"rId{next_relationship}"

    for relationship_id, relationship_type, target in (
        (
            header_relationship_id,
            f"{OFFICE_RELATIONSHIP_NAMESPACE}/header",
            "header1.xml",
        ),
        (
            footer_relationship_id,
            f"{OFFICE_RELATIONSHIP_NAMESPACE}/footer",
            "footer1.xml",
        ),
    ):
        relationship = ET.SubElement(relationships, f"{PR}Relationship")
        relationship.set("Id", relationship_id)
        relationship.set("Type", relationship_type)
        relationship.set("Target", target)

    # Embed all report figures so the DOCX remains portable after the temporary
    # generation directory is removed.
    media_index = 1
    embedded_relationship_ids: set[str] = set()
    for relationship in relationships.findall(f"{PR}Relationship"):
        if relationship.get("Type") != f"{OFFICE_RELATIONSHIP_NAMESPACE}/image":
            continue
        if relationship.get("TargetMode") != "External":
            continue
        source_url = relationship.get("Target") or ""
        parsed = urlparse(source_url)
        source_path = Path(unquote(parsed.path))
        if not source_path.is_file():
            continue
        extension = source_path.suffix.lower() or ".png"
        media_name = f"image{media_index}{extension}"
        media_index += 1
        entries[f"word/media/{media_name}"] = source_path.read_bytes()
        relationship_id = relationship.get("Id")
        if relationship_id:
            embedded_relationship_ids.add(relationship_id)
        relationship.set("Target", f"media/{media_name}")
        relationship.attrib.pop("TargetMode", None)

    for blip in root.findall(f".//{A}blip"):
        relationship_id = blip.get(f"{R}link")
        if relationship_id not in embedded_relationship_ids:
            continue
        blip.set(f"{R}embed", relationship_id)
        blip.attrib.pop(f"{R}link", None)

    ET.register_namespace("", PACKAGE_RELATIONSHIP_NAMESPACE)
    entries["word/_rels/document.xml.rels"] = ET.tostring(
        relationships, encoding="utf-8", xml_declaration=True
    )

    if section_properties is not None:
        for tag, relationship_id in (
            ("headerReference", header_relationship_id),
            ("footerReference", footer_relationship_id),
        ):
            reference = section_properties.find(f"{W}{tag}")
            if reference is None:
                reference = ET.Element(f"{W}{tag}")
                section_properties.insert(0, reference)
            reference.set(f"{W}type", "default")
            reference.set(f"{R}id", relationship_id)

    header = ET.Element(f"{W}hdr")
    header_paragraph = ET.SubElement(header, f"{W}p")
    header_run = ET.SubElement(header_paragraph, f"{W}r")
    header_properties = ET.SubElement(header_run, f"{W}rPr")
    header_fonts = ET.SubElement(header_properties, f"{W}rFonts")
    for name in ("ascii", "hAnsi", "eastAsia"):
        header_fonts.set(f"{W}{name}", "Noto Sans CJK TC")
    ET.SubElement(header_properties, f"{W}color").set(f"{W}val", "5E6D76")
    ET.SubElement(header_properties, f"{W}sz").set(f"{W}val", "16")
    ET.SubElement(header_run, f"{W}t").text = header_title
    entries["word/header1.xml"] = ET.tostring(
        header, encoding="utf-8", xml_declaration=True
    )

    footer = ET.Element(f"{W}ftr")
    footer_paragraph = ET.SubElement(footer, f"{W}p")
    footer_properties = ET.SubElement(footer_paragraph, f"{W}pPr")
    ET.SubElement(footer_properties, f"{W}jc").set(f"{W}val", "right")
    footer_run = ET.SubElement(footer_paragraph, f"{W}r")
    footer_run_properties = ET.SubElement(footer_run, f"{W}rPr")
    ET.SubElement(footer_run_properties, f"{W}color").set(f"{W}val", "5E6D76")
    ET.SubElement(footer_run_properties, f"{W}sz").set(f"{W}val", "17")
    ET.SubElement(footer_run, f"{W}t").text = "第 "
    field_begin_run = ET.SubElement(footer_paragraph, f"{W}r")
    ET.SubElement(field_begin_run, f"{W}fldChar").set(f"{W}fldCharType", "begin")
    instruction_run = ET.SubElement(footer_paragraph, f"{W}r")
    instruction = ET.SubElement(instruction_run, f"{W}instrText")
    instruction.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instruction.text = " PAGE "
    separate_run = ET.SubElement(footer_paragraph, f"{W}r")
    ET.SubElement(separate_run, f"{W}fldChar").set(f"{W}fldCharType", "separate")
    number_run = ET.SubElement(footer_paragraph, f"{W}r")
    ET.SubElement(number_run, f"{W}t").text = "1"
    field_end_run = ET.SubElement(footer_paragraph, f"{W}r")
    ET.SubElement(field_end_run, f"{W}fldChar").set(f"{W}fldCharType", "end")
    suffix_run = ET.SubElement(footer_paragraph, f"{W}r")
    ET.SubElement(suffix_run, f"{W}t").text = " 頁"
    entries["word/footer1.xml"] = ET.tostring(
        footer, encoding="utf-8", xml_declaration=True
    )

    content_types = ET.fromstring(entries["[Content_Types].xml"])
    default_extensions = {
        item.get("Extension") for item in content_types.findall(f"{CT}Default")
    }
    if "jpg" not in default_extensions:
        image_default = ET.SubElement(content_types, f"{CT}Default")
        image_default.set("Extension", "jpg")
        image_default.set("ContentType", "image/jpeg")
    existing_parts = {
        item.get("PartName") for item in content_types.findall(f"{CT}Override")
    }
    for part_name, content_type in (
        (
            "/word/header1.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
        ),
        (
            "/word/footer1.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml",
        ),
    ):
        if part_name in existing_parts:
            continue
        override = ET.SubElement(content_types, f"{CT}Override")
        override.set("PartName", part_name)
        override.set("ContentType", content_type)
    ET.register_namespace("", CONTENT_TYPES_NAMESPACE)
    entries["[Content_Types].xml"] = ET.tostring(
        content_types, encoding="utf-8", xml_declaration=True
    )
    entries["word/document.xml"] = ET.tostring(
        root, encoding="utf-8", xml_declaration=True
    )
    temporary = docx.with_name(f".{docx.name}.normalized")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, value in entries.items():
            target.writestr(name, value)
    os.replace(temporary, docx)


def verify_documents(docx: Path, pdf: Path, qa_directory: Path) -> dict[str, Any]:
    with zipfile.ZipFile(docx) as archive:
        if "word/document.xml" not in archive.namelist():
            raise RuntimeError("Word 檔缺少 word/document.xml")
        if archive.testzip() is not None:
            raise RuntimeError("Word OOXML 壓縮內容損壞")
    if pdf.read_bytes()[:5] != b"%PDF-":
        raise RuntimeError("PDF 檔頭無效")
    info = subprocess.run(
        ["pdfinfo", str(pdf)], capture_output=True, text=True, check=False
    )
    if info.returncode != 0:
        raise RuntimeError(f"pdfinfo 驗證失敗: {info.stderr.strip()}")
    pages_line = next(
        (line for line in info.stdout.splitlines() if line.startswith("Pages:")), None
    )
    pages = int(pages_line.split(":", 1)[1]) if pages_line else 0
    if pages <= 0:
        raise RuntimeError("PDF 沒有頁面")
    qa_directory.mkdir(parents=True, exist_ok=True)
    for prior in qa_directory.glob("page-*.png"):
        prior.unlink()
    render = subprocess.run(
        ["pdftoppm", "-png", "-r", "96", str(pdf), str(qa_directory / "page")],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    rendered = sorted(qa_directory.glob("page-*.png"))
    if render.returncode != 0 or len(rendered) != pages:
        raise RuntimeError(f"PDF 頁面渲染驗證失敗: {render.stderr.strip()}")
    return {"pages": pages, "rendered_pages": len(rendered)}


def generate_report(
    connection: Any,
    run_id: UUID,
    output_directory: Path,
    *,
    aerialmap: Path | None = None,
) -> dict[str, Any]:
    output_directory.mkdir(parents=True, exist_ok=True)
    data = collect_report_data(connection, run_id)
    if aerialmap is not None:
        if not aerialmap.is_file():
            raise FileNotFoundError(f"Report aerial background is missing: {aerialmap}")
        data["aerial_image_path"] = aerialmap.resolve()
    data_path = output_directory / "report-data.json"
    data_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    figures = generate_figures(data, output_directory)
    html_path = output_directory / "analysis-report.html"
    build_html(data, figures, html_path)
    docx_path = _libreoffice_convert(
        html_path, output_directory, "docx:Office Open XML Text"
    )
    site_name = str((data.get("context") or {}).get("site_name") or "未命名調查地點")
    normalize_docx(
        docx_path,
        header_title=f"{site_name}交通運行與安全衝突分析報告",
    )
    pdf_path = _libreoffice_convert(docx_path, output_directory, "pdf")
    verification = verify_documents(
        docx_path, pdf_path, output_directory / ".document-qa"
    )
    return {
        "report_version": REPORT_VERSION,
        "files": [str(path) for path in [data_path, html_path, docx_path, pdf_path, *figures]],
        "docx": str(docx_path),
        "pdf": str(pdf_path),
        "figures": len(figures),
        "verification": verification,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--aerialmap", type=Path)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("SSAS_DATABASE_DSN", "dbname=ssas host=127.0.0.1"),
    )
    parser.add_argument(
        "--postgres-password-env", default="SSAS_LOCAL_POSTGRES_PASSWORD"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    password = os.environ.get(arguments.postgres_password_env)
    try:
        with psycopg.connect(
            arguments.postgres_dsn,
            password=password,
            row_factory=dict_row,
        ) as connection:
            result = generate_report(connection, arguments.run_id, arguments.output_dir,
                                     aerialmap=arguments.aerialmap)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"report generation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
