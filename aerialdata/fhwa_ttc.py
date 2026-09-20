#!/usr/bin/env python3
"""FHWA-style trajectory TTC using path-constrained oriented vehicle bodies.

This module deliberately does not use SUMO SSM-device measures, SUMO lanes,
leader/follower ordering, or the legacy TTC candidate events.  At each source
observation it:

* screens simultaneously observed vehicle pairs in calibrated metric space;
* advances each oriented vehicle body along its observed future path using the
  speed at the current observation (offline, retrospective path geometry);
* finds the first future body overlap within ``maximum_ttc_seconds``; and
* groups consecutive collision-course observations for the same vehicle pair.

The FCD reader exists only to run a non-publishing diagnostic when PostgreSQL
is unavailable to the execution sandbox.  The FCD x/y values are treated only
as a rigid metric-coordinate mirror of the verified video trajectories; lane,
edge, route, and SSM-device values are ignored.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Iterable, Iterator, Sequence
import xml.etree.ElementTree as ET

from vehicle_pose import (
    PoseSourcePoint,
    bounded_predicted_heading,
    canonical_vehicle_pose,
)

METHOD = "fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5"
PREDICTION_MODEL = "current-speed-along-path-bounded-yaw-v2"
BODY_MODEL = "oriented-bounding-rectangle-v1"
INTERACTION_MAXIMUM_FRAME_GAP = 3
INTERACTION_MAXIMUM_TIME_GAP_SECONDS = 0.8
INTERACTION_MAXIMUM_COLLISION_POINT_JUMP_M = 5.0
OPERATIONAL_MINIMUM_TTC_SECONDS = 0.3


@dataclass(frozen=True)
class VehicleDimensions:
    length_m: float
    width_m: float


VEHICLE_DIMENSIONS_BY_CLASS: dict[int, VehicleDimensions] = {
    2: VehicleDimensions(4.5, 1.8),
    3: VehicleDimensions(2.1, 0.8),
    5: VehicleDimensions(12.0, 2.5),
    7: VehicleDimensions(8.0, 2.5),
}

VEHICLE_DIMENSIONS_BY_TYPE: dict[str, tuple[int, VehicleDimensions]] = {
    "passenger": (2, VEHICLE_DIMENSIONS_BY_CLASS[2]),
    "motorcycle": (3, VEHICLE_DIMENSIONS_BY_CLASS[3]),
    "bus": (5, VEHICLE_DIMENSIONS_BY_CLASS[5]),
    "truck": (7, VEHICLE_DIMENSIONS_BY_CLASS[7]),
}


@dataclass(frozen=True)
class TrackPoint:
    frame_number: int
    time_seconds: float
    x_m: float
    y_m: float
    speed_mps: float
    heading_rad: float | None = None


@dataclass(frozen=True)
class Pose:
    x_m: float
    y_m: float
    heading_rad: float


@dataclass(frozen=True)
class VehicleTrack:
    vehicle_id: int
    class_id: int
    dimensions: VehicleDimensions
    points: tuple[TrackPoint, ...]
    cumulative_distance_m: tuple[float, ...]
    heading_rad: tuple[float, ...]


@dataclass(frozen=True)
class TTCSample:
    vehicle_1_id: int
    vehicle_2_id: int
    frame_number: int
    observation_time_seconds: float
    ttc_seconds: float
    solver_ttc_seconds: float
    ttc_resolution_seconds: float
    ttc_interval_censored: bool
    predicted_collision_time_seconds: float
    predicted_collision_x_m: float
    predicted_collision_y_m: float
    vehicle_1_observation_x_m: float
    vehicle_1_observation_y_m: float
    vehicle_1_heading_rad: float
    vehicle_1_class_id: int
    vehicle_1_length_m: float
    vehicle_1_width_m: float
    vehicle_2_observation_x_m: float
    vehicle_2_observation_y_m: float
    vehicle_2_heading_rad: float
    vehicle_2_class_id: int
    vehicle_2_length_m: float
    vehicle_2_width_m: float
    vehicle_1_speed_mps: float
    vehicle_2_speed_mps: float
    vehicle_1_collision_x_m: float
    vehicle_1_collision_y_m: float
    vehicle_1_collision_heading_rad: float
    vehicle_2_collision_x_m: float
    vehicle_2_collision_y_m: float
    vehicle_2_collision_heading_rad: float
    encounter_type: str

    @property
    def pair_key(self) -> tuple[int, int]:
        return self.vehicle_1_id, self.vehicle_2_id


@dataclass(frozen=True)
class TTCEvent:
    vehicle_1_id: int
    vehicle_2_id: int
    begin_frame: int
    critical_frame: int
    end_frame: int
    begin_time_seconds: float
    critical_time_seconds: float
    end_time_seconds: float
    minimum_ttc_seconds: float
    solver_minimum_ttc_seconds: float
    ttc_resolution_seconds: float
    ttc_interval_censored: bool
    predicted_collision_x_m: float
    predicted_collision_y_m: float
    encounter_type: str
    sample_count: int
    severity: str


def _distance(first: tuple[float, float], second: tuple[float, float]) -> float:
    return math.hypot(first[0] - second[0], first[1] - second[1])


def _unit(vector: tuple[float, float]) -> tuple[float, float] | None:
    magnitude = math.hypot(vector[0], vector[1])
    if magnitude <= 1e-12:
        return None
    return vector[0] / magnitude, vector[1] / magnitude


def _track_heading(points: Sequence[TrackPoint], index: int) -> float:
    """Estimate body heading without turning stopped-position jitter into rotation.

    The widest chord inside a four-second local window is preferred.  If a
    vehicle is stopped throughout that window, the search expands until it
    finds one metre of observed travel.  Both rules use only video-trajectory
    geometry; no lane or network heading is consulted.
    """
    if len(points) < 2:
        return 0.0
    positive_steps = [
        later.time_seconds - earlier.time_seconds
        for earlier, later in zip(points, points[1:])
        if later.time_seconds > earlier.time_seconds
    ]
    typical_step = statistics.median(positive_steps) if positive_steps else 0.25
    local_radius = max(2, int(math.ceil(2.0 / typical_step)))
    local_radius = min(local_radius, len(points) - 1)

    best: tuple[float, tuple[float, float]] | None = None
    for radius in range(1, local_radius + 1):
        before = max(0, index - radius)
        after = min(len(points) - 1, index + radius)
        vector = (
            points[after].x_m - points[before].x_m,
            points[after].y_m - points[before].y_m,
        )
        displacement = math.hypot(*vector)
        if best is None or displacement > best[0]:
            best = displacement, vector
    if best is not None and best[0] >= 1.0:
        return math.atan2(best[1][1], best[1][0])

    for radius in range(local_radius + 1, len(points)):
        before = max(0, index - radius)
        after = min(len(points) - 1, index + radius)
        vector = (
            points[after].x_m - points[before].x_m,
            points[after].y_m - points[before].y_m,
        )
        if math.hypot(*vector) >= 1.0:
            return math.atan2(vector[1], vector[0])
        if before == 0 and after == len(points) - 1:
            break
    if best is not None and best[0] > 1e-9:
        return math.atan2(best[1][1], best[1][0])
    return 0.0


def _interpolate_heading(first: float, second: float, fraction: float) -> float:
    difference = (second - first + math.pi) % (2.0 * math.pi) - math.pi
    return first + fraction * difference


def _overall_track_heading(points: Sequence[TrackPoint]) -> float:
    """Robust travel direction used only to undo a front-reference artifact."""
    endpoint_count = min(10, max(1, len(points) // 4))
    first_x = statistics.median(point.x_m for point in points[:endpoint_count])
    first_y = statistics.median(point.y_m for point in points[:endpoint_count])
    last_x = statistics.median(point.x_m for point in points[-endpoint_count:])
    last_y = statistics.median(point.y_m for point in points[-endpoint_count:])
    if math.hypot(last_x - first_x, last_y - first_y) >= 1.0:
        return math.atan2(last_y - first_y, last_x - first_x)
    return _track_heading(points, len(points) // 2)


def make_vehicle_track(
    vehicle_id: int,
    class_id: int,
    points: Sequence[TrackPoint],
) -> VehicleTrack:
    dimensions = VEHICLE_DIMENSIONS_BY_CLASS.get(class_id)
    if dimensions is None:
        raise ValueError(f"vehicle {vehicle_id} has unsupported class {class_id}")
    ordered = tuple(sorted(points, key=lambda row: (row.frame_number, row.time_seconds)))
    if len(ordered) < 2:
        raise ValueError(f"vehicle {vehicle_id} requires at least two observations")
    if len({row.frame_number for row in ordered}) != len(ordered):
        raise ValueError(f"vehicle {vehicle_id} has duplicate frames")
    cumulative = [0.0]
    for first, second in zip(ordered, ordered[1:]):
        cumulative.append(
            cumulative[-1]
            + math.hypot(second.x_m - first.x_m, second.y_m - first.y_m)
        )
    explicit_headings = [point.heading_rad for point in ordered]
    if all(heading is not None and math.isfinite(heading) for heading in explicit_headings):
        headings = tuple(float(heading) for heading in explicit_headings if heading is not None)
    elif any(heading is not None for heading in explicit_headings):
        raise ValueError(f"vehicle {vehicle_id} has incomplete explicit headings")
    else:
        headings = tuple(_track_heading(ordered, index) for index in range(len(ordered)))
    return VehicleTrack(
        vehicle_id=vehicle_id,
        class_id=class_id,
        dimensions=dimensions,
        points=ordered,
        cumulative_distance_m=tuple(cumulative),
        heading_rad=headings,
    )


def pose_along_future_path(
    track: VehicleTrack,
    start_index: int,
    distance_ahead_m: float,
) -> Pose | None:
    """Advance from one observation along the realized future path geometry."""
    if start_index < 0 or start_index >= len(track.points):
        raise IndexError(start_index)
    if distance_ahead_m < 0:
        raise ValueError("distance_ahead_m must be nonnegative")
    start_distance = track.cumulative_distance_m[start_index]
    target = start_distance + distance_ahead_m
    if target > track.cumulative_distance_m[-1] + 1e-9:
        return None
    if distance_ahead_m <= 1e-12:
        point = track.points[start_index]
        return Pose(point.x_m, point.y_m, track.heading_rad[start_index])

    for index in range(start_index, len(track.points) - 1):
        low = track.cumulative_distance_m[index]
        high = track.cumulative_distance_m[index + 1]
        if high + 1e-12 < target or high - low <= 1e-12:
            continue
        fraction = min(1.0, max(0.0, (target - low) / (high - low)))
        first, second = track.points[index], track.points[index + 1]
        return Pose(
            x_m=first.x_m + fraction * (second.x_m - first.x_m),
            y_m=first.y_m + fraction * (second.y_m - first.y_m),
            heading_rad=_interpolate_heading(
                track.heading_rad[index],
                track.heading_rad[index + 1],
                fraction,
            ),
        )
    final = track.points[-1]
    return Pose(final.x_m, final.y_m, track.heading_rad[-1])


def obb_corners(pose: Pose, dimensions: VehicleDimensions) -> tuple[tuple[float, float], ...]:
    forward = (math.cos(pose.heading_rad), math.sin(pose.heading_rad))
    left = (-forward[1], forward[0])
    half_length = dimensions.length_m / 2.0
    half_width = dimensions.width_m / 2.0
    return tuple(
        (
            pose.x_m + longitudinal * half_length * forward[0] + lateral * half_width * left[0],
            pose.y_m + longitudinal * half_length * forward[1] + lateral * half_width * left[1],
        )
        for longitudinal, lateral in ((1, 1), (-1, 1), (-1, -1), (1, -1))
    )


def _projection_interval(
    points: Sequence[tuple[float, float]], axis: tuple[float, float]
) -> tuple[float, float]:
    values = [point[0] * axis[0] + point[1] * axis[1] for point in points]
    return min(values), max(values)


def obb_overlap(
    first_pose: Pose,
    first_dimensions: VehicleDimensions,
    second_pose: Pose,
    second_dimensions: VehicleDimensions,
    *,
    tolerance_m: float = 1e-9,
) -> bool:
    """Separating Axis Theorem overlap for two oriented rectangles."""
    first = obb_corners(first_pose, first_dimensions)
    second = obb_corners(second_pose, second_dimensions)
    axes: list[tuple[float, float]] = []
    for corners in (first, second):
        for start, end in ((corners[0], corners[1]), (corners[1], corners[2])):
            edge = (end[0] - start[0], end[1] - start[1])
            axis = _unit((-edge[1], edge[0]))
            if axis is not None:
                axes.append(axis)
    for axis in axes:
        first_min, first_max = _projection_interval(first, axis)
        second_min, second_max = _projection_interval(second, axis)
        if first_max < second_min - tolerance_m or second_max < first_min - tolerance_m:
            return False
    return True


def _polygon_centroid(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    if not points:
        raise ValueError("empty polygon")
    area_twice = 0.0
    cx = 0.0
    cy = 0.0
    for first, second in zip(points, (*points[1:], points[0])):
        cross = first[0] * second[1] - second[0] * first[1]
        area_twice += cross
        cx += (first[0] + second[0]) * cross
        cy += (first[1] + second[1]) * cross
    if abs(area_twice) <= 1e-12:
        return (
            statistics.fmean(point[0] for point in points),
            statistics.fmean(point[1] for point in points),
        )
    return cx / (3.0 * area_twice), cy / (3.0 * area_twice)


def _inside(point: tuple[float, float], edge_start: tuple[float, float], edge_end: tuple[float, float]) -> bool:
    return (
        (edge_end[0] - edge_start[0]) * (point[1] - edge_start[1])
        - (edge_end[1] - edge_start[1]) * (point[0] - edge_start[0])
    ) >= -1e-9


def _line_intersection(
    first: tuple[float, float],
    second: tuple[float, float],
    edge_start: tuple[float, float],
    edge_end: tuple[float, float],
) -> tuple[float, float]:
    segment = (second[0] - first[0], second[1] - first[1])
    edge = (edge_end[0] - edge_start[0], edge_end[1] - edge_start[1])
    denominator = segment[0] * edge[1] - segment[1] * edge[0]
    if abs(denominator) <= 1e-12:
        return second
    offset = (edge_start[0] - first[0], edge_start[1] - first[1])
    fraction = (offset[0] * edge[1] - offset[1] * edge[0]) / denominator
    return first[0] + fraction * segment[0], first[1] + fraction * segment[1]


def convex_intersection(
    subject: Sequence[tuple[float, float]],
    clip: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman intersection for counter-clockwise rectangles."""
    output = list(subject)
    for edge_start, edge_end in zip(clip, (*clip[1:], clip[0])):
        input_points = output
        output = []
        if not input_points:
            break
        prior = input_points[-1]
        for current in input_points:
            current_inside = _inside(current, edge_start, edge_end)
            prior_inside = _inside(prior, edge_start, edge_end)
            if current_inside:
                if not prior_inside:
                    output.append(_line_intersection(prior, current, edge_start, edge_end))
                output.append(current)
            elif prior_inside:
                output.append(_line_intersection(prior, current, edge_start, edge_end))
            prior = current
    return output


