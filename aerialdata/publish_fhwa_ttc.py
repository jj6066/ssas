#!/usr/bin/env python3
"""Replace the current PostgreSQL-native FHWA TTC result."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from typing import Any, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from metric_descriptions import ttc_calculation_inputs, ttc_description
from publish_safety_result import PUBLISHABLE_RUN_STATUSES
from safety_lineage import (
    PHYSICAL_INPUT_ADAPTER,
    metric_version_for_summary,
    physical_lineage,
)


METHOD = "fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5"
METRIC_VERSION = "fhwa-qualified-conflict-zone-path-obb-ttc-v4"
FORMULA = "min{tau>0: OBB_A(t+tau) intersects OBB_B(t+tau)}"


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--dsn", required=True)
    result.add_argument("--password")
    result.add_argument("--run-id", type=UUID, required=True)
    result.add_argument("--result-dir", type=Path, required=True)
    result.add_argument("--dry-run", action="store_true")
    return result


def quality_flags_for_sample(sample: dict, frame_interval_seconds: float) -> list[str]:
    flags: list[str] = []
    if bool(sample.get("ttc_interval_censored")) or float(sample["ttc_seconds"]) < frame_interval_seconds:
        flags.append("ttc_below_video_frame_interval")
    return flags


def quality_flags_for_event(event: dict, frame_interval_seconds: float) -> list[str]:
    flags: list[str] = []
    if bool(event.get("ttc_interval_censored")) or float(event["minimum_ttc_seconds"]) < frame_interval_seconds:
        flags.append("ttc_below_video_frame_interval")
    if int(event["sample_count"]) == 1:
        flags.append("single_sample_event")
    if float(event["end_time_seconds"]) - float(event["begin_time_seconds"]) < 0.5:
        flags.append("short_duration")
    if event["encounter_type"] == "oncoming":
        flags.append("oncoming_requires_geometry_qa")
    return flags


def _next_attempt(cur, run_id: UUID, name: str) -> int:
    cur.execute(
        "SELECT COALESCE(max(attempt),0)+1 AS attempt FROM core.run_stage WHERE run_id=%s AND name=%s",
        (run_id, name),
    )
    return int(cur.fetchone()["attempt"])


def publish(connection: Any, run_id: UUID, result_dir: Path, *, dry_run: bool) -> dict:
    summary = json.loads((result_dir / "summary.json").read_text(encoding="utf-8"))
    events = json.loads((result_dir / "events.json").read_text(encoding="utf-8"))
    samples = json.loads((result_dir / "samples.json").read_text(encoding="utf-8"))
    if summary.get("method") != METHOD:
        raise ValueError("result method does not match publisher")
    parameters = summary.get("parameters") or {}
    lineage = physical_lineage(summary)
    if lineage is None:
        raise ValueError(
            "TTC publication requires persisted physical vehicle-pose lineage"
        )
    metric_version = metric_version_for_summary(summary, METRIC_VERSION)
    frame_interval_seconds = float(parameters.get("frame_interval_seconds") or 0.0)
    if frame_interval_seconds <= 0:
        source_fps = float(parameters.get("source_fps") or 0.0)
        if source_fps <= 0:
            raise ValueError("TTC result is missing its per-video frame interval")
        frame_interval_seconds = 1.0 / source_fps
    if parameters.get("input_adapter") != PHYSICAL_INPUT_ADAPTER:
        raise ValueError("refusing to publish a non-physical TTC input")
    if parameters.get("network_fields_used") != []:
        raise ValueError("FHWA TTC input unexpectedly contains network fields")
    if not parameters.get("conflict_zone_run_id"):
        raise ValueError("TTC publication requires prior Conflict Zone geometry")
    if parameters.get("conflict_zone_manual_review_dependency") is not False:
        raise ValueError("Conflict Zone qualification must not depend on manual review")
    if float(parameters.get("operational_minimum_ttc_seconds") or 0.0) != 0.3:
        raise ValueError("TTC operational minimum must be the declared 0.3 seconds")

    events_by_pair: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for event in events:
        events_by_pair[(event["vehicle_1_id"], event["vehicle_2_id"])].append(event)
    event_samples: dict[int, list[dict]] = defaultdict(list)
    for sample in samples:
        pair = (sample["vehicle_1_id"], sample["vehicle_2_id"])
        matches = [
            event
            for event in events_by_pair[pair]
            if event["begin_frame"] <= sample["frame_number"] <= event["end_frame"]
        ]
        if len(matches) != 1:
            raise ValueError(f"sample event mapping is not unique: {pair} frame={sample['frame_number']}")
        event_samples[id(matches[0])].append(sample)

    digest = hashlib.sha256()
    for name in (
        "summary.json",
        "events.json",
        "samples.json",
        "rejected-events.json",
    ):
        digest.update((result_dir / name).read_bytes())
    source_signature = digest.hexdigest()

    with connection.transaction(force_rollback=dry_run), connection.cursor() as cur:
        cur.execute("SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE", (run_id,))
        run = cur.fetchone()
        if run is None or run["status"] not in PUBLISHABLE_RUN_STATUSES:
            raise ValueError("processing run is not publishable")
        physical = cur.execute(
            """
            SELECT pkr.id,ptr.id AS physical_track_run_id,ptr.time_basis_id
            FROM tracking.physical_kinematics_run AS pkr
            JOIN tracking.physical_track_run AS ptr
              ON ptr.id=pkr.physical_track_run_id
            WHERE pkr.id=%s AND ptr.run_id=%s
              AND pkr.status='succeeded' AND ptr.status='succeeded'
            """,
            (lineage["physical_kinematics_run_id"], run_id),
        ).fetchone()
        if (
            not physical
            or str(physical["physical_track_run_id"]) != str(lineage["physical_track_run_id"])
            or str(physical["time_basis_id"]) != str(lineage["time_basis_id"])
        ):
            raise ValueError("physical-time safety lineage does not belong to this Run")
        conflict_zone = cur.execute(
            """
            SELECT id,physical_track_run_id,physical_kinematics_run_id,
                   source_signature,status
            FROM analysis.conflict_zone_run
            WHERE id=%s AND run_id=%s
            """,
            (parameters["conflict_zone_run_id"], run_id),
        ).fetchone()
        if (
            not conflict_zone
            or conflict_zone["status"] != "succeeded"
            or str(conflict_zone["physical_track_run_id"])
            != str(lineage["physical_track_run_id"])
            or str(conflict_zone["physical_kinematics_run_id"])
            != str(lineage["physical_kinematics_run_id"])
            or str(conflict_zone["source_signature"])
            != str(parameters.get("conflict_zone_source_signature"))
        ):
            raise ValueError("TTC Conflict Zone lineage is missing or stale")
        cur.execute(
            "SELECT id,version FROM analysis.ttc_analysis_run WHERE run_id=%s ORDER BY version DESC LIMIT 1",
            (run_id,),
        )
        prior_ttc = cur.fetchone()
        cur.execute(
            "SELECT id,version FROM analysis.conflict_analysis_run WHERE run_id=%s ORDER BY version DESC LIMIT 1",
            (run_id,),
        )
        prior_conflict = cur.fetchone()
        # Migration 036 makes calculation publications current-state rows.
        # The database trigger transactionally removes the prior result before
        # this insert, so the compatibility version is always 1.
        ttc_version = 1
        conflict_version = 1

        ttc_attempt = _next_attempt(cur, run_id, "ttc")
        conflict_attempt = _next_attempt(cur, run_id, "conflicts")
        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'ttc',4,%s,'running',now())",
            (run_id, ttc_attempt),
        )
        cur.execute(
            """
            INSERT INTO analysis.ttc_analysis_run
                (run_id,sumo_run_id,kinematics_run_id,version,status,method,formula,
                 source_signature,parameters,supersedes_id)
            VALUES (%s,NULL,NULL,%s,'running',%s,%s,%s,%s,%s)
            RETURNING id
            """,
            (
                run_id,
                ttc_version,
                METHOD,
                FORMULA,
                source_signature,
                Jsonb(parameters),
                None,
            ),
        )
        ttc_id = cur.fetchone()["id"]

        copy_columns = (
            "ttc_analysis_run_id,run_id,vehicle_1_id,vehicle_2_id,frame_number,"
            "observation_time_seconds,ttc_seconds,solver_ttc_seconds,"
            "ttc_resolution_seconds,ttc_interval_censored,predicted_collision_time_seconds,"
            "predicted_collision_x_m,predicted_collision_y_m,"
            "vehicle_1_observation_x_m,vehicle_1_observation_y_m,vehicle_1_speed_mps,"
            "vehicle_1_heading_rad,vehicle_1_class_id,vehicle_1_length_m,vehicle_1_width_m,"
            "vehicle_2_observation_x_m,vehicle_2_observation_y_m,vehicle_2_speed_mps,"
            "vehicle_2_heading_rad,vehicle_2_class_id,vehicle_2_length_m,vehicle_2_width_m,"
            "vehicle_1_collision_x_m,vehicle_1_collision_y_m,vehicle_1_collision_heading_rad,"
            "vehicle_2_collision_x_m,vehicle_2_collision_y_m,vehicle_2_collision_heading_rad,"
            "encounter_type,applicability,quality_flags"
        )
        with cur.copy(f"COPY analysis.fhwa_ttc_sample ({copy_columns}) FROM STDIN") as copy:
            for row in samples:
                copy.write_row(
                    (
                        ttc_id, run_id, row["vehicle_1_id"], row["vehicle_2_id"], row["frame_number"],
                        row["observation_time_seconds"], row["ttc_seconds"],
                        row["solver_ttc_seconds"], row["ttc_resolution_seconds"],
                        row["ttc_interval_censored"], row["predicted_collision_time_seconds"],
                        row["predicted_collision_x_m"], row["predicted_collision_y_m"],
                        row["vehicle_1_observation_x_m"], row["vehicle_1_observation_y_m"], row["vehicle_1_speed_mps"],
                        row["vehicle_1_heading_rad"], row["vehicle_1_class_id"], row["vehicle_1_length_m"], row["vehicle_1_width_m"],
                        row["vehicle_2_observation_x_m"], row["vehicle_2_observation_y_m"], row["vehicle_2_speed_mps"],
                        row["vehicle_2_heading_rad"], row["vehicle_2_class_id"], row["vehicle_2_length_m"], row["vehicle_2_width_m"],
                        row["vehicle_1_collision_x_m"], row["vehicle_1_collision_y_m"], row["vehicle_1_collision_heading_rad"],
                        row["vehicle_2_collision_x_m"], row["vehicle_2_collision_y_m"], row["vehicle_2_collision_heading_rad"],
                        row["encounter_type"], "computed", Jsonb(quality_flags_for_sample(row, frame_interval_seconds)),
                    )
                )

        saved_ttc_summary = dict(summary) | {
            "status": "succeeded",
            "ttc_analysis_run_id": str(ttc_id),
            "version": ttc_version,
            "supersedes_id": None,
            "published_sample_count": len(samples),
            "published_event_count": len(events),
        }
        cur.execute(
            "UPDATE analysis.ttc_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(saved_ttc_summary), ttc_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='ttc' AND attempt=%s",
            (Jsonb(saved_ttc_summary), run_id, ttc_attempt),
        )

        cur.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,sumo_version,effective_from)
            SELECT id,%s,%s,%s,%s,NULL,now()
            FROM analysis.metric_definition WHERE code='TTC'
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (
                metric_version,
                FORMULA,
                Jsonb({"operator": "<=", "seconds": 1.5}),
                Jsonb(parameters | {"analysis_method": METHOD}),
            ),
        )
        cur.execute(
            """
            SELECT version.id FROM analysis.metric_version AS version
            JOIN analysis.metric_definition AS definition ON definition.id=version.metric_definition_id
            WHERE definition.code='TTC' AND version.version=%s
            """,
            (metric_version,),
        )
        metric_version_id = cur.fetchone()["id"]

        cur.execute(
            "INSERT INTO core.run_stage (run_id,name,sequence,attempt,status,started_at) VALUES (%s,'conflicts',5,%s,'running',now())",
            (run_id, conflict_attempt),
        )
        conflict_parameters = parameters | {
            "analysis_method": METHOD,
            "ttc_analysis_run_id": str(ttc_id),
            "included_metrics": ["TTC"],
            "position_semantics": "predicted_collision_position",
            "coordinate_system": "aerial_metric_x_right_y_down",
            "sumo_dependency": False,
            "pair_role_semantics": "symmetric_order_only",
        }
        cur.execute(
            """
            INSERT INTO analysis.conflict_analysis_run
                (run_id,sumo_run_id,kinematics_run_id,version,status,source_signature,
                 parameters,supersedes_id)
            VALUES (%s,NULL,%s,%s,'running',%s,%s,%s)
            RETURNING id
            """,
            (
                run_id,
                None,
                conflict_version,
                source_signature,
                Jsonb(conflict_parameters),
                None,
            ),
        )
        conflict_id = cur.fetchone()["id"]

        for event in events:
            rows = event_samples[id(event)]
            if len(rows) != int(event["sample_count"]):
                raise ValueError("event sample count mismatch")
            flags = quality_flags_for_event(event, frame_interval_seconds)
            critical_sample = min(
                rows,
                key=lambda row: (
                    row["solver_ttc_seconds"], row["observation_time_seconds"]
                ),
            )
            metadata = {
                "analysis_method": METHOD,
                "ttc_analysis_run_id": str(ttc_id),
                "conflict_analysis_run_id": str(conflict_id),
                "begin_frame": event["begin_frame"],
                "critical_frame": event["critical_frame"],
                "end_frame": event["end_frame"],
                "duration_seconds": event["end_time_seconds"] - event["begin_time_seconds"],
                "sample_count": event["sample_count"],
                "quality_flags": flags,
                "position_semantics": "predicted_collision_position",
                "predicted_collision_time_seconds": critical_sample[
                    "predicted_collision_time_seconds"
                ],
                "solver_minimum_ttc_seconds": event["solver_minimum_ttc_seconds"],
                "ttc_resolution_seconds": event["ttc_resolution_seconds"],
                "ttc_interval_censored": event["ttc_interval_censored"],
                "coordinate_system": "aerial_metric_x_right_y_down",
                "sumo_run_id": None,
                "lane_ids": [],
                "pair_role_semantics": "symmetric_order_only",
            }
            ttc_label = (
                f"< {event['ttc_resolution_seconds']:.3f}"
                if event.get("ttc_interval_censored")
                else f"{event['minimum_ttc_seconds']:.3f}"
            )
            description = (
                f"FHWA OBB TTC 候選：V{event['vehicle_1_id']:04d} 與 V{event['vehicle_2_id']:04d}；"
                f"臨界影格 {event['critical_frame']}，TTC={ttc_label} 秒；"
                "位置為目前影格預測的第一次車身接觸位置，不是 observed conflict point。"
            )
            cur.execute(
                """
                INSERT INTO analysis.conflict_event
                    (conflict_analysis_run_id,run_id,event_type,encounter_type,
                     begin_time_seconds,critical_time_seconds,end_time_seconds,
                     geographic_position,aerial_position,ttc_predicted_position,
                     observed_conflict_position,severity,qa_status,
                     source_system,metadata,calculation_description)
                VALUES (%s,%s,'fhwa_predicted_collision',%s,%s,%s,%s,NULL,
                        ST_MakePoint(%s,%s),ST_MakePoint(%s,%s),NULL,
                        %s,'needs_review','custom',%s,%s)
                RETURNING id
                """,
                (
                    conflict_id, run_id, event["encounter_type"],
                    event["begin_time_seconds"], event["critical_time_seconds"], event["end_time_seconds"],
                    event["predicted_collision_x_m"], event["predicted_collision_y_m"],
                    event["predicted_collision_x_m"], event["predicted_collision_y_m"],
                    event["severity"], Jsonb(metadata), description,
                ),
            )
            event_id = cur.fetchone()["id"]
            cur.executemany(
                "INSERT INTO analysis.conflict_participant (event_id,run_id,vehicle_id,role,participant_order) VALUES (%s,%s,%s,%s,%s)",
                [
                    (event_id, run_id, event["vehicle_1_id"], "ego", 1),
                    (event_id, run_id, event["vehicle_2_id"], "foe", 2),
                ],
            )
            cur.execute(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,value_time_seconds,
                     quality_flags,calculation_description,calculation_inputs)
                VALUES (%s,%s,'min',%s,%s,%s,%s,%s)
                """,
                (
                    event_id, metric_version_id, event["minimum_ttc_seconds"],
                    event["critical_time_seconds"], Jsonb(flags),
                    ttc_description(critical_sample | {"frame_interval_seconds": frame_interval_seconds}),
                    Jsonb(ttc_calculation_inputs(critical_sample) | {
                        "frame_interval_seconds": frame_interval_seconds,
                        "frame_interval_source": parameters.get("frame_interval_source"),
                    }),
                ),
            )
            cur.executemany(
                "INSERT INTO analysis.conflict_metric_sample (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags) VALUES (%s,%s,%s,%s,%s,%s)",
                [
                    (event_id, metric_version_id, row["frame_number"], row["observation_time_seconds"], row["ttc_seconds"], Jsonb(quality_flags_for_sample(row, frame_interval_seconds)))
                    for row in rows
                ],
            )

        saved_conflict_summary = {
            "run_id": str(run_id),
            "analysis_method": METHOD,
            "ttc_analysis_run_id": str(ttc_id),
            "conflict_analysis_run_id": str(conflict_id),
            "version": conflict_version,
            "supersedes_id": None,
            "candidate_total": len(events),
            "event_count": len(events),
            "sample_count": len(samples),
            "metric_version_ids": {"TTC": str(metric_version_id)},
            "parameters": conflict_parameters,
            "source_signature": source_signature,
        }
        cur.execute(
            "UPDATE analysis.conflict_analysis_run SET status='succeeded',summary=%s,finished_at=now() WHERE id=%s",
            (Jsonb(saved_conflict_summary), conflict_id),
        )
        cur.execute(
            "UPDATE core.run_stage SET status='succeeded',finished_at=now(),quality_summary=%s WHERE run_id=%s AND name='conflicts' AND attempt=%s",
            (Jsonb(saved_conflict_summary), run_id, conflict_attempt),
        )

        cur.execute(
            """
            SELECT
                (SELECT count(*) FROM analysis.fhwa_ttc_sample WHERE ttc_analysis_run_id=%s) AS saved_samples,
                (SELECT count(*) FROM analysis.conflict_event WHERE conflict_analysis_run_id=%s) AS saved_events,
                (SELECT count(*) FROM analysis.conflict_metric_sample AS sample JOIN analysis.conflict_event AS event ON event.id=sample.event_id WHERE event.conflict_analysis_run_id=%s) AS saved_metric_samples,
                (SELECT COALESCE(bool_and((metadata->>'sumo_run_id') IS NULL AND COALESCE(jsonb_array_length(metadata->'lane_ids'),0)=0),true) FROM analysis.conflict_event WHERE conflict_analysis_run_id=%s) AS independent
            """,
            (ttc_id, conflict_id, conflict_id, conflict_id),
        )
        audit = cur.fetchone()
        saved_samples = audit["saved_samples"]
        saved_events = audit["saved_events"]
        saved_metric_samples = audit["saved_metric_samples"]
        independent = audit["independent"]
        if (saved_samples, saved_events, saved_metric_samples) != (len(samples), len(events), len(samples)) or independent is not True:
            raise RuntimeError("published TTC audit failed")
        return {
            "dry_run": dry_run,
            "ttc_analysis_run_id": str(ttc_id),
            "ttc_version": ttc_version,
            "conflict_analysis_run_id": str(conflict_id),
            "conflict_version": conflict_version,
            "sample_count": saved_samples,
            "event_count": saved_events,
            "metric_sample_count": saved_metric_samples,
            "sumo_lane_leader_independent": independent,
        }


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    kwargs = {"password": arguments.password} if arguments.password else {}
    with psycopg.connect(arguments.dsn, row_factory=dict_row, **kwargs) as connection:
        result = publish(connection, arguments.run_id, arguments.result_dir, dry_run=arguments.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
