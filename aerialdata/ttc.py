#!/usr/bin/env python3
"""Calculate versioned road-section TTC from physical bumper clearance.

The legacy SUMO safety sample stores a residual gap after subtracting the ego
vehicle's configured minGap.  That residual is retained as provenance only.
This module reconstructs the physical front-to-rear clearance from the same
single-frame lane snapshot and uses it for TTC.  It never updates legacy rows.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
import sys
from typing import Any, Iterable, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from conflicts import (
    AnalysisContext,
    ConflictEvent,
    ConflictParameters,
    ConflictSample,
    connect,
    describe,
    group_conflict_events,
    load_context,
)


TTC_ANALYSIS_METHOD = "road-section-physical-bumper-gap-constant-velocity-v2"
CONFLICT_ANALYSIS_METHOD = "fhwa-ssam-road-section-physical-gap-ttc-v2"
TTC_METRIC_VERSION = "road-section-physical-gap-ttc-v2"
TTC_FORMULA = (
    "(leader_front_position_m - leader_length_m - ego_front_position_m) / "
    "(ego_speed_mps - leader_speed_mps), when physical_gap_m > 0 and "
    "closing_speed_mps > epsilon; SUMO minGap is not subtracted"
)

VEHICLE_LENGTHS_M = {
    2: 4.5,   # passenger car
    3: 2.1,   # motorcycle
    5: 12.0,  # bus
    7: 8.0,   # truck
}


@dataclass(frozen=True)
class TTCSample:
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    lane_id: str
    ego_front_position_m: float | None
    leader_front_position_m: float | None
    leader_length_m: float | None
    source_residual_gap_m: float | None
    physical_gap_m: float | None
    ego_speed_mps: float | None
    leader_speed_mps: float | None
    closing_speed_mps: float | None
    ttc_seconds: float | None
    applicability: str
    x_m: float | None
    y_m: float | None
    source_kind: str | None
    quality_flags: tuple[str, ...]


def _finite(value: object) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def vehicle_length_m(class_id: int | None) -> float | None:
    return VEHICLE_LENGTHS_M.get(int(class_id)) if class_id is not None else None


def calculate_ttc(
    *,
    ego_front_position_m: float | None,
    leader_front_position_m: float | None,
    leader_length_m: float | None,
    ego_speed_mps: float | None,
    leader_speed_mps: float | None,
    closing_speed_epsilon_mps: float = 1e-6,
) -> tuple[float | None, float | None, float | None, str, tuple[str, ...]]:
    """Return physical gap, closing speed, TTC, applicability, and QA flags."""
    required = (
        ego_front_position_m,
        leader_front_position_m,
        leader_length_m,
        ego_speed_mps,
        leader_speed_mps,
    )
    if not all(_finite(value) for value in required):
        return None, None, None, "missing_input", ("missing_ttc_input",)
    physical_gap = (
        float(leader_front_position_m)
        - float(leader_length_m)
        - float(ego_front_position_m)
    )
    closing_speed = float(ego_speed_mps) - float(leader_speed_mps)
    if physical_gap <= 0:
        return (
            physical_gap,
            closing_speed,
            None,
            "nonpositive_gap",
            ("nonpositive_physical_gap",),
        )
    if closing_speed <= closing_speed_epsilon_mps:
        return physical_gap, closing_speed, None, "not_closing", ()
    return physical_gap, closing_speed, physical_gap / closing_speed, "computed", ()


def _flags(value: object, *, prefix: str) -> set[str]:
    if not isinstance(value, (list, tuple)):
        return set()
    return {f"{prefix}_{item}" for item in value}


def load_ttc_samples(
    connection: Any,
    context: AnalysisContext,
    *,
    closing_speed_epsilon_mps: float,
) -> list[TTCSample]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT safety.vehicle_id,safety.leader_vehicle_id,
                   safety.frame_number,safety.time_seconds,safety.lane_id,
                   safety.lane_position_m AS ego_front_position_m,
                   leader_safety.lane_position_m AS leader_front_position_m,
                   leader_safety.lane_id AS leader_lane_id,
                   leader_track.class_id AS leader_class_id,
                   safety.space_gap_m AS source_residual_gap_m,
                   ego_kinematics.x_smooth_m AS x_m,
                   ego_kinematics.y_smooth_m AS y_m,
                   ego_kinematics.speed_mps AS ego_speed_mps,
                   leader_kinematics.speed_mps AS leader_speed_mps,
                   ego_kinematics.source_kind AS source_kind,
                   ego_kinematics.quality_flags AS ego_quality_flags,
                   leader_kinematics.quality_flags AS leader_quality_flags
            FROM analysis.road_section_safety_sample AS safety
            LEFT JOIN analysis.road_section_safety_sample AS leader_safety
              ON leader_safety.sumo_run_id=safety.sumo_run_id
             AND leader_safety.vehicle_id=safety.leader_vehicle_id
             AND leader_safety.frame_number=safety.frame_number
            LEFT JOIN tracking.normalized_track AS leader_track
              ON leader_track.run_id=safety.run_id
             AND leader_track.vehicle_id=safety.leader_vehicle_id
            LEFT JOIN analysis.kinematics_sample AS ego_kinematics
              ON ego_kinematics.kinematics_run_id=%s
             AND ego_kinematics.vehicle_id=safety.vehicle_id
             AND ego_kinematics.frame_number=safety.frame_number
            LEFT JOIN analysis.kinematics_sample AS leader_kinematics
              ON leader_kinematics.kinematics_run_id=%s
             AND leader_kinematics.vehicle_id=safety.leader_vehicle_id
             AND leader_kinematics.frame_number=safety.frame_number
            WHERE safety.sumo_run_id=%s
              AND safety.leader_vehicle_id IS NOT NULL
            ORDER BY safety.frame_number,safety.vehicle_id,safety.leader_vehicle_id
            """,
            (
                context.kinematics_run_id,
                context.kinematics_run_id,
                context.sumo_run_id,
            ),
        )
        rows = cursor.fetchall()

    result: list[TTCSample] = []
    for row in rows:
        length = vehicle_length_m(row["leader_class_id"])
        gap, closing, ttc, applicability, metric_flags = calculate_ttc(
            ego_front_position_m=row["ego_front_position_m"],
            leader_front_position_m=row["leader_front_position_m"],
            leader_length_m=length,
            ego_speed_mps=row["ego_speed_mps"],
            leader_speed_mps=row["leader_speed_mps"],
            closing_speed_epsilon_mps=closing_speed_epsilon_mps,
        )
        flags = set(metric_flags)
        flags.update(_flags(row["ego_quality_flags"], prefix="ego"))
        flags.update(_flags(row["leader_quality_flags"], prefix="leader"))
        if row["leader_lane_id"] is not None and row["leader_lane_id"] != row["lane_id"]:
            gap, closing, ttc, applicability = None, None, None, "missing_input"
            flags.add("different_lane_snapshot")
        if length is None:
            flags.add("unknown_leader_vehicle_class")
        if _finite(gap) and _finite(row["source_residual_gap_m"]):
            correction = float(gap) - float(row["source_residual_gap_m"])
            if not math.isclose(correction, 2.5, abs_tol=1e-9):
                flags.add("unexpected_legacy_gap_offset")
        result.append(
            TTCSample(
                vehicle_id=int(row["vehicle_id"]),
                leader_vehicle_id=int(row["leader_vehicle_id"]),
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["time_seconds"]),
                lane_id=str(row["lane_id"]),
                ego_front_position_m=(
                    float(row["ego_front_position_m"])
                    if _finite(row["ego_front_position_m"])
                    else None
                ),
                leader_front_position_m=(
                    float(row["leader_front_position_m"])
                    if _finite(row["leader_front_position_m"])
                    else None
                ),
                leader_length_m=length,
                source_residual_gap_m=(
                    float(row["source_residual_gap_m"])
                    if _finite(row["source_residual_gap_m"])
                    else None
                ),
                physical_gap_m=gap,
                ego_speed_mps=(
                    float(row["ego_speed_mps"])
                    if _finite(row["ego_speed_mps"])
                    else None
                ),
                leader_speed_mps=(
                    float(row["leader_speed_mps"])
                    if _finite(row["leader_speed_mps"])
                    else None
                ),
                closing_speed_mps=closing,
                ttc_seconds=ttc,
                applicability=applicability,
                x_m=float(row["x_m"]) if _finite(row["x_m"]) else None,
                y_m=float(row["y_m"]) if _finite(row["y_m"]) else None,
                source_kind=(
                    str(row["source_kind"]) if row["source_kind"] is not None else None
                ),
                quality_flags=tuple(sorted(flags)),
            )
        )
    return result