def collision_position(
    first_pose: Pose,
    first_dimensions: VehicleDimensions,
    second_pose: Pose,
    second_dimensions: VehicleDimensions,
) -> tuple[float, float]:
    overlap = convex_intersection(
        obb_corners(first_pose, first_dimensions),
        obb_corners(second_pose, second_dimensions),
    )
    if overlap:
        return _polygon_centroid(overlap)
    # A bisection boundary can be a few floating-point ulps before contact.
    return (
        (first_pose.x_m + second_pose.x_m) / 2.0,
        (first_pose.y_m + second_pose.y_m) / 2.0,
    )


def _pose_at_tau(track: VehicleTrack, index: int, speed_mps: float, tau: float) -> Pose | None:
    distance_m = max(0.0, speed_mps) * tau
    path_pose = pose_along_future_path(track, index, distance_m)
    if path_pose is None:
        return None
    return Pose(
        x_m=path_pose.x_m,
        y_m=path_pose.y_m,
        heading_rad=bounded_predicted_heading(
            initial_heading_rad=track.heading_rad[index],
            path_heading_rad=path_pose.heading_rad,
            tau_seconds=tau,
            distance_m=distance_m,
            class_id=track.class_id,
            length_m=track.dimensions.length_m,
        ),
    )


def first_collision_time(
    first_track: VehicleTrack,
    first_index: int,
    second_track: VehicleTrack,
    second_index: int,
    *,
    maximum_ttc_seconds: float = 1.5,
    maximum_coarse_step_seconds: float = 0.02,
    time_tolerance_seconds: float = 0.001,
) -> tuple[float, Pose, Pose, tuple[float, float]] | None:
    """Return earliest OBB overlap under current-speed path-constrained motion."""
    if maximum_ttc_seconds <= 0 or maximum_coarse_step_seconds <= 0:
        raise ValueError("TTC horizon and coarse step must be positive")
    first_speed = max(0.0, first_track.points[first_index].speed_mps)
    second_speed = max(0.0, second_track.points[second_index].speed_mps)
    minimum_width = min(first_track.dimensions.width_m, second_track.dimensions.width_m)
    relative_bound = max(first_speed + second_speed, 0.1)
    step = min(maximum_coarse_step_seconds, minimum_width / (3.0 * relative_bound))
    step = max(0.001, step)

    def poses(tau: float) -> tuple[Pose, Pose] | None:
        first = _pose_at_tau(first_track, first_index, first_speed, tau)
        second = _pose_at_tau(second_track, second_index, second_speed, tau)
        return (first, second) if first is not None and second is not None else None

    initial = poses(0.0)
    if initial is None:
        return None
    # TTC is time from a currently non-colliding state to the first predicted
    # collision.  An observed body overlap at tau=0 is a geometry/tracking QA
    # condition, not a forecast TTC of zero.
    if obb_overlap(initial[0], first_track.dimensions, initial[1], second_track.dimensions):
        return None

    prior_tau = 0.0
    tau = step
    while tau <= maximum_ttc_seconds + 1e-12:
        current_tau = min(tau, maximum_ttc_seconds)
        current = poses(current_tau)
        if current is None:
            return None
        if obb_overlap(current[0], first_track.dimensions, current[1], second_track.dimensions):
            low, high = prior_tau, current_tau
            high_poses = current
            while high - low > time_tolerance_seconds:
                middle = (low + high) / 2.0
                middle_poses = poses(middle)
                if middle_poses is None:
                    return None
                if obb_overlap(
                    middle_poses[0], first_track.dimensions,
                    middle_poses[1], second_track.dimensions,
                ):
                    high = middle
                    high_poses = middle_poses
                else:
                    low = middle
            point = collision_position(
                high_poses[0], first_track.dimensions,
                high_poses[1], second_track.dimensions,
            )
            return high, high_poses[0], high_poses[1], point
        prior_tau = current_tau
        if current_tau >= maximum_ttc_seconds:
            break
        tau += step
    return None


