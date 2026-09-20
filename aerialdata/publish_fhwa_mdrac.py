#!/usr/bin/env python3
"""Replace the current video-path OBB MDRAC result in PostgreSQL."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from fhwa_mdrac import FORMULA, METHOD, METRIC_VERSION
from fhwa_drac import METHOD as DRAC_METHOD, SGAP_METHOD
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
        raise ValueError("MDRAC result method/count mismatch")
    if len(samples) != int(summary["sample_count"]):
        raise ValueError("MDRAC sample count mismatch")
    summary_parameters = summary.get("parameters") or {}
    if summary_parameters.get("network_fields_used") != []:
        raise ValueError("MDRAC unexpectedly used network fields")
    if summary_parameters.get("sgap_values_used") is not False:
        raise ValueError("MDRAC must not use SGAP as a numeric shortcut")
    if summary_parameters.get("future_heading_policy") != (
        "class-bounded yaw rate and travelled-distance turn radius"
    ):
        raise ValueError("MDRAC must use bounded future heading")
    if summary_parameters.get("source_ttc_sub_resolution_policy") != (
        "interval_censored_to_observation_resolution"
    ):
        raise ValueError("MDRAC must retain current TTC interval-censoring policy")
    if summary.get("source_drac_method") != DRAC_METHOD:
        raise ValueError("MDRAC must use current physical stable-pose DRAC")
    if summary.get("source_sgap_method") != SGAP_METHOD:
        raise ValueError("MDRAC must carry current physical SGAP lineage")
    if any(not 1 <= len(row["calculation_description"]) <= 150 for row in results):
        raise ValueError("MDRAC description must contain 1-150 characters")
    by_key = {row["event_key"]: row for row in results}
    if len(by_key) != len(results):
        raise ValueError("duplicate MDRAC event key")

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE", (run_id,))
        processing = cur.fetchone()
        if not processing or processing["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing run is not publishable")
        cur.execute(
            """
            SELECT id,version,parameters FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded' ORDER BY version DESC LIMIT 1
            """,
            (run_id,),
        )
        conflict = cur.fetchone()
        if not conflict or conflict["version"] != int(summary["source_conflict_version"]):
            raise ValueError("current conflict result does not match MDRAC source")
        ttc_id = (conflict.get("parameters") or {}).get("ttc_analysis_run_id")
        cur.execute(
            "SELECT id,method,status,parameters FROM analysis.ttc_analysis_run WHERE id=%s AND run_id=%s",
            (ttc_id, run_id),
        )
        ttc = cur.fetchone()
        if not ttc or ttc["status"] != "succeeded" or ttc["method"] != summary["source_ttc_method"]:
            raise ValueError("source TTC analysis does not match MDRAC input")
        cur.execute(
            """
            SELECT id,method,source_signature,metric_version_id,
                   source_ttc_analysis_run_id,source_sgap_analysis_run_id,parameters
            FROM analysis.drac_analysis_run
            WHERE run_id=%s AND status='succeeded'
              AND source_conflict_analysis_run_id=%s
            ORDER BY version DESC LIMIT 1
            """,
            (run_id, conflict["id"]),
        )
        drac = cur.fetchone()
        if (
            not drac
            or drac["method"] != summary["source_drac_method"]
            or drac["source_signature"] != summary["source_drac_signature"]
        ):
            raise ValueError("latest DRAC analysis does not match MDRAC input")
        cur.execute(
            """
            SELECT id,method,status,source_signature,parameters
            FROM analysis.sgap_analysis_run
            WHERE run_id=%s AND source_conflict_analysis_run_id=%s
              AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (run_id, conflict["id"]),
        )
        sgap = cur.fetchone()
        if (
            not sgap
            or sgap["method"] != summary["source_sgap_method"]
            or sgap["source_signature"] != summary["source_sgap_signature"]
            or str(drac["source_sgap_analysis_run_id"]) != str(sgap["id"])
            or str(drac["source_ttc_analysis_run_id"]) != str(ttc["id"])
        ):
            raise ValueError("current SGAP/DRAC source lineage does not match MDRAC input")
        lineage = require_matching_physical_lineage(
            summary,
            {"parameters": conflict.get("parameters") or {}},
            {"parameters": ttc.get("parameters") or {}},
            {"parameters": sgap.get("parameters") or {}},
            {"parameters": drac.get("parameters") or {}},
        )
        cur.execute(
            """
            SELECT event.id,event.metadata,
                   array_agg(participant.vehicle_id ORDER BY participant.vehicle_id) AS participant_ids
            FROM analysis.conflict_event event
            JOIN analysis.conflict_participant participant ON participant.event_id=event.id
            WHERE event.conflict_analysis_run_id=%s
            GROUP BY event.id,event.metadata
            """,
            (conflict["id"],),
        )
        database_by_key = {_event_key(row): row for row in cur.fetchall()}
        if set(database_by_key) != set(by_key):
            raise ValueError("MDRAC results do not exactly match latest conflict events")

        cur.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,sumo_version,effective_from)
            SELECT id,%s,%s,'{}'::jsonb,%s,NULL,now()
            FROM analysis.metric_definition WHERE code='MDRAC'
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (metric_version, FORMULA, Jsonb(summary["parameters"] | {"analysis_method": METHOD})),
        )
        cur.execute(
            """
            SELECT version.id FROM analysis.metric_version version
            JOIN analysis.metric_definition definition ON definition.id=version.metric_definition_id
            WHERE definition.code='MDRAC' AND version.version=%s
            """,
            (metric_version,),
        )
        metric_version_id = cur.fetchone()["id"]
        version = 1
        cur.execute(
            "SELECT COALESCE(max(attempt),0)+1 AS attempt FROM core.run_stage WHERE run_id=%s AND name='mdrac'",
            (run_id,),
        )
        attempt = int(cur.fetchone()["attempt"])
        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'mdrac',12,%s,'running',now())",
            (run_id, attempt),
        )
        parameters = summary["parameters"] | {
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "source_drac_analysis_run_id": str(drac["id"]),
            "source_sgap_analysis_run_id": str(sgap["id"]),
            "sgap_role": "physical-lineage consistency only; SGAP values are not used",
            "physical_lineage": lineage,
            "sumo_dependency": False,
        }
        cur.execute(
            """
            INSERT INTO analysis.mdrac_analysis_run
                (run_id,source_conflict_analysis_run_id,source_sgap_analysis_run_id,
                 source_ttc_analysis_run_id,source_drac_analysis_run_id,
                 metric_version_id,version,status,method,formula,source_signature,parameters)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            RETURNING id
            """,
            (run_id, conflict["id"], sgap["id"], ttc["id"], drac["id"], metric_version_id,
             version, METHOD, FORMULA, summary["source_signature"], Jsonb(parameters)),
        )
        mdrac_id = cur.fetchone()["id"]

        for row in samples:
            flags = list(row["quality_flags"])
            if row["mdrac_mps2"] is None and row["applicability"] not in flags:
                flags.append(row["applicability"])
            cur.execute(
                """
                INSERT INTO analysis.conflict_metric_sample
                    (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                (database_by_key[row["event_key"]]["id"], metric_version_id,
                 row["frame_number"], row["time_seconds"], row["mdrac_mps2"],
                 Jsonb(sorted(flags))),
            )
        for key, event in database_by_key.items():
            row = by_key[key]
            flags = list(row["quality_flags"])
            if row["maximum_mdrac_mps2"] is None and row["applicability"] not in flags:
                flags.append(row["applicability"])
            cur.execute(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,value_time_seconds,
                     quality_flags,calculation_description,calculation_inputs)
                VALUES (%s,%s,'max',%s,%s,%s,%s,%s)
                """,
                (event["id"], metric_version_id, row["maximum_mdrac_mps2"],
                 row["maximum_time_seconds"], Jsonb(sorted(flags)),
                 row["calculation_description"], Jsonb(row["calculation_inputs"])),
            )

        published = summary | {
            "status": "succeeded", "mdrac_analysis_run_id": str(mdrac_id),
            "mdrac_version": version, "metric_version_id": str(metric_version_id),
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "source_sgap_analysis_run_id": str(sgap["id"]),
            "source_drac_analysis_run_id": str(drac["id"]),
        }
        cur.execute(
            "UPDATE analysis.mdrac_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(published), mdrac_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='mdrac' AND attempt=%s",
            (Jsonb(published), run_id, attempt),
        )
        cur.execute(
            """
            SELECT count(*) AS total,count(value.value) AS values,
                   count(*) FILTER (WHERE value.value=0) AS zero_values,
                   count(*) FILTER (WHERE value.calculation_description IS NOT NULL) AS descriptions,
                   min(length(value.calculation_description)) AS min_description_chars,
                   max(length(value.calculation_description)) AS max_description_chars
            FROM analysis.conflict_metric_value value
            JOIN analysis.conflict_event event ON event.id=value.event_id
            WHERE event.conflict_analysis_run_id=%s AND value.metric_version_id=%s
            """,
            (conflict["id"], metric_version_id),
        )
        audit = cur.fetchone()
        cur.execute(
            """
            SELECT count(*) AS total FROM analysis.conflict_metric_sample sample
            JOIN analysis.conflict_event event ON event.id=sample.event_id
            WHERE event.conflict_analysis_run_id=%s AND sample.metric_version_id=%s
            """,
            (conflict["id"], metric_version_id),
        )
        sample_total = cur.fetchone()["total"]
        if audit["total"] != len(results) or audit["descriptions"] != len(results):
            raise RuntimeError("MDRAC event publication audit failed")
        if sample_total != len(samples):
            raise RuntimeError("MDRAC sample publication audit failed")
        return {
            "mdrac_analysis_run_id": str(mdrac_id), "mdrac_version": version,
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "source_ttc_analysis_run_id": str(ttc["id"]),
            "source_sgap_analysis_run_id": str(sgap["id"]),
            "source_drac_analysis_run_id": str(drac["id"]),
            "event_count": audit["total"], "mdrac_value_count": audit["values"],
            "zero_mdrac_count": audit["zero_values"], "sample_count": sample_total,
            "description_count": audit["descriptions"],
            "minimum_description_length": audit["min_description_chars"],
            "maximum_description_length": audit["max_description_chars"],
            "sumo_independent": True,
            "sgap_values_used": False,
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
