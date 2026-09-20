#!/usr/bin/env python3
"""Calculate immutable event SGAP from audited physical bumper clearance.

SGAP is deliberately implemented on its own.  It reads the physical clearance
inputs retained by the selected TTC analysis, independently reconstructs the
formula, and publishes only SGAP metric values and samples for the selected
conflict-analysis version.  It does not calculate TGAP, DRAC, MDRAC, or BR.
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
SGAP_ANALYSIS_METHOD = "road-section-physical-bumper-space-gap-v1"
SGAP_METRIC_VERSION = "road-section-physical-bumper-space-gap-v1"
SGAP_FORMULA = (
    "leader_front_position_m - leader_length_m - ego_front_position_m; "
    "SUMO minGap is not subtracted"
)
SOURCE_GAP_ABSOLUTE_TOLERANCE_M = 1e-9
NEAR_ZERO_GAP_M = 0.5


@dataclass(frozen=True)
class SGAPContext:
    run_id: UUID
    conflict_analysis_run_id: UUID
    conflict_version: int
    conflict_source_signature: str
    ttc_analysis_run_id: UUID
    ttc_version: int
    ttc_source_signature: str
    sumo_version: str


@dataclass(frozen=True)
class SGAPSample:
    event_id: UUID
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    sgap_m: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class SGAPEventResult:
    event_id: UUID
    minimum_sgap_m: float | None
    minimum_time_seconds: float | None
    sample_count: int
    computed_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]


def _finite(value: object) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def calculate_sgap(
    *,
    ego_front_position_m: float | None,
    leader_front_position_m: float | None,
    leader_length_m: float | None,
    near_zero_gap_m: float = NEAR_ZERO_GAP_M,
) -> tuple[float | None, str, tuple[str, ...]]:
    """Return physical front-to-rear clearance without subtracting minGap."""
    if near_zero_gap_m < 0:
        raise ValueError("near_zero_gap_m cannot be negative")
    if not all(
        _finite(value)
        for value in (
            ego_front_position_m,
            leader_front_position_m,
            leader_length_m,
        )
    ):
        return None, "missing_input", ("missing_sgap_input",)
    if float(leader_length_m) <= 0:
        return None, "missing_input", ("invalid_leader_vehicle_length",)
    gap = (
        float(leader_front_position_m)
        - float(leader_length_m)
        - float(ego_front_position_m)
    )
    if gap <= 0:
        return None, "nonpositive_gap", ("nonpositive_physical_gap",)
    flags = ("near_zero_space_gap",) if gap < near_zero_gap_m else ()
    return gap, "computed", flags


def verify_source_gap(
    calculated_gap_m: float | None,
    source_gap_m: float | None,
    *,
    absolute_tolerance_m: float = SOURCE_GAP_ABSOLUTE_TOLERANCE_M,
) -> None:
    """Fail closed if the retained TTC physical gap differs from the formula."""
    if absolute_tolerance_m < 0:
        raise ValueError("absolute_tolerance_m cannot be negative")
    if calculated_gap_m is None or source_gap_m is None:
        return
    if not math.isclose(
        float(calculated_gap_m),
        float(source_gap_m),
        rel_tol=0.0,
        abs_tol=absolute_tolerance_m,
    ):
        raise ValueError(
            "source physical gap does not match reconstructed bumper clearance"
        )


def load_context(connection: Any, run_id: UUID) -> SGAPContext:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            WITH latest_conflict AS (
                SELECT conflict.*
                FROM analysis.conflict_analysis_run AS conflict
                WHERE conflict.run_id=%s AND conflict.status='succeeded'
                ORDER BY conflict.version DESC
                LIMIT 1
            )
            SELECT conflict.run_id,
                   conflict.id AS conflict_analysis_run_id,
                   conflict.version AS conflict_version,
                   conflict.source_signature AS conflict_source_signature,
                   ttc.id AS ttc_analysis_run_id,
                   ttc.version AS ttc_version,
                   ttc.source_signature AS ttc_source_signature,
                   sumo.sumo_version
            FROM latest_conflict AS conflict
            JOIN analysis.ttc_analysis_run AS ttc
              ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
             AND ttc.run_id=conflict.run_id
             AND ttc.status='succeeded'
            JOIN analysis.sumo_run AS sumo ON sumo.id=ttc.sumo_run_id
            """,
            (run_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise ValueError(
            "latest conflict analysis is missing or does not reference a succeeded TTC analysis"
        )
    return SGAPContext(
        run_id=row["run_id"],
        conflict_analysis_run_id=row["conflict_analysis_run_id"],
        conflict_version=int(row["conflict_version"]),
        conflict_source_signature=str(row["conflict_source_signature"]),
        ttc_analysis_run_id=row["ttc_analysis_run_id"],
        ttc_version=int(row["ttc_version"]),
        ttc_source_signature=str(row["ttc_source_signature"]),
        sumo_version=str(row["sumo_version"]),
    )


def load_samples(connection: Any, context: SGAPContext) -> list[SGAPSample]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT event.id AS event_id,
                   ego.vehicle_id,
                   leader.vehicle_id AS leader_vehicle_id,
                   event_sample.frame_number,event_sample.time_seconds,
                   source.ego_front_position_m,
                   source.leader_front_position_m,
                   source.leader_length_m,
                   source.physical_gap_m AS source_physical_gap_m,
                   source.quality_flags AS source_quality_flags
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            JOIN analysis.conflict_participant AS leader
              ON leader.event_id=event.id AND leader.role='foe'
            JOIN analysis.conflict_metric_sample AS event_sample
              ON event_sample.event_id=event.id
            JOIN analysis.metric_version AS event_metric_version
              ON event_metric_version.id=event_sample.metric_version_id
            JOIN analysis.metric_definition AS event_metric_definition
              ON event_metric_definition.id=event_metric_version.metric_definition_id
             AND event_metric_definition.code='TTC'
            LEFT JOIN analysis.road_section_ttc_sample AS source
              ON source.ttc_analysis_run_id=%s
             AND source.vehicle_id=ego.vehicle_id
             AND source.leader_vehicle_id=leader.vehicle_id
             AND source.frame_number=event_sample.frame_number
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.id,event_sample.time_seconds,event_sample.frame_number
            """,
            (context.ttc_analysis_run_id, context.conflict_analysis_run_id),
        )
        rows = cursor.fetchall()

    samples: list[SGAPSample] = []
    for row in rows:
        gap, applicability, calculated_flags = calculate_sgap(
            ego_front_position_m=row["ego_front_position_m"],
            leader_front_position_m=row["leader_front_position_m"],
            leader_length_m=row["leader_length_m"],
        )
        verify_source_gap(gap, row["source_physical_gap_m"])
        flags = set(calculated_flags)
        if isinstance(row["source_quality_flags"], (list, tuple)):
            flags.update(str(item) for item in row["source_quality_flags"])
        if row["source_physical_gap_m"] is None:
            flags.add("missing_source_ttc_sample")
        samples.append(
            SGAPSample(
                event_id=row["event_id"],
                vehicle_id=int(row["vehicle_id"]),
                leader_vehicle_id=int(row["leader_vehicle_id"]),
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["time_seconds"]),
                sgap_m=gap,
                applicability=applicability,
                quality_flags=tuple(sorted(flags)),
            )
        )
    return samples


def aggregate_events(
    event_ids: Iterable[UUID],
    samples: Sequence[SGAPSample],
) -> list[SGAPEventResult]:
    grouped: dict[UUID, list[SGAPSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.event_id].append(sample)

    results: list[SGAPEventResult] = []
    for event_id in sorted(set(event_ids), key=str):
        event_samples = grouped.get(event_id, [])
        computed = [sample for sample in event_samples if sample.sgap_m is not None]
        if computed:
            minimum = min(
                computed,
                key=lambda sample: (
                    float(sample.sgap_m),
                    sample.time_seconds,
                    sample.frame_number,
                ),
            )
            results.append(
                SGAPEventResult(
                    event_id=event_id,
                    minimum_sgap_m=minimum.sgap_m,
                    minimum_time_seconds=minimum.time_seconds,
                    sample_count=len(event_samples),
                    computed_sample_count=len(computed),
                    applicability="computed",
                    quality_flags=minimum.quality_flags,
                )
            )
        else:
            flags = {
                flag for sample in event_samples for flag in sample.quality_flags
            }
            flags.add("no_computable_sgap_sample")
            results.append(
                SGAPEventResult(
                    event_id=event_id,
                    minimum_sgap_m=None,
                    minimum_time_seconds=None,
                    sample_count=len(event_samples),
                    computed_sample_count=0,
                    applicability="insufficient_input",
                    quality_flags=tuple(sorted(flags)),
                )
            )
    return results


def load_event_ids(connection: Any, context: SGAPContext) -> list[UUID]:
    rows = connection.execute(
        """
        SELECT id
        FROM analysis.conflict_event
        WHERE conflict_analysis_run_id=%s
        ORDER BY id
        """,
        (context.conflict_analysis_run_id,),
    ).fetchall()
    return [row[0] for row in rows]


def source_signature(
    context: SGAPContext,
    samples: Sequence[SGAPSample],
) -> str:
    digest = hashlib.sha256()
    digest.update(context.conflict_source_signature.encode("utf-8"))
    digest.update(context.ttc_source_signature.encode("utf-8"))
    digest.update(SGAP_ANALYSIS_METHOD.encode("utf-8"))
    digest.update(SGAP_FORMULA.encode("utf-8"))
    digest.update(f"{NEAR_ZERO_GAP_M:.12g}".encode("utf-8"))
    for sample in samples:
        digest.update(
            (
                f"{sample.event_id}\t{sample.vehicle_id}\t"
                f"{sample.leader_vehicle_id}\t{sample.frame_number}\t"
                f"{sample.time_seconds:.12g}\t{sample.sgap_m!r}\t"
                f"{sample.applicability}\t{sample.quality_flags!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def summarize(
    event_results: Sequence[SGAPEventResult],
    samples: Sequence[SGAPSample],
) -> dict[str, Any]:
    return {
        "candidate_event_total": len(event_results),
        "calculated_event_total": sum(
            result.minimum_sgap_m is not None for result in event_results
        ),
        "sample_total": len(samples),
        "calculated_sample_total": sum(
            sample.sgap_m is not None for sample in samples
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
        "near_zero_sample_total": sum(
            "near_zero_space_gap" in sample.quality_flags for sample in samples
        ),
        "near_zero_event_total": sum(
            "near_zero_space_gap" in result.quality_flags
            for result in event_results
        ),
        "minimum_sgap_m": describe(
            result.minimum_sgap_m
            for result in event_results
            if result.minimum_sgap_m is not None
        ),
        "sample_sgap_m": describe(
            sample.sgap_m for sample in samples if sample.sgap_m is not None
        ),
        "scope": {
            "included": ["SGAP"],
            "excluded": ["TGAP", "DRAC", "MDRAC", "BR"],
            "event_aggregation": "minimum",
            "sample_scope": "source TTC candidate-event frames",
        },
        "parameters": {
            "gap_definition": "physical_bumper_clearance",
            "subtract_sumo_min_gap": False,
            "source_gap_absolute_tolerance_m": SOURCE_GAP_ABSOLUTE_TOLERANCE_M,
            "near_zero_gap_m": NEAR_ZERO_GAP_M,
        },
    }


def _next_attempt(cursor: Any, run_id: UUID) -> int:
    cursor.execute(
        """
        SELECT COALESCE(max(attempt),0)+1
        FROM core.run_stage
        WHERE run_id=%s AND name='sgap'
        """,
        (run_id,),
    )
    return int(cursor.fetchone()[0])


def _metric_version(cursor: Any, context: SGAPContext) -> UUID:
    cursor.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        SELECT definition.id,%s,%s,'{}'::jsonb,%s,%s,now()
        FROM analysis.metric_definition AS definition
        WHERE definition.code='SGAP'
        ON CONFLICT (metric_definition_id,version) DO NOTHING
        """,
        (
            SGAP_METRIC_VERSION,
            SGAP_FORMULA,
            Jsonb(
                {
                    "analysis_method": SGAP_ANALYSIS_METHOD,
                    "gap_definition": "physical_bumper_clearance",
                    "subtract_sumo_min_gap": False,
                    "source_gap_absolute_tolerance_m": (
                        SOURCE_GAP_ABSOLUTE_TOLERANCE_M
                    ),
                    "near_zero_gap_m": NEAR_ZERO_GAP_M,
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
        WHERE definition.code='SGAP' AND version.version=%s
        """,
        (SGAP_METRIC_VERSION,),
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("SGAP metric_definition is missing")
    return row[0]


def save_results(
    connection: Any,
    context: SGAPContext,
    event_results: Sequence[SGAPEventResult],
    samples: Sequence[SGAPSample],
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
            raise ValueError("processing_run status does not allow SGAP publication")

        cursor.execute(
            """
            SELECT id
            FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (context.run_id,),
        )
        latest = cursor.fetchone()
        if latest is None or latest[0] != context.conflict_analysis_run_id:
            raise RuntimeError("source conflict analysis is no longer the latest version")

        cursor.execute(
            """
            SELECT id
            FROM analysis.sgap_analysis_run
            WHERE run_id=%s AND source_signature=%s AND status='succeeded'
            """,
            (context.run_id, signature),
        )
        if cursor.fetchone() is not None:
            raise RuntimeError("this immutable SGAP input has already been published")

        metric_version_id = _metric_version(cursor, context)
        cursor.execute(
            """
            SELECT COALESCE(max(version),0)+1
            FROM analysis.sgap_analysis_run
            WHERE run_id=%s
            """,
            (context.run_id,),
        )
        version = int(cursor.fetchone()[0])
        attempt = _next_attempt(cursor, context.run_id)
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'sgap',9,%s,'running',now())
            """,
            (context.run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_conflict_version": context.conflict_version,
            "source_ttc_version": context.ttc_version,
            "event_scope": "source TTC candidate-event frames",
            "event_aggregation": "minimum",
        }
        cursor.execute(
            """
            INSERT INTO analysis.sgap_analysis_run (
                run_id,source_conflict_analysis_run_id,
                source_ttc_analysis_run_id,metric_version_id,version,status,
                method,formula,source_signature,parameters
            ) VALUES (%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.conflict_analysis_run_id,
                context.ttc_analysis_run_id,
                metric_version_id,
                version,
                SGAP_ANALYSIS_METHOD,
                SGAP_FORMULA,
                signature,
                Jsonb(parameters),
            ),
        )
        sgap_analysis_run_id = cursor.fetchone()[0]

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
                        sample.sgap_m,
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
                        "min",
                        result.minimum_sgap_m,
                        result.minimum_time_seconds,
                        Jsonb(list(result.quality_flags)),
                    )
                )

        saved_summary = dict(summary) | {
            "sgap_analysis_run_id": str(sgap_analysis_run_id),
            "metric_version_id": str(metric_version_id),
            "version": version,
            "source_signature": signature,
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
        }
        cursor.execute(
            """
            UPDATE analysis.sgap_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_summary), sgap_analysis_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete sgap_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='sgap' AND attempt=%s
              AND status='running'
            """,
            (Jsonb(saved_summary), context.run_id, attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete SGAP run_stage")
    return sgap_analysis_run_id, version, metric_version_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calculate and publish versioned physical-bumper SGAP only"
    )
    parser.add_argument("--run-id", type=UUID, default=RUN_ID)
    parser.add_argument(
        "--postgres-dsn",
        default="dbname=ssas host=127.0.0.1",
        help="PostgreSQL DSN; credentials are read separately",
    )
    parser.add_argument(
        "--postgres-user-env",
        default="SSAS_LOCAL_POSTGRES_USER",
        help="environment variable containing the local PostgreSQL user",
    )
    parser.add_argument(
        "--postgres-password-env",
        default="SSAS_LOCAL_POSTGRES_PASSWORD",
        help="environment variable containing the local PostgreSQL password",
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
                "analysis_method": SGAP_ANALYSIS_METHOD,
                "formula": SGAP_FORMULA,
                "source_signature": signature,
                "source_conflict_analysis_run_id": str(
                    context.conflict_analysis_run_id
                ),
                "source_conflict_version": context.conflict_version,
                "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
                "source_ttc_version": context.ttc_version,
            }
            output: dict[str, Any] = {"sgap": result_summary}
            if not arguments.dry_run:
                analysis_id, version, metric_version_id = save_results(
                    connection,
                    context,
                    event_results,
                    samples,
                    signature=signature,
                    summary=result_summary,
                )
                output["sgap"]["sgap_analysis_run_id"] = str(analysis_id)
                output["sgap"]["version"] = version
                output["sgap"]["metric_version_id"] = str(metric_version_id)
            print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"SGAP analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