def encounter_type(first_pose: Pose, second_pose: Pose) -> str:
    difference = abs(math.degrees(first_pose.heading_rad - second_pose.heading_rad)) % 360.0
    difference = min(difference, 360.0 - difference)
    if difference <= 30.0:
        return "following_or_lane_change"
    if difference >= 150.0:
        return "oncoming"
    return "crossing_or_merging"


def severity(ttc_seconds: float) -> str:
    if ttc_seconds <= 0.5:
        return "critical"
    if ttc_seconds <= 1.0:
        return "high"
    return "moderate"


def compute_ttc_samples(
    tracks: Sequence[VehicleTrack],
    *,
    allowed_pairs: set[tuple[int, int]] | None = None,
    maximum_ttc_seconds: float = 1.5,
    maximum_coarse_step_seconds: float = 0.02,
    time_tolerance_seconds: float = 0.001,
    reporting_resolution_seconds: float | None = None,
) -> tuple[list[TTCSample], dict[str, int]]:
    if reporting_resolution_seconds is None:
        reporting_resolution_seconds = time_tolerance_seconds
    if reporting_resolution_seconds <= 0:
        raise ValueError("TTC reporting resolution must be positive")
    by_frame: dict[int, list[tuple[VehicleTrack, int]]] = defaultdict(list)
    for track in tracks:
        for index, point in enumerate(track.points):
            by_frame[point.frame_number].append((track, index))

    samples: list[TTCSample] = []
    counters: Counter[str] = Counter()
    overlap_pairs: set[tuple[int, int]] = set()
    for frame_number in sorted(by_frame):
        states = by_frame[frame_number]
        counters["frames"] += 1
        for first_offset in range(len(states)):
            first_track, first_index = states[first_offset]
            first_point = first_track.points[first_index]
            for second_offset in range(first_offset + 1, len(states)):
                second_track, second_index = states[second_offset]
                second_point = second_track.points[second_index]
                counters["simultaneous_pairs"] += 1
                pair_key = tuple(
                    sorted((first_track.vehicle_id, second_track.vehicle_id))
                )
                if allowed_pairs is not None and pair_key not in allowed_pairs:
                    counters["pairs_without_prior_conflict_geometry"] += 1
                    continue
                if allowed_pairs is not None:
                    counters["prior_geometry_qualified_pairs"] += 1
                half_diagonal_sum = (
                    math.hypot(first_track.dimensions.length_m, first_track.dimensions.width_m)
                    + math.hypot(second_track.dimensions.length_m, second_track.dimensions.width_m)
                ) / 2.0
                reachable_distance = (
                    (first_point.speed_mps + second_point.speed_mps) * maximum_ttc_seconds
                    + half_diagonal_sum
                    + 0.5
                )
                if _distance(
                    (first_point.x_m, first_point.y_m),
                    (second_point.x_m, second_point.y_m),
                ) > reachable_distance:
                    continue
                counters["broad_phase_pairs"] += 1
                first_observed_pose = pose_along_future_path(first_track, first_index, 0.0)
                second_observed_pose = pose_along_future_path(second_track, second_index, 0.0)
                if (
                    first_observed_pose is not None
                    and second_observed_pose is not None
                    and obb_overlap(
                        first_observed_pose,
                        first_track.dimensions,
                        second_observed_pose,
                        second_track.dimensions,
                    )
                ):
                    counters["initial_body_overlap_qa_samples"] += 1
                    overlap_pairs.add(
                        tuple(sorted((first_track.vehicle_id, second_track.vehicle_id)))
                    )
                    continue
                collision = first_collision_time(
                    first_track,
                    first_index,
                    second_track,
                    second_index,
                    maximum_ttc_seconds=maximum_ttc_seconds,
                    maximum_coarse_step_seconds=maximum_coarse_step_seconds,
                    time_tolerance_seconds=time_tolerance_seconds,
                )
                if collision is None:
                    continue
                solver_ttc, first_collision_pose, second_collision_pose, point = collision
                interval_censored = solver_ttc < reporting_resolution_seconds
                reported_ttc = (
                    reporting_resolution_seconds if interval_censored else solver_ttc
                )
                if interval_censored:
                    counters["ttc_interval_censored_samples"] += 1
                first_id, second_id = sorted((first_track.vehicle_id, second_track.vehicle_id))
                samples.append(
                    TTCSample(
                        vehicle_1_id=first_id,
                        vehicle_2_id=second_id,
                        frame_number=frame_number,
                        observation_time_seconds=first_point.time_seconds,
                        ttc_seconds=reported_ttc,
                        solver_ttc_seconds=solver_ttc,
                        ttc_resolution_seconds=reporting_resolution_seconds,
                        ttc_interval_censored=interval_censored,
                        predicted_collision_time_seconds=first_point.time_seconds + solver_ttc,
                        predicted_collision_x_m=point[0],
                        predicted_collision_y_m=point[1],
                        vehicle_1_observation_x_m=(
                            first_point.x_m if first_track.vehicle_id == first_id else second_point.x_m
                        ),
                        vehicle_1_observation_y_m=(
                            first_point.y_m if first_track.vehicle_id == first_id else second_point.y_m
                        ),
                        vehicle_1_heading_rad=(
                            first_observed_pose.heading_rad
                            if first_track.vehicle_id == first_id
                            else second_observed_pose.heading_rad
                        ),
                        vehicle_1_class_id=(
                            first_track.class_id if first_track.vehicle_id == first_id else second_track.class_id
                        ),
                        vehicle_1_length_m=(
                            first_track.dimensions.length_m
                            if first_track.vehicle_id == first_id
                            else second_track.dimensions.length_m
                        ),
                        vehicle_1_width_m=(
                            first_track.dimensions.width_m
                            if first_track.vehicle_id == first_id
                            else second_track.dimensions.width_m
                        ),
                        vehicle_2_observation_x_m=(
                            second_point.x_m if second_track.vehicle_id == second_id else first_point.x_m
                        ),
                        vehicle_2_observation_y_m=(
                            second_point.y_m if second_track.vehicle_id == second_id else first_point.y_m
                        ),
                        vehicle_2_heading_rad=(
                            second_observed_pose.heading_rad
                            if second_track.vehicle_id == second_id
                            else first_observed_pose.heading_rad
                        ),
                        vehicle_2_class_id=(
                            second_track.class_id if second_track.vehicle_id == second_id else first_track.class_id
                        ),
                        vehicle_2_length_m=(
                            second_track.dimensions.length_m
                            if second_track.vehicle_id == second_id
                            else first_track.dimensions.length_m
                        ),
                        vehicle_2_width_m=(
                            second_track.dimensions.width_m
                            if second_track.vehicle_id == second_id
                            else first_track.dimensions.width_m
                        ),
                        vehicle_1_speed_mps=(
                            first_point.speed_mps if first_track.vehicle_id == first_id else second_point.speed_mps
                        ),
                        vehicle_2_speed_mps=(
                            second_point.speed_mps if second_track.vehicle_id == second_id else first_point.speed_mps
                        ),
                        vehicle_1_collision_x_m=(
                            first_collision_pose.x_m
                            if first_track.vehicle_id == first_id
                            else second_collision_pose.x_m
                        ),
                        vehicle_1_collision_y_m=(
                            first_collision_pose.y_m
                            if first_track.vehicle_id == first_id
                            else second_collision_pose.y_m
                        ),
                        vehicle_1_collision_heading_rad=(
                            first_collision_pose.heading_rad
                            if first_track.vehicle_id == first_id
                            else second_collision_pose.heading_rad
                        ),
                        vehicle_2_collision_x_m=(
                            second_collision_pose.x_m
                            if second_track.vehicle_id == second_id
                            else first_collision_pose.x_m
                        ),
                        vehicle_2_collision_y_m=(
                            second_collision_pose.y_m
                            if second_track.vehicle_id == second_id
                            else first_collision_pose.y_m
                        ),
                        vehicle_2_collision_heading_rad=(
                            second_collision_pose.heading_rad
                            if second_track.vehicle_id == second_id
                            else first_collision_pose.heading_rad
                        ),
                        encounter_type=encounter_type(
                            first_observed_pose, second_observed_pose
                        ),
                    )
                )
    counters["collision_course_samples"] = len(samples)
    counters["collision_course_pairs"] = len({sample.pair_key for sample in samples})
    counters["initial_body_overlap_qa_pairs"] = len(overlap_pairs)
    return sorted(samples, key=lambda row: (row.frame_number, row.pair_key)), dict(counters)


