"""Recalculate effective traffic metrics for one existing Run.

This is a manually invoked data-writing program, not a pytest test. It never
starts tracking, verification, kinematics, safety analysis, or a worker job.
"""

from __future__ import annotations

import argparse
from getpass import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import statistics
from uuid import UUID

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
sys.path.insert(0, str(ROOT_DIR / "aerialdata"))
sys.path.insert(0, str(TESTS_DIR))

from api_test_runtime import ApiTestFailure, running_api_environment  # noqa: E402
from running_space_mean_speed import calculate_running_space_mean_speed  # noqa: E402
from traffic_analysis import describe, histogram  # noqa: E402


def nonempty(value: str) -> str:
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("value cannot be empty")
    return value


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Recalculate only an existing Run's running space-mean speed; no tracking or pipeline stages run."
    )
    result.add_argument("--user", required=True, type=nonempty, help="Existing API account email or unique display name")
    result.add_argument("--sitename", required=True, type=nonempty, help="Exact Site name used to verify Run scope")
    result.add_argument("--projectname", required=True, type=nonempty, help="Exact Project name or source video filename; current Run is resolved automatically")
    result.add_argument("--stop-speed-mps", type=float, default=0.8, help="Stop threshold in m/s (default: 0.8)")
    result.add_argument("--minimum-stop-seconds", type=float, default=3.0, help="Stop confirmation duration (default: 3.0)")
    result.add_argument("--resume-speed-mps", type=float, default=1.5, help="Resume threshold in m/s (default: 1.5)")
    result.add_argument("--minimum-resume-seconds", type=float, default=2.0, help="Resume confirmation duration (default: 2.0)")
    result.add_argument(
        "--smoothing-window-seconds", type=float,
        help="Per-Run default: 3 times the median valid physical sample interval",
    )
    result.add_argument(
        "--maximum-observation-gap-seconds", type=float,
        help="Per-Run default: 1.5 times the median valid physical sample interval",
    )
    result.add_argument(
        "--free-flow-speed-kmh", type=float,
        help="Free-flow baseline for delay; defaults to this Run's stored value, if any",
    )
    result.add_argument("--apply", action="store_true", help="Write effective traffic, travel-time, delay and speed fields")
    return result


def database_connection():
    configured = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if configured:
        connection_options = conninfo_to_dict(configured)
        if (
            connection_options.get("user") == "postgres"
            and not connection_options.get("password")
            and not os.environ.get("PGPASSWORD")
        ):
            password_file = os.environ.get("PGPASSFILE", str(Path.home() / ".pgpass"))
            if not Path(password_file).is_file():
                connection_options["password"] = getpass("PostgreSQL password for postgres: ")
        return psycopg.connect(**connection_options, row_factory=dict_row)
    values = running_api_environment()
    dsn = values.get("SSAS_DATABASE_DSN", "").strip()
    if not dsn:
        raise RuntimeError("local API database configuration is unavailable")
    # Reuse only the local server/database address. The API's ssas_api role is
    # intentionally read-only for published traffic results; this manual
    # recalculation runs with the operator's postgres maintenance credential.
    connection_options = conninfo_to_dict(dsn)
    connection_options["user"] = "postgres"
    connection_options.pop("password", None)
    password_file = os.environ.get("PGPASSFILE", str(Path.home() / ".pgpass"))
    if not os.environ.get("PGPASSWORD") and not Path(password_file).is_file():
        connection_options["password"] = getpass("PostgreSQL password for postgres: ")
    return psycopg.connect(**connection_options, row_factory=dict_row)


