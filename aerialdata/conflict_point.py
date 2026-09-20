"""Observed-trajectory conflict-point geometry.

This module deliberately does not calculate TTC.  It reports two independent
facts: whether finite observed vehicle-centre paths share a location within an
explicit spatial tolerance, and how far apart in time the vehicles reached
that representative location.  The temporal observation is evidence about the
realised interaction, not a replacement for predicted TTC.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence


Point = tuple[float, float]
DEFAULT_CONFLICT_POINT_TOLERANCE_M = 1.0
DEFAULT_TEMPORAL_REFERENCE_SECONDS = 1.5
METHOD = "observed_vehicle_center_shared_location_v2"


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _trajectory(samples: Iterable[dict[str, Any]]) -> list[tuple[float, float, float]]:
    points = [
        (float(sample["time_seconds"]), float(sample["x"]), float(sample["y"]))
        for sample in samples
        if _finite(sample.get("time_seconds"))
        and _finite(sample.get("x"))
        and _finite(sample.get("y"))
    ]
    points.sort(key=lambda row: row[0])
    result: list[tuple[float, float, float]] = []
    for point in points:
        if result and point[0] == result[-1][0]:
            result[-1] = point
        else:
            result.append(point)
    return result


def _projection(point: Point, start: Point, end: Point) -> tuple[Point, float]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared <= 1e-18:
        return start, 0.0
    fraction = (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length_squared
    fraction = max(0.0, min(1.0, fraction))
    return (start[0] + fraction * dx, start[1] + fraction * dy), fraction


def _distance(first: Point, second: Point) -> float:
    return math.hypot(first[0] - second[0], first[1] - second[1])


def _cross(first: Point, second: Point) -> float:
    return first[0] * second[1] - first[1] * second[0]


def _segment_intersection(
    first_start: Point,
    first_end: Point,
    second_start: Point,
    second_end: Point,
) -> tuple[Point, float, float] | None:
    first_vector = (
        first_end[0] - first_start[0],
        first_end[1] - first_start[1],
    )
    second_vector = (
        second_end[0] - second_start[0],
        second_end[1] - second_start[1],
    )
    denominator = _cross(first_vector, second_vector)
    if abs(denominator) <= 1e-12:
        return None
    offset = (
        second_start[0] - first_start[0],
        second_start[1] - first_start[1],
    )
    first_fraction = _cross(offset, second_vector) / denominator
    second_fraction = _cross(offset, first_vector) / denominator
    epsilon = 1e-9
    if not (-epsilon <= first_fraction <= 1.0 + epsilon):
        return None
    if not (-epsilon <= second_fraction <= 1.0 + epsilon):
        return None
    first_fraction = max(0.0, min(1.0, first_fraction))
    second_fraction = max(0.0, min(1.0, second_fraction))
    return (
        (
            first_start[0] + first_fraction * first_vector[0],
            first_start[1] + first_fraction * first_vector[1],
        ),
        first_fraction,
        second_fraction,
    )


def _closest_segment_points(
    first_start: Point,
    first_end: Point,
    second_start: Point,
    second_end: Point,
) -> tuple[Point, Point, float, float]:
    intersection = _segment_intersection(
        first_start, first_end, second_start, second_end
    )
    if intersection is not None:
        point, first_fraction, second_fraction = intersection
        return point, point, first_fraction, second_fraction

    candidates: list[tuple[Point, Point, float, float]] = []
    projected, fraction = _projection(first_start, second_start, second_end)
    candidates.append((first_start, projected, 0.0, fraction))
    projected, fraction = _projection(first_end, second_start, second_end)
    candidates.append((first_end, projected, 1.0, fraction))
    projected, fraction = _projection(second_start, first_start, first_end)
    candidates.append((projected, second_start, fraction, 0.0))
    projected, fraction = _projection(second_end, first_start, first_end)
    candidates.append((projected, second_end, fraction, 1.0))
    return min(candidates, key=lambda row: _distance(row[0], row[1]))


def _interpolate_time(start: float, end: float, fraction: float) -> float:
    return start + (end - start) * fraction


def _segment_angle_degrees(start: Point, end: Point, other_start: Point, other_end: Point) -> float:
    first = (end[0] - start[0], end[1] - start[1])
    second = (other_end[0] - other_start[0], other_end[1] - other_start[1])
    first_length = math.hypot(*first)
    second_length = math.hypot(*second)
    if first_length <= 1e-9 or second_length <= 1e-9:
        return 0.0
    cosine = max(
        -1.0,
        min(1.0, (first[0] * second[0] + first[1] * second[1]) / (first_length * second_length)),
    )
    return math.degrees(math.acos(cosine))


def observed_conflict_point(
    seed: Point,
    first_samples: Sequence[dict[str, Any]],
    second_samples: Sequence[dict[str, Any]],
    *,
    tolerance_m: float = DEFAULT_CONFLICT_POINT_TOLERANCE_M,
    temporal_reference_seconds: float = DEFAULT_TEMPORAL_REFERENCE_SECONDS,
) -> dict[str, Any]:
    """Return observed shared-location geometry and separate timing evidence.

    The marker is the midpoint of the closest positions on the two finite
    trajectory segments.  It is accepted only when their separation is no
    greater than ``tolerance_m``.  Among valid shared locations, the one
    nearest the event's unshifted predicted-contact seed is selected.

    ``valid`` and ``spatial_valid`` mean only that a representative shared
    location exists.  ``temporally_close`` says whether the observed arrival
    gap is within ``temporal_reference_seconds``; it never changes spatial
    validity because a successful avoidance manoeuvre can realise a large
    arrival gap even when TTC previously indicated collision risk.
    """
    if tolerance_m <= 0:
        raise ValueError("tolerance_m must be positive")
    if temporal_reference_seconds <= 0:
        raise ValueError("temporal_reference_seconds must be positive")
    first = _trajectory(first_samples)
    second = _trajectory(second_samples)
    if len(first) < 2 or len(second) < 2:
        return {
            "valid": False,
            "spatial_valid": False,
            "method": METHOD,
            "reason": "insufficient_trajectory",
            "tolerance_m": tolerance_m,
            "temporal_reference_seconds": temporal_reference_seconds,
        }

    accepted: list[tuple[float, float, dict[str, Any]]] = []
    closest_separation = math.inf
    for first_index in range(len(first) - 1):
        first_start = first[first_index]
        first_end = first[first_index + 1]
        for second_index in range(len(second) - 1):
            second_start = second[second_index]
            second_end = second[second_index + 1]
            exact = _segment_intersection(
                (first_start[1], first_start[2]),
                (first_end[1], first_end[2]),
                (second_start[1], second_start[2]),
                (second_end[1], second_end[2]),
            )
            closest = _closest_segment_points(
                    (first_start[1], first_start[2]),
                    (first_end[1], first_end[2]),
                    (second_start[1], second_start[2]),
                    (second_end[1], second_end[2]),
                )
            segment_pairs = [(closest, exact is not None)]
            # Parallel or overlapping segments have many equally close point
            # pairs.  Include the pair nearest the event seed so an arbitrary
            # segment endpoint cannot pull the marker behind both vehicles.
            first_seed_point, first_seed_fraction = _projection(
                seed,
                (first_start[1], first_start[2]),
                (first_end[1], first_end[2]),
            )
            second_seed_point, second_seed_fraction = _projection(
                seed,
                (second_start[1], second_start[2]),
                (second_end[1], second_end[2]),
            )
            segment_pairs.append(
                ((
                    first_seed_point,
                    second_seed_point,
                    first_seed_fraction,
                    second_seed_fraction,
                ), False)
            )
            for (
                first_point,
                second_point,
                first_fraction,
                second_fraction,
            ), exact_intersection in segment_pairs:
                separation = _distance(first_point, second_point)
                closest_separation = min(closest_separation, separation)
                if separation > tolerance_m:
                    continue
                point = (
                    (first_point[0] + second_point[0]) / 2.0,
                    (first_point[1] + second_point[1]) / 2.0,
                )
                first_arrival = _interpolate_time(
                    first_start[0], first_end[0], first_fraction
                )
                second_arrival = _interpolate_time(
                    second_start[0], second_end[0], second_fraction
                )
                arrival_gap = abs(first_arrival - second_arrival)
                angle = _segment_angle_degrees(
                    (first_start[1], first_start[2]),
                    (first_end[1], first_end[2]),
                    (second_start[1], second_start[2]),
                    (second_end[1], second_end[2]),
                )
                transverse = 15.0 <= angle <= 165.0
                result = {
                    "valid": True,
                    "spatial_valid": True,
                    "method": METHOD,
                    "x": point[0],
                    "y": point[1],
                    "path_separation_m": separation,
                    "maximum_path_offset_m": separation / 2.0,
                    "first_arrival_time_seconds": first_arrival,
                    "second_arrival_time_seconds": second_arrival,
                    "arrival_time_gap_seconds": arrival_gap,
                    "temporally_close": arrival_gap <= temporal_reference_seconds,
                    "temporal_reference_seconds": temporal_reference_seconds,
                    "segment_angle_degrees": angle,
                    "geometry_kind": (
                        "transverse_path_intersection"
                        if exact_intersection and transverse
                        else "transverse_closest_approach"
                        if transverse
                        else "shared_or_parallel_corridor_representative"
                    ),
                    "unique_point": bool(exact_intersection and transverse),
                    "tolerance_m": tolerance_m,
                }
                accepted.append((_distance(point, seed), separation, result))

    if not accepted:
        return {
            "valid": False,
            "spatial_valid": False,
            "method": METHOD,
            "reason": "paths_do_not_share_location",
            "minimum_path_separation_m": (
                closest_separation if math.isfinite(closest_separation) else None
            ),
            "tolerance_m": tolerance_m,
            "temporal_reference_seconds": temporal_reference_seconds,
        }
    return min(accepted, key=lambda row: (row[0], row[1]))[2]