def group_ttc_events(
    samples: Iterable[TTCSample],
    *,
    tracks: Sequence[VehicleTrack] | None = None,
    maximum_ttc_seconds: float = 1.5,
    maximum_frame_gap: int = INTERACTION_MAXIMUM_FRAME_GAP,
    maximum_time_gap_seconds: float = INTERACTION_MAXIMUM_TIME_GAP_SECONDS,
    maximum_collision_point_jump_m: float = INTERACTION_MAXIMUM_COLLISION_POINT_JUMP_M,
) -> list[TTCEvent]:
    if maximum_frame_gap < 1 or maximum_time_gap_seconds <= 0:
        raise ValueError("interaction continuity limits must be positive")
    if maximum_collision_point_jump_m <= 0:
        raise ValueError("collision-point continuity limit must be positive")
    by_pair: dict[tuple[int, int], list[TTCSample]] = defaultdict(list)
    for sample in samples:
        by_pair[sample.pair_key].append(sample)
    result: list[TTCEvent] = []
    track_by_vehicle = {track.vehicle_id: track for track in tracks or ()}
    points_by_vehicle_frame = {
        track.vehicle_id: {point.frame_number: point for point in track.points}
        for track in tracks or ()
    }

    def continuously_engaged(previous: TTCSample, current: TTCSample) -> bool:
        """Keep one interaction while both observed bodies remain in reach.

        TTC may temporarily disappear after braking or because of measurement
        noise.  That gap does not create a new interaction if both vehicles
        remain continuously observed inside the same broad-phase engagement
        envelope.  A separation beyond that envelope is explicit disengagement.
        """
        first_track = track_by_vehicle.get(previous.vehicle_1_id)
        second_track = track_by_vehicle.get(previous.vehicle_2_id)
        if first_track is None or second_track is None:
            return False
        first_points = points_by_vehicle_frame[first_track.vehicle_id]
        second_points = points_by_vehicle_frame[second_track.vehicle_id]
        paired = [
            (first_points[frame], second_points[frame])
            for frame in range(previous.frame_number, current.frame_number + 1)
            if frame in first_points and frame in second_points
        ]
        if len(paired) < 2:
            return False
        if any(
            later[0].time_seconds - earlier[0].time_seconds
            > maximum_time_gap_seconds
            for earlier, later in zip(paired, paired[1:])
        ):
            return False
        half_diagonal_sum = (
            math.hypot(
                first_track.dimensions.length_m, first_track.dimensions.width_m
            )
            + math.hypot(
                second_track.dimensions.length_m, second_track.dimensions.width_m
            )
        ) / 2.0
        for first_point, second_point in paired:
            engagement_distance = (
                (first_point.speed_mps + second_point.speed_mps)
                * maximum_ttc_seconds
                + half_diagonal_sum
                + 0.5
            )
            if _distance(
                (first_point.x_m, first_point.y_m),
                (second_point.x_m, second_point.y_m),
            ) > engagement_distance:
                return False
        return True

    def finish(rows: Sequence[TTCSample]) -> None:
        critical = min(
            rows,
            key=lambda row: (row.solver_ttc_seconds, row.observation_time_seconds),
        )
        types = Counter(row.encounter_type for row in rows)
        result.append(
            TTCEvent(
                vehicle_1_id=rows[0].vehicle_1_id,
                vehicle_2_id=rows[0].vehicle_2_id,
                begin_frame=rows[0].frame_number,
                critical_frame=critical.frame_number,
                end_frame=rows[-1].frame_number,
                begin_time_seconds=rows[0].observation_time_seconds,
                critical_time_seconds=critical.observation_time_seconds,
                end_time_seconds=rows[-1].observation_time_seconds,
                minimum_ttc_seconds=critical.ttc_seconds,
                solver_minimum_ttc_seconds=critical.solver_ttc_seconds,
                ttc_resolution_seconds=critical.ttc_resolution_seconds,
                ttc_interval_censored=critical.ttc_interval_censored,
                predicted_collision_x_m=critical.predicted_collision_x_m,
                predicted_collision_y_m=critical.predicted_collision_y_m,
                encounter_type=min(types, key=lambda value: (-types[value], value)),
                sample_count=len(rows),
                severity=severity(critical.ttc_seconds),
            )
        )

    for pair_samples in by_pair.values():
        ordered = sorted(pair_samples, key=lambda row: (row.frame_number, row.observation_time_seconds))
        current: list[TTCSample] = []
        for sample in ordered:
            if current:
                frame_gap = sample.frame_number - current[-1].frame_number
                time_gap = sample.observation_time_seconds - current[-1].observation_time_seconds
                collision_point_jump = _distance(
                    (
                        sample.predicted_collision_x_m,
                        sample.predicted_collision_y_m,
                    ),
                    (
                        current[-1].predicted_collision_x_m,
                        current[-1].predicted_collision_y_m,
                    ),
                )
                direct_continuity = (
                    frame_gap >= 1
                    and frame_gap <= maximum_frame_gap
                    and time_gap > 0
                    and time_gap <= maximum_time_gap_seconds
                    and collision_point_jump <= maximum_collision_point_jump_m
                )
                extended_continuity = (
                    time_gap > 0
                    and continuously_engaged(current[-1], sample)
                    and (
                        sample.encounter_type != "crossing_or_merging"
                        or current[-1].encounter_type != "crossing_or_merging"
                        or collision_point_jump <= maximum_collision_point_jump_m
                    )
                )
                if not (direct_continuity or extended_continuity):
                    finish(current)
                    current = []
            current.append(sample)
        if current:
            finish(current)
    return sorted(result, key=lambda row: (row.critical_time_seconds, row.vehicle_1_id, row.vehicle_2_id))