def account_and_analysis(connection, username: str, site_name: str, project_name: str) -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id,email,display_name,status
            FROM iam.app_user
            WHERE lower(email)=lower(%s) OR display_name=%s
            """,
            (username, username),
        )
        users = cursor.fetchall()
        if len(users) != 1 or users[0]["status"] != "active":
            raise ValueError("--user must uniquely identify an active API account")
        user = users[0]
        cursor.execute(
            """
            SELECT site.id AS site_id,site.name AS site_name,
                   project.name AS project_name,
                   video.metadata->>'original_filename' AS source_filename,
                   run.id AS run_id,run.project_id,run.calibration_id,
                   run.status AS run_status,run.parameters AS run_parameters,
                   run.queued_at,traffic.id AS traffic_analysis_run_id,
                   traffic.parameters AS analysis_parameters,
                   traffic.summary,traffic.availability,
                   traffic.physical_kinematics_run_id,
                   physical.source_checksum_sha256 AS physical_signature
            FROM core.processing_run AS run
            JOIN core.project AS project ON project.id=run.project_id
            JOIN core.site AS site ON site.id=project.site_id
            LEFT JOIN core.video_asset AS video ON video.project_id=project.id
            JOIN iam.workspace_member AS member ON member.workspace_id=site.workspace_id
            JOIN analysis.traffic_analysis_run AS traffic
              ON traffic.run_id=run.id AND traffic.status='succeeded' AND traffic.version=1
            LEFT JOIN tracking.physical_kinematics_run AS physical
              ON physical.id=traffic.physical_kinematics_run_id
            WHERE run.id=project.current_run_id
              AND (project.name=%s OR video.metadata->>'original_filename'=%s)
              AND site.name=%s AND member.user_id=%s
            ORDER BY traffic.finished_at DESC
            LIMIT 2
            """,
            (project_name, project_name, site_name, user["id"]),
        )
        analyses = cursor.fetchall()
        if len(analyses) != 1:
            raise ValueError("Project name or source video filename must uniquely match the exact Site's current Run and succeeded traffic result")
        analysis = analyses[0]
        if analysis["run_status"] not in {"qa_required", "approved", "succeeded"}:
            raise ValueError("Run is not in a completed analysis state")
        if analysis["physical_kinematics_run_id"] is None or not analysis["physical_signature"]:
            raise ValueError("current traffic result has no physical kinematics source signature")
        verify = (analysis["run_parameters"] or {}).get("verify") or {}
        road_length = verify.get("aerial_height_meters")
        if road_length is None or float(road_length) <= 0:
            raise ValueError("Run has no persisted positive aerial_height_meters for the road-progress rule")
        analysis["road_length_m"] = float(road_length)
        analysis["username"] = user["email"]
        return analysis


def load_merged_samples(connection, analysis: dict) -> tuple[dict[int, list[dict]], dict[int, int | None]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT sample.flag AS vehicle_id,sample.frameid AS frame,
                   sample.physical_time_seconds AS time,
                   sample.bottom_center_x_m AS x,sample.bottom_center_y_m AS y,
                   sample.direction,sample.source_kind,
                   sample.derivative_valid AS quality_valid
            FROM tracking.carlist AS sample
            JOIN tracking.physical_kinematics_run AS kinematics
              ON kinematics.id=%s
            JOIN tracking.physical_track_run AS physical_track
              ON physical_track.id=kinematics.physical_track_run_id
             AND physical_track.run_id=sample.run_id
            WHERE sample.run_id=%s AND sample.flag>0
              AND sample.physical_time_seconds IS NOT NULL
            ORDER BY sample.flag,sample.physical_time_seconds,sample.frameid
            """,
            (analysis["physical_kinematics_run_id"], analysis["run_id"]),
        )
        rows = cursor.fetchall()
    samples: dict[int, list[dict]] = {}
    directions: dict[int, set[int | None]] = {}
    for row in rows:
        vehicle_id = int(row["vehicle_id"])
        samples.setdefault(vehicle_id, []).append(
            {
                "frame": int(row["frame"]),
                "time": float(row["time"]),
                "x": float(row["x"]) if row["x"] is not None else None,
                "y": float(row["y"]) if row["y"] is not None else None,
                "quality_valid": bool(row["quality_valid"]),
                "source_kind": row["source_kind"],
            }
        )
        directions.setdefault(vehicle_id, set()).add(
            int(row["direction"]) if row["direction"] in (0, 1) else None
        )
    direction_by_vehicle = {
        vehicle_id: next(iter(values)) if len(values) == 1 and next(iter(values)) in (0, 1) else None
        for vehicle_id, values in directions.items()
    }
    return samples, direction_by_vehicle


