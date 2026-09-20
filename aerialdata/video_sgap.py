#!/usr/bin/env python3
"""Calculate synchronized video-OBB boundary-clearance SGAP."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Sequence

from fhwa_drac import event_key
from fhwa_ttc import Pose, VehicleTrack, obb_corners, obb_overlap, read_normalized_csv
from metric_descriptions import sgap_description
from safety_lineage import require_matching_physical_lineage


METHOD = "physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5"
METRIC_VERSION = METHOD
BODY_MODEL = "stable-vehicle-pose-oriented-bounding-rectangle-v2"
FORMULA = (
    "for a geometrically established same-direction follower-leader pair, SGAP "
    "is leader rear minus follower front along their common travel axis; observed "
    "OBB overlap or ambiguous longitudinal order is non-applicable rather than "
    "reported as zero; event SGAP is the minimum positive applicable sample, with "
    "sub-pixel distances interval-censored to the calibrated metres-per-pixel resolution"
)


@dataclass(frozen=True)
class SGAPSample:
    event_key: str
    frame_number: int
    time_seconds: float
    vehicle_1_id: int
    vehicle_2_id: int
    sgap_m: float | None
    raw_sgap_m: float | None
    sgap_resolution_m: float
    sgap_interval_censored: bool
    vehicle_1_center_x_m: float
    vehicle_1_center_y_m: float
    vehicle_1_heading_rad: float
    vehicle_2_center_x_m: float
    vehicle_2_center_y_m: float
    vehicle_2_heading_rad: float
    follower_vehicle_id: int | None
    leader_vehicle_id: int | None
    common_heading_rad: float | None
    heading_difference_degrees: float
    lateral_projection_overlap_m: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class SGAPResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    minimum_sgap_m: float | None
    raw_minimum_sgap_m: float | None
    sgap_resolution_m: float
    sgap_interval_censored: bool
    minimum_time_seconds: float | None
    sample_count: int
    zero_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def _closest_point_on_segment(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, float]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared <= 1e-18:
        return start
    fraction = (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length_squared
    fraction = min(1.0, max(0.0, fraction))
    return start[0] + fraction * dx, start[1] + fraction * dy


def obb_boundary_clearance(
    first_pose: Pose,
    first_dimensions,
    second_pose: Pose,
    second_dimensions,
) -> tuple[float, tuple[float, float], tuple[float, float]]:
    """Return shortest Euclidean OBB boundary distance and closest points."""
    first = obb_corners(first_pose, first_dimensions)
    second = obb_corners(second_pose, second_dimensions)
    if obb_overlap(first_pose, first_dimensions, second_pose, second_dimensions):
        midpoint = (
            (first_pose.x_m + second_pose.x_m) / 2.0,
            (first_pose.y_m + second_pose.y_m) / 2.0,
        )
        return 0.0, midpoint, midpoint

    best: tuple[float, tuple[float, float], tuple[float, float]] | None = None
    for point in first:
        for start, end in zip(second, (*second[1:], second[0])):
            closest = _closest_point_on_segment(point, start, end)
            candidate = (math.dist(point, closest), point, closest)
            if best is None or candidate[0] < best[0]:
                best = candidate
    for point in second:
        for start, end in zip(first, (*first[1:], first[0])):
            closest = _closest_point_on_segment(point, start, end)
            candidate = (math.dist(point, closest), closest, point)
            if best is None or candidate[0] < best[0]:
                best = candidate
    if best is None:
        raise RuntimeError("OBB clearance search produced no candidate")
    return best


def longitudinal_bumper_gap(
    first_pose: Pose,
    first_dimensions,
    second_pose: Pose,
    second_dimensions,
    *,
    maximum_heading_difference_degrees: float = 30.0,
) -> tuple[float | None, int | None, float | None, float, str]:
    """Return same-direction longitudinal gap and follower index (1 or 2)."""
    first_direction = (
        math.cos(first_pose.heading_rad), math.sin(first_pose.heading_rad)
    )
    second_direction = (
        math.cos(second_pose.heading_rad), math.sin(second_pose.heading_rad)
    )
    cosine = min(1.0, max(-1.0, first_direction[0] * second_direction[0] + first_direction[1] * second_direction[1]))
    heading_difference = math.degrees(math.acos(cosine))
    if heading_difference > maximum_heading_difference_degrees:
        return None, None, None, heading_difference, "not_same_direction"

    summed = (
        first_direction[0] + second_direction[0],
        first_direction[1] + second_direction[1],
    )
    magnitude = math.hypot(*summed)
    if magnitude <= 1e-12:
        return None, None, None, heading_difference, "not_same_direction"
    forward = (summed[0] / magnitude, summed[1] / magnitude)
    lateral = (-forward[1], forward[0])
    first_corners = obb_corners(first_pose, first_dimensions)
    second_corners = obb_corners(second_pose, second_dimensions)

    def interval(corners, axis):
        values = [point[0] * axis[0] + point[1] * axis[1] for point in corners]
        return min(values), max(values)

    first_lateral = interval(first_corners, lateral)
    second_lateral = interval(second_corners, lateral)
    lateral_overlap = min(first_lateral[1], second_lateral[1]) - max(
        first_lateral[0], second_lateral[0]
    )
    if lateral_overlap < -1e-9:
        return None, None, lateral_overlap, heading_difference, "no_shared_longitudinal_corridor"

    first_longitudinal = interval(first_corners, forward)
    second_longitudinal = interval(second_corners, forward)
    first_center = first_pose.x_m * forward[0] + first_pose.y_m * forward[1]
    second_center = second_pose.x_m * forward[0] + second_pose.y_m * forward[1]
    if first_center <= second_center:
        follower_index = 1
        gap = second_longitudinal[0] - first_longitudinal[1]
    else:
        follower_index = 2
        gap = first_longitudinal[0] - second_longitudinal[1]
    if gap <= 0:
        applicability = (
            "observed_obb_overlap"
            if obb_overlap(
                first_pose,
                first_dimensions,
                second_pose,
                second_dimensions,
            )
            else "ambiguous_longitudinal_order"
        )
        return None, None, lateral_overlap, heading_difference, applicability
    return gap, follower_index, lateral_overlap, heading_difference, "computed"


def interval_censor_sgap(
    raw_gap_m: float | None,
    spatial_resolution_m: float,
) -> tuple[float | None, bool]:
    if spatial_resolution_m <= 0:
        raise ValueError("SGAP spatial resolution must be positive")
    if raw_gap_m is None:
        return None, False
    if raw_gap_m <= 0:
        raise ValueError("applicable raw SGAP must be positive")
    if raw_gap_m < spatial_resolution_m:
        return spatial_resolution_m, True
    return raw_gap_m, False


def calculate_event(
    event: dict,
    tracks: dict[int, VehicleTrack],
    frame_indices: dict[int, dict[int, int]],
    *,
    near_zero_gap_m: float = 0.5,
    spatial_resolution_m: float = 0.01,
) -> tuple[SGAPResult, list[SGAPSample]]:
    first_id = int(event["vehicle_1_id"])
    second_id = int(event["vehicle_2_id"])
    first_track = tracks[first_id]
    second_track = tracks[second_id]
    frames = sorted(
        set(frame_indices[first_id]) & set(frame_indices[second_id])
        & set(range(int(event["begin_frame"]), int(event["end_frame"]) + 1))
    )
    samples: list[SGAPSample] = []
    key = event_key(event)
    for frame in frames:
        first_index = frame_indices[first_id][frame]
        second_index = frame_indices[second_id][frame]
        first_point = first_track.points[first_index]
        second_point = second_track.points[second_index]
        first_pose = Pose(
            first_point.x_m, first_point.y_m, first_track.heading_rad[first_index]
        )
        second_pose = Pose(
            second_point.x_m, second_point.y_m, second_track.heading_rad[second_index]
        )
        if event["encounter_type"] != "following_or_lane_change":
            difference = abs(first_pose.heading_rad - second_pose.heading_rad) % (2.0 * math.pi)
            heading_difference = math.degrees(min(difference, 2.0 * math.pi - difference))
            gap, follower_index, lateral_overlap = None, None, None
            applicability = "not_applicable_encounter_type"
        else:
            raw_gap, follower_index, lateral_overlap, heading_difference, applicability = longitudinal_bumper_gap(
                first_pose,
                first_track.dimensions,
                second_pose,
                second_track.dimensions,
            )
            gap, interval_censored = interval_censor_sgap(
                raw_gap,
                spatial_resolution_m,
            )
        if event["encounter_type"] != "following_or_lane_change":
            raw_gap = None
            interval_censored = False
        flags = set()
        if raw_gap is not None and raw_gap < near_zero_gap_m:
            flags.add("near_zero_space_gap")
        if interval_censored:
            flags.add("sgap_below_spatial_resolution")
        if gap is None:
            flags.add(applicability)
        follower_id = (
            first_id if follower_index == 1 else second_id if follower_index == 2 else None
        )
        leader_id = (
            second_id if follower_index == 1 else first_id if follower_index == 2 else None
        )
        samples.append(
            SGAPSample(
                event_key=key,
                frame_number=frame,
                time_seconds=first_point.time_seconds,
                vehicle_1_id=first_id,
                vehicle_2_id=second_id,
                sgap_m=gap,
                raw_sgap_m=raw_gap,
                sgap_resolution_m=spatial_resolution_m,
                sgap_interval_censored=interval_censored,
                vehicle_1_center_x_m=first_pose.x_m,
                vehicle_1_center_y_m=first_pose.y_m,
                vehicle_1_heading_rad=first_pose.heading_rad,
                vehicle_2_center_x_m=second_pose.x_m,
                vehicle_2_center_y_m=second_pose.y_m,
                vehicle_2_heading_rad=second_pose.heading_rad,
                follower_vehicle_id=follower_id,
                leader_vehicle_id=leader_id,
                common_heading_rad=(
                    math.atan2(
                        math.sin(first_pose.heading_rad) + math.sin(second_pose.heading_rad),
                        math.cos(first_pose.heading_rad) + math.cos(second_pose.heading_rad),
                    )
                    if follower_index is not None else None
                ),
                heading_difference_degrees=heading_difference,
                lateral_projection_overlap_m=lateral_overlap,
                applicability=applicability,
                quality_flags=tuple(sorted(flags)),
            )
        )

    observed_overlap = any(
        row.applicability == "observed_obb_overlap" for row in samples
    )
    if observed_overlap:
        samples = [
            replace(
                row,
                sgap_m=None,
                sgap_interval_censored=False,
                applicability=(
                    "event_invalid_observed_obb_overlap"
                    if row.sgap_m is not None
                    else row.applicability
                ),
                quality_flags=tuple(
                    sorted(set(row.quality_flags) | {"event_contains_observed_obb_overlap"})
                ),
            )
            for row in samples
        ]

    computed_samples = [row for row in samples if row.sgap_m is not None]
    if computed_samples:
        selected = min(
            computed_samples,
            key=lambda row: (row.raw_sgap_m, row.time_seconds),
        )
        result_values = {
            "minimum_sgap_m": selected.sgap_m,
            "raw_minimum_sgap_m": selected.raw_sgap_m,
            "sgap_resolution_m": selected.sgap_resolution_m,
            "sgap_interval_censored": selected.sgap_interval_censored,
            "minimum_time_seconds": selected.time_seconds,
            "sample_count": len(samples),
            "zero_sample_count": sum(row.sgap_m == 0 for row in computed_samples),
            "applicability": "computed",
            "quality_flags": selected.quality_flags,
            "calculation_inputs": {
                "method": METHOD,
                "body_model": BODY_MODEL,
                "selected_sample": asdict(selected),
                "vehicle_1": {
                    "vehicle_id": first_id,
                    "class_id": first_track.class_id,
                    "length_m": first_track.dimensions.length_m,
                    "width_m": first_track.dimensions.width_m,
                },
                "vehicle_2": {
                    "vehicle_id": second_id,
                    "class_id": second_track.class_id,
                    "length_m": second_track.dimensions.length_m,
                    "width_m": second_track.dimensions.width_m,
                },
            },
        }
    else:
        event_applicability = (
            "not_applicable_observed_obb_overlap"
            if observed_overlap
            else "not_applicable_no_follower_leader_relation"
        )
        event_flags = (
            ("event_contains_observed_obb_overlap", "no_computable_sgap_sample")
            if observed_overlap
            else (
                "no_computable_sgap_sample",
                "not_applicable_no_follower_leader_relation",
            )
        )
        result_values = {
            "minimum_sgap_m": None,
            "raw_minimum_sgap_m": None,
            "sgap_resolution_m": spatial_resolution_m,
            "sgap_interval_censored": False,
            "minimum_time_seconds": None,
            "sample_count": 0,
            "zero_sample_count": 0,
            "applicability": event_applicability,
            "quality_flags": event_flags,
            "calculation_inputs": {
                "method": METHOD,
                "body_model": BODY_MODEL,
                "event_begin_frame": event["begin_frame"],
                "event_end_frame": event["end_frame"],
            },
        }
    raw = {
        "event_key": key,
        "vehicle_1_id": first_id,
        "vehicle_2_id": second_id,
        "encounter_type": event["encounter_type"],
        **result_values,
    }
    raw["calculation_description"] = sgap_description(raw)
    return SGAPResult(**raw), samples


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values),
        "min": min(values),
        "median": statistics.median(values),
        "mean": statistics.fmean(values),
        "max": max(values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--source-conflict-version", type=int, required=True)
    parser.add_argument("--near-zero-gap", type=float, default=0.5)
    arguments = parser.parse_args()
    if arguments.near_zero_gap < 0:
        raise ValueError("near-zero gap must be nonnegative")

    track_rows, track_metadata = read_normalized_csv(
        arguments.normalized_csv,
        fps=arguments.fps,
        grid_meters=arguments.grid_meters,
    )
    tracks = {row.vehicle_id: row for row in track_rows}
    frame_indices = {
        row.vehicle_id: {
            point.frame_number: index for index, point in enumerate(row.points)
        }
        for row in track_rows
    }
    ttc_summary = json.loads(
        (arguments.ttc_result_dir / "summary.json").read_text(encoding="utf-8")
    )
    require_matching_physical_lineage(track_metadata, ttc_summary)
    events = json.loads(
        (arguments.ttc_result_dir / "events.json").read_text(encoding="utf-8")
    )
    results: list[SGAPResult] = []
    samples: list[SGAPSample] = []
    for event in events:
        result, event_samples = calculate_event(
            event,
            tracks,
            frame_indices,
            near_zero_gap_m=arguments.near_zero_gap,
            spatial_resolution_m=arguments.grid_meters,
        )
        results.append(result)
        samples.extend(event_samples)

    result_payload = [asdict(row) for row in results]
    sample_payload = [asdict(row) for row in samples]
    values = [
        row.minimum_sgap_m for row in results if row.minimum_sgap_m is not None
    ]
    raw_values = [
        row.raw_minimum_sgap_m
        for row in results
        if row.raw_minimum_sgap_m is not None
    ]
    summary = {
        "status": "computed_not_published",
        "method": METHOD,
        "metric_version": METRIC_VERSION,
        "formula": FORMULA,
        "body_model": BODY_MODEL,
        "source_ttc_method": ttc_summary["method"],
        "source_conflict_version": arguments.source_conflict_version,
        "event_count": len(results),
        "sample_count": len(samples),
        "computed_event_total": len(values),
        "zero_event_total": sum(value == 0 for value in values),
        "zero_sample_total": sum(row.sgap_m == 0 for row in samples if row.sgap_m is not None),
        "interval_censored_event_total": sum(
            row.sgap_interval_censored for row in results
        ),
        "interval_censored_sample_total": sum(
            row.sgap_interval_censored for row in samples
        ),
        "near_zero_event_total": sum(
            "near_zero_space_gap" in row.quality_flags for row in results
        ),
        "near_zero_sample_total": sum(
            "near_zero_space_gap" in row.quality_flags for row in samples
        ),
        "observed_overlap_event_total": sum(
            row.applicability == "not_applicable_observed_obb_overlap"
            for row in results
        ),
        "event_applicability_counts": dict(
            sorted(Counter(row.applicability for row in results).items())
        ),
        "sample_applicability_counts": dict(
            sorted(Counter(row.applicability for row in samples).items())
        ),
        "minimum_event_sgap_m": _describe(values),
        "raw_minimum_event_sgap_m": _describe(raw_values),
        "sample_sgap_m": _describe([row.sgap_m for row in samples if row.sgap_m is not None]),
        "raw_sample_sgap_m": _describe(
            [
                row.raw_sgap_m
                for row in samples
                if row.sgap_m is not None and row.raw_sgap_m is not None
            ]
        ),
        "parameters": {
            "gap_definition": "same-direction leader rear to follower front longitudinal OBB clearance",
            "event_aggregation": "minimum",
            "near_zero_gap_m": arguments.near_zero_gap,
            "sgap_resolution_m": arguments.grid_meters,
            "sub_resolution_policy": "interval_censored_to_calibrated_metres_per_pixel",
            "maximum_heading_difference_degrees": 30.0,
            "requires_lateral_body_projection_overlap": True,
            "nonpositive_gap_policy": "null_observed_overlap_or_ambiguous_order",
            "observed_overlap_event_policy": "entire_event_not_applicable",
            "trajectory_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
            "time_source": "physical_time_seconds",
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "standard_status": "video-derived longitudinal space gap; not an FHWA SSAM-native output",
            "network_fields_used": [],
            "subtract_sumo_min_gap": False,
            "ttc_values_used": False,
            "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(result_payload, sort_keys=True).encode())
    digest.update(json.dumps(sample_payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()

    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (("results.json", result_payload), ("samples.json", sample_payload)):
        (arguments.output_dir / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