def _describe(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values),
        "min": min(values),
        "median": statistics.median(values),
        "mean": statistics.fmean(values),
        "max": max(values),
    }


def analysis_summary(
    tracks: Sequence[VehicleTrack],
    samples: Sequence[TTCSample],
    events: Sequence[TTCEvent],
    counters: dict[str, int],
    *,
    source: str,
    source_checksum: str,
    maximum_ttc_seconds: float,
    maximum_coarse_step_seconds: float,
    time_tolerance_seconds: float,
    source_metadata: dict[str, object] | None = None,
    rejected_below_operational_resolution: Sequence[TTCEvent] = (),
) -> dict[str, object]:
    return {
        "status": "computed_not_published",
        "method": METHOD,
        "prediction_model": PREDICTION_MODEL,
        "body_model": BODY_MODEL,
        "source": source,
        "source_checksum_sha256": source_checksum,
        "vehicle_count": len(tracks),
        **counters,
        "event_count": len(events),
        "detected_event_count_before_operational_resolution": (
            len(events) + len(rejected_below_operational_resolution)
        ),
        "rejected_below_operational_resolution_event_count": len(
            rejected_below_operational_resolution
        ),
        "severity_counts": dict(sorted(Counter(row.severity for row in events).items())),
        "encounter_counts": dict(sorted(Counter(row.encounter_type for row in events).items())),
        "sample_ttc_seconds": _describe([row.ttc_seconds for row in samples]),
        "solver_sample_ttc_seconds": _describe(
            [row.solver_ttc_seconds for row in samples]
        ),
        "event_minimum_ttc_seconds": _describe([row.minimum_ttc_seconds for row in events]),
        "solver_event_minimum_ttc_seconds": _describe(
            [row.solver_minimum_ttc_seconds for row in events]
        ),
        "parameters": {
            "maximum_ttc_seconds": maximum_ttc_seconds,
            "ttc_candidate_threshold_seconds": maximum_ttc_seconds,
            "ttc_candidate_threshold_operator": "<=",
            "maximum_coarse_step_seconds": maximum_coarse_step_seconds,
            "time_tolerance_seconds": time_tolerance_seconds,
            "ttc_resolution_seconds": (
                samples[0].ttc_resolution_seconds
                if samples
                else (source_metadata or {}).get("frame_interval_seconds")
            ),
            "sub_resolution_policy": "interval_censored_to_observation_resolution",
            "operational_minimum_ttc_seconds": OPERATIONAL_MINIMUM_TTC_SECONDS,
            "below_operational_minimum_policy": (
                "retained_in_rejected_audit_only_not_published_or_downstream"
            ),
            "vehicle_pair_interaction_definition": {
                "same_unordered_vehicle_pair": True,
                "maximum_frame_gap": INTERACTION_MAXIMUM_FRAME_GAP,
                "maximum_time_gap_seconds": INTERACTION_MAXIMUM_TIME_GAP_SECONDS,
                "maximum_predicted_collision_point_jump_m": INTERACTION_MAXIMUM_COLLISION_POINT_JUMP_M,
                "temporary_ttc_negative_gap_policy": "same interaction while both vehicles remain continuously observed inside the TTC broad-phase envelope",
                "disengagement_policy": "split after physical separation beyond the broad-phase envelope or loss of continuous observations",
            },
            "vehicle_dimensions_by_class": {
                str(key): asdict(value) for key, value in VEHICLE_DIMENSIONS_BY_CLASS.items()
            },
            "coordinate_basis": "calibrated metric trajectory coordinates; no lane/network input",
            "initial_body_overlap_policy": "qa_only_not_ttc_zero",
            "collision_definition": "minimum tau > 0 where the two predicted oriented vehicle rectangles first overlap",
            "subtract_sumo_min_gap": False,
            **(source_metadata or {}),
        },
    }


