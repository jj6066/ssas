#!/usr/bin/env python3
"""Replace the current observed-video Brake Rate result."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from fhwa_ttc import METHOD as TTC_METHOD
from metric_descriptions import br_description
from video_br import FORMULA, HARD_BRAKING_QA_MPS2, METHOD, METRIC_VERSION
from safety_lineage import (
    metric_version_for_summary,
    require_matching_physical_lineage,
)
from publish_safety_result import PUBLISHABLE_RUN_STATUSES


def _event_key(row: dict) -> str:
    participants = sorted(int(value) for value in row["participant_ids"])
    metadata = row.get("metadata") or {}
    return ":".join(str(value) for value in (
        participants[0], participants[1], metadata["begin_frame"],
        metadata["critical_frame"], metadata["end_frame"],
    ))


def _same_number(first: Any, second: Any, *, tolerance: float = 1e-10) -> bool:
    if first is None or second is None:
        return first is second
    return math.isclose(float(first), float(second), rel_tol=tolerance, abs_tol=tolerance)


def _require_number(first: Any, second: Any, label: str) -> None:
    if not _same_number(first, second):
        raise ValueError(f"BR {label} mismatch")


def _validate_payload(summary: dict, results: list[dict], samples: list[dict]) -> None:
    parameters = summary.get("parameters") or {}
    if summary.get("method") != METHOD or len(results) != int(summary["event_count"]):
        raise ValueError("BR result method/count mismatch")
    if len(samples) != int(summary["sample_count"]):
        raise ValueError("BR sample count mismatch")
    if parameters.get("network_fields_used") != [] or parameters.get("sumo_dependency") is not False:
        raise ValueError("BR unexpectedly depends on SUMO/network fields")
    if parameters.get("ttc_values_used") is not False:
        raise ValueError("BR must not use TTC values")
    if parameters.get("trajectory_source") != "tracking.physical_kinematics_sample.speed_mps":
        raise ValueError("BR must use persisted physical speed")
    if parameters.get("time_source") != "tracking.physical_kinematics_sample.physical_time_seconds":
        raise ValueError("BR must use persisted physical time")
    if parameters.get("derivative") != "central physical-speed difference over physical time":
        raise ValueError("BR derivative policy mismatch")
    if parameters.get("sub_resolution_policy") != "not_applicable_observed_rate_over_explicit_interval":
        raise ValueError("BR observed-rate resolution policy mismatch")
    if summary.get("source_ttc_method") != TTC_METHOD:
        raise ValueError("BR must use current stable vehicle-pose TTC encounters")
    require_matching_physical_lineage(summary)
    if any(not 1 <= len(row["calculation_description"]) <= 150 for row in results):
        raise ValueError("BR description must contain 1-150 characters")

    by_key = {row["event_key"]: row for row in results}
    if len(by_key) != len(results):
        raise ValueError("duplicate BR event key")
    grouped: dict[str, list[dict]] = defaultdict(list)
    sample_keys: set[tuple[str, int]] = set()
    for sample in samples:
        key = (sample["event_key"], int(sample["frame_number"]))
        if key in sample_keys:
            raise ValueError("duplicate BR event/frame sample")
        sample_keys.add(key)
        if sample["event_key"] not in by_key:
            raise ValueError("BR sample has no event result")
        participants = sample.get("participant_results") or []
        if len(participants) != 2 or len({int(row["vehicle_id"]) for row in participants}) != 2:
            raise ValueError("BR sample must contain two distinct participants")
        expected_ids = {
            int(by_key[sample["event_key"]]["vehicle_1_id"]),
            int(by_key[sample["event_key"]]["vehicle_2_id"]),
        }
        if {int(row["vehicle_id"]) for row in participants} != expected_ids:
            raise ValueError("BR sample participant mismatch")
        finite: list[dict] = []
        for participant in participants:
            if (
                int(participant["current_frame_number"]) != int(sample["frame_number"])
                or not _same_number(participant["current_time_seconds"], sample["time_seconds"])
            ):
                raise ValueError("BR participant sample time mismatch")
            value = participant.get("br_mps2")
            acceleration = participant.get("central_acceleration_mps2")
            if value is None:
                if acceleration is not None:
                    raise ValueError("unavailable BR participant has acceleration")
                continue
            source_values = (
                participant.get("previous_time_seconds"),
                participant.get("previous_speed_mps"),
                participant.get("following_time_seconds"),
                participant.get("following_speed_mps"),
            )
            if any(item is None or not math.isfinite(float(item)) for item in source_values):
                raise ValueError("computed BR participant has invalid source values")
            duration = float(source_values[2]) - float(source_values[0])
            if duration <= 0:
                raise ValueError("BR central-difference duration must be positive")
            expected_acceleration = (float(source_values[3]) - float(source_values[1])) / duration
            _require_number(acceleration, expected_acceleration, "participant acceleration")
            _require_number(value, max(0.0, -expected_acceleration), "participant value")
            has_hard_flag = "br_at_or_above_3_mps2" in participant.get("quality_flags", [])
            if has_hard_flag != (float(value) >= HARD_BRAKING_QA_MPS2):
                raise ValueError("BR participant hard-braking QA mismatch")
            finite.append(participant)
        if finite:
            selected = max(finite, key=lambda row: (float(row["br_mps2"]), -int(row["vehicle_id"])))
            for field in (
                "br_mps2", "braking_vehicle_id", "previous_time_seconds",
                "previous_speed_mps", "following_time_seconds", "following_speed_mps",
                "central_acceleration_mps2",
            ):
                participant_field = "vehicle_id" if field == "braking_vehicle_id" else field
                _require_number(sample.get(field), selected.get(participant_field), f"sample {field}")
        elif any(sample.get(field) is not None for field in (
            "br_mps2", "braking_vehicle_id", "previous_time_seconds", "previous_speed_mps",
            "following_time_seconds", "following_speed_mps", "central_acceleration_mps2",
        )):
            raise ValueError("unavailable BR sample contains computed fields")
        grouped[sample["event_key"]].append(sample)

    for key, result in by_key.items():
        event_samples = grouped.get(key, [])
        finite = [row for row in event_samples if row.get("br_mps2") is not None]
        if int(result["sample_count"]) != len(event_samples):
            raise ValueError("BR event sample count mismatch")
        if int(result["computed_sample_count"]) != len(finite):
            raise ValueError("BR event computed sample count mismatch")
        if int(result["braking_sample_count"]) != sum(float(row["br_mps2"]) > 0 for row in finite):
            raise ValueError("BR event braking sample count mismatch")
        if finite:
            selected = max(finite, key=lambda row: (float(row["br_mps2"]), -float(row["time_seconds"])))
            mapping = {
                "maximum_br_mps2": "br_mps2",
                "maximum_time_seconds": "time_seconds",
                "braking_vehicle_id": "braking_vehicle_id",
                "previous_time_seconds": "previous_time_seconds",
                "previous_speed_mps": "previous_speed_mps",
                "following_time_seconds": "following_time_seconds",
                "following_speed_mps": "following_speed_mps",
                "central_acceleration_mps2": "central_acceleration_mps2",
            }
            for result_field, sample_field in mapping.items():
                _require_number(result.get(result_field), selected.get(sample_field), f"event {result_field}")
            if result.get("applicability") != "computed":
                raise ValueError("computed BR event applicability mismatch")
        elif result.get("maximum_br_mps2") is not None or result.get("applicability") != "insufficient_speed_triplets":
            raise ValueError("unavailable BR event aggregation mismatch")
        if result["calculation_description"] != br_description(result):
            raise ValueError("BR calculation description mismatch")

    values = [float(row["maximum_br_mps2"]) for row in results if row.get("maximum_br_mps2") is not None]
    sample_values = [float(row["br_mps2"]) for row in samples if row.get("br_mps2") is not None]
    expected_counts = {
        "computed_event_total": len(values),
        "zero_event_total": sum(value == 0 for value in values),
        "computed_sample_total": len(sample_values),
        "zero_sample_total": sum(value == 0 for value in sample_values),
        "braking_sample_total": sum(value > 0 for value in sample_values),
        "hard_braking_event_total": sum(value >= HARD_BRAKING_QA_MPS2 for value in values),
        "hard_braking_sample_total": sum(value >= HARD_BRAKING_QA_MPS2 for value in sample_values),
    }
    if any(int(summary[name]) != count for name, count in expected_counts.items()):
        raise ValueError("BR summary count mismatch")


def publish(connection: Any, run_id: UUID, result_dir: Path) -> dict:
    summary = json.loads((result_dir / "summary.json").read_text(encoding="utf-8"))
    require_matching_physical_lineage(summary)
    metric_version = metric_version_for_summary(summary, METRIC_VERSION)
    results = json.loads((result_dir / "results.json").read_text(encoding="utf-8"))
    samples = json.loads((result_dir / "samples.json").read_text(encoding="utf-8"))
    _validate_payload(summary, results, samples)
    parameters = summary.get("parameters") or {}
    by_key = {row["event_key"]: row for row in results}

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE", (run_id,))
        processing = cur.fetchone()
        if not processing or processing["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing run is not publishable")
        cur.execute(
            """SELECT id,version,parameters FROM analysis.conflict_analysis_run
               WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1""",
            (run_id,),
        )
        conflict = cur.fetchone()
        if not conflict or conflict["version"] != int(summary["source_conflict_version"]):
            raise ValueError("current conflict result does not match BR source")
        ttc_id = (conflict.get("parameters") or {}).get("ttc_analysis_run_id")
        if not ttc_id:
            raise ValueError("latest conflict analysis has no TTC encounter provenance")
        cur.execute(
            "SELECT id,method,status,parameters FROM analysis.ttc_analysis_run WHERE id=%s AND run_id=%s",
            (ttc_id, run_id),
        )
        ttc = cur.fetchone()
        if (
            not ttc
            or ttc["status"] != "succeeded"
            or ttc["method"] != TTC_METHOD
            or ttc["method"] != summary["source_ttc_method"]
        ):
            raise ValueError("source TTC encounter provenance does not match")
        lineage = require_matching_physical_lineage(
            summary,
            {"parameters": conflict.get("parameters") or {}},
            {"parameters": ttc.get("parameters") or {}},
        )
        cur.execute(
            """SELECT event.id,event.metadata,
                      array_agg(participant.vehicle_id ORDER BY participant.vehicle_id) AS participant_ids
               FROM analysis.conflict_event event
               JOIN analysis.conflict_participant participant ON participant.event_id=event.id
               WHERE event.conflict_analysis_run_id=%s GROUP BY event.id,event.metadata""",
            (conflict["id"],),
        )
        database_by_key = {_event_key(row): row for row in cur.fetchall()}
        if set(database_by_key) != set(by_key):
            raise ValueError("BR results do not exactly match latest conflict events")

        cur.execute(
            """INSERT INTO analysis.metric_version
                   (metric_definition_id,version,formula,threshold,parameters,sumo_version,effective_from)
               SELECT id,%s,%s,'{}'::jsonb,%s,NULL,now()
               FROM analysis.metric_definition WHERE code='BR'
               ON CONFLICT (metric_definition_id,version) DO NOTHING""",
            (metric_version, FORMULA, Jsonb(parameters | {"analysis_method": METHOD})),
        )
        cur.execute(
            """SELECT version.id FROM analysis.metric_version version
               JOIN analysis.metric_definition definition ON definition.id=version.metric_definition_id
               WHERE definition.code='BR' AND version.version=%s""",
            (metric_version,),
        )
        metric_version_id = cur.fetchone()["id"]
        version = 1
        cur.execute(
            "SELECT COALESCE(max(attempt),0)+1 AS attempt FROM core.run_stage WHERE run_id=%s AND name='br'",
            (run_id,),
        )
        attempt = int(cur.fetchone()["attempt"])
        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'br',13,%s,'running',now())",
            (run_id, attempt),
        )
        run_parameters = parameters | {
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "source_kinematics_run_id": None,
            "source_sumo_run_id": None,
            "physical_lineage": lineage,
            "legacy_kinematics_column_role": (
                "NULL because source_kinematics_run_id references legacy SUMO kinematics; "
                "physical_kinematics_run_id is retained in physical_lineage"
            ),
            "ttc_role": "encounter and time-window provenance only",
            "sumo_dependency": False,
        }
        cur.execute(
            """INSERT INTO analysis.br_analysis_run
                   (run_id,source_conflict_analysis_run_id,source_ttc_analysis_run_id,
                    source_kinematics_run_id,source_sumo_run_id,metric_version_id,
                    version,status,method,formula,source_signature,parameters)
               VALUES (%s,%s,%s,NULL,NULL,%s,%s,'running',%s,%s,%s,%s) RETURNING id""",
            (
                run_id, conflict["id"], ttc["id"], metric_version_id, version,
                METHOD, FORMULA, summary["source_signature"], Jsonb(run_parameters),
            ),
        )
        br_id = cur.fetchone()["id"]
        for row in samples:
            cur.execute(
                """INSERT INTO analysis.conflict_metric_sample
                       (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (
                    database_by_key[row["event_key"]]["id"], metric_version_id,
                    row["frame_number"], row["time_seconds"], row["br_mps2"],
                    Jsonb(list(row["quality_flags"])),
                ),
            )
        for key, event in database_by_key.items():
            row = by_key[key]
            cur.execute(
                """INSERT INTO analysis.conflict_metric_value
                       (event_id,metric_version_id,aggregation,value,value_time_seconds,
                        quality_flags,calculation_description,calculation_inputs)
                   VALUES (%s,%s,'max',%s,%s,%s,%s,%s)""",
                (
                    event["id"], metric_version_id, row["maximum_br_mps2"],
                    row["maximum_time_seconds"], Jsonb(list(row["quality_flags"])),
                    row["calculation_description"], Jsonb(row["calculation_inputs"]),
                ),
            )
        published = summary | {
            "status": "succeeded", "br_analysis_run_id": str(br_id),
            "br_version": version, "metric_version_id": str(metric_version_id),
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
        }
        cur.execute(
            "UPDATE analysis.br_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(published), br_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='br' AND attempt=%s",
            (Jsonb(published), run_id, attempt),
        )
        cur.execute(
            """SELECT count(*) AS total,count(value.value) AS values,
                      count(*) FILTER (WHERE value.value=0) AS zero_values,
                      count(*) FILTER (WHERE value.calculation_description IS NOT NULL) AS descriptions,
                      min(length(value.calculation_description)) AS min_description_chars,
                      max(length(value.calculation_description)) AS max_description_chars
               FROM analysis.conflict_metric_value value
               JOIN analysis.conflict_event event ON event.id=value.event_id
               WHERE event.conflict_analysis_run_id=%s AND value.metric_version_id=%s""",
            (conflict["id"], metric_version_id),
        )
        audit = cur.fetchone()
        cur.execute(
            """SELECT count(*) AS total FROM analysis.conflict_metric_sample sample
               JOIN analysis.conflict_event event ON event.id=sample.event_id
               WHERE event.conflict_analysis_run_id=%s AND sample.metric_version_id=%s""",
            (conflict["id"], metric_version_id),
        )
        sample_total = cur.fetchone()["total"]
        if audit["total"] != len(results) or audit["descriptions"] != len(results) or sample_total != len(samples):
            raise RuntimeError("BR publication audit failed")
        return {
            "br_analysis_run_id": str(br_id), "br_version": version,
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "event_count": audit["total"], "br_value_count": audit["values"],
            "zero_br_count": audit["zero_values"], "sample_count": sample_total,
            "description_count": audit["descriptions"],
            "minimum_description_length": audit["min_description_chars"],
            "maximum_description_length": audit["max_description_chars"],
            "sumo_independent": True, "ttc_values_used": False,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--password")
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--result-dir", type=Path, required=True)
    arguments = parser.parse_args()
    kwargs = {"password": arguments.password} if arguments.password else {}
    with psycopg.connect(arguments.dsn, row_factory=dict_row, **kwargs) as connection:
        result = publish(connection, arguments.run_id, arguments.result_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
