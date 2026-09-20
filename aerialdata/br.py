#!/usr/bin/env python3
"""Calculate immutable road-section Brake Rate from clean speed triplets.

The published BR corrects the known half-sample timing problem in the legacy
TraCI backward-difference acceleration. It uses a central speed derivative only
when the previous/current/next samples are consecutive, speed-valid, on-network,
and the ego identity is not in the versioned unreliable-ID list.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
import os
import statistics
import sys
from typing import Any, Iterable, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from conflicts import connect, describe


RUN_ID = UUID("09d5d9e4-a14c-4c9c-a748-b3ff396f0189")
BR_ANALYSIS_METHOD = "road-section-clean-central-speed-br-v1"
BR_METRIC_VERSION = "road-section-clean-central-speed-br-v1"
BR_FORMULA = (
    "max(0, -(next_speed_mps - previous_speed_mps) / "
    "(next_time_seconds - previous_time_seconds)), for a clean triplet"
)
HARD_BRAKING_QA_MPS2 = 3.0
SOURCE_SPEED_ABSOLUTE_TOLERANCE_MPS = 1e-9


@dataclass(frozen=True)
class BRContext:
    run_id: UUID
    conflict_analysis_run_id: UUID
    conflict_version: int
    conflict_source_signature: str
    ttc_analysis_run_id: UUID
    ttc_version: int
    ttc_source_signature: str
    kinematics_run_id: UUID
    kinematics_version: int
    kinematics_source_signature: str
    sumo_run_id: UUID
    sumo_version: str
    sumo_source_signature: str
    unreliable_vehicle_ids: tuple[int, ...]


@dataclass(frozen=True)
class BRSourceRow:
    event_id: UUID
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    previous_frame_number: int | None
    previous_time_seconds: float | None
    previous_speed_mps: float | None
    previous_speed_valid: bool
    previous_lane_id: str | None
    previous_source_kind: str | None
    current_speed_mps: float | None
    current_speed_valid: bool
    current_lane_id: str | None
    current_source_kind: str | None
    ttc_ego_speed_mps: float | None
    legacy_br_mps2: float | None
    following_frame_number: int | None
    following_time_seconds: float | None
    following_speed_mps: float | None
    following_speed_valid: bool
    following_lane_id: str | None
    following_source_kind: str | None
    ego_identity_unreliable: bool
    event_identity_fragmentation: bool


@dataclass(frozen=True)
class BRSample:
    event_id: UUID
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    previous_time_seconds: float | None
    previous_speed_mps: float | None
    current_speed_mps: float | None
    following_time_seconds: float | None
    following_speed_mps: float | None
    central_acceleration_mps2: float | None
    legacy_br_mps2: float | None
    br_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class BREventResult:
    event_id: UUID
    maximum_br_mps2: float | None
    maximum_time_seconds: float | None
    sample_count: int
    computed_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]


def _finite(value: object) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def calculate_br(
    source: BRSourceRow,
    *,
    hard_braking_qa_mps2: float = HARD_BRAKING_QA_MPS2,
) -> tuple[float | None, float | None, str, tuple[str, ...]]:
    """Return central acceleration, BR, applicability, and QA flags."""
    if hard_braking_qa_mps2 <= 0:
        raise ValueError("hard_braking_qa_mps2 must be positive")
    if source.ego_identity_unreliable:
        return None, None, "unreliable_ego_identity", (
            "known_ego_identity_fragmentation",
        )

    frames = (
        source.previous_frame_number,
        source.frame_number,
        source.following_frame_number,
    )
    times = (
        source.previous_time_seconds,
        source.time_seconds,
        source.following_time_seconds,
    )
    speeds = (
        source.previous_speed_mps,
        source.current_speed_mps,
        source.following_speed_mps,
    )
    if any(value is None for value in frames) or not all(
        _finite(value) for value in (*times, *speeds)
    ):
        return None, None, "missing_triplet", ("missing_br_speed_triplet",)
    if (
        int(source.previous_frame_number) != source.frame_number - 1
        or int(source.following_frame_number) != source.frame_number + 1
    ):
        return None, None, "nonconsecutive_triplet", (
            "nonconsecutive_br_speed_triplet",
        )
    if not (
        source.previous_speed_valid
        and source.current_speed_valid
        and source.following_speed_valid
    ):
        return None, None, "invalid_speed", ("invalid_br_speed_triplet",)
    if not (
        source.previous_lane_id
        and source.current_lane_id
        and source.following_lane_id
    ):
        return None, None, "off_network_triplet", ("off_network_br_triplet",)
    duration = float(source.following_time_seconds) - float(
        source.previous_time_seconds
    )
    if duration <= 0:
        return None, None, "nonpositive_time", ("invalid_br_time_interval",)

    acceleration = (
        float(source.following_speed_mps) - float(source.previous_speed_mps)
    ) / duration
    value = max(0.0, -acceleration)
    flags: set[str] = set()
    if any(
        kind == "interpolated"
        for kind in (
            source.previous_source_kind,
            source.current_source_kind,
            source.following_source_kind,
        )
    ):
        flags.add("contains_interpolated_speed")
    if source.event_identity_fragmentation:
        flags.add("source_event_known_identity_fragmentation")
    if value >= hard_braking_qa_mps2:
        flags.add("br_at_or_above_3_mps2")
    applicability = "computed_braking" if value > 0 else "computed_not_braking"
    return acceleration, value, applicability, tuple(sorted(flags))


def verify_current_speed(
    current_speed_mps: float | None,
    ttc_ego_speed_mps: float | None,
    *,
    absolute_tolerance_mps: float = SOURCE_SPEED_ABSOLUTE_TOLERANCE_MPS,
) -> None:
    if absolute_tolerance_mps < 0:
        raise ValueError("absolute_tolerance_mps cannot be negative")
    if current_speed_mps is None or ttc_ego_speed_mps is None:
        return
    if not math.isclose(
        float(current_speed_mps),
        float(ttc_ego_speed_mps),
        rel_tol=0.0,
        abs_tol=absolute_tolerance_mps,
    ):
        raise ValueError("kinematics speed does not match TTC ego speed")


def load_context(connection: Any, run_id: UUID) -> BRContext:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            WITH latest_conflict AS (
                SELECT conflict.*
                FROM analysis.conflict_analysis_run AS conflict
                WHERE conflict.run_id=%s AND conflict.status='succeeded'
                ORDER BY conflict.version DESC LIMIT 1
            )
            SELECT conflict.run_id,
                   conflict.id AS conflict_analysis_run_id,
                   conflict.version AS conflict_version,
                   conflict.source_signature AS conflict_source_signature,
                   COALESCE(
                       conflict.parameters->'unreliable_vehicle_ids',
                       '[]'::jsonb
                   ) AS unreliable_vehicle_ids,
                   ttc.id AS ttc_analysis_run_id,
                   ttc.version AS ttc_version,
                   ttc.source_signature AS ttc_source_signature,
                   kinematics.id AS kinematics_run_id,
                   kinematics.version AS kinematics_version,
                   kinematics.source_signature AS kinematics_source_signature,
                   sumo.id AS sumo_run_id,
                   sumo.sumo_version,
                   sumo.source_signature AS sumo_source_signature
            FROM latest_conflict AS conflict
            JOIN analysis.ttc_analysis_run AS ttc
              ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
             AND ttc.status='succeeded'
            JOIN analysis.kinematics_run AS kinematics
              ON kinematics.id=ttc.kinematics_run_id
            JOIN analysis.sumo_run AS sumo ON sumo.id=ttc.sumo_run_id
            """,
            (run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise ValueError("latest conflict analysis has no compatible TTC/kinematics source")
    raw_ids = row["unreliable_vehicle_ids"]
    ids = tuple(sorted(int(value) for value in raw_ids)) if isinstance(raw_ids, list) else ()
    return BRContext(
        run_id=row["run_id"],
        conflict_analysis_run_id=row["conflict_analysis_run_id"],
        conflict_version=int(row["conflict_version"]),
        conflict_source_signature=str(row["conflict_source_signature"]),
        ttc_analysis_run_id=row["ttc_analysis_run_id"],
        ttc_version=int(row["ttc_version"]),
        ttc_source_signature=str(row["ttc_source_signature"]),
        kinematics_run_id=row["kinematics_run_id"],
        kinematics_version=int(row["kinematics_version"]),
        kinematics_source_signature=str(row["kinematics_source_signature"]),
        sumo_run_id=row["sumo_run_id"],
        sumo_version=str(row["sumo_version"]),
        sumo_source_signature=str(row["sumo_source_signature"]),
        unreliable_vehicle_ids=ids,
    )


def load_event_ids(connection: Any, context: BRContext) -> list[UUID]:
    rows = connection.execute(
        """
        SELECT id FROM analysis.conflict_event
        WHERE conflict_analysis_run_id=%s
        ORDER BY id
        """,
        (context.conflict_analysis_run_id,),
    ).fetchall()
    return [row[0] for row in rows]


def load_source_rows(connection: Any, context: BRContext) -> list[BRSourceRow]:
    unreliable = list(context.unreliable_vehicle_ids)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT event.id AS event_id,
                   ego.vehicle_id,
                   leader.vehicle_id AS leader_vehicle_id,
                   scope.frame_number,scope.time_seconds,
                   previous.frame_number AS previous_frame_number,
                   previous.time_seconds AS previous_time_seconds,
                   previous.speed_mps AS previous_speed_mps,
                   COALESCE(previous.speed_valid,false) AS previous_speed_valid,
                   previous_lane.lane_id AS previous_lane_id,
                   previous.source_kind AS previous_source_kind,
                   current.speed_mps AS current_speed_mps,
                   COALESCE(current.speed_valid,false) AS current_speed_valid,
                   current_lane.lane_id AS current_lane_id,
                   current.source_kind AS current_source_kind,
                   ttc_source.ego_speed_mps AS ttc_ego_speed_mps,
                   current_lane.brake_rate_mps2 AS legacy_br_mps2,
                   following.frame_number AS following_frame_number,
                   following.time_seconds AS following_time_seconds,
                   following.speed_mps AS following_speed_mps,
                   COALESCE(following.speed_valid,false) AS following_speed_valid,
                   following_lane.lane_id AS following_lane_id,
                   following.source_kind AS following_source_kind,
                   ego.vehicle_id=ANY(%s) AS ego_identity_unreliable,
                   COALESCE(event.metadata->'quality_flags','[]'::jsonb)
                       ? 'known_identity_fragmentation'
                       AS event_identity_fragmentation
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            JOIN analysis.conflict_participant AS leader
              ON leader.event_id=event.id AND leader.role='foe'
            JOIN analysis.conflict_metric_sample AS scope
              ON scope.event_id=event.id
            JOIN analysis.metric_version AS scope_version
              ON scope_version.id=scope.metric_version_id
            JOIN analysis.metric_definition AS scope_definition
              ON scope_definition.id=scope_version.metric_definition_id
             AND scope_definition.code='TTC'
            LEFT JOIN analysis.kinematics_sample AS current
              ON current.kinematics_run_id=%s
             AND current.vehicle_id=ego.vehicle_id
             AND current.frame_number=scope.frame_number
            LEFT JOIN analysis.kinematics_sample AS previous
              ON previous.kinematics_run_id=%s
             AND previous.vehicle_id=ego.vehicle_id
             AND previous.frame_number=scope.frame_number-1
            LEFT JOIN analysis.kinematics_sample AS following
              ON following.kinematics_run_id=%s
             AND following.vehicle_id=ego.vehicle_id
             AND following.frame_number=scope.frame_number+1
            LEFT JOIN analysis.road_section_safety_sample AS previous_lane
              ON previous_lane.sumo_run_id=%s
             AND previous_lane.vehicle_id=ego.vehicle_id
             AND previous_lane.frame_number=scope.frame_number-1
            LEFT JOIN analysis.road_section_safety_sample AS current_lane
              ON current_lane.sumo_run_id=%s
             AND current_lane.vehicle_id=ego.vehicle_id
             AND current_lane.frame_number=scope.frame_number
            LEFT JOIN analysis.road_section_safety_sample AS following_lane
              ON following_lane.sumo_run_id=%s
             AND following_lane.vehicle_id=ego.vehicle_id
             AND following_lane.frame_number=scope.frame_number+1
            LEFT JOIN analysis.road_section_ttc_sample AS ttc_source
              ON ttc_source.ttc_analysis_run_id=%s
             AND ttc_source.vehicle_id=ego.vehicle_id
             AND ttc_source.leader_vehicle_id=leader.vehicle_id
             AND ttc_source.frame_number=scope.frame_number
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.id,scope.time_seconds,scope.frame_number
            """,
            (
                unreliable,
                context.kinematics_run_id,
                context.kinematics_run_id,
                context.kinematics_run_id,
                context.sumo_run_id,
                context.sumo_run_id,
                context.sumo_run_id,
                context.ttc_analysis_run_id,
                context.conflict_analysis_run_id,
            ),
        )
        rows = cursor.fetchall()

    result: list[BRSourceRow] = []
    for row in rows:
        result.append(
            BRSourceRow(
                event_id=row["event_id"],
                vehicle_id=int(row["vehicle_id"]),
                leader_vehicle_id=int(row["leader_vehicle_id"]),
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["time_seconds"]),
                previous_frame_number=(
                    int(row["previous_frame_number"])
                    if row["previous_frame_number"] is not None
                    else None
                ),
                previous_time_seconds=(
                    float(row["previous_time_seconds"])
                    if _finite(row["previous_time_seconds"])
                    else None
                ),
                previous_speed_mps=(
                    float(row["previous_speed_mps"])
                    if _finite(row["previous_speed_mps"])
                    else None
                ),
                previous_speed_valid=bool(row["previous_speed_valid"]),
                previous_lane_id=row["previous_lane_id"],
                previous_source_kind=row["previous_source_kind"],
                current_speed_mps=(
                    float(row["current_speed_mps"])
                    if _finite(row["current_speed_mps"])
                    else None
                ),
                current_speed_valid=bool(row["current_speed_valid"]),
                current_lane_id=row["current_lane_id"],
                current_source_kind=row["current_source_kind"],
                ttc_ego_speed_mps=(
                    float(row["ttc_ego_speed_mps"])
                    if _finite(row["ttc_ego_speed_mps"])
                    else None
                ),
                legacy_br_mps2=(
                    float(row["legacy_br_mps2"])
                    if _finite(row["legacy_br_mps2"])
                    else None
                ),
                following_frame_number=(
                    int(row["following_frame_number"])
                    if row["following_frame_number"] is not None
                    else None
                ),
                following_time_seconds=(
                    float(row["following_time_seconds"])
                    if _finite(row["following_time_seconds"])
                    else None
                ),
                following_speed_mps=(
                    float(row["following_speed_mps"])
                    if _finite(row["following_speed_mps"])
                    else None
                ),
                following_speed_valid=bool(row["following_speed_valid"]),
                following_lane_id=row["following_lane_id"],
                following_source_kind=row["following_source_kind"],
                ego_identity_unreliable=bool(row["ego_identity_unreliable"]),
                event_identity_fragmentation=bool(
                    row["event_identity_fragmentation"]
                ),
            )
        )
    return result


def calculate_samples(source_rows: Sequence[BRSourceRow]) -> list[BRSample]:
    samples: list[BRSample] = []
    for source in source_rows:
        verify_current_speed(source.current_speed_mps, source.ttc_ego_speed_mps)
        acceleration, value, applicability, flags = calculate_br(source)
        samples.append(
            BRSample(
                event_id=source.event_id,
                vehicle_id=source.vehicle_id,
                leader_vehicle_id=source.leader_vehicle_id,
                frame_number=source.frame_number,
                time_seconds=source.time_seconds,
                previous_time_seconds=source.previous_time_seconds,
                previous_speed_mps=source.previous_speed_mps,
                current_speed_mps=source.current_speed_mps,
                following_time_seconds=source.following_time_seconds,
                following_speed_mps=source.following_speed_mps,
                central_acceleration_mps2=acceleration,
                legacy_br_mps2=source.legacy_br_mps2,
                br_mps2=value,
                applicability=applicability,
                quality_flags=flags,
            )
        )
    return samples


def aggregate_events(
    event_ids: Iterable[UUID],
    samples: Sequence[BRSample],
) -> list[BREventResult]:
    grouped: dict[UUID, list[BRSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.event_id].append(sample)
    results: list[BREventResult] = []
    for event_id in sorted(set(event_ids), key=str):
        event_samples = grouped.get(event_id, [])
        computed = [sample for sample in event_samples if sample.br_mps2 is not None]
        if computed:
            maximum = max(
                computed,
                key=lambda sample: (
                    float(sample.br_mps2),
                    -sample.time_seconds,
                    -sample.frame_number,
                ),
            )
            flags = set(maximum.quality_flags)
            if len(computed) != len(event_samples):
                flags.add("contains_unavailable_br_sample")
            results.append(
                BREventResult(
                    event_id=event_id,
                    maximum_br_mps2=maximum.br_mps2,
                    maximum_time_seconds=maximum.time_seconds,
                    sample_count=len(event_samples),
                    computed_sample_count=len(computed),
                    applicability="computed",
                    quality_flags=tuple(sorted(flags)),
                )
            )
        else:
            flags = {
                flag for sample in event_samples for flag in sample.quality_flags
            }
            flags.add("no_computable_br_sample")
            results.append(
                BREventResult(
                    event_id=event_id,
                    maximum_br_mps2=None,
                    maximum_time_seconds=None,
                    sample_count=len(event_samples),
                    computed_sample_count=0,
                    applicability="insufficient_clean_triplet",
                    quality_flags=tuple(sorted(flags)),
                )
            )
    return results


def source_signature(context: BRContext, samples: Sequence[BRSample]) -> str:
    digest = hashlib.sha256()
    for value in (
        context.conflict_source_signature,
        context.ttc_source_signature,
        context.kinematics_source_signature,
        context.sumo_source_signature,
        BR_ANALYSIS_METHOD,
        BR_FORMULA,
        f"{HARD_BRAKING_QA_MPS2:.12g}",
        json.dumps(context.unreliable_vehicle_ids),
    ):
        digest.update(value.encode("utf-8"))
    for sample in samples:
        digest.update(
            (
                f"{sample.event_id}\t{sample.vehicle_id}\t"
                f"{sample.leader_vehicle_id}\t{sample.frame_number}\t"
                f"{sample.time_seconds:.12g}\t{sample.previous_time_seconds!r}\t"
                f"{sample.previous_speed_mps!r}\t{sample.current_speed_mps!r}\t"
                f"{sample.following_time_seconds!r}\t"
                f"{sample.following_speed_mps!r}\t"
                f"{sample.central_acceleration_mps2!r}\t"
                f"{sample.legacy_br_mps2!r}\t{sample.br_mps2!r}\t"
                f"{sample.applicability}\t{sample.quality_flags!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def _comparison(samples: Sequence[BRSample]) -> dict[str, float | int | None]:
    differences = [
        abs(float(sample.br_mps2) - float(sample.legacy_br_mps2))
        for sample in samples
        if sample.br_mps2 is not None and sample.legacy_br_mps2 is not None
    ]
    return {
        "count": len(differences),
        "mean_absolute_difference_mps2": (
            statistics.fmean(differences) if differences else None
        ),
        "median_absolute_difference_mps2": (
            statistics.median(differences) if differences else None
        ),
        "maximum_absolute_difference_mps2": max(differences) if differences else None,
    }


def summarize(
    event_results: Sequence[BREventResult],
    samples: Sequence[BRSample],
) -> dict[str, Any]:
    return {
        "candidate_event_total": len(event_results),
        "calculated_event_total": sum(
            result.maximum_br_mps2 is not None for result in event_results
        ),
        "unavailable_event_total": sum(
            result.maximum_br_mps2 is None for result in event_results
        ),
        "sample_total": len(samples),
        "calculated_sample_total": sum(sample.br_mps2 is not None for sample in samples),
        "unavailable_sample_total": sum(sample.br_mps2 is None for sample in samples),
        "braking_sample_total": sum(
            sample.br_mps2 is not None and sample.br_mps2 > 0 for sample in samples
        ),
        "hard_braking_qa_sample_total": sum(
            sample.br_mps2 is not None
            and sample.br_mps2 >= HARD_BRAKING_QA_MPS2
            for sample in samples
        ),
        "hard_braking_qa_event_total": sum(
            result.maximum_br_mps2 is not None
            and result.maximum_br_mps2 >= HARD_BRAKING_QA_MPS2
            for result in event_results
        ),
        "event_applicability_counts": dict(
            sorted(Counter(result.applicability for result in event_results).items())
        ),
        "sample_applicability_counts": dict(
            sorted(Counter(sample.applicability for sample in samples).items())
        ),
        "quality_flag_counts": dict(
            sorted(
                Counter(flag for sample in samples for flag in sample.quality_flags).items()
            )
        ),
        "maximum_br_mps2": describe(
            result.maximum_br_mps2
            for result in event_results
            if result.maximum_br_mps2 is not None
        ),
        "sample_br_mps2": describe(
            sample.br_mps2 for sample in samples if sample.br_mps2 is not None
        ),
        "central_acceleration_mps2": describe(
            sample.central_acceleration_mps2
            for sample in samples
            if sample.central_acceleration_mps2 is not None
        ),
        "legacy_br_comparison": _comparison(samples),
        "scope": {
            "included": ["BR"],
            "excluded": [],
            "event_aggregation": "maximum",
            "sample_scope": "source TTC event frames",
        },
        "parameters": {
            "derivative": "central_speed_difference",
            "required_frames": ["frame-1", "frame", "frame+1"],
            "require_speed_valid": True,
            "require_on_network_lane_triplet": True,
            "unreliable_ego_identity_policy": "NULL_with_quality_flag",
            "hard_braking_qa_mps2": HARD_BRAKING_QA_MPS2,
            "source_speed_absolute_tolerance_mps": (
                SOURCE_SPEED_ABSOLUTE_TOLERANCE_MPS
            ),
            "legacy_backward_difference_used_for_result": False,
        },
    }


def _next_attempt(cursor: Any, run_id: UUID) -> int:
    cursor.execute(
        """
        SELECT COALESCE(max(attempt),0)+1
        FROM core.run_stage WHERE run_id=%s AND name='br'
        """,
        (run_id,),
    )
    return int(cursor.fetchone()[0])


def _metric_version(cursor: Any, context: BRContext) -> UUID:
    cursor.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        SELECT definition.id,%s,%s,%s,%s,%s,now()
        FROM analysis.metric_definition AS definition
        WHERE definition.code='BR'
        ON CONFLICT (metric_definition_id,version) DO NOTHING
        """,
        (
            BR_METRIC_VERSION,
            BR_FORMULA,
            Jsonb({"hard_braking_qa_mps2": HARD_BRAKING_QA_MPS2}),
            Jsonb(
                {
                    "analysis_method": BR_ANALYSIS_METHOD,
                    "derivative": "central_speed_difference",
                    "require_speed_valid": True,
                    "require_on_network_lane_triplet": True,
                    "unreliable_ego_identity_policy": "NULL_with_quality_flag",
                    "source_speed_absolute_tolerance_mps": (
                        SOURCE_SPEED_ABSOLUTE_TOLERANCE_MPS
                    ),
                    "legacy_backward_difference_used_for_result": False,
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
        WHERE definition.code='BR' AND version.version=%s
        """,
        (BR_METRIC_VERSION,),
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("BR metric_definition is missing")
    return row[0]


def save_results(
    connection: Any,
    context: BRContext,
    event_results: Sequence[BREventResult],
    samples: Sequence[BRSample],
    *,
    signature: str,
    summary: dict[str, Any],
) -> tuple[UUID, int, UUID]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
            (context.run_id,),
        )
        run = cursor.fetchone()
        if run is None or run[0] not in {"qa_required", "approved"}:
            raise ValueError("processing_run status does not allow BR publication")

        cursor.execute(
            """
            SELECT id FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (context.run_id,),
        )
        latest = cursor.fetchone()
        if latest is None or latest[0] != context.conflict_analysis_run_id:
            raise RuntimeError("source conflict analysis is no longer latest")

        cursor.execute(
            """
            SELECT id FROM analysis.br_analysis_run
            WHERE run_id=%s AND source_signature=%s AND status='succeeded'
            """,
            (context.run_id, signature),
        )
        if cursor.fetchone() is not None:
            raise RuntimeError("this immutable BR input has already been published")

        metric_version_id = _metric_version(cursor, context)
        cursor.execute(
            """
            SELECT COALESCE(max(version),0)+1
            FROM analysis.br_analysis_run WHERE run_id=%s
            """,
            (context.run_id,),
        )
        version = int(cursor.fetchone()[0])
        attempt = _next_attempt(cursor, context.run_id)
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'br',13,%s,'running',now())
            """,
            (context.run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_kinematics_run_id": str(context.kinematics_run_id),
            "source_sumo_run_id": str(context.sumo_run_id),
            "source_conflict_version": context.conflict_version,
            "source_ttc_version": context.ttc_version,
            "source_kinematics_version": context.kinematics_version,
            "event_scope": "source TTC event frames",
            "event_aggregation": "maximum",
            "unreliable_vehicle_ids": list(context.unreliable_vehicle_ids),
        }
        cursor.execute(
            """
            INSERT INTO analysis.br_analysis_run (
                run_id,source_conflict_analysis_run_id,
                source_ttc_analysis_run_id,source_kinematics_run_id,
                source_sumo_run_id,metric_version_id,version,status,method,
                formula,source_signature,parameters
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.conflict_analysis_run_id,
                context.ttc_analysis_run_id,
                context.kinematics_run_id,
                context.sumo_run_id,
                metric_version_id,
                version,
                BR_ANALYSIS_METHOD,
                BR_FORMULA,
                signature,
                Jsonb(parameters),
            ),
        )
        br_analysis_run_id = cursor.fetchone()[0]

        with cursor.copy(
            """
            COPY analysis.conflict_metric_sample (
                event_id,metric_version_id,frame_number,time_seconds,
                value,quality_flags
            ) FROM STDIN
            """
        ) as copy:
            for sample in samples:
                copy.write_row(
                    (
                        sample.event_id,
                        metric_version_id,
                        sample.frame_number,
                        sample.time_seconds,
                        sample.br_mps2,
                        Jsonb(list(sample.quality_flags)),
                    )
                )

        with cursor.copy(
            """
            COPY analysis.conflict_metric_value (
                event_id,metric_version_id,aggregation,value,
                value_time_seconds,quality_flags
            ) FROM STDIN
            """
        ) as copy:
            for result in event_results:
                copy.write_row(
                    (
                        result.event_id,
                        metric_version_id,
                        "max",
                        result.maximum_br_mps2,
                        result.maximum_time_seconds,
                        Jsonb(list(result.quality_flags)),
                    )
                )

        saved_summary = dict(summary) | {
            "br_analysis_run_id": str(br_analysis_run_id),
            "metric_version_id": str(metric_version_id),
            "version": version,
            "source_signature": signature,
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_kinematics_run_id": str(context.kinematics_run_id),
            "source_sumo_run_id": str(context.sumo_run_id),
        }
        cursor.execute(
            """
            UPDATE analysis.br_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_summary), br_analysis_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete br_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='br' AND attempt=%s AND status='running'
            """,
            (Jsonb(saved_summary), context.run_id, attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete BR run_stage")
    return br_analysis_run_id, version, metric_version_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calculate and publish versioned clean central-speed BR only"
    )
    parser.add_argument("--run-id", type=UUID, default=RUN_ID)
    parser.add_argument(
        "--postgres-dsn",
        default="dbname=ssas host=127.0.0.1",
        help="PostgreSQL DSN; credentials are read separately",
    )
    parser.add_argument("--postgres-user-env", default="SSAS_LOCAL_POSTGRES_USER")
    parser.add_argument(
        "--postgres-password-env", default="SSAS_LOCAL_POSTGRES_PASSWORD"
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    user = os.environ.get(arguments.postgres_user_env)
    password = os.environ.get(arguments.postgres_password_env)
    dsn = arguments.postgres_dsn
    if user:
        dsn = f"{dsn} user={user}"
    try:
        with connect(dsn, password) as connection:
            context = load_context(connection, arguments.run_id)
            event_ids = load_event_ids(connection, context)
            source_rows = load_source_rows(connection, context)
            samples = calculate_samples(source_rows)
            event_results = aggregate_events(event_ids, samples)
            signature = source_signature(context, samples)
            result_summary = summarize(event_results, samples) | {
                "run_id": str(context.run_id),
                "analysis_method": BR_ANALYSIS_METHOD,
                "formula": BR_FORMULA,
                "source_signature": signature,
                "source_conflict_analysis_run_id": str(
                    context.conflict_analysis_run_id
                ),
                "source_conflict_version": context.conflict_version,
                "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
                "source_ttc_version": context.ttc_version,
                "source_kinematics_run_id": str(context.kinematics_run_id),
                "source_kinematics_version": context.kinematics_version,
                "source_sumo_run_id": str(context.sumo_run_id),
            }
            output: dict[str, Any] = {"br": result_summary}
            if not arguments.dry_run:
                analysis_id, version, metric_version_id = save_results(
                    connection,
                    context,
                    event_results,
                    samples,
                    signature=signature,
                    summary=result_summary,
                )
                output["br"]["br_analysis_run_id"] = str(analysis_id)
                output["br"]["version"] = version
                output["br"]["metric_version_id"] = str(metric_version_id)
            print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"BR analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