PHYSICAL_INPUT_ADAPTER = "postgres_physical_kinematics_csv_v1"


def _read_physical_kinematics_csv(
    path: Path,
) -> tuple[list[VehicleTrack], dict[str, object]]:
    """Build TTC tracks from persisted canonical vehicle-centre kinematics."""
    rows: dict[int, list[dict[str, str]]] = defaultdict(list)
    classes: dict[int, int] = {}
    frame_times: dict[int, float] = {}
    provenance: dict[str, str] = {}
    provenance_fields = (
        "time_basis_id",
        "physical_track_run_id",
        "physical_kinematics_run_id",
        "time_source_kind",
        "actual_start_at",
        "actual_end_at",
        "seconds_per_frame",
        "time_uncertainty_seconds",
        "media_fps",
        "media_duration_seconds",
    )
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        required = {
            "physical_time_seconds", "bottom_center_x_m", "bottom_center_y_m",
            "center_x_m", "center_y_m", "safety_heading_rad",
        }
        if not required.issubset(set(reader.fieldnames or ())):
            raise ValueError("physical kinematics CSV 缺少 bottom-center 或 canonical vehicle-center 欄位")
        for row in reader:
            if row.get("input_adapter") != PHYSICAL_INPUT_ADAPTER:
                raise ValueError("physical kinematics CSV 的 input_adapter 不一致")
            vehicle_id = int(row["vehicle_id"])
            class_id = int(row["class_id"])
            if class_id not in VEHICLE_DIMENSIONS_BY_CLASS:
                continue
            rows[vehicle_id].append(row)
            classes.setdefault(vehicle_id, class_id)
            if classes[vehicle_id] != class_id:
                raise ValueError(f"vehicle {vehicle_id} has inconsistent classes")
            frame_times.setdefault(
                int(row["frame_number"]), float(row["physical_time_seconds"])
            )
            for field in provenance_fields:
                value = (row.get(field) or "").strip()
                if not value:
                    raise ValueError(f"physical kinematics CSV 缺少 {field}")
                provenance.setdefault(field, value)
                if provenance[field] != value:
                    raise ValueError(f"physical kinematics CSV 的 {field} 不一致")
    if not rows:
        raise ValueError("physical kinematics CSV 沒有可用車輛")

    tracks: list[VehicleTrack] = []
    for vehicle_id, vehicle_rows in sorted(rows.items()):
        ordered = sorted(
            vehicle_rows,
            key=lambda row: (int(row["frame_number"]), float(row["physical_time_seconds"])),
        )
        anchor_points = [
            TrackPoint(
                frame_number=int(row["frame_number"]),
                time_seconds=float(row["physical_time_seconds"]),
                x_m=float(row["center_x_m"]),
                y_m=float(row["center_y_m"]),
                speed_mps=float(row["speed_mps"]),
                heading_rad=float(row["safety_heading_rad"]),
            )
            for row in ordered
        ]
        if len(anchor_points) < 2:
            continue
        if any(
            later.time_seconds <= earlier.time_seconds
            for earlier, later in zip(anchor_points, anchor_points[1:])
        ):
            raise ValueError(f"vehicle {vehicle_id} physical time is not increasing")
        tracks.append(make_vehicle_track(vehicle_id, classes[vehicle_id], anchor_points))

    ordered_frame_times = sorted(frame_times.items())
    intervals = [
        (later_time - earlier_time) / (later_frame - earlier_frame)
        for (earlier_frame, earlier_time), (later_frame, later_time)
        in zip(ordered_frame_times, ordered_frame_times[1:])
        if later_frame > earlier_frame and later_time > earlier_time
    ]
    return tracks, {
        "input_adapter": PHYSICAL_INPUT_ADAPTER,
        "coordinate_system": "aerial_metric_x_right_y_down",
        "source_anchor": "registered_detection_box_bottom_center",
        "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
        "position_reference_model": "canonical_vehicle_pose_v3",
        "obb_reference_point": "vehicle_center",
        "network_fields_used": [],
        "frame_interval_seconds": statistics.median(intervals),
        "frame_interval_source": "median_physical_timestamp_delta_per_frame",
        "trajectory_position_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
        "trajectory_speed_source": "tracking.physical_kinematics_sample.speed_mps",
        "trajectory_heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
        "derivative_valid_only": True,
        **{
            field: (
                float(provenance[field])
                if field in {
                    "seconds_per_frame",
                    "time_uncertainty_seconds",
                    "media_fps",
                    "media_duration_seconds",
                }
                else provenance[field]
            )
            for field in provenance_fields
        },
    }