def sampling_defaults(samples: dict[int, list[dict]]) -> tuple[float, float, float]:
    intervals = []
    for vehicle_samples in samples.values():
        ordered = sorted(vehicle_samples, key=lambda item: (item["time"], item["frame"]))
        for before, after in zip(ordered, ordered[1:]):
            dt = float(after["time"]) - float(before["time"])
            if (
                dt > 0
                and before.get("quality_valid")
                and after.get("quality_valid")
                and before.get("x") is not None
                and before.get("y") is not None
                and after.get("x") is not None
                and after.get("y") is not None
            ):
                intervals.append(dt)
    if not intervals:
        raise ValueError("Run has no positive adjacent valid physical-time intervals")
    median_interval = statistics.median(intervals)
    return median_interval, 3.0 * median_interval, 1.5 * median_interval


def speed_summary(result: dict) -> dict:
    vehicle_speeds = [
        row["distance_run_m"] / row["time_run_seconds"]
        for row in result["tracks"]
        if row.get("eligible") and row.get("time_run_seconds", 0) > 0
    ]
    summary = describe(vehicle_speeds)
    pooled = result["speed_kmh"] / 3.6 if result["speed_kmh"] is not None else None
    summary.update(
        {
            "mean": pooled,
            "space_mean": pooled,
            "arithmetic_mean": summary["mean"],
            "total_running_distance_m": result["distance_run_m"],
            "total_time_seconds": result["time_run_seconds"],
            "method": result["method"],
            "histogram": histogram(vehicle_speeds),
        }
    )
    return summary


def effective_trajectory_summaries(calculation: dict, free_flow_speed_kmh: float | None) -> dict:
    """Summarize effective volume, partial observed travel time and delay.

    The population is the same merged-flag trajectory set that meets the
    directional quarter-road-progress rule. Distance uses directed Y progress;
    duration uses first-to-last physical observation time. These are effective
    partial observations, not complete road-section traversals.
    """
    tracks = [row for row in calculation["tracks"] if row.get("eligible")]
    observed = [
        row for row in tracks
        if float(row.get("time_span_seconds") or 0) > 0
        and float(row.get("y_progress_m") or 0) > 0
    ]
    travel_times = [float(row["time_span_seconds"]) for row in observed]
    distances = [float(row["y_progress_m"]) for row in observed]
    per_track_speeds = [distance / duration for distance, duration in zip(distances, travel_times)]
    travel_speed = describe(per_track_speeds)
    total_time = sum(travel_times)
    total_distance = sum(distances)
    travel_speed.update(
        {
            "mean": total_distance / total_time if total_time > 0 else None,
            "space_mean": total_distance / total_time if total_time > 0 else None,
            "arithmetic_mean": travel_speed["mean"],
            "total_reference_distance_m": total_distance,
            "total_time_seconds": total_time,
            "method": "sum_directed_y_progress_over_effective_observation_span",
        }
    )
    delay_values = []
    if free_flow_speed_kmh is not None:
        free_flow_mps = float(free_flow_speed_kmh) / 3.6
        if not math.isfinite(free_flow_mps) or free_flow_mps <= 0:
            raise ValueError("--free-flow-speed-kmh must be finite and positive")
        delay_values = [
            max(0.0, duration - distance / free_flow_mps)
            for distance, duration in zip(distances, travel_times)
        ]
    direction_counts = {"up": 0, "down": 0}
    for row in tracks:
        direction_key = "up" if row.get("direction") == 0 else "down"
        direction_counts[direction_key] += 1
    return {
        "effective_trajectory_count": len(tracks),
        "effective_trajectory_count_by_direction": direction_counts,
        "travel_time_count": len(travel_times),
        "travel_time_seconds": describe(travel_times),
        "travel_speed_mps": travel_speed,
        "delay_count": len(delay_values),
        "delay_seconds": describe(delay_values),
        "free_flow_speed_kmh": free_flow_speed_kmh,
        "delay_unavailable_reason": None if free_flow_speed_kmh is not None else "free_flow_speed_not_configured",
        "travel_time_definition": "first_to_last_physical_observation_span",
        "distance_definition": "directed_y_progress_between_first_and_last_valid_positions",
        "delay_formula": (
            "max(0, effective_observation_span - directed_y_progress / free_flow_speed_mps)"
            if free_flow_speed_kmh is not None else None
        ),
    }


