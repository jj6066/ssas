#!/usr/bin/env python3
"""Publish immutable human-readable TTC, PET, and PPET description revisions."""

from __future__ import annotations

import argparse
import hashlib
import json
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from metric_descriptions import pet_description, ppet_description, ttc_description


TTC_SOURCE_VERSION = "fhwa-trajectory-path-obb-ttc-v1"
TTC_DESCRIPTION_VERSION = f"{TTC_SOURCE_VERSION}-description-v2"
PET_DESCRIPTION_VERSION = "fhwa-ssam-observed-obb-occupancy-pet-v2-description-v2"
PPET_DESCRIPTION_VERSION = "video-path-obb-contact-point-ppet-v2-description-v2"
DESCRIPTION_TEMPLATE_VERSION = "human-readable-video-time-v2"


def _signature(source_signature: str, metric_code: str) -> str:
    value = f"{source_signature}:{metric_code}:{DESCRIPTION_TEMPLATE_VERSION}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _copy_metric_version(
    cur: Any,
    *,
    source_id: UUID,
    version_name: str,
) -> UUID:
    cur.execute(
        """
        SELECT metric_definition_id,formula,threshold,parameters,sumo_version
        FROM analysis.metric_version WHERE id=%s
        """,
        (source_id,),
    )
    source = cur.fetchone()
    if source is None:
        raise ValueError("source metric version does not exist")
    parameters = (source["parameters"] or {}) | {
        "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
        "numeric_calculation_unchanged": True,
        "source_metric_version_id": str(source_id),
    }
    cur.execute(
        """
        INSERT INTO analysis.metric_version
            (metric_definition_id,version,formula,threshold,parameters,
             sumo_version,effective_from)
        VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp())
        RETURNING id
        """,
        (
            source["metric_definition_id"], version_name, source["formula"],
            Jsonb(source["threshold"] or {}), Jsonb(parameters), source["sumo_version"],
        ),
    )
    return cur.fetchone()["id"]


def _ttc_description_from_inputs(inputs: dict) -> str:
    vehicles = inputs["vehicles"]
    position = inputs["predicted_collision_position_m"]
    return ttc_description(
        {
            "vehicle_1_id": vehicles[0]["vehicle_id"],
            "vehicle_2_id": vehicles[1]["vehicle_id"],
            "observation_time_seconds": inputs["observation_time_seconds"],
            "ttc_seconds": inputs["ttc_seconds"],
            "predicted_collision_x_m": position[0],
            "predicted_collision_y_m": position[1],
        }
    )


