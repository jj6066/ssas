#!/usr/bin/env python3
"""Replace the current FHWA observed-OBB PET result."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from fhwa_pet import FORMULA, METHOD, METRIC_VERSION
from fhwa_ttc import METHOD as TTC_METHOD
from safety_lineage import metric_version_for_summary, require_matching_physical_lineage
from publish_safety_result import PUBLISHABLE_RUN_STATUSES


def _event_key_from_database(row: dict) -> str:
    participants = sorted(int(value) for value in row["participant_ids"])
    metadata = row.get("metadata") or {}
    return ":".join(
        str(value)
        for value in (
            participants[0], participants[1], metadata["begin_frame"],
            metadata["critical_frame"], metadata["end_frame"],
        )
    )


def publish(connection: Any, run_id: UUID, result_dir: Path) -> dict:
    summary = json.loads((result_dir / "summary.json").read_text(encoding="utf-8"))
    require_matching_physical_lineage(summary)
    metric_version = metric_version_for_summary(summary, METRIC_VERSION)
    results = json.loads((result_dir / "results.json").read_text(encoding="utf-8"))
    if summary.get("method") != METHOD or len(results) != int(summary["event_count"]):
        raise ValueError("PET result method/count mismatch")
    summary_parameters = summary.get("parameters") or {}
    if summary_parameters.get("network_fields_used") != []:
        raise ValueError("FHWA PET unexpectedly used network fields")
    if summary.get("source_ttc_method") != TTC_METHOD:
        raise ValueError("PET must use current physical stable-pose TTC")
    if not summary.get("source_ttc_artifact_signature"):
        raise ValueError("PET is missing source TTC artifact signature")
    if summary_parameters.get("observed_conflict_point_used") is not False:
        raise ValueError("PET must not use observed Conflict Point validity")
    if summary_parameters.get("pet_validity_independent_of_observed_conflict_point") is not True:
        raise ValueError("PET/Conflict Point validity independence is not declared")
    if summary_parameters.get("conflict_point_tolerance_m_used") is not None:
        raise ValueError("PET must not reuse the observed Conflict Point tolerance")
    if summary_parameters.get("source_ttc_sub_resolution_policy") != (
        "interval_censored_to_observation_resolution"
    ):
        raise ValueError("PET must retain current TTC interval-censoring lineage")
    by_key = {row["event_key"]: row for row in results}
    if len(by_key) != len(results):
        raise ValueError("duplicate PET event key")
    if any(len(row["ttc_calculation_description"]) > 150 for row in results):
        raise ValueError("TTC calculation description exceeds 100 characters")
    if any(len(row["calculation_description"]) > 150 for row in results):
        raise ValueError("PET calculation description exceeds 100 characters")
    for row in results:
        has_pet = row.get("pet_seconds") is not None
        if bool(row.get("geometry_valid")) != has_pet:
            raise ValueError("PET occupancy applicability/value mismatch")
        if bool(row.get("effective_conflict")) != (
            has_pet and row.get("qa_status_snapshot") != "rejected"
        ):
            raise ValueError("PET compatibility effective flag mismatch")
        if row.get("path_separation_m") is not None:
            raise ValueError("PET must not fabricate observed path separation")
        if has_pet:
            resolution = float(row["pet_resolution_seconds"])
            raw_value = float(row["raw_pet_seconds"])
            reported = float(row["pet_seconds"])
            censored = bool(row["pet_interval_censored"])
            if resolution <= 0 or raw_value < 0:
                raise ValueError("PET time values are invalid")
            if censored != (0 < raw_value < resolution):
                raise ValueError("PET interval-censor flag is invalid")
            expected = resolution if censored else raw_value
            if abs(reported - expected) > 1e-9:
                raise ValueError("PET reported/raw interval-censor values disagree")
        elif row.get("raw_pet_seconds") is not None or row.get("pet_interval_censored"):
            raise ValueError("NULL PET cannot have a raw or censored value")

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE", (run_id,))
        processing = cur.fetchone()
        if not processing or processing["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing run is not publishable")
        cur.execute(
            """
            SELECT id,version,source_signature,parameters
            FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        conflict = cur.fetchone()
        if not conflict or conflict["version"] != int(summary["source_conflict_version"]):
            raise ValueError("latest conflict analysis does not match PET source")
        parameters = conflict.get("parameters") or {}
        ttc_id = parameters.get("ttc_analysis_run_id")
        cur.execute(
            """
            SELECT id,method,status,source_signature,parameters
            FROM analysis.ttc_analysis_run
            WHERE id=%s AND run_id=%s
            """,
            (ttc_id, run_id),
        )
        ttc = cur.fetchone()
        if (
            not ttc
            or ttc["status"] != "succeeded"
            or ttc["method"] != summary["source_ttc_method"]
        ):
            raise ValueError("current TTC analysis does not match PET input")
        lineage = require_matching_physical_lineage(
            summary,
            {"parameters": parameters},
            {"parameters": ttc.get("parameters") or {}},
        )

        cur.execute(
            """
            SELECT event.id,event.metadata,event.qa_status,
                   array_agg(participant.vehicle_id ORDER BY participant.vehicle_id) AS participant_ids
            FROM analysis.conflict_event event
            JOIN analysis.conflict_participant participant ON participant.event_id=event.id
            JOIN analysis.conflict_metric_value value ON value.event_id=event.id
            JOIN analysis.metric_version version ON version.id=value.metric_version_id
            JOIN analysis.metric_definition definition
              ON definition.id=version.metric_definition_id AND definition.code='TTC'
            WHERE event.conflict_analysis_run_id=%s
            GROUP BY event.id,event.metadata,event.qa_status
            ORDER BY event.critical_time_seconds,event.id
            """,
            (conflict["id"],),
        )
        events = cur.fetchall()
        database_by_key = {_event_key_from_database(row): row for row in events}
        if set(database_by_key) != set(by_key):
            raise ValueError("PET result events do not exactly match latest conflict events")

        for key, event in database_by_key.items():
            if by_key[key]["qa_status_snapshot"] != event["qa_status"]:
                raise ValueError("event QA changed after PET calculation")

        cur.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,
                 sumo_version,effective_from)
            SELECT id,%s,%s,%s,%s,NULL,now()
            FROM analysis.metric_definition WHERE code='PET'
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (
                metric_version, FORMULA,
                Jsonb({"operator": "<=", "seconds": 5.0, "basis": "FHWA SSAM default maximum PET"}),
                Jsonb(summary["parameters"] | {"analysis_method": METHOD}),
            ),
        )
        cur.execute(
            """
            SELECT version.id FROM analysis.metric_version version
            JOIN analysis.metric_definition definition
              ON definition.id=version.metric_definition_id
            WHERE definition.code='PET' AND version.version=%s
            """,
            (metric_version,),
        )
        pet_metric_version_id = cur.fetchone()["id"]
        version = 1
        cur.execute(
            "SELECT COALESCE(max(attempt),0)+1 AS attempt FROM core.run_stage WHERE run_id=%s AND name='pet'",
            (run_id,),
        )
        attempt = int(cur.fetchone()["attempt"])
        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'pet',7,%s,'running',now())",
            (run_id, attempt),
        )
        cur.execute(
            """
            INSERT INTO analysis.pet_analysis_run
                (run_id,source_conflict_analysis_run_id,kinematics_run_id,
                 metric_version_id,version,status,method,formula,source_signature,parameters)
            VALUES (%s,%s,NULL,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (
                run_id, conflict["id"], pet_metric_version_id, version,
                METHOD, FORMULA, summary["source_signature"],
                Jsonb(summary["parameters"] | {
                    "source_conflict_analysis_run_id": str(conflict["id"]),
                    "source_ttc_analysis_run_id": str(ttc["id"]),
                    "source_ttc_database_signature": ttc["source_signature"],
                    "source_ttc_artifact_signature": summary[
                        "source_ttc_artifact_signature"
                    ],
                    "physical_lineage": lineage,
                    "legacy_geometry_valid_semantics": "pet_obb_occupancy_applicable",
                    "legacy_effective_conflict_semantics": "pet_applicable_and_source_qa_not_rejected",
                    "sumo_dependency": False,
                }),
            ),
        )
        pet_id = cur.fetchone()["id"]

        for key, event in database_by_key.items():
            row = by_key[key]
            cur.execute(
                """
                INSERT INTO analysis.conflict_pet_result
                    (pet_analysis_run_id,source_conflict_analysis_run_id,source_event_id,
                     run_id,encounter_type,qa_status_snapshot,participant_1_vehicle_id,
                     participant_2_vehicle_id,geometry_valid,effective_conflict,
                     conflict_x_m,conflict_y_m,path_separation_m,encroaching_vehicle_id,
                     subsequent_vehicle_id,encroaching_vehicle_length_m,
                     encroaching_arrival_time_seconds,subsequent_arrival_time_seconds,
                     encroaching_departure_time_seconds,reference_arrival_gap_seconds,
                     pet_seconds,within_threshold,applicability,quality_flags,
                     calculation_description,calculation_inputs)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                        %s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    pet_id, conflict["id"], event["id"], run_id,
                    row["encounter_type"], row["qa_status_snapshot"],
                    row["vehicle_1_id"], row["vehicle_2_id"], row["geometry_valid"],
                    row["effective_conflict"], row["conflict_x_m"], row["conflict_y_m"],
                    row["path_separation_m"], row["encroaching_vehicle_id"],
                    row["subsequent_vehicle_id"], row["encroaching_vehicle_length_m"],
                    row["encroaching_arrival_time_seconds"],
                    row["subsequent_arrival_time_seconds"],
                    row["encroaching_departure_time_seconds"],
                    row["reference_arrival_gap_seconds"], row["pet_seconds"],
                    row["within_threshold"], row["applicability"],
                    Jsonb(row["quality_flags"]), row["calculation_description"],
                    Jsonb(row["calculation_inputs"]),
                ),
            )

        published_summary = summary | {
            "status": "succeeded",
            "pet_analysis_run_id": str(pet_id),
            "pet_version": version,
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "metric_version_id": str(pet_metric_version_id),
            "ttc_descriptions_preserved": len(events),
        }
        cur.execute(
            "UPDATE analysis.pet_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(published_summary), pet_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='pet' AND attempt=%s",
            (Jsonb(published_summary), run_id, attempt),
        )
        cur.execute(
            """
            SELECT count(*) AS total,count(pet_seconds) AS with_pet,
                   count(*) FILTER (WHERE length(calculation_description) BETWEEN 1 AND 150) AS described,
                   count(*) FILTER (WHERE pet_seconds=0) AS zero_pet
                   ,count(*) FILTER (
                       WHERE (calculation_inputs->>'pet_interval_censored')::boolean
                   ) AS interval_censored
            FROM analysis.conflict_pet_result WHERE pet_analysis_run_id=%s
            """,
            (pet_id,),
        )
        audit = cur.fetchone()
        cur.execute(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE length(value.calculation_description) BETWEEN 1 AND 150) AS described
            FROM analysis.conflict_metric_value value
            JOIN analysis.conflict_event event ON event.id=value.event_id
            JOIN analysis.metric_version version ON version.id=value.metric_version_id
            JOIN analysis.metric_definition definition ON definition.id=version.metric_definition_id
            WHERE event.conflict_analysis_run_id=%s AND definition.code='TTC'
            """,
            (conflict["id"],),
        )
        ttc_audit = cur.fetchone()
        if audit["total"] != len(results) or audit["described"] != len(results):
            raise RuntimeError("PET publication audit failed")
        if ttc_audit["total"] != len(results) or ttc_audit["described"] != len(results):
            raise RuntimeError("TTC description audit failed")
        return {
            "pet_analysis_run_id": str(pet_id),
            "pet_version": version,
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "event_count": audit["total"],
            "pet_value_count": audit["with_pet"],
            "zero_pet_count": audit["zero_pet"],
            "interval_censored_count": audit["interval_censored"],
            "pet_description_count": audit["described"],
            "ttc_description_count": ttc_audit["described"],
            "sumo_independent": True,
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
