#!/usr/bin/env python3
"""Write vehicle-centre observed Conflict Points into the current result."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
from collections import Counter
from typing import Any, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from conflict_point import observed_conflict_point
from safety_lineage import physical_lineage


METHOD = "observed_vehicle_center_conflict_point_v6"
DEFAULT_TOLERANCE_M = 1.0
DEFAULT_WINDOW_SECONDS = 3.0
DEFAULT_TEMPORAL_REFERENCE_SECONDS = 1.5
PUBLISHABLE_RUN_STATUSES = frozenset({"processing", "qa_required", "approved"})


def _connect(dsn: str, password: str | None):
    kwargs = {"password": password} if password else {}
    return psycopg.connect(dsn, row_factory=dict_row, **kwargs)


def load_candidates(
    connection: Any,
    run_id: UUID,
    *,
    window_seconds: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    prior = connection.execute(
        """
        SELECT id,run_id,sumo_run_id,kinematics_run_id,version,
               source_signature,parameters,summary
        FROM analysis.conflict_analysis_run
        WHERE run_id=%s AND status='succeeded'
        ORDER BY version DESC LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not prior:
        raise ValueError("run 沒有成功的 TTC 候選事件版本")
    rows = connection.execute(
        """
        SELECT event.id,event.event_type,event.encounter_type,
               event.begin_time_seconds,event.critical_time_seconds,
               event.end_time_seconds,event.severity,event.qa_status,
               event.source_system,event.metadata,event.evidence_artifact_id,
               event.calculation_description,
               COALESCE(
                   ST_X(event.ttc_predicted_position),
                   (ttc.calculation_inputs->'predicted_collision_position_m'->>0)::double precision,
                   ST_X(event.aerial_position)
               ) AS seed_x,
               COALESCE(
                   ST_Y(event.ttc_predicted_position),
                   (ttc.calculation_inputs->'predicted_collision_position_m'->>1)::double precision,
                   ST_Y(event.aerial_position)
               ) AS seed_y,
               participant.vehicle_id,participant.role,
               participant.participant_order
        FROM analysis.conflict_event AS event
        JOIN analysis.conflict_participant AS participant
          ON participant.event_id=event.id
        LEFT JOIN LATERAL (
            SELECT value.calculation_inputs
            FROM analysis.conflict_metric_value AS value
            JOIN analysis.metric_version AS version
              ON version.id=value.metric_version_id
            JOIN analysis.metric_definition AS definition
              ON definition.id=version.metric_definition_id
             AND definition.code='TTC'
            WHERE value.event_id=event.id AND value.aggregation='min'
            LIMIT 1
        ) AS ttc ON true
        WHERE event.conflict_analysis_run_id=%s
        ORDER BY event.critical_time_seconds,event.id,
                 participant.participant_order,participant.vehicle_id
        """,
        (prior["id"],),
    ).fetchall()
    grouped: dict[UUID, dict[str, Any]] = {}
    for row in rows:
        event = grouped.setdefault(
            row["id"],
            {
                key: row[key]
                for key in (
                    "id",
                    "event_type",
                    "encounter_type",
                    "begin_time_seconds",
                    "critical_time_seconds",
                    "end_time_seconds",
                    "severity",
                    "qa_status",
                    "source_system",
                    "metadata",
                    "evidence_artifact_id",
                    "calculation_description",
                    "seed_x",
                    "seed_y",
                )
            }
            | {"participants": []},
        )
        event["participants"].append(
            {
                "vehicle_id": int(row["vehicle_id"]),
                "role": row["role"],
                "participant_order": int(row["participant_order"]),
            }
        )
    events = list(grouped.values())
    lineage = physical_lineage({"parameters": prior.get("parameters") or {}})
    if lineage is None:
        raise ValueError(
            "Conflict Point requires the TTC candidate's persisted physical vehicle-pose lineage"
        )
    physical = connection.execute(
        """
        SELECT pkr.id
        FROM tracking.physical_kinematics_run AS pkr
        JOIN tracking.physical_track_run AS ptr
          ON ptr.id=pkr.physical_track_run_id
        WHERE pkr.id=%s AND ptr.id=%s AND ptr.time_basis_id=%s
          AND ptr.run_id=%s
          AND pkr.status='succeeded' AND ptr.status='succeeded'
        """,
        (
            lineage["physical_kinematics_run_id"],
            lineage["physical_track_run_id"],
            lineage["time_basis_id"],
            run_id,
        ),
    ).fetchone()
    if not physical:
        raise ValueError("Conflict Point physical lineage does not belong to this Run")
    for event in events:
        participants = event["participants"]
        trajectories: dict[int, list[dict[str, Any]]] = {}
        for participant in participants:
            vehicle_id = participant["vehicle_id"]
            bounds = (
                max(0.0, float(event["begin_time_seconds"]) - window_seconds),
                float(event["end_time_seconds"]) + window_seconds,
            )
            samples = connection.execute(
                """
                SELECT physical_time_seconds AS time_seconds,
                       center_x_m AS x,center_y_m AS y
                FROM tracking.carlist AS sample
                JOIN tracking.physical_kinematics_run AS kinematics
                  ON kinematics.id=%s
                JOIN tracking.physical_track_run AS physical_track
                  ON physical_track.id=kinematics.physical_track_run_id
                 AND physical_track.run_id=sample.run_id
                WHERE sample.flag=%s
                  AND sample.physical_time_seconds BETWEEN %s AND %s
                  AND sample.center_x_m IS NOT NULL AND sample.center_y_m IS NOT NULL
                ORDER BY sample.physical_time_seconds,sample.frameid
                """,
                (
                    lineage["physical_kinematics_run_id"],
                    vehicle_id,
                    *bounds,
                ),
            ).fetchall()
            trajectories[vehicle_id] = [dict(sample) for sample in samples]
        event["trajectories"] = trajectories
    return dict(prior), events