def publish(connection: Any, run_id: UUID) -> dict:
    with connection.transaction(), connection.cursor() as cur:
        cur.execute(
            "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
            (run_id,),
        )
        processing = cur.fetchone()
        if processing is None or processing["status"] not in {"qa_required", "approved"}:
            raise ValueError("processing run is not publishable")
        cur.execute(
            """
            SELECT id,version,kinematics_run_id,source_signature
            FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        conflict = cur.fetchone()
        if conflict is None or conflict["version"] != 4:
            raise ValueError("latest conflict analysis is not the validated v4 source")

        cur.execute(
            """
            SELECT version.id
            FROM analysis.metric_version AS version
            JOIN analysis.metric_definition AS definition
              ON definition.id=version.metric_definition_id
            WHERE definition.code='TTC' AND version.version=%s
            """,
            (TTC_SOURCE_VERSION,),
        )
        ttc_source = cur.fetchone()
        if ttc_source is None:
            raise ValueError("source TTC metric version is missing")
        ttc_metric_id = _copy_metric_version(
            cur, source_id=ttc_source["id"], version_name=TTC_DESCRIPTION_VERSION
        )
        cur.execute(
            """
            SELECT value.event_id,value.aggregation,value.value,
                   value.value_time_seconds,value.quality_flags,
                   value.calculation_inputs
            FROM analysis.conflict_metric_value AS value
            JOIN analysis.conflict_event AS event ON event.id=value.event_id
            WHERE event.conflict_analysis_run_id=%s
              AND value.metric_version_id=%s
            ORDER BY value.event_id
            """,
            (conflict["id"], ttc_source["id"]),
        )
        ttc_values = cur.fetchall()
        for row in ttc_values:
            description = _ttc_description_from_inputs(row["calculation_inputs"])
            cur.execute(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,value_time_seconds,
                     quality_flags,calculation_description,calculation_inputs)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["event_id"], ttc_metric_id, row["aggregation"], row["value"],
                    row["value_time_seconds"], Jsonb(row["quality_flags"] or []),
                    description, Jsonb((row["calculation_inputs"] or {}) | {
                        "description_template_version": DESCRIPTION_TEMPLATE_VERSION
                    }),
                ),
            )
        cur.execute(
            """
            INSERT INTO analysis.conflict_metric_sample
                (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
            SELECT sample.event_id,%s,sample.frame_number,sample.time_seconds,
                   sample.value,sample.quality_flags
            FROM analysis.conflict_metric_sample AS sample
            JOIN analysis.conflict_event AS event ON event.id=sample.event_id
            WHERE event.conflict_analysis_run_id=%s
              AND sample.metric_version_id=%s
            """,
            (ttc_metric_id, conflict["id"], ttc_source["id"]),
        )
        ttc_sample_count = cur.rowcount

        cur.execute(
            """
            SELECT * FROM analysis.pet_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        pet_source = cur.fetchone()
        if pet_source is None:
            raise ValueError("source PET analysis is missing")
        pet_metric_id = _copy_metric_version(
            cur,
            source_id=pet_source["metric_version_id"],
            version_name=PET_DESCRIPTION_VERSION,
        )
        pet_signature = _signature(pet_source["source_signature"], "PET")
        pet_parameters = (pet_source["parameters"] or {}) | {
            "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
            "numeric_calculation_unchanged": True,
            "source_pet_analysis_run_id": str(pet_source["id"]),
        }
        pet_summary = (pet_source["summary"] or {}) | {
            "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
            "numeric_calculation_unchanged": True,
            "source_pet_analysis_run_id": str(pet_source["id"]),
        }
        cur.execute(
            """
            INSERT INTO analysis.pet_analysis_run
                (run_id,source_conflict_analysis_run_id,kinematics_run_id,
                 metric_version_id,version,status,method,formula,source_signature,
                 parameters,summary,started_at,finished_at)
            VALUES (%s,%s,%s,%s,%s,'succeeded',%s,%s,%s,%s,%s,now(),now())
            RETURNING id,version
            """,
            (
                run_id, pet_source["source_conflict_analysis_run_id"],
                pet_source["kinematics_run_id"], pet_metric_id,
                int(pet_source["version"]) + 1, pet_source["method"],
                pet_source["formula"], pet_signature, Jsonb(pet_parameters),
                Jsonb(pet_summary),
            ),
        )
        pet_new = cur.fetchone()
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
            SELECT %s,source_conflict_analysis_run_id,source_event_id,run_id,
                   encounter_type,qa_status_snapshot,participant_1_vehicle_id,
                   participant_2_vehicle_id,geometry_valid,effective_conflict,
                   conflict_x_m,conflict_y_m,path_separation_m,encroaching_vehicle_id,
                   subsequent_vehicle_id,encroaching_vehicle_length_m,
                   encroaching_arrival_time_seconds,subsequent_arrival_time_seconds,
                   encroaching_departure_time_seconds,reference_arrival_gap_seconds,
                   pet_seconds,within_threshold,applicability,quality_flags,
                   calculation_description,
                   calculation_inputs || jsonb_build_object(
                       'description_template_version',%s::text)
            FROM analysis.conflict_pet_result
            WHERE pet_analysis_run_id=%s
            """,
            (pet_new["id"], DESCRIPTION_TEMPLATE_VERSION, pet_source["id"]),
        )
        pet_count = cur.rowcount
        cur.execute(
            "SELECT * FROM analysis.conflict_pet_result WHERE pet_analysis_run_id=%s",
            (pet_new["id"],),
        )
        for row in cur.fetchall():
            cur.execute(
                """
                UPDATE analysis.conflict_pet_result
                SET calculation_description=%s
                WHERE pet_analysis_run_id=%s AND source_event_id=%s
                """,
                (pet_description(row), pet_new["id"], row["source_event_id"]),
            )

        cur.execute(
            """
            SELECT * FROM analysis.ppet_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        ppet_source = cur.fetchone()
        if ppet_source is None:
            raise ValueError("source PPET analysis is missing")
        ppet_metric_id = _copy_metric_version(
            cur,
            source_id=ppet_source["metric_version_id"],
            version_name=PPET_DESCRIPTION_VERSION,
        )
        ppet_signature = _signature(ppet_source["source_signature"], "PPET")
        ppet_parameters = (ppet_source["parameters"] or {}) | {
            "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
            "numeric_calculation_unchanged": True,
            "source_ppet_analysis_run_id": str(ppet_source["id"]),
            "source_pet_analysis_run_id": str(pet_new["id"]),
        }
        ppet_summary = (ppet_source["summary"] or {}) | {
            "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
            "numeric_calculation_unchanged": True,
            "source_ppet_analysis_run_id": str(ppet_source["id"]),
            "source_pet_analysis_run_id": str(pet_new["id"]),
        }
        cur.execute(
            """
            INSERT INTO analysis.ppet_analysis_run
                (run_id,source_conflict_analysis_run_id,source_pet_analysis_run_id,
                 kinematics_run_id,metric_version_id,version,status,method,formula,
                 prediction_model,source_signature,parameters,summary,started_at,finished_at)
            VALUES (%s,%s,%s,%s,%s,%s,'succeeded',%s,%s,%s,%s,%s,%s,now(),now())
            RETURNING id,version
            """,
            (
                run_id, ppet_source["source_conflict_analysis_run_id"], pet_new["id"],
                ppet_source["kinematics_run_id"], ppet_metric_id,
                int(ppet_source["version"]) + 1, ppet_source["method"],
                ppet_source["formula"], ppet_source["prediction_model"],
                ppet_signature, Jsonb(ppet_parameters), Jsonb(ppet_summary),
            ),
        )
        ppet_new = cur.fetchone()
        cur.execute(
            """
            INSERT INTO analysis.conflict_ppet_result
                (ppet_analysis_run_id,source_conflict_analysis_run_id,
                 source_pet_analysis_run_id,source_event_id,run_id,encounter_type,
                 qa_status_snapshot,participant_1_vehicle_id,participant_2_vehicle_id,
                 geometry_valid,effective_conflict,conflict_x_m,conflict_y_m,
                 path_separation_m,participant_1_observed_arrival_time_seconds,
                 participant_2_observed_arrival_time_seconds,prediction_sample_count,
                 first_prediction_time_seconds,last_prediction_time_seconds,
                 minimum_ppet_seconds,minimum_ppet_time_seconds,within_threshold,
                 overlap_at_minimum,minimum_predicted_first_vehicle_id,
                 minimum_predicted_subsequent_vehicle_id,
                 minimum_first_remaining_distance_m,
                 minimum_subsequent_remaining_distance_m,minimum_first_speed_mps,
                 minimum_subsequent_speed_mps,
                 minimum_first_predicted_arrival_time_seconds,
                 minimum_first_predicted_clearance_time_seconds,
                 minimum_subsequent_predicted_arrival_time_seconds,applicability,
                 quality_flags,calculation_description,calculation_inputs)
            SELECT %s,source_conflict_analysis_run_id,%s,source_event_id,run_id,
                   encounter_type,qa_status_snapshot,participant_1_vehicle_id,
                   participant_2_vehicle_id,geometry_valid,effective_conflict,
                   conflict_x_m,conflict_y_m,path_separation_m,
                   participant_1_observed_arrival_time_seconds,
                   participant_2_observed_arrival_time_seconds,prediction_sample_count,
                   first_prediction_time_seconds,last_prediction_time_seconds,
                   minimum_ppet_seconds,minimum_ppet_time_seconds,within_threshold,
                   overlap_at_minimum,minimum_predicted_first_vehicle_id,
                   minimum_predicted_subsequent_vehicle_id,
                   minimum_first_remaining_distance_m,
                   minimum_subsequent_remaining_distance_m,minimum_first_speed_mps,
                   minimum_subsequent_speed_mps,
                   minimum_first_predicted_arrival_time_seconds,
                   minimum_first_predicted_clearance_time_seconds,
                   minimum_subsequent_predicted_arrival_time_seconds,applicability,
                   quality_flags,calculation_description,
                   calculation_inputs || jsonb_build_object(
                       'description_template_version',%s::text)
            FROM analysis.conflict_ppet_result
            WHERE ppet_analysis_run_id=%s
            """,
            (
                ppet_new["id"], pet_new["id"], DESCRIPTION_TEMPLATE_VERSION,
                ppet_source["id"],
            ),
        )
        ppet_count = cur.rowcount
        cur.execute(
            "SELECT * FROM analysis.conflict_ppet_result WHERE ppet_analysis_run_id=%s",
            (ppet_new["id"],),
        )
        for row in cur.fetchall():
            cur.execute(
                """
                UPDATE analysis.conflict_ppet_result
                SET calculation_description=%s
                WHERE ppet_analysis_run_id=%s AND source_event_id=%s
                """,
                (ppet_description(row), ppet_new["id"], row["source_event_id"]),
            )
        cur.execute(
            """
            INSERT INTO analysis.conflict_ppet_sample
                (ppet_analysis_run_id,source_event_id,run_id,frame_number,time_seconds,
                 predicted_first_vehicle_id,predicted_subsequent_vehicle_id,
                 first_remaining_distance_m,subsequent_remaining_distance_m,
                 first_speed_mps,subsequent_speed_mps,
                 first_predicted_arrival_time_seconds,
                 first_predicted_clearance_time_seconds,
                 subsequent_predicted_arrival_time_seconds,
                 predicted_reference_arrival_gap_seconds,ppet_seconds,
                 within_threshold,occupancy_overlap,quality_flags)
            SELECT %s,source_event_id,run_id,frame_number,time_seconds,
                   predicted_first_vehicle_id,predicted_subsequent_vehicle_id,
                   first_remaining_distance_m,subsequent_remaining_distance_m,
                   first_speed_mps,subsequent_speed_mps,
                   first_predicted_arrival_time_seconds,
                   first_predicted_clearance_time_seconds,
                   subsequent_predicted_arrival_time_seconds,
                   predicted_reference_arrival_gap_seconds,ppet_seconds,
                   within_threshold,occupancy_overlap,quality_flags
            FROM analysis.conflict_ppet_sample
            WHERE ppet_analysis_run_id=%s
            """,
            (ppet_new["id"], ppet_source["id"]),
        )
        ppet_sample_count = cur.rowcount

        for table, id_column, new_id, source_id, value_column in (
            ("conflict_pet_result", "pet_analysis_run_id", pet_new["id"],
             pet_source["id"], "pet_seconds"),
            ("conflict_ppet_result", "ppet_analysis_run_id", ppet_new["id"],
             ppet_source["id"], "minimum_ppet_seconds"),
        ):
            cur.execute(
                f"""
                SELECT count(*) AS differences
                FROM analysis.{table} AS newer
                JOIN analysis.{table} AS older USING (source_event_id)
                WHERE newer.{id_column}=%s AND older.{id_column}=%s
                  AND newer.{value_column} IS DISTINCT FROM older.{value_column}
                """,
                (new_id, source_id),
            )
            if cur.fetchone()["differences"]:
                raise RuntimeError(f"{table} numeric values changed")
        cur.execute(
            """
            SELECT count(*) AS invalid
            FROM (
                SELECT calculation_description FROM analysis.conflict_metric_value
                WHERE metric_version_id=%s
                UNION ALL
                SELECT calculation_description FROM analysis.conflict_pet_result
                WHERE pet_analysis_run_id=%s
                UNION ALL
                SELECT calculation_description FROM analysis.conflict_ppet_result
                WHERE ppet_analysis_run_id=%s
            ) AS descriptions
            WHERE calculation_description IS NULL
               OR length(calculation_description)>150
               OR calculation_description LIKE '%%影格%%'
            """,
            (ttc_metric_id, pet_new["id"], ppet_new["id"]),
        )
        if cur.fetchone()["invalid"]:
            raise RuntimeError("description audit failed")

        return {
            "description_template_version": DESCRIPTION_TEMPLATE_VERSION,
            "numeric_values_recalculated": False,
            "ttc": {
                "metric_version_id": str(ttc_metric_id),
                "event_count": len(ttc_values),
                "sample_count": ttc_sample_count,
            },
            "pet": {
                "analysis_run_id": str(pet_new["id"]),
                "version": pet_new["version"],
                "event_count": pet_count,
            },
            "ppet": {
                "analysis_run_id": str(ppet_new["id"]),
                "version": ppet_new["version"],
                "event_count": ppet_count,
                "sample_count": ppet_sample_count,
            },
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--password")
    parser.add_argument("--run-id", required=True, type=UUID)
    arguments = parser.parse_args()
    kwargs = {"password": arguments.password} if arguments.password else {}
    with psycopg.connect(arguments.dsn, row_factory=dict_row, **kwargs) as connection:
        result = publish(connection, arguments.run_id)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
