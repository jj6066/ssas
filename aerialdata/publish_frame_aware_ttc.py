#!/usr/bin/env python3
"""Publish an immutable TTC description/QA revision using each video's frame interval."""

from __future__ import annotations

import argparse
from hashlib import sha256
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from metric_descriptions import ttc_description


VERSION = "fhwa-trajectory-path-obb-ttc-v2-frame-aware-resolution"
FLAG = "ttc_below_video_frame_interval"


def _flags(values: list[str] | None, ttc: float, interval: float) -> list[str]:
    result = [value for value in (values or []) if value != "ttc_below_method_resolution"]
    if ttc < interval and FLAG not in result:
        result.append(FLAG)
    return result


def publish(connection: psycopg.Connection, run_id: UUID) -> dict:
    with connection.transaction(), connection.cursor() as cur:
        cur.execute(
            """
            SELECT run.status,video.fps
            FROM core.processing_run AS run
            JOIN core.video_asset AS video ON video.project_id=run.project_id
            WHERE run.id=%s FOR UPDATE OF run
            """,
            (run_id,),
        )
        run = cur.fetchone()
        if run is None or run["status"] not in {"qa_required", "approved"}:
            raise ValueError("processing run is not publishable")
        cur.execute(
            """
            WITH samples AS (
                SELECT flag AS vehicle_id,frameid AS frame_number,
                       image_time_seconds AS time_seconds,
                       lag(frameid) OVER vehicle_window AS prior_frame,
                       lag(image_time_seconds) OVER vehicle_window AS prior_time
                FROM tracking.carlist WHERE run_id=%s AND flag>=0
                WINDOW vehicle_window AS (PARTITION BY flag ORDER BY frameid)
            )
            SELECT percentile_cont(0.5) WITHIN GROUP (
                       ORDER BY (time_seconds-prior_time)/(frame_number-prior_frame)
                   ) AS interval
            FROM samples
            WHERE frame_number>prior_frame AND time_seconds>prior_time
            """,
            (run_id,),
        )
        measured = cur.fetchone()["interval"]
        interval = float(measured) if measured is not None else 1.0 / float(run["fps"])
        interval_source = (
            "median_normalized_track_timestamp_delta_per_frame"
            if measured is not None else "video_asset_fps_fallback"
        )

        cur.execute(
            """
            SELECT conflict.id
            FROM analysis.conflict_analysis_run AS conflict
            WHERE conflict.run_id=%s AND conflict.status='succeeded'
            ORDER BY conflict.version DESC LIMIT 1
            """,
            (run_id,),
        )
        conflict = cur.fetchone()
        if conflict is None:
            raise ValueError("conflict analysis is missing")
        cur.execute(
            """
            SELECT version.id,version.metric_definition_id,version.formula,
                   version.threshold,version.parameters,version.sumo_version
            FROM analysis.metric_version AS version
            JOIN analysis.metric_definition AS definition
              ON definition.id=version.metric_definition_id
            WHERE definition.code='TTC'
              AND EXISTS (
                  SELECT 1 FROM analysis.conflict_metric_value AS value
                  JOIN analysis.conflict_event AS event ON event.id=value.event_id
                  WHERE value.metric_version_id=version.id
                    AND event.conflict_analysis_run_id=%s
              )
            ORDER BY version.effective_from DESC NULLS LAST,version.id DESC LIMIT 1
            """,
            (conflict["id"],),
        )
        source = cur.fetchone()
        if source is None:
            raise ValueError("source TTC metric version is missing")
        cur.execute(
            "SELECT 1 FROM analysis.metric_version WHERE metric_definition_id=%s AND version=%s",
            (source["metric_definition_id"], VERSION),
        )
        if cur.fetchone() is not None:
            raise ValueError(f"metric version already exists: {VERSION}")
        parameters = (source["parameters"] or {}) | {
            "temporal_resolution_policy": "per_video_frame_interval_v1",
            "frame_interval_formula": "median(delta_time_seconds/delta_frame_number)",
            "frame_interval_fallback": "1/video_asset_fps",
            "numeric_calculation_unchanged": True,
            "source_metric_version_id": str(source["id"]),
        }
        cur.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,threshold,parameters,sumo_version,effective_from)
            VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp()) RETURNING id
            """,
            (source["metric_definition_id"], VERSION, source["formula"],
             Jsonb(source["threshold"] or {}), Jsonb(parameters), source["sumo_version"]),
        )
        target_id = cur.fetchone()["id"]

        cur.execute(
            """
            SELECT value.* FROM analysis.conflict_metric_value AS value
            JOIN analysis.conflict_event AS event ON event.id=value.event_id
            WHERE value.metric_version_id=%s AND event.conflict_analysis_run_id=%s
            ORDER BY value.event_id
            """,
            (source["id"], conflict["id"]),
        )
        values = cur.fetchall()
        for row in values:
            inputs = (row["calculation_inputs"] or {}) | {
                "frame_interval_seconds": interval,
                "frame_interval_source": interval_source,
            }
            vehicles = inputs["vehicles"]
            position = inputs["predicted_collision_position_m"]
            description = ttc_description({
                "vehicle_1_id": vehicles[0]["vehicle_id"],
                "vehicle_2_id": vehicles[1]["vehicle_id"],
                "observation_time_seconds": inputs["observation_time_seconds"],
                "ttc_seconds": row["value"],
                "predicted_collision_x_m": position[0],
                "predicted_collision_y_m": position[1],
                "frame_interval_seconds": interval,
            })
            cur.execute(
                """
                INSERT INTO analysis.conflict_metric_value
                    (event_id,metric_version_id,aggregation,value,value_time_seconds,
                     quality_flags,calculation_description,calculation_inputs)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (row["event_id"], target_id, row["aggregation"], row["value"],
                 row["value_time_seconds"], Jsonb(_flags(row["quality_flags"], float(row["value"]), interval)),
                 description, Jsonb(inputs)),
            )
        cur.execute(
            """
            INSERT INTO analysis.conflict_metric_sample
                (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
            SELECT sample.event_id,%s,sample.frame_number,sample.time_seconds,sample.value,
                   CASE WHEN sample.value<%s THEN
                     (SELECT jsonb_agg(DISTINCT flag) FROM jsonb_array_elements_text(
                       (sample.quality_flags-'ttc_below_method_resolution') || jsonb_build_array(%s::text)
                     ) AS flag)
                   ELSE sample.quality_flags-'ttc_below_method_resolution' END
            FROM analysis.conflict_metric_sample AS sample
            JOIN analysis.conflict_event AS event ON event.id=sample.event_id
            WHERE sample.metric_version_id=%s AND event.conflict_analysis_run_id=%s
            """,
            (target_id, interval, FLAG, source["id"], conflict["id"]),
        )
        sample_count = cur.rowcount
        signature = sha256(f"{source['id']}:{interval}:{VERSION}".encode()).hexdigest()
        return {"metric_version_id": str(target_id), "source_metric_version_id": str(source["id"]),
                "event_count": len(values), "sample_count": sample_count,
                "frame_interval_seconds": interval, "frame_interval_source": interval_source,
                "source_signature": signature}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--run-id", required=True, type=UUID)
    args = parser.parse_args()
    with psycopg.connect(args.dsn, row_factory=dict_row) as connection:
        print(publish(connection, args.run_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