def recalculate(connection, args: argparse.Namespace) -> dict:
    with connection.transaction():
        analysis = account_and_analysis(connection, args.user, args.sitename, args.projectname)
        samples, directions = load_merged_samples(connection, analysis)
        if not samples:
            raise ValueError("Run has no flag>0 physical-time carlist samples")
        median_interval, default_window, default_gap = sampling_defaults(samples)
        parameters = {
            "stop_speed_mps": args.stop_speed_mps,
            "minimum_stop_seconds": args.minimum_stop_seconds,
            "resume_speed_mps": args.resume_speed_mps,
            "minimum_resume_seconds": args.minimum_resume_seconds,
            "smoothing_window_seconds": args.smoothing_window_seconds if args.smoothing_window_seconds is not None else default_window,
            "maximum_observation_gap_seconds": args.maximum_observation_gap_seconds if args.maximum_observation_gap_seconds is not None else default_gap,
        }
        calculation = calculate_running_space_mean_speed(
            samples,
            road_length_m=analysis["road_length_m"],
            direction_by_vehicle=directions,
            parameters=parameters,
        )
        summary = dict(analysis["summary"] or {})
        availability = dict(analysis["availability"] or {})
        metric = speed_summary(calculation)
        free_flow_speed_kmh = (
            args.free_flow_speed_kmh
            if args.free_flow_speed_kmh is not None
            else (analysis["analysis_parameters"] or {}).get("free_flow_speed_kmh")
        )
        effective_metrics = effective_trajectory_summaries(calculation, free_flow_speed_kmh)
        signature_content = {
            "algorithm": calculation["method"],
            "run_id": str(analysis["run_id"]),
            "physical_kinematics_signature": analysis["physical_signature"],
            "road_length_m": analysis["road_length_m"],
            "parameters": parameters,
            "free_flow_speed_kmh": free_flow_speed_kmh,
        }
        speed_signature = hashlib.sha256(
            json.dumps(signature_content, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        calculation["source_signature"] = speed_signature
        calculation["speed_kmh"] = calculation["speed_kmh"]
        summary["speed_mps"] = metric
        summary["running_speed_mps"] = metric
        summary["running_space_mean_speed"] = calculation
        volume = dict(summary.get("volume") or {})
        volume.update(
            {
                "effective_count": effective_metrics["effective_trajectory_count"],
                "effective_count_method": "merged_flag_directional_y_progress_at_least_quarter_road_length",
            }
        )
        summary["volume"] = volume
        for direction in summary.get("directions") or []:
            key = direction.get("key")
            if key in effective_metrics["effective_trajectory_count_by_direction"]:
                direction["effective_track_count"] = effective_metrics["effective_trajectory_count_by_direction"][key]
        summary["travel_time_seconds"] = effective_metrics["travel_time_seconds"]
        summary["travel_speed_mps"] = effective_metrics["travel_speed_mps"]
        summary["delay_seconds"] = effective_metrics["delay_seconds"]
        summary["effective_trajectory_metrics"] = {
            key: value for key, value in effective_metrics.items()
            if key not in {"travel_time_seconds", "travel_speed_mps", "delay_seconds"}
        }
        methodology = dict(summary.get("methodology") or {})
        methodology.update(
            {
                "version": 3,
                "primary_speed": calculation["method"],
                "primary_formula": "3.6 * sum(D_run_m) / sum(T_run_seconds)",
                "running_time_definition": "confirmed_run_intervals_with_physical_xy_path_distance",
                "effective_volume_method": "merged_flag_directional_y_progress_at_least_quarter_road_length",
                "travel_time_population": "quarter_length_eligible_merged_flag_tracks",
                "travel_time_definition": effective_metrics["travel_time_definition"],
                "delay_formula": effective_metrics["delay_formula"],
            }
        )
        summary["methodology"] = methodology
        population = dict(summary.get("speed_population") or {})
        reasons: dict[str, int] = {}
        qualifying_count = 0
        for track in calculation["tracks"]:
            if track.get("eligible"):
                qualifying_count += 1
            elif track.get("reason"):
                reasons[track["reason"]] = reasons.get(track["reason"], 0) + 1
        population.update(
            {
                "eligible_trip_count": len([value for value in calculation["tracks"] if value.get("eligible") and value.get("time_run_seconds", 0) > 0]),
                "eligible_observation_track_count": qualifying_count,
                "excluded_observation_track_count": calculation["excluded_track_count"],
                "running_space_mean_speed_exclusion_reasons": reasons,
            }
        )
        summary["speed_population"] = population
        availability["running_speed"] = calculation["speed_kmh"] is not None
        availability["effective_volume"] = effective_metrics["effective_trajectory_count"] > 0
        availability["travel_time"] = effective_metrics["travel_time_count"] > 0
        availability["delay"] = effective_metrics["delay_count"] > 0

        if args.apply:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT has_column_privilege(current_user,'analysis.vehicle_operation_summary','running_speed_mps','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','eligible_for_speed','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','speed_exclusion_reason','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','trip_moving_time_seconds','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','travel_time_seconds','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','travel_speed_mps','UPDATE')
                       AND has_column_privilege(current_user,'analysis.vehicle_operation_summary','delay_seconds','UPDATE')
                       AND has_column_privilege(current_user,'analysis.traffic_analysis_run','summary','UPDATE')
                       AND has_column_privilege(current_user,'analysis.traffic_analysis_run','availability','UPDATE')
                       AND (NOT %s OR has_column_privilege(current_user,'analysis.traffic_analysis_run','parameters','UPDATE'))
                           AS has_required_update_privileges
                    """,
                    (args.free_flow_speed_kmh is not None,),
                )
                if not cursor.fetchone()["has_required_update_privileges"]:
                    raise PermissionError(
                        "database role lacks UPDATE permission on one or more traffic result columns; "
                        "preview is available, but no write was attempted"
                    )
                cursor.execute(
                    """
                    SELECT id FROM analysis.traffic_analysis_run
                    WHERE id=%s AND run_id=%s AND version=1 AND status='succeeded'
                    FOR UPDATE
                    """,
                    (analysis["traffic_analysis_run_id"], analysis["run_id"]),
                )
                if cursor.fetchone() is None:
                    raise ValueError("current traffic analysis row changed during recalculation")
                cursor.execute(
                    """
                    UPDATE analysis.vehicle_operation_summary AS vehicle
                    SET travel_time_seconds=NULL,travel_speed_mps=NULL,delay_seconds=NULL,
                        running_speed_mps=NULL,eligible_for_speed=false,
                        speed_exclusion_reason='outside_flag_positive_population',
                        trip_moving_time_seconds=NULL
                    WHERE vehicle.traffic_analysis_run_id=%s AND vehicle.run_id=%s
                    """,
                    (analysis["traffic_analysis_run_id"], analysis["run_id"]),
                )
                for track in calculation["tracks"]:
                    duration = float(track.get("time_run_seconds") or 0)
                    observed_duration = float(track.get("time_span_seconds") or 0)
                    observed_distance = float(track.get("y_progress_m") or 0)
                    is_effective = bool(track.get("eligible"))
                    has_travel_time = is_effective and observed_duration > 0 and observed_distance > 0
                    is_running_eligible = is_effective and duration > 0
                    speed_mps = float(track["distance_run_m"]) / duration if is_running_eligible else None
                    travel_speed_mps = observed_distance / observed_duration if has_travel_time else None
                    delay_seconds = (
                        max(0.0, observed_duration - observed_distance / (float(free_flow_speed_kmh) / 3.6))
                        if has_travel_time and free_flow_speed_kmh is not None else None
                    )
                    reason = track.get("reason")
                    if is_effective and not is_running_eligible:
                        reason = "no_classified_running_time"
                    cursor.execute(
                        """
                        UPDATE analysis.vehicle_operation_summary
                        SET travel_time_seconds=%s,travel_speed_mps=%s,delay_seconds=%s,
                            running_speed_mps=%s,eligible_for_speed=%s,
                            speed_exclusion_reason=%s,trip_moving_time_seconds=%s
                        WHERE traffic_analysis_run_id=%s AND run_id=%s AND vehicle_id=%s
                        """,
                        (observed_duration if has_travel_time else None, travel_speed_mps, delay_seconds,
                         speed_mps, is_running_eligible, reason, duration if is_running_eligible else None,
                         analysis["traffic_analysis_run_id"], analysis["run_id"], track["vehicle_id"]),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(f"current vehicle summary row mismatch for vehicle {track['vehicle_id']}")
                if args.free_flow_speed_kmh is not None:
                    cursor.execute(
                        """
                        UPDATE analysis.traffic_analysis_run
                        SET summary=%s,availability=%s,
                            parameters=coalesce(parameters,'{}'::jsonb) || %s::jsonb
                        WHERE id=%s AND run_id=%s AND version=1 AND status='succeeded'
                        """,
                        (
                            Jsonb(summary), Jsonb(availability),
                            json.dumps({"free_flow_speed_kmh": args.free_flow_speed_kmh}),
                            analysis["traffic_analysis_run_id"], analysis["run_id"],
                        ),
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE analysis.traffic_analysis_run
                        SET summary=%s,availability=%s
                        WHERE id=%s AND run_id=%s AND version=1 AND status='succeeded'
                        """,
                        (
                            Jsonb(summary), Jsonb(availability),
                            analysis["traffic_analysis_run_id"], analysis["run_id"],
                        ),
                    )
                if cursor.rowcount != 1:
                    raise ValueError("current traffic analysis row changed during recalculation")
        return {
            "site_name": analysis["site_name"],
            "project_name": analysis["project_name"],
            "source_filename": analysis["source_filename"],
            "run_id": str(analysis["run_id"]),
            "traffic_analysis_run_id": str(analysis["traffic_analysis_run_id"]),
            "write_mode": "apply" if args.apply else "preview",
            "merged_vehicle_count": len(samples),
            "median_valid_sample_interval_seconds": median_interval,
            "metric": calculation,
            "speed_summary_mps": metric,
            "effective_trajectory_metrics": effective_metrics,
        }


def main(argv: list[str] | None = None) -> int:
    stage = "parse_arguments"
    args = parser().parse_args(argv)
    try:
        stage = "connect_database"
        connection = database_connection()
        try:
            stage = "calculate_preview" if not args.apply else "calculate_and_apply"
            report = recalculate(connection, args)
            stage = "commit"
            connection.commit()
            report["passed"] = True
            stage = "serialize_result"
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        finally:
            connection.close()
    except (ValueError, RuntimeError, PermissionError, ApiTestFailure) as exc:
        print(json.dumps({"passed": False, "stage": stage, "error": type(exc).__name__ + ": " + str(exc)}, ensure_ascii=False, indent=2))
        return 1
    except Exception as exc:
        # Never print database connection strings, exception payloads, or credentials.
        print(json.dumps({"passed": False, "stage": stage, "error": type(exc).__name__}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
