#!/usr/bin/env python3
"""Three-layer validation of PostgreSQL longitudinal acceleration samples."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
from typing import Any, Iterable, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import psycopg
from psycopg.rows import dict_row


DEFAULT_RUN_ID = "09d5d9e4-a14c-4c9c-a748-b3ff396f0189"
KNOWN_CEMENT_TRUCK_IDS = {
    144, 145, 147, 148, 149, 151, 153, 159, 170, 171, 174, 175,
    178, 179, 180, 182, 196, 197, 200, 202, 213, 215, 216, 217,
}


def finite(value: object) -> bool:
    return value is not None and math.isfinite(float(value))


def contiguous_segments(rows: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    segments: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for row in rows:
        if current and int(row["frame_number"]) != int(current[-1]["frame_number"]) + 1:
            segments.append(current)
            current = []
        current.append(row)
    if current:
        segments.append(current)
    return segments


def comparison(
    estimates: Iterable[float], references: Iterable[float]
) -> dict[str, float | int | None]:
    pairs = [
        (float(estimate), float(reference))
        for estimate, reference in zip(estimates, references)
        if math.isfinite(float(estimate)) and math.isfinite(float(reference))
    ]
    if not pairs:
        return {
            "n": 0,
            "bias": None,
            "mae": None,
            "rmse": None,
            "p95_abs_error": None,
            "max_abs_error": None,
            "correlation": None,
        }
    estimate = np.asarray([pair[0] for pair in pairs], dtype=np.float64)
    reference = np.asarray([pair[1] for pair in pairs], dtype=np.float64)
    error = estimate - reference
    absolute = np.abs(error)
    correlation: float | None
    if len(pairs) > 1 and np.std(estimate) > 0 and np.std(reference) > 0:
        correlation = float(np.corrcoef(estimate, reference)[0, 1])
    else:
        correlation = None
    return {
        "n": len(pairs),
        "bias": float(np.mean(error)),
        "mae": float(np.mean(absolute)),
        "rmse": float(np.sqrt(np.mean(error * error))),
        "p95_abs_error": float(np.percentile(absolute, 95)),
        "max_abs_error": float(np.max(absolute)),
        "correlation": correlation,
    }


def threshold_event_count(
    rows: Sequence[dict[str, Any]],
    *,
    value_field: str,
    threshold: float,
    braking: bool,
    valid=lambda row: True,
    maximum_gap_seconds: float = 0.75,
    minimum_duration_seconds: float = 0.5,
) -> int:
    """Count episodes with the same rules used by traffic_analysis.py."""
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[int(row["vehicle_id"])].append(row)
    count = 0
    for track in grouped.values():
        current: list[dict[str, Any]] = []
        for row in track:
            value = row.get(value_field)
            qualifies = (
                valid(row)
                and finite(value)
                and (float(value) <= threshold if braking else float(value) >= threshold)
            )
            if qualifies:
                if (
                    current
                    and float(row["time_seconds"])
                    - float(current[-1]["time_seconds"])
                    > maximum_gap_seconds
                ):
                    if (
                        float(current[-1]["time_seconds"])
                        - float(current[0]["time_seconds"])
                        >= minimum_duration_seconds
                    ):
                        count += 1
                    current = []
                current.append(row)
            elif current:
                if (
                    float(current[-1]["time_seconds"])
                    - float(current[0]["time_seconds"])
                    >= minimum_duration_seconds
                ):
                    count += 1
                current = []
        if current and (
            float(current[-1]["time_seconds"])
            - float(current[0]["time_seconds"])
            >= minimum_duration_seconds
        ):
            count += 1
    return count


def load_samples(
    dsn: str,
    password: str | None,
    run_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    keyword_arguments = {"password": password} if password is not None else {}
    with psycopg.connect(dsn, row_factory=dict_row, **keyword_arguments) as connection:
        run = connection.execute(
            """
            SELECT id::text AS kinematics_run_id,version,smoothing_method,
                   parameters,code_version,created_at
            FROM analysis.kinematics_run
            WHERE run_id=%s
            ORDER BY version DESC,created_at DESC
            LIMIT 1
            """,
            (run_id,),
        ).fetchone()
        if run is None:
            raise ValueError(f"找不到 analysis.kinematics_run: {run_id}")
        rows = connection.execute(
            """
            SELECT sample.vehicle_id,sample.frame_number,sample.time_seconds,
                   sample.x_smooth_m,sample.y_smooth_m,
                   sample.vx_mps,sample.vy_mps,sample.speed_mps,
                   sample.ax_mps2,sample.ay_mps2,
                   sample.longitudinal_acceleration_mps2,
                   sample.source_kind,sample.speed_valid,
                   sample.acceleration_valid,sample.quality_flags,
                   normalized.aerial_x_m AS source_x_m,
                   normalized.aerial_y_m AS source_y_m,
                   safety.lane_id
            FROM analysis.kinematics_sample AS sample
            JOIN tracking.normalized_track_sample AS normalized
              ON normalized.run_id=sample.run_id
             AND normalized.vehicle_id=sample.vehicle_id
             AND normalized.frame_number=sample.frame_number
            LEFT JOIN analysis.sumo_run AS sumo
              ON sumo.kinematics_run_id=sample.kinematics_run_id
            LEFT JOIN analysis.road_section_safety_sample AS safety
              ON safety.sumo_run_id=sumo.id
             AND safety.vehicle_id=sample.vehicle_id
             AND safety.frame_number=sample.frame_number
            WHERE sample.kinematics_run_id=%s
            ORDER BY sample.vehicle_id,sample.frame_number
            """,
            (run["kinematics_run_id"],),
        ).fetchall()
    return dict(run), [dict(row) for row in rows]


def spatial_derivatives(
    segment: Sequence[dict[str, Any]],
    *,
    x_field: str,
    y_field: str,
) -> dict[int, dict[str, float]]:
    """Central-difference vector velocity/acceleration from x(t), y(t)."""
    result: dict[int, dict[str, float]] = {}
    if len(segment) < 5:
        return result
    times = np.asarray([float(row["time_seconds"]) for row in segment])
    x = np.asarray([float(row[x_field]) for row in segment])
    y = np.asarray([float(row[y_field]) for row in segment])
    velocity = np.full((len(segment), 2), np.nan, dtype=np.float64)
    for index in range(1, len(segment) - 1):
        dt = times[index + 1] - times[index - 1]
        if dt > 0:
            velocity[index] = (
                np.asarray((x[index + 1] - x[index - 1], y[index + 1] - y[index - 1]))
                / dt
            )
    vector_speed = np.linalg.norm(velocity, axis=1)
    for index in range(2, len(segment) - 2):
        dt = times[index + 1] - times[index - 1]
        if dt <= 0 or not np.isfinite(velocity[index - 1 : index + 2]).all():
            continue
        acceleration = (velocity[index + 1] - velocity[index - 1]) / dt
        speed = float(vector_speed[index])
        if speed <= 1e-12:
            continue
        longitudinal = float(np.dot(velocity[index], acceleration) / speed)
        scalar_derivative = float(
            (vector_speed[index + 1] - vector_speed[index - 1]) / dt
        )
        cross = float(
            velocity[index, 0] * acceleration[1]
            - velocity[index, 1] * acceleration[0]
        )
        result[int(segment[index]["frame_number"])] = {
            "vector_speed_mps": speed,
            "vx_mps": float(velocity[index, 0]),
            "vy_mps": float(velocity[index, 1]),
            "ax_mps2": float(acceleration[0]),
            "ay_mps2": float(acceleration[1]),
            "longitudinal_mps2": longitudinal,
            "speed_derivative_mps2": scalar_derivative,
            "lateral_mps2": cross / speed,
            "total_magnitude_mps2": float(np.linalg.norm(acceleration)),
        }
    return result


def reconstruct_speed(
    grouped: dict[int, list[dict[str, Any]]]
) -> tuple[list[dict[str, float | int]], dict[int, list[dict[str, float]]]]:
    comparisons: list[dict[str, float | int]] = []
    curves: dict[int, list[dict[str, float]]] = defaultdict(list)
    for vehicle_id, rows in grouped.items():
        for segment in contiguous_segments(rows):
            if not segment or not finite(segment[0]["speed_mps"]):
                continue
            causal = float(segment[0]["speed_mps"])
            trapezoid = causal
            curves[vehicle_id].append(
                {
                    "time_seconds": float(segment[0]["time_seconds"]),
                    "stored_speed_mps": causal,
                    "causal_reconstruction_mps": causal,
                    "trapezoid_reconstruction_mps": trapezoid,
                }
            )
            for index in range(1, len(segment)):
                previous = segment[index - 1]
                current = segment[index]
                if not finite(current["speed_mps"]):
                    continue
                dt = float(current["time_seconds"]) - float(previous["time_seconds"])
                if dt <= 0 or not current["acceleration_valid"] or not finite(
                    current["longitudinal_acceleration_mps2"]
                ):
                    causal = float(current["speed_mps"])
                    trapezoid = causal
                    continue
                acceleration = float(current["longitudinal_acceleration_mps2"])
                causal += acceleration * dt
                if previous["acceleration_valid"] and finite(
                    previous["longitudinal_acceleration_mps2"]
                ):
                    trapezoid += 0.5 * (
                        float(previous["longitudinal_acceleration_mps2"])
                        + acceleration
                    ) * dt
                else:
                    trapezoid = float(current["speed_mps"])
                actual = float(current["speed_mps"])
                comparisons.append(
                    {
                        "vehicle_id": vehicle_id,
                        "frame_number": int(current["frame_number"]),
                        "actual": actual,
                        "causal": causal,
                        "trapezoid": trapezoid,
                    }
                )
                curves[vehicle_id].append(
                    {
                        "time_seconds": float(current["time_seconds"]),
                        "stored_speed_mps": actual,
                        "causal_reconstruction_mps": causal,
                        "trapezoid_reconstruction_mps": trapezoid,
                    }
                )
    return comparisons, curves


def validate(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], dict[int, list[dict[str, float]]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[int(row["vehicle_id"])].append(row)

    comparisons: list[dict[str, Any]] = []
    for vehicle_id, track in grouped.items():
        for segment in contiguous_segments(track):
            processed = spatial_derivatives(
                segment, x_field="x_smooth_m", y_field="y_smooth_m"
            )
            source = spatial_derivatives(
                segment, x_field="source_x_m", y_field="source_y_m"
            )
            for index in range(1, len(segment) - 1):
                previous = segment[index - 1]
                current = segment[index]
                following = segment[index + 1]
                values = (
                    previous["speed_mps"],
                    current["speed_mps"],
                    following["speed_mps"],
                    current["longitudinal_acceleration_mps2"],
                )
                if not all(finite(value) for value in values):
                    continue
                before_dt = float(current["time_seconds"]) - float(previous["time_seconds"])
                after_dt = float(following["time_seconds"]) - float(current["time_seconds"])
                total_dt = before_dt + after_dt
                if before_dt <= 0 or after_dt <= 0 or total_dt <= 0:
                    continue
                current_acceleration = float(current["longitudinal_acceleration_mps2"])
                central = (
                    float(following["speed_mps"])
                    - float(previous["speed_mps"])
                ) / total_dt
                backward = (
                    float(current["speed_mps"])
                    - float(previous["speed_mps"])
                ) / before_dt
                aligned = math.nan
                if following["acceleration_valid"] and finite(
                    following["longitudinal_acceleration_mps2"]
                ):
                    aligned = (
                        current_acceleration * before_dt
                        + float(following["longitudinal_acceleration_mps2"])
                        * after_dt
                    ) / total_dt
                frame = int(current["frame_number"])
                processed_values = processed.get(frame, {})
                source_values = source.get(frame, {})
                comparisons.append(
                    {
                        "vehicle_id": vehicle_id,
                        "frame_number": frame,
                        "time_seconds": float(current["time_seconds"]),
                        "source_kind": str(current["source_kind"]),
                        "previous_lane_id": str(previous["lane_id"] or ""),
                        "lane_id": str(current["lane_id"] or ""),
                        "following_lane_id": str(following["lane_id"] or ""),
                        "speed_mps": float(current["speed_mps"]),
                        "current_acceleration_mps2": current_acceleration,
                        "central_speed_derivative_mps2": central,
                        "backward_speed_derivative_mps2": backward,
                        "time_aligned_current_mps2": aligned,
                        "processed_spatial_longitudinal_mps2": processed_values.get(
                            "longitudinal_mps2", math.nan
                        ),
                        "processed_spatial_vector_speed_mps": processed_values.get(
                            "vector_speed_mps", math.nan
                        ),
                        "processed_spatial_speed_derivative_mps2": processed_values.get(
                            "speed_derivative_mps2", math.nan
                        ),
                        "processed_spatial_lateral_mps2": processed_values.get(
                            "lateral_mps2", math.nan
                        ),
                        "processed_spatial_total_magnitude_mps2": processed_values.get(
                            "total_magnitude_mps2", math.nan
                        ),
                        "source_spatial_longitudinal_mps2": source_values.get(
                            "longitudinal_mps2", math.nan
                        ),
                        "source_spatial_speed_derivative_mps2": source_values.get(
                            "speed_derivative_mps2", math.nan
                        ),
                    }
                )

    def pairs(field_estimate: str, field_reference: str, predicate=lambda row: True):
        selected = [
            row
            for row in comparisons
            if predicate(row)
            and finite(row[field_estimate])
            and finite(row[field_reference])
        ]
        return comparison(
            (row[field_estimate] for row in selected),
            (row[field_reference] for row in selected),
        )

    layer1 = {
        "current_vs_central_speed_derivative": pairs(
            "current_acceleration_mps2", "central_speed_derivative_mps2"
        ),
        "current_vs_backward_speed_derivative": pairs(
            "current_acceleration_mps2", "backward_speed_derivative_mps2"
        ),
        "on_network_current_vs_backward_speed_derivative": pairs(
            "current_acceleration_mps2",
            "backward_speed_derivative_mps2",
            lambda row: bool(row["previous_lane_id"] and row["lane_id"]),
        ),
        "time_aligned_current_vs_central_speed_derivative": pairs(
            "time_aligned_current_mps2", "central_speed_derivative_mps2"
        ),
        "moving_speed_ge_0_5": pairs(
            "time_aligned_current_mps2",
            "central_speed_derivative_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
        "on_network_time_aligned_vs_central": pairs(
            "time_aligned_current_mps2",
            "central_speed_derivative_mps2",
            lambda row: bool(
                row["previous_lane_id"]
                and row["lane_id"]
                and row["following_lane_id"]
            ),
        ),
        "by_source_kind": {},
    }
    for source_kind in sorted({str(row["source_kind"]) for row in comparisons}):
        layer1["by_source_kind"][source_kind] = pairs(
            "time_aligned_current_mps2",
            "central_speed_derivative_mps2",
            lambda row, kind=source_kind: row["source_kind"] == kind,
        )

    reconstruction, curves = reconstruct_speed(grouped)
    on_network_grouped = {
        vehicle_id: [row for row in track if row["lane_id"]]
        for vehicle_id, track in grouped.items()
    }
    on_network_reconstruction, _ = reconstruct_speed(on_network_grouped)
    layer2 = {
        "causal_interval_integration": comparison(
            (row["causal"] for row in reconstruction),
            (row["actual"] for row in reconstruction),
        ),
        "trapezoidal_point_integration": comparison(
            (row["trapezoid"] for row in reconstruction),
            (row["actual"] for row in reconstruction),
        ),
        "on_network_causal_interval_integration": comparison(
            (row["causal"] for row in on_network_reconstruction),
            (row["actual"] for row in on_network_reconstruction),
        ),
    }

    layer3 = {
        "processed_xy_identity_along_speed_ge_0_5": pairs(
            "processed_spatial_longitudinal_mps2",
            "processed_spatial_speed_derivative_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
        "processed_xy_identity_on_network_vector_speed_ge_0_5": pairs(
            "processed_spatial_longitudinal_mps2",
            "processed_spatial_speed_derivative_mps2",
            lambda row: bool(row["lane_id"])
            and finite(row["processed_spatial_vector_speed_mps"])
            and row["processed_spatial_vector_speed_mps"] >= 0.5,
        ),
        "processed_xy_identity_on_network_vector_speed_ge_2": pairs(
            "processed_spatial_longitudinal_mps2",
            "processed_spatial_speed_derivative_mps2",
            lambda row: bool(row["lane_id"])
            and finite(row["processed_spatial_vector_speed_mps"])
            and row["processed_spatial_vector_speed_mps"] >= 2.0,
        ),
        "time_aligned_current_vs_processed_xy_longitudinal_speed_ge_0_5": pairs(
            "time_aligned_current_mps2",
            "processed_spatial_longitudinal_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
        "time_aligned_current_vs_processed_xy_on_network_vector_speed_ge_2": pairs(
            "time_aligned_current_mps2",
            "processed_spatial_longitudinal_mps2",
            lambda row: bool(
                row["previous_lane_id"]
                and row["lane_id"]
                and row["following_lane_id"]
            )
            and finite(row["processed_spatial_vector_speed_mps"])
            and row["processed_spatial_vector_speed_mps"] >= 2.0,
        ),
        "current_vs_processed_xy_longitudinal_speed_ge_0_5": pairs(
            "current_acceleration_mps2",
            "processed_spatial_longitudinal_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
        "source_xy_identity_along_speed_ge_0_5": pairs(
            "source_spatial_longitudinal_mps2",
            "source_spatial_speed_derivative_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
        "time_aligned_current_vs_unsmoothed_source_xy_speed_ge_0_5": pairs(
            "time_aligned_current_mps2",
            "source_spatial_longitudinal_mps2",
            lambda row: row["speed_mps"] >= 0.5,
        ),
    }

    eligible = [
        row
        for row in comparisons
        if finite(row["time_aligned_current_mps2"])
        and finite(row["central_speed_derivative_mps2"])
    ]
    current_hard = [row for row in eligible if abs(row["current_acceleration_mps2"]) >= 3.0]
    aligned_hard = [row for row in eligible if abs(row["time_aligned_current_mps2"]) >= 3.0]

    def hard_agreement(selected: Sequence[dict[str, Any]], field: str) -> dict[str, int | float]:
        same_sign = sum(
            math.copysign(1.0, row[field])
            == math.copysign(1.0, row["central_speed_derivative_mps2"])
            for row in selected
            if row[field] != 0 and row["central_speed_derivative_mps2"] != 0
        )
        also_hard = sum(abs(row["central_speed_derivative_mps2"]) >= 3.0 for row in selected)
        count = len(selected)
        return {
            "samples": count,
            "same_sign": same_sign,
            "same_sign_ratio": same_sign / count if count else 0.0,
            "central_also_exceeds_threshold": also_hard,
            "central_also_exceeds_threshold_ratio": also_hard / count if count else 0.0,
        }


    def event_pair(
        event_rows: Sequence[dict[str, Any]],
        *,
        value_field: str,
        valid=lambda row: True,
    ) -> dict[str, int]:
        return {
            "hard_braking": threshold_event_count(
                event_rows,
                value_field=value_field,
                threshold=-3.0,
                braking=True,
                valid=valid,
            ),
            "hard_acceleration": threshold_event_count(
                event_rows,
                value_field=value_field,
                threshold=3.0,
                braking=False,
                valid=valid,
            ),
        }

    current_events = event_pair(
        rows,
        value_field="longitudinal_acceleration_mps2",
        valid=lambda row: bool(row["acceleration_valid"]),
    )
    current_events_without_known_cement_truck = event_pair(
        [row for row in rows if int(row["vehicle_id"]) not in KNOWN_CEMENT_TRUCK_IDS],
        value_field="longitudinal_acceleration_mps2",
        valid=lambda row: bool(row["acceleration_valid"]),
    )
    clean_lane_triplet = lambda row: bool(
        row["previous_lane_id"] and row["lane_id"] and row["following_lane_id"]
    )
    clean_lane_pair = lambda row: bool(row["previous_lane_id"] and row["lane_id"])
    event_counts = {
        "current_frontend_definition": current_events,
        "current_without_known_cement_truck_identity_chain": (
            current_events_without_known_cement_truck
        ),
        "clean_backward_speed_derivative": event_pair(
            comparisons,
            value_field="backward_speed_derivative_mps2",
            valid=clean_lane_pair,
        ),
        "clean_backward_without_known_cement_truck_identity_chain": event_pair(
            [
                row
                for row in comparisons
                if int(row["vehicle_id"]) not in KNOWN_CEMENT_TRUCK_IDS
            ],
            value_field="backward_speed_derivative_mps2",
            valid=clean_lane_pair,
        ),
        "clean_time_aligned_current": event_pair(
            comparisons,
            value_field="time_aligned_current_mps2",
            valid=clean_lane_triplet,
        ),
        "clean_central_speed_derivative": event_pair(
            comparisons,
            value_field="central_speed_derivative_mps2",
            valid=clean_lane_triplet,
        ),
        "clean_central_without_known_cement_truck_identity_chain": event_pair(
            [
                row
                for row in comparisons
                if int(row["vehicle_id"]) not in KNOWN_CEMENT_TRUCK_IDS
            ],
            value_field="central_speed_derivative_mps2",
            valid=clean_lane_triplet,
        ),
    }
    vehicle_20_comparisons = [
        row for row in comparisons if int(row["vehicle_id"]) == 20
    ]
    vehicle_20_reconstruction = [
        row for row in reconstruction if int(row["vehicle_id"]) == 20
    ]
    vehicle_20 = {
        "samples": sum(int(row["vehicle_id"]) == 20 for row in rows),
        "current_vs_backward_speed_derivative": comparison(
            (
                row["current_acceleration_mps2"]
                for row in vehicle_20_comparisons
                if clean_lane_pair(row)
            ),
            (
                row["backward_speed_derivative_mps2"]
                for row in vehicle_20_comparisons
                if clean_lane_pair(row)
            ),
        ),
        "time_aligned_current_vs_central_speed_derivative": comparison(
            (
                row["time_aligned_current_mps2"]
                for row in vehicle_20_comparisons
                if clean_lane_triplet(row)
            ),
            (
                row["central_speed_derivative_mps2"]
                for row in vehicle_20_comparisons
                if clean_lane_triplet(row)
            ),
        ),
        "reverse_integration": comparison(
            (row["causal"] for row in vehicle_20_reconstruction),
            (row["actual"] for row in vehicle_20_reconstruction),
        ),
        "hard_events_current_definition": event_pair(
            [row for row in rows if int(row["vehicle_id"]) == 20],
            value_field="longitudinal_acceleration_mps2",
            valid=lambda row: bool(row["acceleration_valid"]),
        ),
        "hard_events_clean_central_derivative": event_pair(
            vehicle_20_comparisons,
            value_field="central_speed_derivative_mps2",
            valid=clean_lane_triplet,
        ),
    }

    summary = {
        "rows": len(rows),
        "vehicles": len(grouped),
        "comparison_rows": len(comparisons),
        "off_network_samples": sum(not row["lane_id"] for row in rows),
        "zero_acceleration_with_nonzero_backward_derivative": sum(
            abs(row["current_acceleration_mps2"]) < 1e-12
            and abs(row["backward_speed_derivative_mps2"]) >= 0.1
            for row in comparisons
        ),
        "layer1_speed_derivative": layer1,
        "layer2_reverse_integration": layer2,
        "layer3_spatial_derivative": layer3,
        "hard_threshold_sample_agreement": {
            "current_samples_abs_ge_3": hard_agreement(
                current_hard, "current_acceleration_mps2"
            ),
            "time_aligned_samples_abs_ge_3": hard_agreement(
                aligned_hard, "time_aligned_current_mps2"
            ),
        },
        "hard_event_sensitivity": {
            "threshold_mps2": 3.0,
            "maximum_gap_seconds": 0.75,
            "minimum_duration_seconds": 0.5,
            **event_counts,
        },
        "vehicle_20": vehicle_20,
    }
    return summary, comparisons, curves


def save_plots(
    output_directory: Path,
    comparisons: list[dict[str, Any]],
    curves: dict[int, list[dict[str, float]]],
) -> list[Path]:
    plots: list[Path] = []
    sample = comparisons[:: max(1, len(comparisons) // 7000)]
    figure, axes = plt.subplots(2, 2, figsize=(13, 10), constrained_layout=True)
    panels = (
        (
            axes[0, 0],
            "central_speed_derivative_mps2",
            "current_acceleration_mps2",
            "Current value vs central d|v|/dt",
        ),
        (
            axes[0, 1],
            "backward_speed_derivative_mps2",
            "current_acceleration_mps2",
            "Current value vs backward d|v|/dt",
        ),
        (
            axes[1, 0],
            "central_speed_derivative_mps2",
            "time_aligned_current_mps2",
            "Time-aligned current value vs central d|v|/dt",
        ),
        (
            axes[1, 1],
            "processed_spatial_speed_derivative_mps2",
            "processed_spatial_longitudinal_mps2",
            "Spatial identity: projected a vs d|v|/dt",
        ),
    )
    for axis, x_field, y_field, title in panels:
        x = np.asarray([row[x_field] for row in sample if finite(row[x_field]) and finite(row[y_field])])
        y = np.asarray([row[y_field] for row in sample if finite(row[x_field]) and finite(row[y_field])])
        axis.scatter(x, y, s=7, alpha=0.25)
        if len(x):
            low = float(min(np.percentile(x, 1), np.percentile(y, 1)))
            high = float(max(np.percentile(x, 99), np.percentile(y, 99)))
            axis.plot((low, high), (low, high), color="black", linewidth=1)
            axis.set_xlim(low, high)
            axis.set_ylim(low, high)
        axis.set_title(title)
        axis.set_xlabel("Reference (m/s²)")
        axis.set_ylabel("Estimate (m/s²)")
        axis.grid(True, alpha=0.2)
    path = output_directory / "acceleration_three_layer_scatter.png"
    figure.savefig(path, dpi=170)
    plt.close(figure)
    plots.append(path)

    if 20 in curves and curves[20]:
        rows = curves[20]
        time_values = np.asarray([row["time_seconds"] for row in rows])
        time_values -= time_values[0]
        figure, axis = plt.subplots(figsize=(13, 5.5), constrained_layout=True)
        axis.plot(time_values, [row["stored_speed_mps"] for row in rows], label="stored speed", linewidth=2)
        axis.plot(time_values, [row["causal_reconstruction_mps"] for row in rows], label="integrated acceleration", linewidth=1.3)
        axis.plot(time_values, [row["trapezoid_reconstruction_mps"] for row in rows], label="trapezoidal interpretation", linewidth=1.0, alpha=0.75)
        axis.set_title("Vehicle 20: reverse integration validation")
        axis.set_xlabel("Seconds since first appearance")
        axis.set_ylabel("Speed (m/s)")
        axis.grid(True, alpha=0.25)
        axis.legend()
        path = output_directory / "vehicle_20_reverse_integration.png"
        figure.savefig(path, dpi=170)
        plt.close(figure)
        plots.append(path)
    return plots


def write_outputs(
    output_directory: Path,
    run: dict[str, Any],
    summary: dict[str, Any],
    comparisons: list[dict[str, Any]],
    curves: dict[int, list[dict[str, float]]],
) -> dict[str, Any]:
    output_directory.mkdir(parents=True, exist_ok=True)
    summary_path = output_directory / "summary.json"
    payload = {"kinematics_run": run, **summary}
    summary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    csv_path = output_directory / "sample_comparisons.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(comparisons[0]))
        writer.writeheader()
        writer.writerows(comparisons)
    plots = save_plots(output_directory, comparisons, curves)
    return {
        "summary": str(summary_path),
        "samples": str(csv_path),
        "plots": [str(path) for path in plots],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--postgres-dsn",
        default="dbname=ssas user=postgres host=127.0.0.1",
    )
    parser.add_argument("--postgres-password")
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID)
    parser.add_argument("--output-directory", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    run, rows = load_samples(
        arguments.postgres_dsn,
        arguments.postgres_password,
        arguments.run_id,
    )
    summary, comparisons, curves = validate(rows)
    outputs = write_outputs(
        arguments.output_directory,
        run,
        summary,
        comparisons,
        curves,
    )
    print(json.dumps({**summary, "outputs": outputs}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