def evaluate_candidates(
    events: Sequence[dict[str, Any]],
    *,
    tolerance_m: float,
    temporal_reference_seconds: float = DEFAULT_TEMPORAL_REFERENCE_SECONDS,
) -> dict[UUID, dict[str, Any]]:
    results: dict[UUID, dict[str, Any]] = {}
    for event in events:
        participants = event["participants"]
        seed_x, seed_y = event["seed_x"], event["seed_y"]
        if len(participants) < 2 or seed_x is None or seed_y is None:
            results[event["id"]] = {
                "valid": False,
                "spatial_valid": False,
                "method": METHOD,
                "reason": "insufficient_participants_or_seed",
                "tolerance_m": tolerance_m,
                "temporal_reference_seconds": temporal_reference_seconds,
            }
            continue
        first_id = participants[0]["vehicle_id"]
        second_id = participants[1]["vehicle_id"]
        result = observed_conflict_point(
            (float(seed_x), float(seed_y)),
            event["trajectories"].get(first_id, []),
            event["trajectories"].get(second_id, []),
            tolerance_m=tolerance_m,
            temporal_reference_seconds=temporal_reference_seconds,
        )
        result["arrival_times_by_vehicle"] = (
            {
                str(first_id): result.get("first_arrival_time_seconds"),
                str(second_id): result.get("second_arrival_time_seconds"),
            }
            if result.get("spatial_valid")
            else {}
        )
        results[event["id"]] = result
    return results


