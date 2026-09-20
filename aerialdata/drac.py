#!/usr/bin/env python3
"""Calculate immutable road-section DRAC from physical-bumper SGAP.

This module publishes DRAC only. It uses the selected SGAP sample and the
same-frame positive closing speed retained by the source TTC analysis. It does
not calculate MDRAC or BR.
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
DRAC_ANALYSIS_METHOD = "road-section-physical-bumper-drac-v1"
DRAC_METRIC_VERSION = "road-section-physical-bumper-drac-v1"
DRAC_FORMULA = (
    "closing_speed_mps^2 / (2 * physical_bumper_sgap_m), when SGAP > 0 "
    "and closing_speed_mps > epsilon"
)
CLOSING_SPEED_EPSILON_MPS = 1e-6
SOURCE_SGAP_ABSOLUTE_TOLERANCE_M = 1e-9
EXTREME_DRAC_QA_MPS2 = 15.0


@dataclass(frozen=True)
class DRACContext:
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
    sumo_version: str


@dataclass(frozen=True)
class DRACSample:
    event_id: UUID
    vehicle_id: int
    leader_vehicle_id: int
    frame_number: int
    time_seconds: float
    source_sgap_m: float | None
    closing_speed_mps: float | None
    drac_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class DRACEventResult:
    event_id: UUID
    maximum_drac_mps2: float | None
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


def calculate_drac(
    *,
    sgap_m: float | None,
    closing_speed_mps: float | None,
    closing_speed_epsilon_mps: float = CLOSING_SPEED_EPSILON_MPS,
    extreme_drac_qa_mps2: float = EXTREME_DRAC_QA_MPS2,
) -> tuple[float | None, str, tuple[str, ...]]:
    """Return DRAC, applicability, and QA flags without clipping values."""
    if closing_speed_epsilon_mps <= 0 or extreme_drac_qa_mps2 <= 0:
        raise ValueError("DRAC parameters must be positive")
    if not _finite(sgap_m) or not _finite(closing_speed_mps):
        return None, "missing_input", ("missing_drac_input",)
    if float(sgap_m) <= 0:
        return None, "nonpositive_gap", ("nonpositive_physical_gap",)
    if float(closing_speed_mps) <= closing_speed_epsilon_mps:
        return None, "not_closing", ()
    value = float(closing_speed_mps) ** 2 / (2.0 * float(sgap_m))
    flags = ("extreme_drac",) if value >= extreme_drac_qa_mps2 else ()
    return value, "computed", flags


def verify_source_sgap(
    source_sgap_m: float | None,
    physical_gap_m: float | None,
    *,
    absolute_tolerance_m: float = SOURCE_SGAP_ABSOLUTE_TOLERANCE_M,
) -> None:
    if absolute_tolerance_m < 0:
        raise ValueError("absolute_tolerance_m cannot be negative")
    if source_sgap_m is None or physical_gap_m is None:
        return
    if not math.isclose(
        float(source_sgap_m),
        float(physical_gap_m),
        rel_tol=0.0,
        abs_tol=absolute_tolerance_m,
    ):
        raise ValueError("source SGAP does not match TTC physical bumper gap")


def load_context(connection: Any, run_id: UUID) -> DRACContext:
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
                   sumo.sumo_version
            FROM latest_conflict AS conflict
            JOIN latest_sgap AS sgap ON true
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
            "latest conflict analysis has no compatible succeeded SGAP analysis"
        )
    return DRACContext(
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
        sumo_version=str(row["sumo_version"]),
    )


def load_event_ids(connection: Any, context: DRACContext) -> list[UUID]:
    rows = connection.execute(
        """
        SELECT id FROM analysis.conflict_event
        WHERE conflict_analysis_run_id=%s
        ORDER BY id
        """,
        (context.conflict_analysis_run_id,),
    ).fetchall()
    return [row[0] for row in rows]


def load_samples(connection: Any, context: DRACContext) -> list[DRACSample]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT event.id AS event_id,
                   ego.vehicle_id,
                   leader.vehicle_id AS leader_vehicle_id,
                   sgap_sample.frame_number,sgap_sample.time_seconds,
                   sgap_sample.value AS source_sgap_m,
                   sgap_sample.quality_flags AS sgap_quality_flags,
                   source.physical_gap_m,
                   source.closing_speed_mps,
                   source.quality_flags AS ttc_quality_flags
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS ego
              ON ego.event_id=event.id AND ego.role='ego'
            JOIN analysis.conflict_participant AS leader
              ON leader.event_id=event.id AND leader.role='foe'
            JOIN analysis.conflict_metric_sample AS sgap_sample
              ON sgap_sample.event_id=event.id
             AND sgap_sample.metric_version_id=%s
            LEFT JOIN analysis.road_section_ttc_sample AS source
              ON source.ttc_analysis_run_id=%s
             AND source.vehicle_id=ego.vehicle_id
             AND source.leader_vehicle_id=leader.vehicle_id
             AND source.frame_number=sgap_sample.frame_number
            WHERE event.conflict_analysis_run_id=%s
            ORDER BY event.id,sgap_sample.time_seconds,sgap_sample.frame_number
            """,
            (
                context.sgap_metric_version_id,
                context.ttc_analysis_run_id,
                context.conflict_analysis_run_id,
            ),
        )
        rows = cursor.fetchall()

    samples: list[DRACSample] = []
    for row in rows:
        verify_source_sgap(row["source_sgap_m"], row["physical_gap_m"])
        value, applicability, calculated_flags = calculate_drac(
            sgap_m=row["source_sgap_m"],
            closing_speed_mps=row["closing_speed_mps"],
        )
        flags = set(calculated_flags)
        for source_flags in (
            row["sgap_quality_flags"],
            row["ttc_quality_flags"],
        ):
            if isinstance(source_flags, (list, tuple)):
                flags.update(str(item) for item in source_flags)
        if row["physical_gap_m"] is None:
            flags.add("missing_source_ttc_sample")
        samples.append(
            DRACSample(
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
                closing_speed_mps=(
                    float(row["closing_speed_mps"])
                    if _finite(row["closing_speed_mps"])
                    else None
                ),
                drac_mps2=value,
                applicability=applicability,
                quality_flags=tuple(sorted(flags)),
            )
        )
    return samples