def read_normalized_csv(
    path: Path,
    *,
    fps: float,
    grid_meters: float,
    smooth_window_frames: int = 11,
    smooth_outlier_radius_m: float = 0.45,
    stop_window_frames: int = 7,
    stop_radius_m: float = 0.45,
    stop_minimum_frames: int = 3,
    stop_merge_gap_frames: int = 15,
) -> tuple[list[VehicleTrack], dict[str, object]]:
    """Convert calibrated bottom-center anchors to vehicle-centre TTC tracks."""
    with path.open(newline="", encoding="utf-8") as stream:
        fieldnames = csv.DictReader(stream).fieldnames or []
    if "physical_time_seconds" in fieldnames:
        return _read_physical_kinematics_csv(path)
    if fps <= 0 or grid_meters <= 0:
        raise ValueError("fps and grid_meters must be positive")
    from sumotrajectory import Observation, smooth_tracks, stabilize_stop_tracks

    observations: dict[int, list[Observation]] = defaultdict(list)
    times: dict[tuple[int, int], float] = {}
    frame_times: dict[int, float] = {}
    source_kinds: Counter[str] = Counter()
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            vehicle_id = int(row["vehicle_id"])
            class_id = int(row["class_id"])
            if class_id not in VEHICLE_DIMENSIONS_BY_CLASS:
                continue
            frame = int(row["frame_number"])
            observations[vehicle_id].append(
                Observation(
                    frame=frame,
                    stable_id=vehicle_id,
                    class_id=class_id,
                    aerial_x=float(row["aerial_x_m"]) / grid_meters,
                    aerial_y=float(row["aerial_y_m"]) / grid_meters,
                )
            )
            times[(vehicle_id, frame)] = float(row["time_seconds"])
            frame_times.setdefault(frame, float(row["time_seconds"]))
            source_kinds[row.get("source_kind") or "unknown"] += 1
    for track in observations.values():
        track.sort(key=lambda item: item.frame)

    smoothed, smoothing = smooth_tracks(
        dict(observations),
        grid_meters=grid_meters,
        window_frames=smooth_window_frames,
        outlier_radius_meters=smooth_outlier_radius_m,
    )
    stabilised, stopping = stabilize_stop_tracks(
        smoothed,
        grid_meters=grid_meters,
        window_frames=stop_window_frames,
        radius_meters=stop_radius_m,
        minimum_frames=stop_minimum_frames,
        merge_gap_frames=stop_merge_gap_frames,
        fps=fps,
    )

    tracks: list[VehicleTrack] = []
    horizontal_reference_tracks = 0
    for vehicle_id, observations_for_vehicle in sorted(stabilised.items()):
        if len(observations_for_vehicle) < 2:
            continue
        class_id = Counter(row.class_id for row in observations_for_vehicle).most_common(1)[0][0]
        dimensions = VEHICLE_DIMENSIONS_BY_CLASS[class_id]
        anchor_points = [
            TrackPoint(
                frame_number=row.frame,
                time_seconds=times[(vehicle_id, row.frame)],
                x_m=row.aerial_x * grid_meters,
                y_m=row.aerial_y * grid_meters,
                speed_mps=0.0,
            )
            for row in observations_for_vehicle
        ]
        reference_heading = _overall_track_heading(anchor_points)
        if abs(math.sin(reference_heading)) < 0.3:
            horizontal_reference_tracks += 1
        source_points: list[PoseSourcePoint] = []
        for index, point in enumerate(anchor_points):
            if index == 0:
                before, after = 0, 1
            elif index == len(anchor_points) - 1:
                before, after = index - 1, index
            else:
                before, after = index - 1, index + 1
            seconds = anchor_points[after].time_seconds - anchor_points[before].time_seconds
            speed = (
                _distance(
                    (anchor_points[before].x_m, anchor_points[before].y_m),
                    (anchor_points[after].x_m, anchor_points[after].y_m),
                ) / seconds
                if seconds > 0
                else 0.0
            )
            source_points.append(
                PoseSourcePoint(
                    time_seconds=point.time_seconds,
                    bottom_center_x_m=point.x_m,
                    bottom_center_y_m=point.y_m,
                    speed_mps=max(0.0, speed),
                )
            )
        poses = canonical_vehicle_pose(
            source_points,
            class_id=class_id,
            length_m=dimensions.length_m,
        )
        centre_points: list[TrackPoint] = []
        for point, source_point, pose in zip(anchor_points, source_points, poses):
            centre_points.append(
                TrackPoint(
                    frame_number=point.frame_number,
                    time_seconds=point.time_seconds,
                    x_m=pose.center_x_m,
                    y_m=pose.center_y_m,
                    speed_mps=float(source_point.speed_mps or 0.0),
                    heading_rad=pose.heading_rad,
                )
            )
        tracks.append(make_vehicle_track(vehicle_id, class_id, centre_points))

    ordered_frame_times = sorted(frame_times.items())
    per_frame_intervals = [
        (later_time - earlier_time) / (later_frame - earlier_frame)
        for (earlier_frame, earlier_time), (later_frame, later_time)
        in zip(ordered_frame_times, ordered_frame_times[1:])
        if later_frame > earlier_frame and later_time > earlier_time
    ]
    frame_interval_seconds = (
        statistics.median(per_frame_intervals) if per_frame_intervals else 1.0 / fps
    )
    return tracks, {
        "input_adapter": "postgres_normalized_track_sample_csv_v1",
        "coordinate_system": "aerial_metric_x_right_y_down",
        "source_anchor": "registered_detection_box_bottom_center",
        "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
        "position_reference_model": "canonical_vehicle_pose_v3",
        "obb_reference_point": "vehicle_center",
        "network_fields_used": [],
        "source_fps": fps,
        "frame_interval_seconds": frame_interval_seconds,
        "frame_interval_source": "median_normalized_track_timestamp_delta_per_frame",
        "source_kind_counts": dict(sorted(source_kinds.items())),
        "horizontal_reference_tracks_requiring_qa": horizontal_reference_tracks,
        "smoothing": smoothing,
        "stop_stabilisation": stopping,
    }


def read_fcd_diagnostic(path: Path) -> tuple[list[VehicleTrack], float]:
    """Read a PostgreSQL-derived FCD artifact without using lane/network fields.

    Even the exported ``angle`` is ignored because that diagnostic field was
    snapped to a SUMO lane.  Body orientation is reconstructed from the video
    trajectory itself before the front-reference coordinates are shifted to
    vehicle centres.
    """
    if not path.is_file():
        raise FileNotFoundError(path)
    rows: dict[int, list[TrackPoint]] = defaultdict(list)
    classes: dict[int, int] = {}
    times: list[float] = []
    frame_number = -1
    for event, element in ET.iterparse(path, events=("end",)):
        if element.tag == "timestep":
            frame_number += 1
            time_seconds = float(element.attrib["time"])
            times.append(time_seconds)
            for vehicle in element:
                vehicle_id = int(vehicle.attrib["id"].removeprefix("veh_"))
                type_name = vehicle.attrib["type"]
                if type_name not in VEHICLE_DIMENSIONS_BY_TYPE:
                    continue
                class_id, dimensions = VEHICLE_DIMENSIONS_BY_TYPE[type_name]
                front_x = float(vehicle.attrib["x"])
                front_y = float(vehicle.attrib["y"])
                rows[vehicle_id].append(
                    TrackPoint(
                        frame_number=frame_number,
                        time_seconds=time_seconds,
                        x_m=front_x,
                        y_m=front_y,
                        speed_mps=max(0.0, float(vehicle.attrib["speed"])),
                    )
                )
                classes[vehicle_id] = class_id
            element.clear()
    differences = [later - earlier for earlier, later in zip(times, times[1:]) if later > earlier]
    fps = 1.0 / statistics.median(differences) if differences else 0.0
    tracks: list[VehicleTrack] = []
    for vehicle_id, front_points in sorted(rows.items()):
        if len(front_points) < 2:
            continue
        dimensions = VEHICLE_DIMENSIONS_BY_CLASS[classes[vehicle_id]]
        reference_heading = _overall_track_heading(front_points)
        centre_points: list[TrackPoint] = []
        for index, point in enumerate(front_points):
            centre_points.append(
                TrackPoint(
                    frame_number=point.frame_number,
                    time_seconds=point.time_seconds,
                    x_m=point.x_m - math.cos(reference_heading) * dimensions.length_m / 2.0,
                    y_m=point.y_m - math.sin(reference_heading) * dimensions.length_m / 2.0,
                    speed_mps=point.speed_mps,
                )
            )
        tracks.append(make_vehicle_track(vehicle_id, classes[vehicle_id], centre_points))
    return tracks, fps


