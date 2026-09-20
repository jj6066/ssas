"""Canonical vehicle pose derived from a calibrated detection bottom-center anchor.

The detector anchor is retained as source evidence.  Safety analysis consumes a
vehicle-centre position and a continuous, physically bounded heading.  Heading
is estimated only from meaningful motion; stopped samples inherit the last
reliable body direction and can never rotate merely because of position jitter.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import statistics
from typing import Sequence


HEADING_RELIABLE_SPEED_MPS = 0.5
HEADING_MINIMUM_CHORD_M = 0.75
HEADING_HALF_WINDOW_SECONDS = 1.0

MAXIMUM_YAW_RATE_DEGREES_PER_SECOND_BY_CLASS = {
    2: 45.0,
    3: 90.0,
    5: 25.0,
    7: 30.0,
}


@dataclass(frozen=True)
class PoseSourcePoint:
    time_seconds: float
    bottom_center_x_m: float
    bottom_center_y_m: float
    speed_mps: float | None


@dataclass(frozen=True)
class CanonicalPosePoint:
    center_x_m: float
    center_y_m: float
    heading_rad: float
    quality_flags: tuple[str, ...]


def angular_difference(target: float, source: float) -> float:
    return (target - source + math.pi) % (2.0 * math.pi) - math.pi


def _overall_heading(points: Sequence[PoseSourcePoint]) -> float:
    if len(points) < 2:
        raise ValueError("vehicle pose requires at least two samples")
    endpoint_count = min(10, max(1, len(points) // 4))
    first_x = statistics.median(point.bottom_center_x_m for point in points[:endpoint_count])
    first_y = statistics.median(point.bottom_center_y_m for point in points[:endpoint_count])
    last_x = statistics.median(point.bottom_center_x_m for point in points[-endpoint_count:])
    last_y = statistics.median(point.bottom_center_y_m for point in points[-endpoint_count:])
    dx, dy = last_x - first_x, last_y - first_y
    if math.hypot(dx, dy) < 1.0:
        raise ValueError("vehicle pose requires at least one metre of net travel")
    return math.atan2(dy, dx)


def _moving_heading_candidate(
    points: Sequence[PoseSourcePoint], index: int
) -> float | None:
    point = points[index]
    if point.speed_mps is None or point.speed_mps < HEADING_RELIABLE_SPEED_MPS:
        return None
    before = index
    while (
        before > 0
        and point.time_seconds - points[before - 1].time_seconds <= HEADING_HALF_WINDOW_SECONDS
    ):
        before -= 1
    after = index
    while (
        after + 1 < len(points)
        and points[after + 1].time_seconds - point.time_seconds <= HEADING_HALF_WINDOW_SECONDS
    ):
        after += 1
    if before == after:
        return None
    dx = points[after].bottom_center_x_m - points[before].bottom_center_x_m
    dy = points[after].bottom_center_y_m - points[before].bottom_center_y_m
    if math.hypot(dx, dy) < HEADING_MINIMUM_CHORD_M:
        return None
    return math.atan2(dy, dx)


def _smoothed_candidates(
    points: Sequence[PoseSourcePoint], overall_heading: float
) -> list[float | None]:
    raw = [_moving_heading_candidate(points, index) for index in range(len(points))]
    result: list[float | None] = []
    for index, value in enumerate(raw):
        if value is None:
            result.append(None)
            continue
        nearby = [
            candidate
            for candidate in raw[max(0, index - 2) : min(len(raw), index + 3)]
            if candidate is not None
        ]
        reference = result[-1] if result and result[-1] is not None else overall_heading
        unwrapped = [reference + angular_difference(candidate, reference) for candidate in nearby]
        result.append(statistics.median(unwrapped))
    return result


def canonical_vehicle_pose(
    points: Sequence[PoseSourcePoint],
    *,
    class_id: int,
    length_m: float,
) -> list[CanonicalPosePoint]:
    """Create per-sample vehicle-centre coordinates and stable body headings.

    The front/rear role of the image-box bottom-center anchor is selected once
    from the robust whole-track direction.  The longitudinal offset then
    rotates with the bounded per-sample body heading, rather than remaining a
    fixed translation or following stopped-position jitter.
    """
    if length_m <= 0:
        raise ValueError("vehicle length must be positive")
    if class_id not in MAXIMUM_YAW_RATE_DEGREES_PER_SECOND_BY_CLASS:
        raise ValueError(f"unsupported vehicle class {class_id}")
    if any(
        not math.isfinite(value)
        for point in points
        for value in (
            point.time_seconds,
            point.bottom_center_x_m,
            point.bottom_center_y_m,
        )
    ):
        raise ValueError("vehicle pose source contains non-finite values")
    if any(later.time_seconds <= earlier.time_seconds for earlier, later in zip(points, points[1:])):
        raise ValueError("vehicle pose time must be strictly increasing")

    overall = _overall_heading(points)
    candidates = _smoothed_candidates(points, overall)
    first_reliable = next((value for value in candidates if value is not None), overall)
    desired: list[float] = []
    last = first_reliable
    for candidate in candidates:
        if candidate is not None:
            last = last + angular_difference(candidate, last)
        desired.append(last)

    maximum_yaw_rate = math.radians(
        MAXIMUM_YAW_RATE_DEGREES_PER_SECOND_BY_CLASS[class_id]
    )
    minimum_turn_radius_m = max(1.0, length_m / 2.0)
    headings = [desired[0]]
    limited = [False]
    for index in range(1, len(points)):
        # A sample without a reliable motion chord contributes no new body
        # direction.  In particular, low-speed detector jitter must not let a
        # previously requested turn continue rotating an otherwise stopped
        # vehicle body.
        if candidates[index] is None:
            headings.append(headings[-1])
            limited.append(False)
            continue
        dt = points[index].time_seconds - points[index - 1].time_seconds
        speed = max(
            0.0,
            float(points[index - 1].speed_mps or 0.0),
            float(points[index].speed_mps or 0.0),
        )
        maximum_change = min(
            maximum_yaw_rate * dt,
            speed * dt / minimum_turn_radius_m,
        )
        difference = angular_difference(desired[index], headings[-1])
        bounded = max(-maximum_change, min(maximum_change, difference))
        headings.append(headings[-1] + bounded)
        limited.append(abs(bounded - difference) > 1e-9)

    # The fixed-camera bottom edge represents the front end for motion toward
    # increasing image Y and the rear end for the opposite direction.
    anchor_to_centre_sign = -1.0 if math.sin(overall) >= 0 else 1.0
    overall_vertical_direction = math.sin(overall)
    ambiguous_anchor = abs(overall_vertical_direction) < 0.3
    output: list[CanonicalPosePoint] = []
    for index, (point, heading) in enumerate(zip(points, headings)):
        flags: list[str] = []
        if candidates[index] is None:
            flags.append("heading_inherited_without_reliable_motion")
        if limited[index]:
            flags.append("heading_change_physically_limited")
        if ambiguous_anchor:
            flags.append("bottom_center_front_rear_role_ambiguous")
        current_vertical_direction = math.sin(heading)
        if (
            not ambiguous_anchor
            and abs(current_vertical_direction) >= 0.3
            and current_vertical_direction * overall_vertical_direction < 0
        ):
            # A fixed half-length offset cannot remain physically meaningful
            # after the track reverses which image-facing end supplies the
            # detection-box bottom anchor.  Preserve the raw anchor and pose
            # for QA, but let safety-track qualification reject the track.
            flags.append("bottom_center_front_rear_role_inconsistent")
        output.append(
            CanonicalPosePoint(
                center_x_m=(
                    point.bottom_center_x_m
                    + anchor_to_centre_sign * math.cos(heading) * length_m / 2.0
                ),
                center_y_m=(
                    point.bottom_center_y_m
                    + anchor_to_centre_sign * math.sin(heading) * length_m / 2.0
                ),
                heading_rad=heading,
                quality_flags=tuple(flags),
            )
        )
    return output


def bounded_predicted_heading(
    *,
    initial_heading_rad: float,
    path_heading_rad: float,
    tau_seconds: float,
    distance_m: float,
    class_id: int,
    length_m: float,
) -> float:
    """Bound future OBB rotation by elapsed time and centre-path distance."""
    if tau_seconds < 0 or distance_m < 0:
        raise ValueError("prediction time and distance must be nonnegative")
    maximum_yaw_rate = math.radians(
        MAXIMUM_YAW_RATE_DEGREES_PER_SECOND_BY_CLASS[class_id]
    )
    maximum_change = min(
        maximum_yaw_rate * tau_seconds,
        distance_m / max(1.0, length_m / 2.0),
    )
    difference = angular_difference(path_heading_rad, initial_heading_rad)
    difference = max(-maximum_change, min(maximum_change, difference))
    return initial_heading_rad + difference
