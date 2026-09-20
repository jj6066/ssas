#!/usr/bin/env python3
"""Replace the current video-path OBB PPET result in PostgreSQL."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from fhwa_pet import METHOD as PET_METHOD
from fhwa_ppet import FORMULA, METHOD, METRIC_VERSION, PREDICTION_MODEL
from fhwa_ttc import METHOD as TTC_METHOD
from safety_lineage import metric_version_for_summary, require_matching_physical_lineage
from publish_safety_result import PUBLISHABLE_RUN_STATUSES


def _event_key(row: dict) -> str:
    participants = sorted(int(value) for value in row["participant_ids"])
    metadata = row.get("metadata") or {}
    return ":".join(str(value) for value in (
        participants[0], participants[1], metadata["begin_frame"],
        metadata["critical_frame"], metadata["end_frame"],
    ))


def publish(connection: Any, run_id: UUID, result_dir: Path) -> dict:
    summary = json.loads((result_dir / "summary.json").read_text(encoding="utf-8"))
    require_matching_physical_lineage(summary)
    metric_version = metric_version_for_summary(summary, METRIC_VERSION)
    results = json.loads((result_dir / "results.json").read_text(encoding="utf-8"))
    samples = json.loads((result_dir / "samples.json").read_text(encoding="utf-8"))
    if summary.get("method") != METHOD or len(results) != int(summary["event_count"]):
        raise ValueError("PPET result method/count mismatch")
    if len(samples) != int(summary["sample_count"]):
        raise ValueError("PPET sample count mismatch")
    summary_parameters = summary.get("parameters") or {}
    if summary_parameters.get("network_fields_used") != []:
        raise ValueError("PPET unexpectedly used network fields")
    if summary.get("source_pet_method") != PET_METHOD:
        raise ValueError("PPET requires current physical vehicle-center PET")
    if summary.get("source_ttc_method") != TTC_METHOD:
        raise ValueError("PPET must carry current stable-pose TTC lineage")
    if summary_parameters.get("future_heading_policy") != (
        "class-bounded yaw rate and travelled-distance turn radius"
    ):
        raise ValueError("PPET must use bounded future heading")
    if summary_parameters.get("observed_conflict_point_used") is not False:
        raise ValueError("PPET must not use observed Conflict Point validity")
    if summary_parameters.get("ppet_validity_independent_of_observed_conflict_point") is not True:
        raise ValueError("PPET/Conflict Point validity independence is not declared")
    if summary_parameters.get("conflict_point_tolerance_m_used") is not None:
        raise ValueError("PPET must not reuse the observed Conflict Point tolerance")
    if summary_parameters.get("sub_resolution_policy") != (
        "event_interval_censored_to_observation_resolution"
    ):
        raise ValueError("PPET interval-censoring policy is invalid")
    if any(not 1 <= len(row["calculation_description"]) <= 150 for row in results):
        raise ValueError("PPET calculation description length is invalid")
    by_key = {row["event_key"]: row for row in results}
    if len(by_key) != len(results):
        raise ValueError("duplicate PPET event key")
    sample_counts: dict[str, int] = {}
    for sample in samples:
        key = sample["event_key"]
        if key not in by_key:
            raise ValueError("PPET sample references an unknown event")
        sample_counts[key] = sample_counts.get(key, 0) + 1
        if abs(float(sample["ppet_seconds"]) - float(sample["raw_ppet_seconds"])) > 1e-9:
            raise ValueError("PPET sample must retain its raw model value")
        expected_censored = (
            0
            < float(sample["raw_ppet_seconds"])
            < float(sample["ppet_resolution_seconds"])
        )
        if bool(sample["ppet_interval_censored"]) != expected_censored:
            raise ValueError("PPET sample interval-censor flag is invalid")
    for row in results:
        if sample_counts.get(row["event_key"], 0) != int(row["prediction_sample_count"]):
            raise ValueError("PPET result/sample count mismatch")
        has_value = row.get("minimum_ppet_seconds") is not None
        has_seed = bool(row.get("geometry_valid"))
        if bool(row.get("effective_conflict")) != (
            has_seed and row.get("qa_status_snapshot") != "rejected"
        ):
            raise ValueError("PPET compatibility effective flag mismatch")
        if row.get("path_separation_m") is not None:
            raise ValueError("PPET must not fabricate observed path separation")
        if has_value:
            raw_value = float(row["raw_minimum_ppet_seconds"])
            resolution = float(row["ppet_resolution_seconds"])
            reported = float(row["minimum_ppet_seconds"])
            censored = bool(row["ppet_interval_censored"])
            if censored != (0 < raw_value < resolution):
                raise ValueError("PPET result interval-censor flag is invalid")
            expected = resolution if censored else raw_value
            if abs(reported - expected) > 1e-9:
                raise ValueError("PPET reported/raw interval-censor values disagree")
            if bool(row["overlap_at_minimum"]) != (raw_value <= 1e-12):
                raise ValueError("PPET overlap flag does not match raw value")
        elif row.get("raw_minimum_ppet_seconds") is not None or row.get("ppet_interval_censored"):
            raise ValueError("NULL PPET cannot have a raw or censored value")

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
            raise ValueError("current conflict result does not match PPET source")
        cur.execute(
            """
            SELECT id,version,source_signature,method,
                   source_conflict_analysis_run_id,parameters
            FROM analysis.pet_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        pet = cur.fetchone()
        if (
            not pet
            or pet["method"] != summary["source_pet_method"]
            or str(pet["source_conflict_analysis_run_id"]) != str(conflict["id"])
        ):
            raise ValueError("latest PET method does not match PPET source")
        if pet["source_signature"] != summary["source_pet_signature"]:
            raise ValueError("latest PET signature does not match PPET source")
        pet_parameters = pet.get("parameters") or {}
        if pet_parameters.get("pet_validity_independent_of_observed_conflict_point") is not True:
            raise ValueError("source PET does not declare Conflict Point independence")
        ttc_id = (conflict.get("parameters") or {}).get("ttc_analysis_run_id")
        cur.execute(
            """
            SELECT id,method,status,parameters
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
            or str(pet_parameters.get("source_ttc_analysis_run_id")) != str(ttc["id"])
        ):
            raise ValueError("current TTC/PET lineage does not match PPET input")
        lineage = require_matching_physical_lineage(
            summary,
            {"parameters": conflict.get("parameters") or {}},
            {"parameters": ttc.get("parameters") or {}},
            {"parameters": pet_parameters},
        )

        cur.execute(
            """
            SELECT event.id,event.metadata,event.qa_status,
                   array_agg(participant.vehicle_id ORDER BY participant.vehicle_id) AS participant_ids
            FROM analysis.conflict_event event
            JOIN analysis.conflict_participant participant ON participant.event_id=event.id
            WHERE event.conflict_analysis_run_id=%s
            GROUP BY event.id,event.metadata,event.qa_status
            ORDER BY event.critical_time_seconds,event.id
            """,
            (conflict["id"],),
        )
        events = cur.fetchall()
        database_by_key = {_event_key(row): row for row in events}
        if set(database_by_key) != set(by_key):
            raise ValueError("PPET results do not exactly match latest conflict events")
        for key, event in database_by_key.items():
            if by_key[key]["qa_status_snapshot"] != event["qa_status"]:
                raise ValueError("event QA changed after PPET calculation")

        cur.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,
                 sumo_version,effective_from)
            SELECT id,%s,%s,%s,%s,NULL,now()
            FROM analysis.metric_definition WHERE code='PPET'
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (
                metric_version, FORMULA,
                Jsonb({"operator": "<=", "seconds": 5.0,
                       "basis": "project configuration; PPET is not an FHWA SSAM metric"}),
                Jsonb(summary["parameters"] | {"analysis_method": METHOD}),
            ),
        )
        cur.execute(
            """
            SELECT version.id FROM analysis.metric_version version
            JOIN analysis.metric_definition definition
              ON definition.id=version.metric_definition_id
            WHERE definition.code='PPET' AND version.version=%s
            """,
            (metric_version,),
        )
        metric_version_id = cur.fetchone()["id"]
        version = 1
        cur.execute(
            "SELECT COALESCE(max(attempt),0)+1 AS attempt FROM core.run_stage WHERE run_id=%s AND name='ppet'",
            (run_id,),
        )
        attempt = int(cur.fetchone()["attempt"])
        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'ppet',8,%s,'running',now())",
            (run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_pet_analysis_run_id": str(pet["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "physical_lineage": lineage,
            "legacy_geometry_valid_semantics": "source_pet_reference_seed_available",
            "legacy_effective_conflict_semantics": "source_pet_seed_available_and_source_qa_not_rejected",
            "sumo_dependency": False,
        }
        cur.execute(
            """
            INSERT INTO analysis.ppet_analysis_run
                (run_id,source_conflict_analysis_run_id,source_pet_analysis_run_id,
                 kinematics_run_id,metric_version_id,version,status,method,formula,
                 prediction_model,source_signature,parameters)
            VALUES (%s,%s,%s,NULL,%s,%s,'running',%s,%s,%s,%s,%s)
            RETURNING id
            """,
            (run_id, conflict["id"], pet["id"], metric_version_id, version,
             METHOD, FORMULA, PREDICTION_MODEL, summary["source_signature"], Jsonb(parameters)),
        )
        ppet_id = cur.fetchone()["id"]

        result_columns = (
            "ppet_analysis_run_id,source_conflict_analysis_run_id,source_pet_analysis_run_id,"
            "source_event_id,run_id,encounter_type,qa_status_snapshot,participant_1_vehicle_id,"
            "participant_2_vehicle_id,geometry_valid,effective_conflict,conflict_x_m,conflict_y_m,"
            "path_separation_m,participant_1_observed_arrival_time_seconds,"
            "participant_2_observed_arrival_time_seconds,prediction_sample_count,"
            "first_prediction_time_seconds,last_prediction_time_seconds,minimum_ppet_seconds,"
            "minimum_ppet_time_seconds,within_threshold,overlap_at_minimum,"
            "minimum_predicted_first_vehicle_id,minimum_predicted_subsequent_vehicle_id,"
            "minimum_first_remaining_distance_m,minimum_subsequent_remaining_distance_m,"
            "minimum_first_speed_mps,minimum_subsequent_speed_mps,"
            "minimum_first_predicted_arrival_time_seconds,"
            "minimum_first_predicted_clearance_time_seconds,"
            "minimum_subsequent_predicted_arrival_time_seconds,applicability,quality_flags,"
            "calculation_description,calculation_inputs"
        )
        for key, event in database_by_key.items():
            row = by_key[key]
            values = (
                ppet_id, conflict["id"], pet["id"], event["id"], run_id,
                row["encounter_type"], row["qa_status_snapshot"], row["vehicle_1_id"],
                row["vehicle_2_id"], row["geometry_valid"], row["effective_conflict"],
                row["conflict_x_m"], row["conflict_y_m"], row["path_separation_m"],
                row["participant_1_observed_arrival_time_seconds"],
                row["participant_2_observed_arrival_time_seconds"],
                row["prediction_sample_count"], row["first_prediction_time_seconds"],
                row["last_prediction_time_seconds"], row["minimum_ppet_seconds"],
                row["minimum_ppet_time_seconds"], row["within_threshold"],
                row["overlap_at_minimum"], row["minimum_predicted_first_vehicle_id"],
                row["minimum_predicted_subsequent_vehicle_id"],
                row["minimum_first_remaining_distance_m"],
                row["minimum_subsequent_remaining_distance_m"],
                row["minimum_first_speed_mps"], row["minimum_subsequent_speed_mps"],
                row["minimum_first_predicted_arrival_time_seconds"],
                row["minimum_first_predicted_clearance_time_seconds"],
                row["minimum_subsequent_predicted_arrival_time_seconds"],
                row["applicability"], Jsonb(row["quality_flags"]),
                row["calculation_description"], Jsonb(row["calculation_inputs"]),
            )
            placeholders = ",".join(["%s"] * len(values))
            cur.execute(
                f"INSERT INTO analysis.conflict_ppet_result ({result_columns}) VALUES ({placeholders})",
                values,
            )

        for row in samples:
            event_id = database_by_key[row["event_key"]]["id"]
            cur.execute(
                """
                INSERT INTO analysis.conflict_ppet_sample
                    (ppet_analysis_run_id,source_event_id,run_id,frame_number,time_seconds,
                     predicted_first_vehicle_id,predicted_subsequent_vehicle_id,
                     first_remaining_distance_m,subsequent_remaining_distance_m,
                     first_speed_mps,subsequent_speed_mps,first_predicted_arrival_time_seconds,
                     first_predicted_clearance_time_seconds,subsequent_predicted_arrival_time_seconds,
                     predicted_reference_arrival_gap_seconds,ppet_seconds,within_threshold,
                     occupancy_overlap,quality_flags)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (ppet_id, event_id, run_id, row["frame_number"], row["time_seconds"],
                 row["predicted_first_vehicle_id"], row["predicted_subsequent_vehicle_id"],
                 row["first_remaining_distance_m"], row["subsequent_remaining_distance_m"],
                 row["first_speed_mps"], row["subsequent_speed_mps"],
                 row["first_predicted_arrival_time_seconds"],
                 row["first_predicted_clearance_time_seconds"],
                 row["subsequent_predicted_arrival_time_seconds"],
                 row["predicted_reference_arrival_gap_seconds"], row["ppet_seconds"],
                 row["within_threshold"], row["occupancy_overlap"], Jsonb(row["quality_flags"])),
            )

        published = summary | {
            "status": "succeeded", "ppet_analysis_run_id": str(ppet_id),
            "ppet_version": version, "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_pet_analysis_run_id": str(pet["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "metric_version_id": str(metric_version_id),
        }
        cur.execute(
            "UPDATE analysis.ppet_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(published), ppet_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='ppet' AND attempt=%s",
            (Jsonb(published), run_id, attempt),
        )
        cur.execute(
            """
            SELECT count(*) AS total,count(minimum_ppet_seconds) AS with_ppet,
                   count(*) FILTER (WHERE minimum_ppet_seconds=0) AS zero_ppet,
                   count(*) FILTER (
                       WHERE (calculation_inputs->>'ppet_interval_censored')::boolean
                   ) AS interval_censored,
                   count(*) FILTER (WHERE length(calculation_description) BETWEEN 1 AND 150) AS described,
                   max(length(calculation_description)) AS maximum_description_length
            FROM analysis.conflict_ppet_result WHERE ppet_analysis_run_id=%s
            """,
            (ppet_id,),
        )
        audit = cur.fetchone()
        cur.execute(
            "SELECT count(*) AS total FROM analysis.conflict_ppet_sample WHERE ppet_analysis_run_id=%s",
            (ppet_id,),
        )
        sample_audit = cur.fetchone()["total"]
        if audit["total"] != len(results) or audit["described"] != len(results):
            raise RuntimeError("PPET result publication audit failed")
        if sample_audit != len(samples):
            raise RuntimeError("PPET sample publication audit failed")
        return {
            "ppet_analysis_run_id": str(ppet_id), "ppet_version": version,
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_pet_analysis_run_id": str(pet["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "event_count": audit["total"], "ppet_value_count": audit["with_ppet"],
            "zero_ppet_count": audit["zero_ppet"], "sample_count": sample_audit,
            "interval_censored_count": audit["interval_censored"],
            "description_count": audit["described"],
            "maximum_description_length": audit["maximum_description_length"],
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
