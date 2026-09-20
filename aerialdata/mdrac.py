#!/usr/bin/env python3
"""Calculate immutable road-section MDRAC with a versioned reaction time.

This module publishes MDRAC only. It uses physical-bumper SGAP, TTC, positive
closing speed, and the independently published DRAC at the same event/frame.
It does not calculate BR.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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

from conflicts import connect, describe


RUN_ID = UUID("09d5d9e4-a14c-4c9c-a748-b3ff396f0189")
MDRAC_ANALYSIS_METHOD = "road-section-physical-bumper-mdrac-prt-v1"
MDRAC_METRIC_VERSION = "road-section-physical-bumper-mdrac-prt-v1"
MDRAC_FORMULA = (
    "closing_speed_mps / (2 * (ttc_seconds - perception_reaction_time_seconds)), "
    "when TTC > PRT and closing_speed_mps > epsilon"
)
PERCEPTION_REACTION_TIME_SECONDS = 1.0
CLOSING_SPEED_EPSILON_MPS = 1e-6
SOURCE_ABSOLUTE_TOLERANCE = 1e-9
REACTION_BOUNDARY_QA_SECONDS = 0.1


@dataclass(frozen=True)
class MDRACContext:
    run_id: UUID
    conflict_analysis_run_id: UUID
    conflict_version: int
    conflict_source_signature: str
    sgap_analysis_run_id: UUID
    sgap_version: int
    sgap_metric_version_id: UUID
    sgap_source_signature: str
    ttc_analysis_run_id: UUID
    ttc_version: int
    ttc_source_signature: str
    drac_analysis_run_id: UUID
    drac_version: int
    drac_metric_version_id: UUID
    drac_source_signature: str
    sumo_version: str


@dataclass(frozen=True)
class MDRACSample:
    event_id: UUID
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    source_sgap_m: float | None
    source_ttc_seconds: float | None
    source_drac_mps2: float | None
    closing_speed_mps: float | None
    mdrac_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class MDRACEventResult:
    event_id: UUID
    maximum_finite_mdrac_mps2: float | None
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


def calculate_mdrac(
    *,
    sgap_m: float | None,
    closing_speed_mps: float | None,
    ttc_seconds: float | None,
    perception_reaction_time_seconds: float = PERCEPTION_REACTION_TIME_SECONDS,
    closing_speed_epsilon_mps: float = CLOSING_SPEED_EPSILON_MPS,
    reaction_boundary_qa_seconds: float = REACTION_BOUNDARY_QA_SECONDS,
) -> tuple[float | None, str, tuple[str, ...]]:
    """Return finite MDRAC or an explicit non-finite applicability state."""
    if (
        perception_reaction_time_seconds <= 0
        or closing_speed_epsilon_mps <= 0
        or reaction_boundary_qa_seconds <= 0
    ):
        raise ValueError("MDRAC parameters must be positive")
    if not _finite(sgap_m) or not _finite(closing_speed_mps) or not _finite(
        ttc_seconds
    ):
        return None, "missing_input", ("missing_mdrac_input",)
    if float(sgap_m) <= 0:
        return None, "nonpositive_gap", ("nonpositive_physical_gap",)
    if float(closing_speed_mps) <= closing_speed_epsilon_mps:
        return None, "not_closing", ()
    if float(ttc_seconds) <= perception_reaction_time_seconds:
        return (
            None,
            "ttc_at_or_below_prt",
            ("mdrac_undefined_at_or_below_prt",),
        )
    value = float(closing_speed_mps) / (
        2.0 * (float(ttc_seconds) - perception_reaction_time_seconds)
    )
    flags = (
        ("mdrac_near_prt_boundary",)
        if float(ttc_seconds) - perception_reaction_time_seconds
        <= reaction_boundary_qa_seconds
        else ()
    )
    return value, "computed", flags


def verify_source_values(
    *,
    sgap_m: float | None,
    physical_gap_m: float | None,
    closing_speed_mps: float | None,
    ttc_seconds: float | None,
    drac_mps2: float | None,
    absolute_tolerance: float = SOURCE_ABSOLUTE_TOLERANCE,
) -> None:
    if absolute_tolerance < 0:
        raise ValueError("absolute_tolerance cannot be negative")
    values = (
        sgap_m,
        physical_gap_m,
        closing_speed_mps,
        ttc_seconds,
        drac_mps2,
    )
    if any(value is None for value in values):
        return
    gap = float(sgap_m)
    closing = float(closing_speed_mps)
    if not math.isclose(
        gap,
        float(physical_gap_m),
        rel_tol=0.0,
        abs_tol=absolute_tolerance,
    ):
        raise ValueError("source SGAP does not match TTC physical bumper gap")
    if gap <= 0 or closing <= 0:
        return
    expected_ttc = gap / closing
    if not math.isclose(
        float(ttc_seconds),
        expected_ttc,
        rel_tol=0.0,
        abs_tol=absolute_tolerance,
    ):
        raise ValueError("source TTC does not match SGAP divided by closing speed")
    expected_drac = closing * closing / (2.0 * gap)
    if not math.isclose(
        float(drac_mps2),
        expected_drac,
        rel_tol=0.0,
        abs_tol=absolute_tolerance,
    ):
        raise ValueError("source DRAC does not match physical bumper inputs")


def load_context(connection: Any, run_id: UUID) -> MDRACContext:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            WITH latest_conflict AS (
                SELECT conflict.*
                FROM analysis.conflict_analysis_run AS conflict
                WHERE conflict.run_id=%s AND conflict.status='succeeded'
                ORDER BY conflict.version DESC LIMIT 1
            ), latest_sgap AS (
                SELECT sgap.*
                FROM analysis.sgap_analysis_run AS sgap
                JOIN latest_conflict AS conflict
                  ON conflict.id=sgap.source_conflict_analysis_run_id
                WHERE sgap.status='succeeded'
                ORDER BY sgap.version DESC LIMIT 1
            ), latest_drac AS (
                SELECT drac.*
                FROM analysis.drac_analysis_run AS drac
                JOIN latest_sgap AS sgap
                  ON sgap.source_conflict_analysis_run_id
                     =drac.source_conflict_analysis_run_id
                 AND sgap.id=drac.source_sgap_analysis_run_id
                 AND sgap.source_ttc_analysis_run_id
                     =drac.source_ttc_analysis_run_id
                WHERE drac.status='succeeded'
                ORDER BY drac.version DESC LIMIT 1
            )
            SELECT conflict.run_id,
                   conflict.id AS conflict_analysis_run_id,
                   conflict.version AS conflict_version,
                   conflict.source_signature AS conflict_source_signature,
                   sgap.id AS sgap_analysis_run_id,
                   sgap.version AS sgap_version,
                   sgap.metric_version_id AS sgap_metric_version_id,
                   sgap.source_signature AS sgap_source_signature,
                   ttc.id AS ttc_analysis_run_id,
                   ttc.version AS ttc_version,
                   ttc.source_signature AS ttc_source_signature,
                   drac.id AS drac_analysis_run_id,
                   drac.version AS drac_version,
                   drac.metric_version_id AS drac_metric_version_id,
                   drac.source_signature AS drac_source_signature,
                   sumo.sumo_version
            FROM latest_conflict AS conflict
            JOIN latest_sgap AS sgap ON true
            JOIN latest_drac AS drac ON true
            JOIN analysis.ttc_analysis_run AS ttc
              ON ttc.id=sgap.source_ttc_analysis_run_id
             AND ttc.run_id=conflict.run_id
             AND ttc.status='succeeded'
            JOIN analysis.sumo_run AS sumo ON sumo.id=ttc.sumo_run_id
            """,
            (run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise ValueError(
            "latest conflict analysis has no compatible succeeded SGAP/DRAC analyses"
        )
    return MDRACContext(
        run_id=row["run_id"],
        conflict_analysis_run_id=row["conflict_analysis_run_id"],
        conflict_version=int(row["conflict_version"]),
        conflict_source_signature=str(row["conflict_source_signature"]),
        sgap_analysis_run_id=row["sgap_analysis_run_id"],
        sgap_version=int(row["sgap_version"]),
        sgap_metric_version_id=row["sgap_metric_version_id"],
        sgap_source_signature=str(row["sgap_source_signature"]),
        ttc_analysis_run_id=row["ttc_analysis_run_id"],
        ttc_version=int(row["ttc_version"]),
        ttc_source_signature=str(row["ttc_source_signature"]),
        drac_analysis_run_id=row["drac_analysis_run_id"],
        drac_version=int(row["drac_version"]),
        drac_metric_version_id=row["drac_metric_version_id"],
        drac_source_signature=str(row["drac_source_signature"]),
        sumo_version=str(row["sumo_version"]),
    )


def load_event_ids(connection: Any, context: MDRACContext) -> list[UUID]:
    rows = connection.execute(
        """
        SELECT id FROM analysis.conflict_event
        WHERE conflict_analysis_run_id=%s
        ORDER BY id
        """,
        (context.conflict_analysis_run_id,),
    ).fetchall()
    return [row[0] for row in rows]


def load_samples(connection: Any, context: MDRACContext) -> list[MDRACSample]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT event.id AS event_id,
                   ego.vehicle_id,
                   leader.vehicle_id AS leader_vehicle_id,
                   sgap.frame_number,sgap.time_seconds,
                   sgap.value AS source_sgap_m,
                   sgap.quality_flags AS sgap_quality_flags,
                   source.physical_gap_m,source.closing_speed_mps,
                   source.ttc_seconds AS source_ttc_seconds,
                   source.quality_flags AS ttc_quality_flags,
                   drac.value AS source_drac_mps2,
                   drac.quality_flags AS drac_quality_flags
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            JOIN analysis.conflict_participant AS leader
              ON leader.event_id=event.id AND leader.role='foe'
            JOIN analysis.conflict_metric_sample AS sgap
              ON sgap.event_id=event.id
             AND sgap.metric_version_id=%s
            LEFT JOIN analysis.road_section_ttc_sample AS source
              ON source.ttc_analysis_run_id=%s
             AND source.vehicle_id=ego.vehicle_id
             AND source.leader_vehicle_id=leader.vehicle_id
             AND source.frame_number=sgap.frame_number
            LEFT JOIN analysis.conflict_metric_sample AS drac
              ON drac.event_id=event.id
             AND drac.metric_version_id=%s
             AND drac.frame_number=sgap.frame_number
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.id,sgap.time_seconds,sgap.frame_number
            """,
            (
                context.sgap_metric_version_id,
                context.ttc_analysis_run_id,
                context.drac_metric_version_id,
                context.conflict_analysis_run_id,
            ),
        )
        rows = cursor.fetchall()

    samples: list[MDRACSample] = []
    for row in rows:
        verify_source_values(
            sgap_m=row["source_sgap_m"],
            physical_gap_m=row["physical_gap_m"],
            closing_speed_mps=row["closing_speed_mps"],
            ttc_seconds=row["source_ttc_seconds"],
            drac_mps2=row["source_drac_mps2"],
        )
        value, applicability, calculated_flags = calculate_mdrac(
            sgap_m=row["source_sgap_m"],
            closing_speed_mps=row["closing_speed_mps"],
            ttc_seconds=row["source_ttc_seconds"],
        )
        flags = set(calculated_flags)
        for source_flags in (
            row["sgap_quality_flags"],
            row["ttc_quality_flags"],
            row["drac_quality_flags"],
        ):
            if isinstance(source_flags, (list, tuple)):
                flags.update(str(item) for item in source_flags)
        if row["physical_gap_m"] is None:
            flags.add("missing_source_ttc_sample")
        if row["source_drac_mps2"] is None:
            flags.add("missing_source_drac_sample")
        samples.append(
            MDRACSample(
                event_id=row["event_id"],
                vehicle_id=int(row["vehicle_id"]),
                leader_vehicle_id=int(row["leader_vehicle_id"]),
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["time_seconds"]),
                source_sgap_m=(
                    float(row["source_sgap_m"])
                    if _finite(row["source_sgap_m"])
                    else None
                ),
                source_ttc_seconds=(
                    float(row["source_ttc_seconds"])
                    if _finite(row["source_ttc_seconds"])
                    else None
                ),
                source_drac_mps2=(
                    float(row["source_drac_mps2"])
                    if _finite(row["source_drac_mps2"])
                    else None
                ),
                closing_speed_mps=(
                    float(row["closing_speed_mps"])
                    if _finite(row["closing_speed_mps"])
                    else None
                ),
                mdrac_mps2=value,
                applicability=applicability,
                quality_flags=tuple(sorted(flags)),
            )
        )
    return samples


def aggregate_events(
    event_ids: Iterable[UUID],
    samples: Sequence[MDRACSample],
) -> list[MDRACEventResult]:
    grouped: dict[UUID, list[MDRACSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.event_id].append(sample)

    results: list[MDRACEventResult] = []
    for event_id in sorted(set(event_ids), key=str):
        event_samples = grouped.get(event_id, [])
        computed = [
            sample for sample in event_samples if sample.mdrac_mps2 is not None
        ]
        contains_undefined = any(
            sample.applicability == "ttc_at_or_below_prt"
            for sample in event_samples
        )
        if computed:
            maximum = max(
                computed,
                key=lambda sample: (
                    float(sample.mdrac_mps2),
                    -sample.time_seconds,
                    -sample.frame_number,
                ),
            )
            flags = set(maximum.quality_flags)
            if contains_undefined:
                flags.add("contains_mdrac_undefined_at_or_below_prt")
            results.append(
                MDRACEventResult(
                    event_id=event_id,
                    maximum_finite_mdrac_mps2=maximum.mdrac_mps2,
                    maximum_time_seconds=maximum.time_seconds,
                    sample_count=len(event_samples),
                    computed_sample_count=len(computed),
                    applicability="computed_finite_maximum",
                    quality_flags=tuple(sorted(flags)),
                )
            )
        else:
            flags = {
                flag for sample in event_samples for flag in sample.quality_flags
            }
            flags.add("no_computable_mdrac_sample")
            results.append(
                MDRACEventResult(
                    event_id=event_id,
                    maximum_finite_mdrac_mps2=None,
                    maximum_time_seconds=None,
                    sample_count=len(event_samples),
                    computed_sample_count=0,
                    applicability="insufficient_finite_input",
                    quality_flags=tuple(sorted(flags)),
                )
            )
    return results


def source_signature(
    context: MDRACContext,
    samples: Sequence[MDRACSample],
) -> str:
    digest = hashlib.sha256()
    for value in (
        context.conflict_source_signature,
        context.sgap_source_signature,
        context.ttc_source_signature,
        context.drac_source_signature,
        MDRAC_ANALYSIS_METHOD,
        MDRAC_FORMULA,
        f"{PERCEPTION_REACTION_TIME_SECONDS:.12g}",
        f"{CLOSING_SPEED_EPSILON_MPS:.12g}",
        f"{REACTION_BOUNDARY_QA_SECONDS:.12g}",
    ):
        digest.update(value.encode("utf-8"))
    for sample in samples:
        digest.update(
            (
                f"{sample.event_id}\t{sample.vehicle_id}\t"
                f"{sample.leader_vehicle_id}\t{sample.frame_number}\t"
                f"{sample.time_seconds:.12g}\t{sample.source_sgap_m!r}\t"
                f"{sample.source_ttc_seconds!r}\t{sample.source_drac_mps2!r}\t"
                f"{sample.closing_speed_mps!r}\t{sample.mdrac_mps2!r}\t"
                f"{sample.applicability}\t{sample.quality_flags!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def summarize(
    event_results: Sequence[MDRACEventResult],
    samples: Sequence[MDRACSample],
) -> dict[str, Any]:
    return {
        "candidate_event_total": len(event_results),
        "calculated_event_total": sum(
            result.maximum_finite_mdrac_mps2 is not None
            for result in event_results
        ),
        "unavailable_event_total": sum(
            result.maximum_finite_mdrac_mps2 is None
            for result in event_results
        ),
        "event_with_ttc_at_or_below_prt_total": sum(
            "contains_mdrac_undefined_at_or_below_prt" in result.quality_flags
            or "mdrac_undefined_at_or_below_prt" in result.quality_flags
            for result in event_results
        ),
        "sample_total": len(samples),
        "calculated_sample_total": sum(
            sample.mdrac_mps2 is not None for sample in samples
        ),
        "ttc_at_or_below_prt_sample_total": sum(
            sample.applicability == "ttc_at_or_below_prt" for sample in samples
        ),
        "event_applicability_counts": dict(
            sorted(Counter(result.applicability for result in event_results).items())
        ),
        "sample_applicability_counts": dict(
            sorted(Counter(sample.applicability for sample in samples).items())
        ),
        "quality_flag_counts": dict(
            sorted(
                Counter(
                    flag for sample in samples for flag in sample.quality_flags
                ).items()
            )
        ),
        "maximum_finite_mdrac_mps2": describe(
            result.maximum_finite_mdrac_mps2
            for result in event_results
            if result.maximum_finite_mdrac_mps2 is not None
        ),
        "sample_finite_mdrac_mps2": describe(
            sample.mdrac_mps2
            for sample in samples
            if sample.mdrac_mps2 is not None
        ),
        "source_ttc_seconds": describe(
            sample.source_ttc_seconds
            for sample in samples
            if sample.source_ttc_seconds is not None
        ),
        "closing_speed_mps": describe(
            sample.closing_speed_mps
            for sample in samples
            if sample.closing_speed_mps is not None
        ),
        "scope": {
            "included": ["MDRAC"],
            "excluded": ["BR"],
            "event_aggregation": "maximum_finite_value",
            "sample_scope": "source SGAP event frames",
        },
        "parameters": {
            "gap_definition": "physical_bumper_clearance",
            "perception_reaction_time_seconds": (
                PERCEPTION_REACTION_TIME_SECONDS
            ),
            "closing_speed_epsilon_mps": CLOSING_SPEED_EPSILON_MPS,
            "source_absolute_tolerance": SOURCE_ABSOLUTE_TOLERANCE,
            "reaction_boundary_qa_seconds": REACTION_BOUNDARY_QA_SECONDS,
            "nonfinite_representation": "NULL_with_quality_flag",
        },
    }


def _next_attempt(cursor: Any, run_id: UUID) -> int:
    cursor.execute(
        """
        SELECT COALESCE(max(attempt),0)+1
        FROM core.run_stage
        WHERE run_id=%s AND name='mdrac'
        """,
        (run_id,),
    )
    return int(cursor.fetchone()[0])


def _metric_version(cursor: Any, context: MDRACContext) -> UUID:
    cursor.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        SELECT definition.id,%s,%s,'{}'::jsonb,%s,%s,now()
        FROM analysis.metric_definition AS definition
        WHERE definition.code='MDRAC'
        ON CONFLICT (metric_definition_id,version) DO NOTHING
        """,
        (
            MDRAC_METRIC_VERSION,
            MDRAC_FORMULA,
            Jsonb(
                {
                    "analysis_method": MDRAC_ANALYSIS_METHOD,
                    "gap_definition": "physical_bumper_clearance",
                    "perception_reaction_time_seconds": (
                        PERCEPTION_REACTION_TIME_SECONDS
                    ),
                    "closing_speed_epsilon_mps": CLOSING_SPEED_EPSILON_MPS,
                    "source_absolute_tolerance": SOURCE_ABSOLUTE_TOLERANCE,
                    "reaction_boundary_qa_seconds": (
                        REACTION_BOUNDARY_QA_SECONDS
                    ),
                    "nonfinite_representation": "NULL_with_quality_flag",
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
        WHERE definition.code='MDRAC' AND version.version=%s
        """,
        (MDRAC_METRIC_VERSION,),
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("MDRAC metric_definition is missing")
    return row[0]


def save_results(
    connection: Any,
    context: MDRACContext,
    event_results: Sequence[MDRACEventResult],
    samples: Sequence[MDRACSample],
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
            raise ValueError("processing_run status does not allow MDRAC publication")

        for table, expected_id in (
            ("conflict_analysis_run", context.conflict_analysis_run_id),
            ("sgap_analysis_run", context.sgap_analysis_run_id),
            ("drac_analysis_run", context.drac_analysis_run_id),
        ):
            cursor.execute(
                f"""
                SELECT id FROM analysis.{table}
                WHERE run_id=%s AND status='succeeded'
                ORDER BY version DESC LIMIT 1
                """,
                (context.run_id,),
            )
            latest = cursor.fetchone()
            if latest is None or latest[0] != expected_id:
                raise RuntimeError(f"source {table} is no longer latest")

        cursor.execute(
            """
            SELECT id FROM analysis.mdrac_analysis_run
            WHERE run_id=%s AND source_signature=%s AND status='succeeded'
            """,
            (context.run_id, signature),
        )
        if cursor.fetchone() is not None:
            raise RuntimeError("this immutable MDRAC input has already been published")

        metric_version_id = _metric_version(cursor, context)
        cursor.execute(
            """
            SELECT COALESCE(max(version),0)+1
            FROM analysis.mdrac_analysis_run WHERE run_id=%s
            """,
            (context.run_id,),
        )
        version = int(cursor.fetchone()[0])
        attempt = _next_attempt(cursor, context.run_id)
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'mdrac',12,%s,'running',now())
            """,
            (context.run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_drac_analysis_run_id": str(context.drac_analysis_run_id),
            "source_conflict_version": context.conflict_version,
            "source_sgap_version": context.sgap_version,
            "source_ttc_version": context.ttc_version,
            "source_drac_version": context.drac_version,
            "event_scope": "source SGAP event frames",
            "event_aggregation": "maximum_finite_value",
        }
        cursor.execute(
            """
            INSERT INTO analysis.mdrac_analysis_run (
                run_id,source_conflict_analysis_run_id,
                source_sgap_analysis_run_id,source_ttc_analysis_run_id,
                source_drac_analysis_run_id,metric_version_id,version,status,
                method,formula,source_signature,parameters
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.conflict_analysis_run_id,
                context.sgap_analysis_run_id,
                context.ttc_analysis_run_id,
                context.drac_analysis_run_id,
                metric_version_id,
                version,
                MDRAC_ANALYSIS_METHOD,
                MDRAC_FORMULA,
                signature,
                Jsonb(parameters),
            ),
        )
        mdrac_analysis_run_id = cursor.fetchone()[0]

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
                        sample.mdrac_mps2,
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
                        result.maximum_finite_mdrac_mps2,
                        result.maximum_time_seconds,
                        Jsonb(list(result.quality_flags)),
                    )
                )

        saved_summary = dict(summary) | {
            "mdrac_analysis_run_id": str(mdrac_analysis_run_id),
            "metric_version_id": str(metric_version_id),
            "version": version,
            "source_signature": signature,
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_drac_analysis_run_id": str(context.drac_analysis_run_id),
        }
        cursor.execute(
            """
            UPDATE analysis.mdrac_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_summary), mdrac_analysis_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete mdrac_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='mdrac' AND attempt=%s
              AND status='running'
            """,
            (Jsonb(saved_summary), context.run_id, attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete MDRAC run_stage")
    return mdrac_analysis_run_id, version, metric_version_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calculate and publish versioned physical-bumper MDRAC only"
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
            samples = load_samples(connection, context)
            event_results = aggregate_events(event_ids, samples)
            signature = source_signature(context, samples)
            result_summary = summarize(event_results, samples) | {
                "run_id": str(context.run_id),
                "analysis_method": MDRAC_ANALYSIS_METHOD,
                "formula": MDRAC_FORMULA,
                "source_signature": signature,
                "source_conflict_analysis_run_id": str(
                    context.conflict_analysis_run_id
                ),
                "source_conflict_version": context.conflict_version,
                "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
                "source_sgap_version": context.sgap_version,
                "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
                "source_ttc_version": context.ttc_version,
                "source_drac_analysis_run_id": str(context.drac_analysis_run_id),
                "source_drac_version": context.drac_version,
            }
            output: dict[str, Any] = {"mdrac": result_summary}
            if not arguments.dry_run:
                analysis_id, version, metric_version_id = save_results(
                    connection,
                    context,
                    event_results,
                    samples,
                    signature=signature,
                    summary=result_summary,
                )
                output["mdrac"]["mdrac_analysis_run_id"] = str(analysis_id)
                output["mdrac"]["version"] = version
                output["mdrac"]["metric_version_id"] = str(metric_version_id)
            print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"MDRAC analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