def write_results(
    output_dir: Path,
    summary: dict[str, object],
    samples: Sequence[TTCSample],
    events: Sequence[TTCEvent],
    rejected_events: Sequence[TTCEvent] = (),
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "events.json").write_text(
        json.dumps([asdict(row) for row in events], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "samples.json").write_text(
        json.dumps([asdict(row) for row in samples], ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_dir / "rejected-events.json").write_text(
        json.dumps(
            [asdict(row) for row in rejected_events],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def read_conflict_zone_allowlist(
    directory: Path,
) -> tuple[set[tuple[int, int]], dict[str, object]]:
    summary_path = directory / "summary.json"
    pairs_path = directory / "allowed-pairs.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    rows = json.loads(pairs_path.read_text(encoding="utf-8"))
    if summary.get("method") != "qualified-trajectory-geometry-first-conflict-zones-v1":
        raise ValueError("conflict-zone method is not supported")
    if summary.get("status") != "succeeded":
        raise ValueError("conflict-zone result is not succeeded")
    pairs = {
        tuple(sorted((int(row["vehicle_1_id"]), int(row["vehicle_2_id"]))))
        for row in rows
    }
    return pairs, {
        "conflict_zone_run_id": summary.get("conflict_zone_run_id"),
        "conflict_zone_source_signature": summary.get("source_signature"),
        "conflict_zone_method": summary.get("method"),
        "conflict_zone_pair_count": len(pairs),
        "conflict_zone_count": int(summary.get("conflict_zone_count") or 0),
        "conflict_zone_physical_track_run_id": summary.get(
            "physical_track_run_id"
        ),
        "conflict_zone_physical_kinematics_run_id": summary.get(
            "physical_kinematics_run_id"
        ),
        "conflict_zone_manual_review_dependency": False,
    }
def samples_for_events(
    samples: Sequence[TTCSample], events: Sequence[TTCEvent]
) -> list[TTCSample]:
    ranges: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for event in events:
        ranges[(event.vehicle_1_id, event.vehicle_2_id)].append(
            (event.begin_frame, event.end_frame)
        )
    return [
        sample
        for sample in samples
        if any(
            begin <= sample.frame_number <= end
            for begin, end in ranges.get(sample.pair_key, ())
        )
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--diagnostic-fcd", type=Path)
    source.add_argument("--normalized-csv", type=Path)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--grid-meters", type=float)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--conflict-zone-dir", type=Path)
    parser.add_argument("--maximum-ttc", type=float, default=1.5)
    parser.add_argument("--coarse-step", type=float, default=0.02)
    parser.add_argument("--time-tolerance", type=float, default=0.001)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    source_path = arguments.diagnostic_fcd or arguments.normalized_csv
    if source_path is None:
        raise ValueError("trajectory source is required")
    source_checksum = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if arguments.normalized_csv is not None:
        if arguments.fps is None or arguments.grid_meters is None:
            raise ValueError("--normalized-csv requires --fps and --grid-meters")
        tracks, source_metadata = read_normalized_csv(
            arguments.normalized_csv,
            fps=arguments.fps,
            grid_meters=arguments.grid_meters,
        )
        if arguments.conflict_zone_dir is None:
            raise ValueError(
                "physical TTC requires geometry-first --conflict-zone-dir"
            )
        allowed_pairs, conflict_zone_metadata = read_conflict_zone_allowlist(
            arguments.conflict_zone_dir
        )
        if str(conflict_zone_metadata["conflict_zone_physical_track_run_id"]) != str(
            source_metadata["physical_track_run_id"]
        ) or str(
            conflict_zone_metadata["conflict_zone_physical_kinematics_run_id"]
        ) != str(source_metadata["physical_kinematics_run_id"]):
            raise ValueError("conflict-zone and TTC physical lineage differ")
        source_metadata |= conflict_zone_metadata
        source_checksum = hashlib.sha256(
            source_path.read_bytes()
            + (arguments.conflict_zone_dir / "summary.json").read_bytes()
            + (arguments.conflict_zone_dir / "allowed-pairs.json").read_bytes()
        ).hexdigest()
        fps = arguments.fps
    else:
        tracks, fps = read_fcd_diagnostic(arguments.diagnostic_fcd)
        allowed_pairs = None
        source_metadata = {
            "diagnostic_input_adapter": "legacy_fcd_metric_coordinate_mirror",
            "ignored_diagnostic_fields": ["lane", "edge", "route", "pos", "angle"],
            "production_input_required": "tracking.normalized_track_sample plus versioned centre/heading derivation",
        }
    samples, counters = compute_ttc_samples(
        tracks,
        allowed_pairs=allowed_pairs,
        maximum_ttc_seconds=arguments.maximum_ttc,
        maximum_coarse_step_seconds=arguments.coarse_step,
        time_tolerance_seconds=arguments.time_tolerance,
        reporting_resolution_seconds=float(
            source_metadata.get("frame_interval_seconds")
            or (1.0 / fps if fps > 0 else arguments.time_tolerance)
        ),
    )
    detected_events = group_ttc_events(
        samples,
        tracks=tracks,
        maximum_ttc_seconds=arguments.maximum_ttc,
        maximum_frame_gap=INTERACTION_MAXIMUM_FRAME_GAP,
        maximum_time_gap_seconds=INTERACTION_MAXIMUM_TIME_GAP_SECONDS,
        maximum_collision_point_jump_m=INTERACTION_MAXIMUM_COLLISION_POINT_JUMP_M,
    )
    rejected_events = [
        event
        for event in detected_events
        if event.solver_minimum_ttc_seconds < OPERATIONAL_MINIMUM_TTC_SECONDS
    ]
    events = [
        event
        for event in detected_events
        if event.solver_minimum_ttc_seconds >= OPERATIONAL_MINIMUM_TTC_SECONDS
    ]
    samples = samples_for_events(samples, events)
    summary = analysis_summary(
        tracks,
        samples,
        events,
        counters,
        source=str(source_path),
        source_checksum=source_checksum,
        maximum_ttc_seconds=arguments.maximum_ttc,
        maximum_coarse_step_seconds=arguments.coarse_step,
        time_tolerance_seconds=arguments.time_tolerance,
        source_metadata=source_metadata,
        rejected_below_operational_resolution=rejected_events,
    )
    write_results(
        arguments.output_dir,
        summary,
        samples,
        events,
        rejected_events,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