def aggregate_events(
    event_ids: Iterable[UUID],
    samples: Sequence[DRACSample],
) -> list[DRACEventResult]:
    grouped: dict[UUID, list[DRACSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.event_id].append(sample)

    results: list[DRACEventResult] = []
    for event_id in sorted(set(event_ids), key=str):
        event_samples = grouped.get(event_id, [])
        computed = [sample for sample in event_samples if sample.drac_mps2 is not None]
        if computed:
            maximum = max(
                computed,
                key=lambda sample: (
                    float(sample.drac_mps2),
                    -sample.time_seconds,
                    -sample.frame_number,
                ),
            )
            results.append(
                DRACEventResult(
                    event_id=event_id,
                    maximum_drac_mps2=maximum.drac_mps2,
                    maximum_time_seconds=maximum.time_seconds,
                    sample_count=len(event_samples),
                    computed_sample_count=len(computed),
                    applicability="computed",
                    quality_flags=maximum.quality_flags,
                )
            )
        else:
            flags = {
                flag for sample in event_samples for flag in sample.quality_flags
            }
            flags.add("no_computable_drac_sample")
            results.append(
                DRACEventResult(
                    event_id=event_id,
                    maximum_drac_mps2=None,
                    maximum_time_seconds=None,
                    sample_count=len(event_samples),
                    computed_sample_count=0,
                    applicability="insufficient_input",
                    quality_flags=tuple(sorted(flags)),
                )
            )
    return results


def source_signature(
    context: DRACContext,
    samples: Sequence[DRACSample],
) -> str:
    digest = hashlib.sha256()
    digest.update(context.conflict_source_signature.encode("utf-8"))
    digest.update(context.sgap_source_signature.encode("utf-8"))
    digest.update(context.ttc_source_signature.encode("utf-8"))
    digest.update(DRAC_ANALYSIS_METHOD.encode("utf-8"))
    digest.update(DRAC_FORMULA.encode("utf-8"))
    digest.update(f"{CLOSING_SPEED_EPSILON_MPS:.12g}".encode("utf-8"))
    digest.update(f"{EXTREME_DRAC_QA_MPS2:.12g}".encode("utf-8"))
    for sample in samples:
        digest.update(
            (
                f"{sample.event_id}\t{sample.vehicle_id}\t"
                f"{sample.leader_vehicle_id}\t{sample.frame_number}\t"
                f"{sample.time_seconds:.12g}\t{sample.source_sgap_m!r}\t"
                f"{sample.closing_speed_mps!r}\t{sample.drac_mps2!r}\t"
                f"{sample.applicability}\t{sample.quality_flags!r}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def summarize(
    event_results: Sequence[DRACEventResult],
    samples: Sequence[DRACSample],
) -> dict[str, Any]:
    return {
        "candidate_event_total": len(event_results),
        "calculated_event_total": sum(
            result.maximum_drac_mps2 is not None for result in event_results
        ),
        "sample_total": len(samples),
        "calculated_sample_total": sum(
            sample.drac_mps2 is not None for sample in samples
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
        "extreme_sample_total": sum(
            "extreme_drac" in sample.quality_flags for sample in samples
        ),
        "extreme_event_total": sum(
            "extreme_drac" in result.quality_flags for result in event_results
        ),
        "maximum_drac_mps2": describe(
            result.maximum_drac_mps2
            for result in event_results
            if result.maximum_drac_mps2 is not None
        ),
        "sample_drac_mps2": describe(
            sample.drac_mps2
            for sample in samples
            if sample.drac_mps2 is not None
        ),
        "closing_speed_mps": describe(
            sample.closing_speed_mps
            for sample in samples
            if sample.closing_speed_mps is not None
        ),
        "scope": {
            "included": ["DRAC"],
            "excluded": ["MDRAC", "BR"],
            "event_aggregation": "maximum",
            "sample_scope": "source SGAP event frames",
        },
        "parameters": {
            "gap_definition": "physical_bumper_clearance",
            "closing_speed_epsilon_mps": CLOSING_SPEED_EPSILON_MPS,
            "source_sgap_absolute_tolerance_m": (
                SOURCE_SGAP_ABSOLUTE_TOLERANCE_M
            ),
            "extreme_drac_qa_mps2": EXTREME_DRAC_QA_MPS2,
        },
    }


def _next_attempt(cursor: Any, run_id: UUID) -> int:
    cursor.execute(
        """
        SELECT COALESCE(max(attempt),0)+1
        FROM core.run_stage
        WHERE run_id=%s AND name='drac'
        """,
        (run_id,),
    )
    return int(cursor.fetchone()[0])


def _metric_version(cursor: Any, context: DRACContext) -> UUID:
    cursor.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        SELECT definition.id,%s,%s,'{}'::jsonb,%s,%s,now()
        FROM analysis.metric_definition AS definition
        WHERE definition.code='DRAC'
        ON CONFLICT (metric_definition_id,version) DO NOTHING
        """,
        (
            DRAC_METRIC_VERSION,
            DRAC_FORMULA,
            Jsonb(
                {
                    "analysis_method": DRAC_ANALYSIS_METHOD,
                    "gap_definition": "physical_bumper_clearance",
                    "closing_speed_epsilon_mps": CLOSING_SPEED_EPSILON_MPS,
                    "source_sgap_absolute_tolerance_m": (
                        SOURCE_SGAP_ABSOLUTE_TOLERANCE_M
                    ),
                    "extreme_drac_qa_mps2": EXTREME_DRAC_QA_MPS2,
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
        WHERE definition.code='DRAC' AND version.version=%s
        """,
        (DRAC_METRIC_VERSION,),
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError("DRAC metric_definition is missing")
    return row[0]


def save_results(
    connection: Any,
    context: DRACContext,
    event_results: Sequence[DRACEventResult],
    samples: Sequence[DRACSample],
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
            raise ValueError("processing_run status does not allow DRAC publication")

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
            SELECT id FROM analysis.sgap_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (context.run_id,),
        )
        latest_sgap = cursor.fetchone()
        if latest_sgap is None or latest_sgap[0] != context.sgap_analysis_run_id:
            raise RuntimeError("source SGAP analysis is no longer latest")

        cursor.execute(
            """
            SELECT id FROM analysis.drac_analysis_run
            WHERE run_id=%s AND source_signature=%s AND status='succeeded'
            """,
            (context.run_id, signature),
        )
        if cursor.fetchone() is not None:
            raise RuntimeError("this immutable DRAC input has already been published")

        metric_version_id = _metric_version(cursor, context)
        cursor.execute(
            """
            SELECT COALESCE(max(version),0)+1
            FROM analysis.drac_analysis_run WHERE run_id=%s
            """,
            (context.run_id,),
        )
        version = int(cursor.fetchone()[0])
        attempt = _next_attempt(cursor, context.run_id)
        cursor.execute(
            """
            INSERT INTO core.run_stage
                (run_id,name,sequence,attempt,status,started_at)
            VALUES (%s,'drac',11,%s,'running',now())
            """,
            (context.run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
            "source_conflict_version": context.conflict_version,
            "source_sgap_version": context.sgap_version,
            "source_ttc_version": context.ttc_version,
            "event_scope": "source SGAP event frames",
            "event_aggregation": "maximum",
        }
        cursor.execute(
            """
            INSERT INTO analysis.drac_analysis_run (
                run_id,source_conflict_analysis_run_id,
                source_sgap_analysis_run_id,source_ttc_analysis_run_id,
                metric_version_id,version,status,method,formula,
                source_signature,parameters
            ) VALUES (%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                context.run_id,
                context.conflict_analysis_run_id,
                context.sgap_analysis_run_id,
                context.ttc_analysis_run_id,
                metric_version_id,
                version,
                DRAC_ANALYSIS_METHOD,
                DRAC_FORMULA,
                signature,
                Jsonb(parameters),
            ),
        )
        drac_analysis_run_id = cursor.fetchone()[0]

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
                        sample.drac_mps2,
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
                        result.maximum_drac_mps2,
                        result.maximum_time_seconds,
                        Jsonb(list(result.quality_flags)),
                    )
                )

        saved_summary = dict(summary) | {
            "drac_analysis_run_id": str(drac_analysis_run_id),
            "metric_version_id": str(metric_version_id),
            "version": version,
            "source_signature": signature,
            "source_conflict_analysis_run_id": str(
                context.conflict_analysis_run_id
            ),
            "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
            "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
        }
        cursor.execute(
            """
            UPDATE analysis.drac_analysis_run
            SET status='succeeded',summary=%s,finished_at=now()
            WHERE id=%s AND status='running'
            """,
            (Jsonb(saved_summary), drac_analysis_run_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete drac_analysis_run")
        cursor.execute(
            """
            UPDATE core.run_stage
            SET status='succeeded',finished_at=now(),quality_summary=%s
            WHERE run_id=%s AND name='drac' AND attempt=%s
              AND status='running'
            """,
            (Jsonb(saved_summary), context.run_id, attempt),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("could not complete DRAC run_stage")
    return drac_analysis_run_id, version, metric_version_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calculate and publish versioned physical-bumper DRAC only"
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
                "analysis_method": DRAC_ANALYSIS_METHOD,
                "formula": DRAC_FORMULA,
                "source_signature": signature,
                "source_conflict_analysis_run_id": str(
                    context.conflict_analysis_run_id
                ),
                "source_conflict_version": context.conflict_version,
                "source_sgap_analysis_run_id": str(context.sgap_analysis_run_id),
                "source_sgap_version": context.sgap_version,
                "source_ttc_analysis_run_id": str(context.ttc_analysis_run_id),
                "source_ttc_version": context.ttc_version,
            }
            output: dict[str, Any] = {"drac": result_summary}
            if not arguments.dry_run:
                analysis_id, version, metric_version_id = save_results(
                    connection,
                    context,
                    event_results,
                    samples,
                    signature=signature,
                    summary=result_summary,
                )
                output["drac"]["drac_analysis_run_id"] = str(analysis_id)
                output["drac"]["version"] = version
                output["drac"]["metric_version_id"] = str(metric_version_id)
            print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"DRAC analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