def load_unreliable_vehicle_ids(connection: Any, run_id: UUID) -> list[int]:
    row = connection.execute(
        """
        SELECT parameters->'unreliable_vehicle_ids'
        FROM analysis.conflict_analysis_run
        WHERE run_id=%s AND status='succeeded'
        ORDER BY version DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if row is None or not isinstance(row[0], list):
        return []
    return sorted({int(value) for value in row[0]})


def source_signature(
    context: AnalysisContext,
    samples: Sequence[TTCSample],
    *,
    closing_speed_epsilon_mps: float,
) -> str:
    digest = hashlib.sha256()
    digest.update(context.source_signature.encode("utf-8"))
    digest.update(TTC_ANALYSIS_METHOD.encode("utf-8"))
    digest.update(TTC_FORMULA.encode("utf-8"))
    digest.update(f"{closing_speed_epsilon_mps:.12g}".encode("utf-8"))
    digest.update(json.dumps(VEHICLE_LENGTHS_M, sort_keys=True).encode("utf-8"))
    for row in samples:
        digest.update(
            (
                f"{row.vehicle_id}\t{row.leader_vehicle_id}\t{row.frame_number}\t"
                f"{row.time_seconds:.12g}\t{row.lane_id}\t"
                f"{row.ego_front_position_m!r}\t{row.leader_front_position_m!r}\t"
                f"{row.leader_length_m!r}\t{row.ego_speed_mps!r}\t"
                f"{row.leader_speed_mps!r}\t{row.ttc_seconds!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def ttc_summary(
    samples: Sequence[TTCSample],
    *,
    maximum_ttc_seconds: float,
    closing_speed_epsilon_mps: float,
) -> dict[str, Any]:
    applicability = Counter(row.applicability for row in samples)
    corrections = [
        float(row.physical_gap_m) - float(row.source_residual_gap_m)
        for row in samples
        if _finite(row.physical_gap_m) and _finite(row.source_residual_gap_m)
    ]
    return {
        "sample_count": len(samples),
        "applicability_counts": dict(sorted(applicability.items())),
        "candidate_sample_count": sum(
            row.ttc_seconds is not None
            and 0 <= row.ttc_seconds <= maximum_ttc_seconds
            for row in samples
        ),
        "ttc_seconds": describe(
            row.ttc_seconds for row in samples if row.ttc_seconds is not None
        ),
        "physical_gap_m": describe(
            row.physical_gap_m for row in samples if row.physical_gap_m is not None
        ),
        "closing_speed_mps": describe(
            row.closing_speed_mps
            for row in samples
            if row.closing_speed_mps is not None
        ),
        "legacy_gap_correction_m": describe(corrections),
        "parameters": {
            "maximum_ttc_seconds": maximum_ttc_seconds,
            "closing_speed_epsilon_mps": closing_speed_epsilon_mps,
            "vehicle_lengths_m_by_yolo_class": VEHICLE_LENGTHS_M,
            "subtract_sumo_min_gap": False,
            "constant_velocity_assumption": True,
        },
    }


def conflict_samples(samples: Iterable[TTCSample]) -> list[ConflictSample]:
    return [
        ConflictSample(
            vehicle_id=row.vehicle_id,
            leader_vehicle_id=row.leader_vehicle_id,
            frame_number=row.frame_number,
            time_seconds=row.time_seconds,
            lane_id=row.lane_id,
            x_m=row.x_m,
            y_m=row.y_m,
            ego_speed_mps=row.ego_speed_mps,
            leader_speed_mps=row.leader_speed_mps,
            relative_speed_mps=row.closing_speed_mps,
            space_gap_m=row.physical_gap_m,
            time_gap_seconds=None,
            ttc_seconds=row.ttc_seconds,
            drac_mps2=None,
            mdrac_mps2=None,
            brake_rate_mps2=None,
            source_kind=row.source_kind,
            quality_flags=row.quality_flags,
        )
        for row in samples
        if row.ttc_seconds is not None
    ]


def event_summary(events: Sequence[ConflictEvent]) -> dict[str, Any]:
    return {
        "event_count": len(events),
        "severity_counts": dict(sorted(Counter(row.severity for row in events).items())),
        "encounter_counts": dict(
            sorted(Counter(row.encounter_type for row in events).items())
        ),
        "qa_status_counts": dict(
            sorted(Counter(row.qa_status for row in events).items())
        ),
        "quality_flag_counts": dict(
            sorted(Counter(flag for row in events for flag in row.quality_flags).items())
        ),
        "metric_distributions": {
            "TTC": describe(
                row.metrics["TTC"].value
                for row in events
                if row.metrics["TTC"].value is not None
            )
        },
        "scope": {
            "included": ["TTC"],
            "excluded": ["SGAP", "TGAP", "DRAC", "MDRAC", "BR", "PET", "PPET"],
        },
    }


def _next_attempt(cursor: Any, run_id: UUID, name: str) -> int:
    cursor.execute(
        "SELECT COALESCE(max(attempt),0)+1 FROM core.run_stage WHERE run_id=%s AND name=%s",
        (run_id, name),
    )
    return int(cursor.fetchone()[0])


def _ttc_metric_version(
    cursor: Any,
    context: AnalysisContext,
    parameters: ConflictParameters,
    closing_speed_epsilon_mps: float,
) -> UUID:
    cursor.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        SELECT definition.id,%s,%s,%s,%s,%s,now()
        FROM analysis.metric_definition AS definition
        WHERE definition.code='TTC'
        ON CONFLICT (metric_definition_id,version) DO NOTHING
        """,
        (
            TTC_METRIC_VERSION,
            TTC_FORMULA,
            Jsonb(
                {
                    "event_maximum_ttc_seconds": parameters.maximum_ttc_seconds,
                    "severity_bins_seconds": [
                        parameters.critical_ttc_seconds,
                        parameters.high_ttc_seconds,
                        parameters.maximum_ttc_seconds,
                    ],
                }
            ),
            Jsonb(
                {
                    "analysis_method": TTC_ANALYSIS_METHOD,
                    "closing_speed_epsilon_mps": closing_speed_epsilon_mps,
                    "vehicle_lengths_m_by_yolo_class": VEHICLE_LENGTHS_M,
                    "subtract_sumo_min_gap": False,
                    "constant_velocity_assumption": True,
                }
            ),
            context.sumo_version,
        ),
    )
    cursor.execute(
        """
        SELECT version.id
        FROM analysis.metric_version AS version
        JOIN analysis.metric_definition AS definition
          ON definition.id=version.metric_definition_id
        WHERE definition.code='TTC' AND version.version=%s
        """,
        (TTC_METRIC_VERSION,),
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("TTC metric_definition 不存在")
    return row[0]


def save_results(
    connection: Any,
    context: AnalysisContext,
    samples: Sequence[TTCSample],
    events: Sequence[ConflictEvent],
    *,
    parameters: ConflictParameters,
    closing_speed_epsilon_mps: float,
    unreliable_vehicle_ids: Sequence[int],
    signature: str,
    ttc_run_summary: dict[str, Any],
    conflict_run_summary: dict[str, Any],
) -> tuple[UUID, int, UUID, int]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
            (context.run_id,),
        )
        run = cursor.fetchone()
        if run is None or run[0] not in {"qa_required", "approved"}:
            raise ValueError("processing_run 狀態不允許寫入 TTC")

        cursor.execute(
            "SELECT COALESCE(max(version),0)+1 FROM analysis.ttc_analysis_run WHERE run_id=%s",
            (context.run_id,),
        )
        ttc_version = int(cursor.fetchone()[0])
        ttc_attempt = _next_attempt(cursor, context.run_id, "ttc")
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'ttc',4,%s,'running',now())
            """,
            (context.run_id, ttc_attempt),
        )
        cursor.execute(
            """
            INSERT INTO analysis.ttc_analysis_run
                (run_id,sumo_run_id,kinematics_run_id,version,status,method,
                 formula,source_signature,parameters)
            VALUES (%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.sumo_run_id,
                context.kinematics_run_id,
                ttc_version,
                TTC_ANALYSIS_METHOD,
                TTC_FORMULA,
                signature,
                Jsonb(ttc_run_summary["parameters"]),
            ),
        )
        ttc_run_id = cursor.fetchone()[0]

        with cursor.copy(
            """
            COPY analysis.road_section_ttc_sample (
                ttc_analysis_run_id,run_id,vehicle_id,leader_vehicle_id,
                frame_number,time_seconds,lane_id,ego_front_position_m,
                leader_front_position_m,leader_length_m,source_residual_gap_m,
                physical_gap_m,ego_speed_mps,leader_speed_mps,closing_speed_mps,
                ttc_seconds,applicability,quality_flags
            ) FROM STDIN
            """
        ) as copy:
            for row in samples:
                copy.write_row(
                    (
                        ttc_run_id,
                        context.run_id,
                        row.vehicle_id,
                        row.leader_vehicle_id,
                        row.frame_number,
                        row.time_seconds,
                        row.lane_id,
                        row.ego_front_position_m,
                        row.leader_front_position_m,
                        row.leader_length_m,
                        row.source_residual_gap_m,
                        row.physical_gap_m,
                        row.ego_speed_mps,
                        row.leader_speed_mps,
                        row.closing_speed_mps,
                        row.ttc_seconds,
                        row.applicability,
                        Jsonb(list(row.quality_flags)),
                    )
                )

        saved_ttc_summary = dict(ttc_run_summary) | {
            "ttc_analysis_run_id": str(ttc_run_id),
            "version": ttc_version,
            "source_signature": signature,
        }
        cursor.execute(
            """
            UPDATE analysis.ttc_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_ttc_summary), ttc_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("無法完成 ttc_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='ttc' AND attempt=%s AND status='running'
            """,
            (Jsonb(saved_ttc_summary), context.run_id, ttc_attempt),
        )

        cursor.execute(
            "SELECT COALESCE(max(version),0)+1 FROM analysis.conflict_analysis_run WHERE run_id=%s",
            (context.run_id,),
        )
        conflict_version = int(cursor.fetchone()[0])
        conflict_attempt = _next_attempt(cursor, context.run_id, "conflicts")
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'conflicts',5,%s,'running',now())
            """,
            (context.run_id, conflict_attempt),
        )
        conflict_signature = hashlib.sha256(
            (
                signature
                + CONFLICT_ANALYSIS_METHOD
                + json.dumps(parameters.as_dict(), sort_keys=True)
                + json.dumps(sorted(set(unreliable_vehicle_ids)))
            ).encode("utf-8")
        ).hexdigest()
        complete_parameters = parameters.as_dict() | {
            "analysis_method": CONFLICT_ANALYSIS_METHOD,
            "metric_version": TTC_METRIC_VERSION,
            "ttc_analysis_run_id": str(ttc_run_id),
            "unreliable_vehicle_ids": list(sorted(set(unreliable_vehicle_ids))),
            "included_metrics": ["TTC"],
        }
        cursor.execute(
            """
            INSERT INTO analysis.conflict_analysis_run
                (run_id,sumo_run_id,kinematics_run_id,version,status,
                 source_signature,parameters)
            VALUES (%s,%s,%s,%s,'running',%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.sumo_run_id,
                context.kinematics_run_id,
                conflict_version,
                conflict_signature,
                Jsonb(complete_parameters),
            ),
        )
        conflict_run_id = cursor.fetchone()[0]
        metric_version_id = _ttc_metric_version(
            cursor,
            context,
            parameters,
            closing_speed_epsilon_mps,
        )

        for event in events:
            metadata = {
                "analysis_method": CONFLICT_ANALYSIS_METHOD,
                "ttc_analysis_run_id": str(ttc_run_id),
                "conflict_analysis_run_id": str(conflict_run_id),
                "sumo_run_id": str(context.sumo_run_id),
                "begin_frame": event.begin_frame,
                "critical_frame": event.critical_frame,
                "end_frame": event.end_frame,
                "duration_seconds": event.duration_seconds,
                "sample_count": len(event.samples),
                "lane_ids": sorted({sample.lane_id for sample in event.samples}),
                "quality_flags": list(event.quality_flags),
                "gap_definition": "physical_bumper_clearance",
                "subtract_sumo_min_gap": False,
                "pet_applicability": "not_applicable_road_section",
            }
            cursor.execute(
                """
                INSERT INTO analysis.conflict_event (
                    conflict_analysis_run_id,run_id,event_type,encounter_type,
                    begin_time_seconds,critical_time_seconds,end_time_seconds,
                    geographic_position,aerial_position,severity,qa_status,
                    source_system,metadata
                ) VALUES (
                    %s,%s,'road_section_vehicle_conflict',%s,%s,%s,%s,
                    (
                        SELECT CASE
                                 WHEN sample.latitude IS NULL OR sample.longitude IS NULL
                                   THEN NULL
                                 ELSE ST_SetSRID(ST_MakePoint(sample.longitude,sample.latitude),4326)
                               END
                        FROM tracking.carlist AS sample
                        WHERE sample.run_id=%s AND sample.flag=%s
                          AND sample.frameid=%s
                    ),
                    CASE WHEN %s IS NULL OR %s IS NULL THEN NULL
                         ELSE ST_MakePoint(%s,%s) END,
                    %s,%s,'custom',%s
                ) RETURNING id
                """,
                (
                    conflict_run_id,
                    context.run_id,
                    event.encounter_type,
                    event.begin_time_seconds,
                    event.critical_time_seconds,
                    event.end_time_seconds,
                    context.run_id,
                    event.ego_vehicle_id,
                    event.critical_frame,
                    event.x_m,
                    event.y_m,
                    event.x_m,
                    event.y_m,
                    event.severity,
                    event.qa_status,
                    Jsonb(metadata),
                ),
            )
            event_id = cursor.fetchone()[0]
            cursor.executemany(
                """
                INSERT INTO analysis.conflict_participant
                    (event_id,run_id,vehicle_id,role,participant_order)
                VALUES (%s,%s,%s,%s,%s)
                """,
                [
                    (event_id, context.run_id, event.ego_vehicle_id, "ego", 1),
                    (event_id, context.run_id, event.foe_vehicle_id, "foe", 2),
                ],
            )
            extreme = event.metrics["TTC"]
            cursor.execute(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,
                     value_time_seconds,quality_flags)
                VALUES (%s,%s,'min',%s,%s,%s)
                """,
                (
                    event_id,
                    metric_version_id,
                    extreme.value,
                    extreme.time_seconds,
                    Jsonb(list(extreme.quality_flags)),
                ),
            )
            cursor.executemany(
                """
                INSERT INTO analysis.conflict_metric_sample
                    (event_id,metric_version_id,frame_number,time_seconds,
                     value,quality_flags)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                [
                    (
                        event_id,
                        metric_version_id,
                        sample.frame_number,
                        sample.time_seconds,
                        sample.ttc_seconds,
                        Jsonb(list(sample.quality_flags)),
                    )
                    for sample in event.samples
                ],
            )

        saved_conflict_summary = dict(conflict_run_summary) | {
            "run_id": str(context.run_id),
            "sumo_run_id": str(context.sumo_run_id),
            "ttc_analysis_run_id": str(ttc_run_id),
            "conflict_analysis_run_id": str(conflict_run_id),
            "analysis_method": CONFLICT_ANALYSIS_METHOD,
            "metric_version_ids": {"TTC": str(metric_version_id)},
            "version": conflict_version,
            "source_signature": conflict_signature,
            "parameters": parameters.as_dict(),
        }
        cursor.execute(
            """
            UPDATE analysis.conflict_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_conflict_summary), conflict_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("無法完成新版 conflict_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='conflicts' AND attempt=%s
              AND status='running'
            """,
            (Jsonb(saved_conflict_summary), context.run_id, conflict_attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("無法完成新版 conflicts run_stage")
    return ttc_run_id, ttc_version, conflict_run_id, conflict_version


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="以實際車身淨距重算並版本化保存道路路段 TTC"
    )
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("SSAS_DATABASE_DSN", "dbname=ssas"),
        help="PostgreSQL DSN；預設讀取 SSAS_DATABASE_DSN",
    )
    parser.add_argument("--password")
    parser.add_argument(
        "--postgres-password-env", default="SSAS_LOCAL_POSTGRES_PASSWORD"
    )
    parser.add_argument("--maximum-ttc", type=float, default=1.5)
    parser.add_argument("--critical-ttc", type=float, default=0.5)
    parser.add_argument("--high-ttc", type=float, default=1.0)
    parser.add_argument("--maximum-frame-gap", type=int, default=1)
    parser.add_argument("--maximum-time-gap", type=float, default=0.5)
    parser.add_argument("--minimum-duration", type=float, default=0.5)
    parser.add_argument("--near-zero-gap", type=float, default=0.5)
    parser.add_argument("--ttc-resolution", type=float, default=0.1)
    parser.add_argument("--closing-speed-epsilon", type=float, default=1e-6)
    parser.add_argument("--unreliable-vehicle-id", action="append", type=int)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    parameters = ConflictParameters(
        maximum_ttc_seconds=arguments.maximum_ttc,
        critical_ttc_seconds=arguments.critical_ttc,
        high_ttc_seconds=arguments.high_ttc,
        maximum_frame_gap=arguments.maximum_frame_gap,
        maximum_time_gap_seconds=arguments.maximum_time_gap,
        minimum_duration_seconds=arguments.minimum_duration,
        near_zero_gap_m=arguments.near_zero_gap,
        ttc_resolution_seconds=arguments.ttc_resolution,
    )
    parameters.validate()
    if arguments.closing_speed_epsilon <= 0:
        raise ValueError("closing-speed-epsilon 必須大於 0")
    try:
        password = arguments.password or os.environ.get(arguments.postgres_password_env)
        with connect(arguments.postgres_dsn, password) as connection:
            context = load_context(connection, arguments.run_id)
            unreliable = (
                sorted(set(arguments.unreliable_vehicle_id))
                if arguments.unreliable_vehicle_id is not None
                else load_unreliable_vehicle_ids(connection, context.run_id)
            )
            samples = load_ttc_samples(
                connection,
                context,
                closing_speed_epsilon_mps=arguments.closing_speed_epsilon,
            )
            signature = source_signature(
                context,
                samples,
                closing_speed_epsilon_mps=arguments.closing_speed_epsilon,
            )
            events = group_conflict_events(
                conflict_samples(samples),
                parameters=parameters,
                unreliable_vehicle_ids=unreliable,
            )
            ttc_result = ttc_summary(
                samples,
                maximum_ttc_seconds=parameters.maximum_ttc_seconds,
                closing_speed_epsilon_mps=arguments.closing_speed_epsilon,
            ) | {
                "run_id": str(context.run_id),
                "sumo_run_id": str(context.sumo_run_id),
                "kinematics_run_id": str(context.kinematics_run_id),
                "analysis_method": TTC_ANALYSIS_METHOD,
                "formula": TTC_FORMULA,
                "source_signature": signature,
            }
            conflict_result = event_summary(events)
            output: dict[str, Any] = {
                "ttc": ttc_result,
                "conflicts": conflict_result,
            }
            if not arguments.dry_run:
                ttc_id, ttc_version, conflict_id, conflict_version = save_results(
                    connection,
                    context,
                    samples,
                    events,
                    parameters=parameters,
                    closing_speed_epsilon_mps=arguments.closing_speed_epsilon,
                    unreliable_vehicle_ids=unreliable,
                    signature=signature,
                    ttc_run_summary=ttc_result,
                    conflict_run_summary=conflict_result,
                )
                output["ttc"]["ttc_analysis_run_id"] = str(ttc_id)
                output["ttc"]["version"] = ttc_version
                output["conflicts"]["conflict_analysis_run_id"] = str(conflict_id)
                output["conflicts"]["version"] = conflict_version
            print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"TTC analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