def load_pre_ttc_zone_candidates(
    connection: Any,
    run_id: UUID,
    *,
    window_seconds: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    prior = connection.execute(
        """
        SELECT id,run_id,sumo_run_id,kinematics_run_id,version,
               source_signature,parameters,summary
        FROM analysis.conflict_analysis_run
        WHERE run_id=%s AND status='succeeded'
        ORDER BY version DESC LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not prior:
        raise ValueError("run 沒有成功的 TTC 候選事件版本")
    parameters = prior.get("parameters") or {}
    zone_run_id = parameters.get("conflict_zone_run_id")
    if not zone_run_id:
        raise ValueError("TTC 候選缺少先行 Conflict Zone lineage")
    zone_run = connection.execute(
        """
        SELECT id,physical_track_run_id,physical_kinematics_run_id,
               source_signature,parameters,summary
        FROM analysis.conflict_zone_run
        WHERE id=%s AND run_id=%s AND status='succeeded'
        """,
        (zone_run_id, run_id),
    ).fetchone()
    if not zone_run:
        raise ValueError("找不到 TTC 使用的先行 Conflict Zone 結果")
    if str(zone_run["source_signature"]) != str(
        parameters.get("conflict_zone_source_signature")
    ):
        raise ValueError("TTC 與 Conflict Zone source signature 不一致")
    lineage = physical_lineage({"parameters": parameters})
    if lineage is None or (
        str(zone_run["physical_track_run_id"])
        != str(lineage["physical_track_run_id"])
        or str(zone_run["physical_kinematics_run_id"])
        != str(lineage["physical_kinematics_run_id"])
    ):
        raise ValueError("TTC 與 Conflict Zone physical lineage 不一致")
    rows = connection.execute(
        """
        SELECT event.id,event.event_type,event.encounter_type,
               event.begin_time_seconds,event.critical_time_seconds,
               event.end_time_seconds,event.severity,event.qa_status,
               event.source_system,event.metadata,event.evidence_artifact_id,
               event.calculation_description,
               ST_X(event.ttc_predicted_position) AS seed_x,
               ST_Y(event.ttc_predicted_position) AS seed_y,
               participant.vehicle_id,participant.role,participant.participant_order
        FROM analysis.conflict_event AS event
        JOIN analysis.conflict_participant AS participant
          ON participant.event_id=event.id
        WHERE event.conflict_analysis_run_id=%s
        ORDER BY event.critical_time_seconds,event.id,
                 participant.participant_order,participant.vehicle_id
        """,
        (prior["id"],),
    ).fetchall()
    grouped: dict[UUID, dict[str, Any]] = {}
    for row in rows:
        event = grouped.setdefault(
            row["id"],
            {
                key: row[key]
                for key in (
                    "id", "event_type", "encounter_type",
                    "begin_time_seconds", "critical_time_seconds",
                    "end_time_seconds", "severity", "qa_status",
                    "source_system", "metadata", "evidence_artifact_id",
                    "calculation_description", "seed_x", "seed_y",
                )
            }
            | {"participants": []},
        )
        event["participants"].append(
            {
                "vehicle_id": int(row["vehicle_id"]),
                "role": row["role"],
                "participant_order": int(row["participant_order"]),
            }
        )
    observation_rows = connection.execute(
        """
        SELECT observation.vehicle_1_id,observation.vehicle_2_id,
               zone.id AS conflict_zone_id,zone.zone_number,zone.geometry_kind,
               ST_X(observation.representative_position) AS x,
               ST_Y(observation.representative_position) AS y,
               observation.path_separation_m,
               observation.vehicle_1_arrival_time_seconds,
               observation.vehicle_2_arrival_time_seconds,
               observation.arrival_time_gap_seconds,
               observation.segment_angle_degrees,
               observation.exact_path_intersection,
               observation.measurement_status,observation.evidence,
               zone.precision_radius_m
        FROM analysis.conflict_zone_observation AS observation
        JOIN analysis.conflict_zone AS zone ON zone.id=observation.conflict_zone_id
        WHERE zone.conflict_zone_run_id=%s
        ORDER BY observation.vehicle_1_id,observation.vehicle_2_id,zone.zone_number
        """,
        (zone_run["id"],),
    ).fetchall()
    by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for row in observation_rows:
        by_pair.setdefault(
            (int(row["vehicle_1_id"]), int(row["vehicle_2_id"])), []
        ).append(dict(row))
    events = list(grouped.values())
    for event in events:
        ids = tuple(sorted(participant["vehicle_id"] for participant in event["participants"]))
        event["pre_ttc_zone_observations"] = by_pair.get(ids, [])
        trajectories: dict[int, list[dict[str, Any]]] = {}
        for participant in event["participants"]:
            bounds = (
                max(0.0, float(event["begin_time_seconds"]) - window_seconds),
                float(event["end_time_seconds"]) + window_seconds,
            )
            samples = connection.execute(
                """
                SELECT physical_time_seconds AS time_seconds,
                       center_x_m AS x,center_y_m AS y
                FROM tracking.carlist AS sample
                JOIN tracking.physical_kinematics_run AS kinematics
                  ON kinematics.id=%s
                JOIN tracking.physical_track_run AS physical_track
                  ON physical_track.id=kinematics.physical_track_run_id
                 AND physical_track.run_id=sample.run_id
                WHERE sample.flag=%s
                  AND sample.physical_time_seconds BETWEEN %s AND %s
                ORDER BY sample.physical_time_seconds,sample.frameid
                """,
                (
                    lineage["physical_kinematics_run_id"],
                    participant["vehicle_id"],
                    *bounds,
                ),
            ).fetchall()
            trajectories[participant["vehicle_id"]] = [dict(row) for row in samples]
        event["trajectories"] = trajectories
    result = dict(prior)
    result["pre_ttc_conflict_zone_run"] = dict(zone_run)
    return result, events


def evaluate_pre_ttc_zone_candidates(
    events: Sequence[dict[str, Any]],
    *,
    tolerance_m: float,
    temporal_reference_seconds: float = DEFAULT_TEMPORAL_REFERENCE_SECONDS,
) -> dict[UUID, dict[str, Any]]:
    results: dict[UUID, dict[str, Any]] = {}
    for event in events:
        observations = event.get("pre_ttc_zone_observations") or []
        if not observations:
            results[event["id"]] = {
                "valid": False,
                "spatial_valid": False,
                "method": METHOD,
                "reason": "no_pre_ttc_conflict_zone_observation",
                "tolerance_m": tolerance_m,
                "temporal_reference_seconds": temporal_reference_seconds,
            }
            continue
        seed = (event.get("seed_x"), event.get("seed_y"))
        selected = min(
            observations,
            key=lambda row: (
                math.hypot(float(row["x"]) - float(seed[0]), float(row["y"]) - float(seed[1]))
                if seed[0] is not None and seed[1] is not None
                else float(row["arrival_time_gap_seconds"]),
                float(row["path_separation_m"]),
                int(row["zone_number"]),
            ),
        )
        first_id, second_id = (
            int(selected["vehicle_1_id"]), int(selected["vehicle_2_id"])
        )
        arrival_gap = float(selected["arrival_time_gap_seconds"])
        kind = str(selected["geometry_kind"])
        geometry = {
            "x": float(selected["x"]),
            "y": float(selected["y"]),
            "path_separation_m": float(selected["path_separation_m"]),
            "maximum_path_offset_m": float(selected["path_separation_m"]) / 2.0,
            "first_arrival_time_seconds": float(
                selected["vehicle_1_arrival_time_seconds"]
            ),
            "second_arrival_time_seconds": float(
                selected["vehicle_2_arrival_time_seconds"]
            ),
            "arrival_time_gap_seconds": arrival_gap,
            "segment_angle_degrees": float(selected["segment_angle_degrees"]),
            "unique_point": bool(
                selected["exact_path_intersection"]
                and kind == "transverse_conflict_zone"
            ),
            "calculated_before_ttc": True,
        }
        if kind == "shared_corridor_zone" and seed[0] is not None and seed[1] is not None:
            participants = sorted(
                int(participant["vehicle_id"])
                for participant in event.get("participants") or []
            )
            if len(participants) >= 2:
                dynamic = observed_conflict_point(
                    (float(seed[0]), float(seed[1])),
                    event.get("trajectories", {}).get(participants[0], []),
                    event.get("trajectories", {}).get(participants[1], []),
                    tolerance_m=tolerance_m,
                    temporal_reference_seconds=temporal_reference_seconds,
                )
                if dynamic.get("spatial_valid"):
                    geometry |= {
                        key: dynamic[key]
                        for key in (
                            "x", "y", "path_separation_m",
                            "maximum_path_offset_m",
                            "first_arrival_time_seconds",
                            "second_arrival_time_seconds",
                            "arrival_time_gap_seconds", "segment_angle_degrees",
                            "unique_point",
                        )
                        if key in dynamic
                    }
                    geometry["calculated_before_ttc"] = False
                    geometry["shared_corridor_calculated_before_ttc"] = True
                    arrival_gap = float(geometry["arrival_time_gap_seconds"])
        results[event["id"]] = {
            "valid": True,
            "spatial_valid": True,
            "method": METHOD,
            **geometry,
            "arrival_times_by_vehicle": {
                str(first_id): float(geometry["first_arrival_time_seconds"]),
                str(second_id): float(geometry["second_arrival_time_seconds"]),
            },
            "arrival_time_gap_seconds": arrival_gap,
            "temporally_close": arrival_gap <= temporal_reference_seconds,
            "temporal_reference_seconds": temporal_reference_seconds,
            "geometry_kind": kind,
            "tolerance_m": tolerance_m,
            "conflict_zone_id": str(selected["conflict_zone_id"]),
            "conflict_zone_number": int(selected["zone_number"]),
            "measurement_status": str(selected["measurement_status"]),
            "precision_radius_m": float(selected["precision_radius_m"]),
            "precision_semantics": "track_fit_proxy_not_absolute_accuracy",
        }
    return results


def geometry_summary(
    events: Sequence[dict[str, Any]],
    results: dict[UUID, dict[str, Any]],
    *,
    tolerance_m: float,
    window_seconds: float,
    temporal_reference_seconds: float = DEFAULT_TEMPORAL_REFERENCE_SECONDS,
) -> dict[str, Any]:
    valid_events = [
        event for event in events if results[event["id"]].get("spatial_valid")
    ]
    temporally_close_events = [
        event
        for event in valid_events
        if results[event["id"]].get("temporally_close")
    ]
    severity = Counter(str(event.get("severity") or "unknown") for event in valid_events)
    reasons = Counter(
        str(results[event["id"]].get("reason") or "unknown")
        for event in events
        if not results[event["id"]].get("spatial_valid")
    )
    separations = [
        float(results[event["id"]]["path_separation_m"])
        for event in valid_events
        if results[event["id"]].get("path_separation_m") is not None
    ]
    encounter_counts = Counter(str(event.get("encounter_type") or "unknown") for event in events)
    valid_by_encounter = Counter(
        str(event.get("encounter_type") or "unknown") for event in valid_events
    )
    geometry_kinds = Counter(
        str(results[event["id"]].get("geometry_kind") or "unknown")
        for event in valid_events
    )
    arrival_gaps = [
        float(results[event["id"]]["arrival_time_gap_seconds"])
        for event in valid_events
        if results[event["id"]].get("arrival_time_gap_seconds") is not None
    ]
    distance_bins = (0.5, 1.0, 2.0, 3.0, 5.0)
    distance_distribution: dict[str, Counter[str]] = {}
    for event in events:
        result = results[event["id"]]
        distance = result.get("path_separation_m")
        if distance is None:
            distance = result.get("minimum_path_separation_m")
        if distance is None:
            label = "unavailable"
        else:
            value = float(distance)
            lower = 0.0
            label = ">5.0"
            for upper in distance_bins:
                if value <= upper:
                    label = f"{lower:.1f}-{upper:.1f}"
                    break
                lower = upper
        encounter = str(event.get("encounter_type") or "unknown")
        distance_distribution.setdefault(encounter, Counter())[label] += 1
    return {
        "analysis_method": METHOD,
        "candidate_total": len(events),
        "geometry_valid_total": len(valid_events),
        "geometry_invalid_total": len(events) - len(valid_events),
        "spatially_valid_total": len(valid_events),
        "temporally_close_total": len(temporally_close_events),
        "unique_transverse_point_total": sum(
            bool(results[event["id"]].get("unique_point")) for event in valid_events
        ),
        "geometry_kind_counts": dict(sorted(geometry_kinds.items())),
        "severity_counts": dict(sorted(severity.items())),
        "encounter_counts": dict(sorted(encounter_counts.items())),
        "geometry_valid_by_encounter": dict(sorted(valid_by_encounter.items())),
        "path_distance_distribution_by_encounter": {
            encounter: dict(sorted(counts.items()))
            for encounter, counts in sorted(distance_distribution.items())
        },
        "invalid_reason_counts": dict(sorted(reasons.items())),
        "path_separation_m": {
            "minimum": min(separations) if separations else None,
            "maximum": max(separations) if separations else None,
        },
        "observed_arrival_time_gap_seconds": {
            "minimum": min(arrival_gaps) if arrival_gaps else None,
            "median": statistics.median(arrival_gaps) if arrival_gaps else None,
            "maximum": max(arrival_gaps) if arrival_gaps else None,
        },
        "parameters": {
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "conflict_point_tolerance_m": tolerance_m,
            "conflict_point_window_seconds": window_seconds,
            "temporal_reference_seconds": temporal_reference_seconds,
            "validity_semantics": "spatial shared location; observed arrival timing reported separately",
        },
        "ttc_recalculated": False,
    }


def published_coordinates(result: dict[str, Any]) -> tuple[float, float] | None:
    """Expose a marker only for canonical vehicle-centre geometry."""
    if not result.get("spatial_valid", result.get("valid", False)):
        return None
    x, y = result.get("x"), result.get("y")
    if x is None or y is None:
        raise ValueError("有效的 conflict-point 幾何缺少座標")
    return float(x), float(y)


def publish_geometry(
    connection: Any,
    run_id: UUID,
    *,
    tolerance_m: float = DEFAULT_TOLERANCE_M,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
    temporal_reference_seconds: float = DEFAULT_TEMPORAL_REFERENCE_SECONDS,
) -> dict[str, Any]:
    if tolerance_m <= 0 or window_seconds <= 0 or temporal_reference_seconds <= 0:
        raise ValueError("幾何容許值與軌跡視窗必須大於 0")
    # TTC v6 candidates are deliberately independent of Conflict Zone
    # membership.  Conflict Point validity is established here from the
    # persisted physical vehicle-centre paths around the TTC prediction; it
    # must not be gated by, or inferred from, a Conflict Zone lineage.
    prior, events = load_candidates(
        connection, run_id, window_seconds=window_seconds
    )
    results = evaluate_candidates(
        events,
        tolerance_m=tolerance_m,
        temporal_reference_seconds=temporal_reference_seconds,
    )
    summary = geometry_summary(
        events,
        results,
        tolerance_m=tolerance_m,
        window_seconds=window_seconds,
        temporal_reference_seconds=temporal_reference_seconds,
    )
    signature_payload = [
        {
            "event_id": str(event_id),
            "result": result,
        }
        for event_id, result in sorted(results.items(), key=lambda item: str(item[0]))
    ]
    signature = hashlib.sha256(
        (
            prior["source_signature"]
            + METHOD
            + json.dumps(
                {
                    "tolerance_m": tolerance_m,
                    "window_seconds": window_seconds,
                    "temporal_reference_seconds": temporal_reference_seconds,
                    "events": signature_payload,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        ).encode("utf-8")
    ).hexdigest()
    with connection.transaction(), connection.cursor() as cursor:
        locked = cursor.execute(
            "SELECT id,status FROM core.processing_run WHERE id=%s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if not locked or locked["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing_run 狀態不允許寫入 conflict-point 幾何結果")
        latest = cursor.execute(
            """
            SELECT id FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        ).fetchone()
        if not latest or latest["id"] != prior["id"]:
            raise RuntimeError("計算期間 conflict analysis 最新版本已改變")
        attempt = int(
            cursor.execute(
                "SELECT COALESCE(max(attempt),0)+1 AS value FROM core.run_stage WHERE run_id=%s AND name='conflict_geometry'",
                (run_id,),
            ).fetchone()["value"]
        )
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'conflict_geometry',6,%s,'running',now())
            """,
            (run_id, attempt),
        )
        parameters = dict(prior.get("parameters") or {})
        parameters |= {
            "conflict_point_method": METHOD,
            "position_semantics": "observed_vehicle_center_shared_location",
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "conflict_point_tolerance_m": tolerance_m,
            "conflict_point_window_seconds": window_seconds,
            "temporal_reference_seconds": temporal_reference_seconds,
            "temporal_validity_semantics": "reported_separately_not_a_spatial_filter",
            "geometry_calculation_order": "safety_track_then_ttc_then_observed_conflict_point",
            "manual_review_dependency": False,
            "conflict_zone_dependency": False,
            "ttc_recalculated": False,
        }
        complete_summary = dict(prior.get("summary") or {}) | summary | {
            "conflict_analysis_run_id": str(prior["id"]),
            "version": 1,
            "source_signature": signature,
        }
        cursor.execute(
            """
            UPDATE analysis.conflict_analysis_run
            SET status='running',version=1,source_signature=%s,parameters=%s,
                summary='{}'::jsonb,supersedes_id=NULL,started_at=now(),finished_at=NULL
            WHERE id=%s
            """,
            (
                signature,
                Jsonb(parameters),
                prior["id"],
            ),
        )
        for event in events:
            result = results[event["id"]]
            prior_metadata = dict(event.get("metadata") or {})
            metadata = prior_metadata | {
                "conflict_point_geometry": result,
                "ttc_position_semantics": prior_metadata.get("position_semantics")
                or "predicted_collision_position",
                "position_semantics": "observed_vehicle_center_shared_location",
                "coordinate_reference": "canonical_vehicle_pose_v3",
            }
            point = published_coordinates(result)
            x, y = point if point is not None else (None, None)
            cursor.execute(
                """
                UPDATE analysis.conflict_event
                SET geographic_position=NULL,
                    aerial_position=CASE
                        WHEN %s::double precision IS NULL OR %s::double precision IS NULL THEN NULL
                        ELSE ST_MakePoint(%s::double precision,%s::double precision)
                    END,
                    observed_conflict_position=CASE
                        WHEN %s::double precision IS NULL OR %s::double precision IS NULL THEN NULL
                        ELSE ST_MakePoint(%s::double precision,%s::double precision)
                    END,
                    metadata=%s
                WHERE id=%s AND conflict_analysis_run_id=%s
                """,
                (
                    x,
                    y,
                    x,
                    y,
                    x,
                    y,
                    x,
                    y,
                    Jsonb(metadata),
                    event["id"],
                    prior["id"],
                ),
            )
        cursor.execute(
            """
            UPDATE analysis.conflict_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(complete_summary), prior["id"]),
        )
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='conflict_geometry' AND attempt=%s
              AND status='running'
            """,
            (Jsonb(complete_summary), run_id, attempt),
        )
    return complete_summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("SSAS_DATABASE_DSN", "dbname=ssas host=127.0.0.1"),
    )
    parser.add_argument("--postgres-user-env", default="SSAS_LOCAL_POSTGRES_USER")
    parser.add_argument(
        "--postgres-password-env", default="SSAS_LOCAL_POSTGRES_PASSWORD"
    )
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE_M)
    parser.add_argument("--window", type=float, default=DEFAULT_WINDOW_SECONDS)
    parser.add_argument(
        "--temporal-reference",
        type=float,
        default=DEFAULT_TEMPORAL_REFERENCE_SECONDS,
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    user = os.environ.get(arguments.postgres_user_env)
    password = os.environ.get(arguments.postgres_password_env)
    dsn = arguments.postgres_dsn
    if user and "user=" not in dsn and "://" not in dsn:
        dsn = f"{dsn} user={user}"
    try:
        with _connect(dsn, password) as connection:
            result = publish_geometry(
                connection,
                arguments.run_id,
                tolerance_m=arguments.tolerance,
                window_seconds=arguments.window,
                temporal_reference_seconds=arguments.temporal_reference,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"conflict geometry failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
