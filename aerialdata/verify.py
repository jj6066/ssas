#!/usr/bin/env python3
"""Verify PostgreSQL carlist observations into track summaries and audit tables.

``tracking.carlist`` is updated in place. Strict world-coordinate,
direction, size and appearance gates join short tracker interruptions. Only
moving motor-vehicle trajectories with enough observations are written to the
PostgreSQL normalized tables. Audit tables retain the relationship to every
raw tracker ID and segment.
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
import getpass
import json
import math
import os
import sys
from typing import Iterable, Sequence
from uuid import UUID

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

MOTOR_VEHICLE_CLASSES = {2, 3, 5, 7}
GRID_METERS = 0.03
APPEARANCE_ENDPOINT_WINDOW = 8
SAME_RAW_PREDICTION_ALLOWANCE_METERS = 1.0
SAME_RAW_PRIORITY_MAX_COST_DISADVANTAGE = 0.30
ALIGNED_PREDICTION_ALLOWANCE_METERS = 0.5
ALIGNED_VELOCITY_COSINE = 0.95
IMAGE_PREDICTION_MAX_ERROR_HEIGHTS = 0.60
IMAGE_DIRECT_MAX_DISTANCE_HEIGHTS = 1.50
CARLIST_DIRECTION_UP = 0
CARLIST_DIRECTION_DOWN = 1


@dataclass
class Tracklet:
    raw_id: int
    segment_id: int
    rows: list[tuple[object, ...]]
    class_id: int
    vehicle_group: str
    first_frame: int
    last_frame: int
    start: np.ndarray
    end: np.ndarray
    start_velocity: np.ndarray
    end_velocity: np.ndarray
    start_image: np.ndarray
    end_image: np.ndarray
    start_image_velocity: np.ndarray
    end_image_velocity: np.ndarray
    detected_observations: int
    start_mean_intensity: float
    end_mean_intensity: float
    start_rms_intensity: float
    end_rms_intensity: float
    start_median_area: float
    end_median_area: float
    range_cells: float


@dataclass(frozen=True)
class Match:
    predecessor: int
    successor: int
    cost: float


@dataclass(frozen=True)
class PostgresVerifyContext:
    run_id: UUID
    fps: float
    grid_meters: float
    aerial_height: int
    verify_attempt: int


def dominant_class(rows: list[tuple[object, ...]]) -> int:
    measured = [int(row[1]) for row in rows if float(row[6]) > 0.0]
    values = measured or [int(row[1]) for row in rows]
    return Counter(values).most_common(1)[0][0]


def vehicle_group(class_id: int) -> str:
    if class_id == 3:
        return "motorcycle"
    if class_id in (2, 5, 7):
        return "motor_vehicle"
    return "other"


def endpoint_velocity(
    rows: list[tuple[object, ...]],
    *,
    start: bool,
    coordinate_indices: tuple[int, int] = (9, 10),
    window: int = 12,
) -> np.ndarray:
    sample = rows[:window] if start else rows[-window:]
    if len(sample) < 3 or int(sample[-1][0]) == int(sample[0][0]):
        return np.zeros(2, dtype=float)
    frames = np.asarray([int(row[0]) for row in sample], dtype=float)
    frames -= frames[0]
    coordinates = np.asarray(
        [
            (float(row[coordinate_indices[0]]), float(row[coordinate_indices[1]]))
            for row in sample
        ],
        dtype=float,
    )
    design = np.column_stack((frames, np.ones_like(frames)))
    slopes = np.linalg.lstsq(design, coordinates, rcond=None)[0][0]
    return slopes.astype(float)


def endpoint_median(
    rows: list[tuple[object, ...]],
    index: int,
    *,
    start: bool,
    window: int = APPEARANCE_ENDPOINT_WINDOW,
) -> float:
    measured = [row for row in rows if float(row[6]) > 0.0]
    samples = measured or rows
    endpoint = samples[:window] if start else samples[-window:]
    return float(np.median([float(row[index]) for row in endpoint]))


def make_tracklet(
    raw_id: int,
    rows: list[tuple[object, ...]],
    segment_id: int = 0,
) -> Tracklet:
    rows.sort(key=lambda row: int(row[0]))
    coordinates = np.asarray(
        [(float(row[9]), float(row[10])) for row in rows], dtype=float
    )
    image_coordinates = np.asarray(
        [(float(row[7]), float(row[8])) for row in rows], dtype=float
    )
    class_id = dominant_class(rows)
    return Tracklet(
        raw_id=raw_id,
        segment_id=segment_id,
        rows=rows,
        class_id=class_id,
        vehicle_group=vehicle_group(class_id),
        first_frame=int(rows[0][0]),
        last_frame=int(rows[-1][0]),
        start=coordinates[0],
        end=coordinates[-1],
        start_velocity=endpoint_velocity(rows, start=True),
        end_velocity=endpoint_velocity(rows, start=False),
        start_image=image_coordinates[0],
        end_image=image_coordinates[-1],
        start_image_velocity=endpoint_velocity(
            rows, start=True, coordinate_indices=(7, 8)
        ),
        end_image_velocity=endpoint_velocity(
            rows, start=False, coordinate_indices=(7, 8)
        ),
        detected_observations=sum(float(row[6]) > 0.0 for row in rows),
        start_mean_intensity=endpoint_median(rows, 14, start=True),
        end_mean_intensity=endpoint_median(rows, 14, start=False),
        start_rms_intensity=endpoint_median(rows, 15, start=True),
        end_rms_intensity=endpoint_median(rows, 15, start=False),
        start_median_area=max(1.0, endpoint_median(rows, 13, start=True)),
        end_median_area=max(1.0, endpoint_median(rows, 13, start=False)),
        range_cells=float(
            max(np.ptp(coordinates[:, 0]), np.ptp(coordinates[:, 1]))
        ),
    )


def split_implausible_motion(
    rows: list[tuple[object, ...]],
    *,
    fps: float,
    maximum_speed_mps: float,
    grid_meters: float = GRID_METERS,
) -> list[list[tuple[object, ...]]]:
    """Split raw IDs at frame-to-frame teleports before any ID association."""
    ordered = sorted(rows, key=lambda row: int(row[0]))
    segments: list[list[tuple[object, ...]]] = [[ordered[0]]]
    for row in ordered[1:]:
        previous = segments[-1][-1]
        frame_delta = int(row[0]) - int(previous[0])
        distance_meters = math.hypot(
            float(row[9]) - float(previous[9]),
            float(row[10]) - float(previous[10]),
        ) * grid_meters
        speed = (
            distance_meters * fps / frame_delta
            if frame_delta > 0
            else float("inf")
        )
        if speed > maximum_speed_mps:
            segments.append([row])
        else:
            segments[-1].append(row)
    return segments


def build_tracklets(
    rows: list[tuple[object, ...]],
    *,
    fps: float,
    maximum_speed_mps: float,
    grid_meters: float = GRID_METERS,
) -> list[Tracklet]:
    if not rows:
        raise ValueError("tracking.carlist 沒有資料")
    grouped: dict[int, list[tuple[object, ...]]] = {}
    for row in rows:
        grouped.setdefault(int(row[16]), []).append(row)
    tracklets: list[Tracklet] = []
    for raw_id, values in grouped.items():
        for segment_id, segment in enumerate(
            split_implausible_motion(
                values,
                fps=fps,
                maximum_speed_mps=maximum_speed_mps,
                grid_meters=grid_meters,
            )
        ):
            tracklets.append(make_tracklet(raw_id, segment, segment_id))
    return tracklets


def direction_sign(velocity: np.ndarray) -> int:
    if abs(float(velocity[1])) < 2.0:
        return 0
    return 1 if velocity[1] > 0.0 else -1


def same_raw_continuation(first: Tracklet, second: Tracklet) -> bool:
    """Return whether two chronological pieces retain the tracker's raw ID."""
    return first.raw_id == second.raw_id and first.segment_id < second.segment_id


def image_space_continuation(
    first: Tracklet, second: Tracklet, *, gap: int, fps: float
) -> bool:
    """Use fixed-camera image motion when aerial coordinates are locally noisy."""
    if gap < 1 or gap > fps:
        return False
    first_row = first.rows[-1]
    second_row = second.rows[0]
    predicted_forward = first.end_image + first.end_image_velocity * gap
    predicted_backward = second.start_image - second.start_image_velocity * gap
    prediction_error = min(
        float(np.linalg.norm(second.start_image - predicted_forward)),
        float(np.linalg.norm(first.end_image - predicted_backward)),
    )
    direct_distance = float(np.linalg.norm(second.start_image - first.end_image))
    mean_height = max(
        1.0, (float(first_row[5]) + float(second_row[5])) / 2.0
    )
    area_ratio = max(float(first_row[13]), float(second_row[13]), 1.0) / max(
        min(float(first_row[13]), float(second_row[13])), 1.0
    )
    return (
        prediction_error / mean_height <= IMAGE_PREDICTION_MAX_ERROR_HEIGHTS
        and direct_distance / mean_height <= IMAGE_DIRECT_MAX_DISTANCE_HEIGHTS
        and area_ratio <= 3.0
    )


def match_cost(
    first: Tracklet,
    second: Tracklet,
    *,
    fps: float,
    max_gap_frames: int,
    aerial_height: int,
    grid_meters: float = GRID_METERS,
) -> float | None:
    gap = second.first_frame - first.last_frame
    if gap < 1 or gap > max_gap_frames:
        return None
    if (
        len(first.rows) < 2
        or len(second.rows) < 2
        or first.detected_observations < 2
        or second.detected_observations < 2
    ):
        return None
    if first.vehicle_group == "other" or first.vehicle_group != second.vehicle_group:
        return None
    image_continuation = image_space_continuation(
        first, second, gap=gap, fps=fps
    )

    # Tracks ending/starting at the calibrated longitudinal boundary represent
    # a legitimate exit/entry, not an interrupted vehicle in the scene.
    boundary_margin = 45.0
    if (
        first.end[1] <= boundary_margin
        or first.end[1] >= aerial_height - 1 - boundary_margin
        or second.start[1] <= boundary_margin
        or second.start[1] >= aerial_height - 1 - boundary_margin
    ):
        return None

    first_direction = direction_sign(first.end_velocity)
    second_direction = direction_sign(second.start_velocity)
    if (
        first_direction
        and second_direction
        and first_direction != second_direction
        and not image_continuation
    ):
        return None

    first_speed = float(np.linalg.norm(first.end_velocity))
    second_speed = float(np.linalg.norm(second.start_velocity))
    velocity_cosine: float | None = None
    if first_speed > 10.0 and second_speed > 10.0:
        velocity_cosine = float(
            np.dot(first.end_velocity, second.start_velocity)
            / (first_speed * second_speed)
        )
        if velocity_cosine < 0.50 and not image_continuation:
            return None

    predicted_forward = first.end + first.end_velocity * gap
    predicted_backward = second.start - second.start_velocity * gap
    forward_error = float(np.linalg.norm(second.start - predicted_forward))
    backward_error = float(np.linalg.norm(first.end - predicted_backward))
    prediction_error = min(forward_error, backward_error)
    direct_distance = float(np.linalg.norm(second.start - first.end))
    gap_seconds = gap / fps
    prediction_gate_meters = 2.0 + 0.45 * gap_seconds
    # A raw track is split from a single noisy world-coordinate step.  Retain
    # a narrow, identity-specific allowance so a borderline split can be
    # rejoined without weakening the gate between unrelated tracker IDs.
    if same_raw_continuation(first, second) and gap <= fps:
        prediction_gate_meters += SAME_RAW_PREDICTION_ALLOWANCE_METERS
    elif (
        velocity_cosine is not None
        and velocity_cosine >= ALIGNED_VELOCITY_COSINE
        and gap <= fps
    ):
        prediction_gate_meters += ALIGNED_PREDICTION_ALLOWANCE_METERS
    prediction_gate = prediction_gate_meters / grid_meters
    direct_gate = (
        3.0 + max(first_speed, second_speed) * gap * grid_meters * 1.5
    ) / grid_meters
    if (
        prediction_error > prediction_gate or direct_distance > direct_gate
    ) and not image_continuation:
        return None

    area_ratio = max(first.end_median_area, second.start_median_area) / min(
        first.end_median_area, second.start_median_area
    )
    mean_delta = abs(first.end_mean_intensity - second.start_mean_intensity)
    rms_delta = abs(first.end_rms_intensity - second.start_rms_intensity)
    if area_ratio > 4.0 or mean_delta > 45.0 or rms_delta > 45.0:
        return None

    effective_prediction_error = min(prediction_error, prediction_gate)
    effective_direct_distance = min(direct_distance, direct_gate)
    return (
        effective_prediction_error / max(prediction_gate, 1.0)
        + 0.35 * effective_direct_distance / max(direct_gate, 1.0)
        + 0.18 * math.log(area_ratio)
        + 0.12 * mean_delta / 45.0
        + 0.12 * rms_delta / 45.0
        + 0.08 * gap / max_gap_frames
    )


def select_unambiguous_matches(
    candidates: list[Match], tracklets: list[Tracklet]
) -> list[Match]:
    """Select one-to-one links, then reconsider candidates unblocked by them."""
    active = list(candidates)
    selected: list[Match] = []
    while active:
        by_predecessor: dict[int, list[Match]] = {}
        by_successor: dict[int, list[Match]] = {}
        for candidate in active:
            by_predecessor.setdefault(candidate.predecessor, []).append(candidate)
            by_successor.setdefault(candidate.successor, []).append(candidate)
        for values in (*by_predecessor.values(), *by_successor.values()):
            values.sort(key=lambda match: match.cost)

        selected_this_round: list[Match] = []
        for candidate in sorted(active, key=lambda match: match.cost):
            predecessor_options = by_predecessor[candidate.predecessor]
            successor_options = by_successor[candidate.successor]
            if (
                predecessor_options[0] != candidate
                or successor_options[0] != candidate
            ):
                continue
            # Segments carrying one raw ID are alternative pieces of the same
            # tracker identity, not distinct vehicles for ambiguity purposes.
            predecessor_alternative = next(
                (
                    option
                    for option in predecessor_options[1:]
                    if tracklets[option.successor].raw_id
                    != tracklets[candidate.successor].raw_id
                ),
                None,
            )
            successor_alternative = next(
                (
                    option
                    for option in successor_options[1:]
                    if tracklets[option.predecessor].raw_id
                    != tracklets[candidate.predecessor].raw_id
                ),
                None,
            )
            if (
                predecessor_alternative is not None
                and predecessor_alternative.cost - candidate.cost < 0.15
            ):
                continue
            if (
                successor_alternative is not None
                and successor_alternative.cost - candidate.cost < 0.15
            ):
                continue
            selected_this_round.append(candidate)

        if not selected_this_round:
            break
        selected.extend(selected_this_round)
        occupied_predecessors = {
            candidate.predecessor for candidate in selected_this_round
        }
        occupied_successors = {
            candidate.successor for candidate in selected_this_round
        }
        active = [
            candidate
            for candidate in active
            if candidate.predecessor not in occupied_predecessors
            and candidate.successor not in occupied_successors
        ]
    return selected


def find_matches(
    tracklets: list[Tracklet],
    *,
    fps: float,
    max_gap_frames: int,
    aerial_height: int,
    grid_meters: float = GRID_METERS,
) -> list[Match]:
    starts = sorted((track.first_frame, index) for index, track in enumerate(tracklets))
    start_frames = [item[0] for item in starts]
    candidates: list[Match] = []
    for predecessor, first in enumerate(tracklets):
        left = bisect_right(start_frames, first.last_frame)
        right = bisect_right(start_frames, first.last_frame + max_gap_frames)
        for _, successor in starts[left:right]:
            cost = match_cost(
                first,
                tracklets[successor],
                fps=fps,
                max_gap_frames=max_gap_frames,
                aerial_height=aerial_height,
                grid_meters=grid_meters,
            )
            if cost is not None:
                candidates.append(Match(predecessor, successor, cost))

    # First reconnect chronological segments that retain the raw tracker ID.
    # Prefer the nearest segment number so a short isolated outlier is skipped
    # without allowing a lower-cost track from a neighbouring vehicle to take
    # the association.  All ordinary direction, position and appearance gates
    # above still apply.
    all_by_predecessor: dict[int, list[Match]] = {}
    all_by_successor: dict[int, list[Match]] = {}
    for candidate in candidates:
        all_by_predecessor.setdefault(candidate.predecessor, []).append(candidate)
        all_by_successor.setdefault(candidate.successor, []).append(candidate)

    def has_clearly_better_different_raw(candidate: Match) -> bool:
        first = tracklets[candidate.predecessor]
        second = tracklets[candidate.successor]
        predecessor_competition = any(
            tracklets[option.successor].raw_id != second.raw_id
            and option.cost + SAME_RAW_PRIORITY_MAX_COST_DISADVANTAGE
            < candidate.cost
            for option in all_by_predecessor[candidate.predecessor]
        )
        successor_competition = any(
            tracklets[option.predecessor].raw_id != first.raw_id
            and option.cost + SAME_RAW_PRIORITY_MAX_COST_DISADVANTAGE
            < candidate.cost
            for option in all_by_successor[candidate.successor]
        )
        return predecessor_competition or successor_competition

    same_raw_candidates = []
    for candidate in candidates:
        if not same_raw_continuation(
            tracklets[candidate.predecessor], tracklets[candidate.successor]
        ):
            continue
        # A retained raw ID is strong evidence, but a tracker can switch from
        # one nearby vehicle to another.  Do not reserve the raw-ID edge when
        # a different identity is substantially more convincing at either end.
        if not has_clearly_better_different_raw(candidate):
            same_raw_candidates.append(candidate)
    same_raw_by_predecessor: dict[int, list[Match]] = {}
    same_raw_by_successor: dict[int, list[Match]] = {}
    for candidate in same_raw_candidates:
        same_raw_by_predecessor.setdefault(candidate.predecessor, []).append(candidate)
        same_raw_by_successor.setdefault(candidate.successor, []).append(candidate)

    def raw_sequence_key(candidate: Match) -> tuple[int, int, float]:
        first = tracklets[candidate.predecessor]
        second = tracklets[candidate.successor]
        return (
            second.segment_id - first.segment_id,
            second.first_frame - first.last_frame,
            candidate.cost,
        )

    for values in (
        *same_raw_by_predecessor.values(),
        *same_raw_by_successor.values(),
    ):
        values.sort(key=raw_sequence_key)
    selected: list[Match] = []
    for candidate in sorted(same_raw_candidates, key=raw_sequence_key):
        if (
            same_raw_by_predecessor[candidate.predecessor][0] == candidate
            and same_raw_by_successor[candidate.successor][0] == candidate
        ):
            selected.append(candidate)

    occupied_predecessors = {candidate.predecessor for candidate in selected}
    occupied_successors = {candidate.successor for candidate in selected}
    remaining_candidates = [
        candidate
        for candidate in candidates
        if candidate not in same_raw_candidates
        and candidate.predecessor not in occupied_predecessors
        and candidate.successor not in occupied_successors
    ]

    selected.extend(select_unambiguous_matches(remaining_candidates, tracklets))
    return selected


def build_chains(
    tracklets: list[Tracklet], matches: list[Match]
) -> tuple[list[list[int]], dict[int, Match]]:
    outgoing = {match.predecessor: match.successor for match in matches}
    incoming = {match.successor: match for match in matches}
    chains: list[list[int]] = []
    visited: set[int] = set()
    for index in sorted(
        range(len(tracklets)), key=lambda item: tracklets[item].first_frame
    ):
        if index in incoming or index in visited:
            continue
        chain: list[int] = []
        current = index
        while current not in visited:
            visited.add(current)
            chain.append(current)
            if current not in outgoing:
                break
            current = outgoing[current]
        chains.append(chain)
    for index in range(len(tracklets)):
        if index not in visited:
            chains.append([index])
    return chains, incoming


def interpolate_row(
    start: tuple[object, ...],
    end: tuple[object, ...],
    frame: int,
    normalized_id: int,
    class_id: int,
) -> tuple[object, ...]:
    start_frame = int(start[0])
    alpha = (frame - start_frame) / (int(end[0]) - start_frame)

    def value(index: int) -> float:
        return float(start[index]) + alpha * (float(end[index]) - float(start[index]))

    left = int(round(value(2)))
    top = int(round(value(3)))
    width = max(1, int(round(value(4))))
    height = max(1, int(round(value(5))))
    delta_y = float(end[10]) - float(start[10])
    direction = "" if abs(delta_y) < 2.0 else ("u" if delta_y < 0.0 else "d")
    return (
        frame,
        class_id,
        left,
        top,
        width,
        height,
        0.0,
        int(round(value(7))),
        int(round(value(8))),
        int(round(value(9))),
        int(round(value(10))),
        value(11),
        value(12),
        width * height,
        value(14),
        value(15),
        normalized_id,
        direction,
    )


def normalize_chain(
    chain: list[int],
    tracklets: list[Tracklet],
    normalized_id: int,
    *,
    max_gap_frames: int,
) -> tuple[list[tuple[object, ...]], list[tuple[int, int, int, int, int]]]:
    source_by_frame: dict[int, tuple[tuple[object, ...], int, int]] = {}
    class_votes: Counter[int] = Counter()
    for index in chain:
        track = tracklets[index]
        class_votes.update(
            int(row[1]) for row in track.rows if float(row[6]) > 0.0
        )
        for row in track.rows:
            frame = int(row[0])
            previous = source_by_frame.get(frame)
            if previous is None or float(row[6]) > float(previous[0][6]):
                source_by_frame[frame] = (row, track.raw_id, track.segment_id)
    class_id = class_votes.most_common(1)[0][0] if class_votes else tracklets[chain[0]].class_id

    normalized: list[tuple[object, ...]] = []
    sources: list[tuple[int, int, int, int, int]] = []
    measured = sorted(source_by_frame.items())
    for position, (frame, (row, raw_id, raw_segment)) in enumerate(measured):
        normalized_row = row[:1] + (class_id,) + row[2:16] + (normalized_id,) + row[17:]
        normalized.append(normalized_row)
        sources.append((frame, normalized_id, raw_id, raw_segment, 0))
        if position + 1 >= len(measured):
            continue
        next_frame, (next_row, _, _) = measured[position + 1]
        gap = next_frame - frame - 1
        if gap <= 0 or gap > max_gap_frames:
            continue
        for missing_frame in range(frame + 1, next_frame):
            normalized.append(
                interpolate_row(row, next_row, missing_frame, normalized_id, class_id)
            )
            sources.append(
                (missing_frame, normalized_id, raw_id, raw_segment, 1)
            )
    normalized.sort(key=lambda row: int(row[0]))
    sources.sort()
    return normalized, sources


def trajectory_metrics(
    rows: list[tuple[object, ...]],
    fps: float,
    *,
    grid_meters: float = GRID_METERS,
) -> dict[str, float]:
    coordinates = np.asarray(
        [(float(row[9]), float(row[10])) for row in rows], dtype=float
    )
    differences = np.diff(coordinates, axis=0)
    path_length = float(np.linalg.norm(differences, axis=1).sum()) * grid_meters
    displacement = float(np.linalg.norm(coordinates[-1] - coordinates[0])) * grid_meters
    coordinate_range = float(
        max(np.ptp(coordinates[:, 0]), np.ptp(coordinates[:, 1]))
    ) * grid_meters
    return {
        "duration_seconds": (int(rows[-1][0]) - int(rows[0][0])) / fps,
        "displacement_meters": displacement,
        "coordinate_range_meters": coordinate_range,
        "path_length_meters": path_length,
    }


def motion_eligibility_reasons(
    *,
    longitudinal_progress_meters: float,
    road_axis_length_meters: float,
    minimum_range_meters: float,
    minimum_road_fraction: float,
) -> list[str]:
    """Reject tracks that traverse less than the required road-axis fraction."""

    if longitudinal_progress_meters < 0 or road_axis_length_meters <= 0:
        raise ValueError("軌跡距離不可為負，且道路軸長必須為正值")
    if minimum_range_meters < 0 or not 0 < minimum_road_fraction <= 1:
        raise ValueError("移動門檻不可為負值")
    required_range_meters = max(
        minimum_range_meters,
        road_axis_length_meters * minimum_road_fraction,
    )
    reasons: list[str] = []
    if longitudinal_progress_meters < required_range_meters:
        reasons.append("insufficient_road_coverage")
    return reasons


def road_segment_y_motion_metrics(
    coordinates: np.ndarray,
    *,
    grid_meters: float,
    aerial_height: int,
    minimum_range_meters: float,
    minimum_road_fraction: float,
    endpoint_window: int = 5,
) -> dict[str, object]:
    """Measure robust ordered Y progress; X remains lateral QA only."""

    if coordinates.ndim != 2 or coordinates.shape[1] != 2:
        raise ValueError("道路軌跡座標必須是 Nx2 array")
    if grid_meters <= 0 or aerial_height <= 0:
        raise ValueError("grid_meters 與 aerial_height 必須為正值")
    if endpoint_window < 1:
        raise ValueError("endpoint_window 必須至少為 1")
    motion_eligibility_reasons(
        longitudinal_progress_meters=0.0,
        road_axis_length_meters=aerial_height * grid_meters,
        minimum_range_meters=minimum_range_meters,
        minimum_road_fraction=minimum_road_fraction,
    )
    detected_count = int(coordinates.shape[0])
    if detected_count:
        window = min(endpoint_window, max(1, detected_count // 2))
        start_x = float(np.median(coordinates[:window, 0]))
        start_y = float(np.median(coordinates[:window, 1]))
        end_x = float(np.median(coordinates[-window:, 0]))
        end_y = float(np.median(coordinates[-window:, 1]))
        x_range_meters = float(np.ptp(coordinates[:, 0])) * grid_meters
        y_range_meters = float(np.ptp(coordinates[:, 1])) * grid_meters
    else:
        window = 0
        start_x = start_y = end_x = end_y = 0.0
        x_range_meters = y_range_meters = 0.0
    signed_progress_meters = (end_y - start_y) * grid_meters
    longitudinal_progress_meters = abs(signed_progress_meters)
    road_axis_length_meters = aerial_height * grid_meters
    required_range_meters = max(
        minimum_range_meters,
        road_axis_length_meters * minimum_road_fraction,
    )
    return {
        "motion_axis": "y",
        "road_axis_length_meters": road_axis_length_meters,
        "minimum_road_fraction": minimum_road_fraction,
        "required_range_meters": required_range_meters,
        "longitudinal_progress_meters": longitudinal_progress_meters,
        "signed_longitudinal_progress_meters": signed_progress_meters,
        "travel_direction": (
            "positive_y" if signed_progress_meters > 0
            else "negative_y" if signed_progress_meters < 0
            else "stationary"
        ),
        "detected_observations_used": detected_count,
        "endpoint_window": window,
        "start_y_median_meters": start_y * grid_meters,
        "end_y_median_meters": end_y * grid_meters,
        "lateral_endpoint_shift_meters_qa_only": (end_x - start_x) * grid_meters,
        "x_range_meters_qa_only": x_range_meters,
        "y_range_meters_qa_only": y_range_meters,
    }


def _connect_postgres(dsn: str, password: str | None = None):
    keyword_arguments = {"password": password} if password is not None else {}
    return psycopg.connect(dsn, **keyword_arguments)


def prepare_postgres_verify(
    dsn: str,
    run_id: UUID,
    *,
    password: str | None = None,
    dry_run: bool = False,
) -> PostgresVerifyContext:
    """Validate source data and optionally start a verify run stage."""
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run.status, video.fps, calibration.grid_meters,
                       calibration.aerial_grid_height,
                       track_stage.status
                FROM core.processing_run AS run
                JOIN core.video_asset AS video ON video.project_id = run.project_id
                JOIN core.calibration_version AS calibration
                  ON calibration.id = run.calibration_id
                LEFT JOIN core.run_stage AS track_stage
                  ON track_stage.run_id = run.id
                 AND track_stage.name = 'track_oc'
                 AND track_stage.attempt = (
                     SELECT max(stage_attempt.attempt)
                     FROM core.run_stage AS stage_attempt
                     WHERE stage_attempt.run_id = run.id
                       AND stage_attempt.name = 'track_oc'
                 )
                WHERE run.id = %s
                FOR UPDATE OF run
                """,
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError(
                    f"processing_run 不存在或缺少 video/calibration: {run_id}"
                )
            run_status, fps, grid_meters, aerial_height_value, track_status = row
            if run_status != "processing":
                raise ValueError(
                    f"processing_run {run_id} 必須是 processing，目前是 {run_status}"
                )
            if track_status != "succeeded":
                raise ValueError(
                    f"processing_run {run_id} 的 track_oc stage 尚未 succeeded"
                )
            if fps is None or float(fps) <= 0.0:
                raise ValueError(f"processing_run {run_id} 缺少有效影片 FPS")
            if grid_meters is None or float(grid_meters) <= 0.0:
                raise ValueError(f"processing_run {run_id} 缺少 grid_meters")
            if aerial_height_value is None or int(aerial_height_value) <= 0:
                raise ValueError(f"processing_run {run_id} 缺少 aerial_grid_height")
            cursor.execute(
                "SELECT count(*) FROM tracking.carlist WHERE run_id = %s",
                (run_id,),
            )
            raw_rows = int(cursor.fetchone()[0])
            if not raw_rows:
                raise ValueError(f"processing_run {run_id} 沒有 carlist observations")
            cursor.execute(
                """
                SELECT
                    (SELECT count(*) FROM tracking.normalized_track
                     WHERE run_id = %s),
                    (SELECT count(*) FROM tracking.track_identity_map
                     WHERE run_id = %s)
                """,
                (run_id, run_id),
            )
            existing = tuple(int(value) for value in cursor.fetchone())
            if any(existing):
                raise ValueError(
                    f"processing_run {run_id} 已有 normalized/audit 資料: {existing}"
                )
            cursor.execute(
                """
                SELECT COALESCE(max(attempt), 0),
                       count(*) FILTER (WHERE status IN ('running', 'succeeded'))
                FROM core.run_stage
                WHERE run_id = %s AND name = 'verify'
                """,
                (run_id,),
            )
            previous_attempt, active_attempts = cursor.fetchone()
            if int(active_attempts):
                raise ValueError(
                    f"processing_run {run_id} 已有 running/succeeded verify stage"
                )
            verify_attempt = int(previous_attempt) + 1
            if not dry_run:
                cursor.execute(
                    """
                    INSERT INTO core.run_stage
                        (run_id, name, sequence, attempt, status, started_at)
                    VALUES (%s, 'verify', 1, %s, 'running', now())
                    """,
                    (run_id, verify_attempt),
                )
    return PostgresVerifyContext(
        run_id=run_id,
        fps=float(fps),
        grid_meters=float(grid_meters),
        aerial_height=int(aerial_height_value),
        verify_attempt=verify_attempt,
    )


def load_postgres_raw_rows(
    dsn: str,
    context: PostgresVerifyContext,
    *,
    password: str | None = None,
) -> list[tuple[object, ...]]:
    """Reconstruct the legacy row shape used by the verified algorithm."""
    with _connect_postgres(dsn, password) as connection:
        records = connection.execute(
            """
            SELECT frameid, classid, confidence,
                   bbox_left, bbox_top, bbox_left+bbox_width, bbox_top+bbox_height,
                   bottom_center_x_px, bottom_center_y_px,
                   bottom_center_x_m, bottom_center_y_m,
                   latitude, longitude, raw_track_id
            FROM tracking.carlist
            WHERE run_id = %s
            ORDER BY raw_track_id, frameid
            """,
            (context.run_id,),
        ).fetchall()
    rows: list[tuple[object, ...]] = []
    for record in records:
        (
            frame,
            class_id,
            confidence,
            bbox_x1,
            bbox_y1,
            bbox_x2,
            bbox_y2,
            image_x,
            image_y,
            aerial_x_m,
            aerial_y_m,
            latitude,
            longitude,
            raw_track_id,
        ) = record
        details: dict[str, object] = {}
        left = int(round(float(bbox_x1)))
        top = int(round(float(bbox_y1)))
        width = max(1, int(round(float(bbox_x2) - float(bbox_x1))))
        height = max(1, int(round(float(bbox_y2) - float(bbox_y1))))
        aerial_grid_x = details.get("aerial_grid_x")
        aerial_grid_y = details.get("aerial_grid_y")
        if aerial_grid_x is None and aerial_x_m is not None:
            aerial_grid_x = round(float(aerial_x_m) / context.grid_meters)
        if aerial_grid_y is None and aerial_y_m is not None:
            aerial_grid_y = round(float(aerial_y_m) / context.grid_meters)
        rows.append(
            (
                int(frame),
                int(class_id) if class_id is not None else -1,
                left,
                top,
                width,
                height,
                float(confidence) if confidence is not None else 0.0,
                int(round(float(image_x))) if image_x is not None else 0,
                int(round(float(image_y))) if image_y is not None else 0,
                int(aerial_grid_x) if aerial_grid_x is not None else 0,
                int(aerial_grid_y) if aerial_grid_y is not None else 0,
                float(latitude) if latitude is not None else 0.0,
                float(longitude) if longitude is not None else 0.0,
                int(details.get("bbox_area_px", width * height)),
                float(details.get("pixel_mean", 0.0)),
                float(details.get("pixel_rms", 0.0)),
                int(raw_track_id),
                str(details.get("direction", "")),
            )
        )
    return rows


def postgres_identity_decision(action: str, raw_segment_count: int) -> str:
    if action == "rejected":
        return "rejected"
    if action == "merged":
        return "merged"
    return "split" if raw_segment_count > 1 else "kept"


def _geographic_position(row: tuple[object, ...]) -> str | None:
    latitude = float(row[11])
    longitude = float(row[12])
    if not np.isfinite(latitude) or not np.isfinite(longitude):
        return None
    if latitude == 0.0 and longitude == 0.0:
        return None
    return f"SRID=4326;POINT({longitude:.15g} {latitude:.15g})"


def vehicle_direction_codes(
    samples: Iterable[tuple[int, int, float | None]],
) -> dict[int, int | None]:
    """Classify whole verified tracks: 0 = decreasing Y, 1 = increasing Y.

    Samples contain (verified vehicle ID, frame, calibrated Y in metres).
    Every fragment and interpolated observation shares its vehicle's direction.
    Missing positions or zero net Y displacement leave direction unknown.
    """
    directions: dict[int, int | None] = {}
    endpoints: dict[int, tuple[tuple[int, float], tuple[int, float]]] = {}
    for vehicle_id, frame, y in samples:
        if vehicle_id < 0:
            continue
        directions.setdefault(vehicle_id, None)
        if y is None or not math.isfinite(y):
            continue
        point = (frame, y)
        first, last = endpoints.get(vehicle_id, (point, point))
        endpoints[vehicle_id] = (
            point if frame < first[0] else first,
            point if frame > last[0] else last,
        )
    for vehicle_id, (first, last) in endpoints.items():
        delta_y = last[1] - first[1]
        if not math.isclose(delta_y, 0.0, abs_tol=1e-9):
            directions[vehicle_id] = (
                CARLIST_DIRECTION_UP if delta_y < 0 else CARLIST_DIRECTION_DOWN
            )
    return directions


def write_postgres_verified_tables(
    dsn: str,
    context: PostgresVerifyContext,
    rows: list[tuple[object, ...]],
    sources: list[tuple[int, int, int, int, int]],
    mappings: list[tuple[object, ...]],
    tracks: list[tuple[object, ...]],
    metadata: dict[str, object],
    *,
    password: str | None = None,
) -> None:
    source_by_sample = {
        (int(source[0]), int(source[1])): source for source in sources
    }
    mapping_by_segment = {
        (int(mapping[0]), int(mapping[1])): mapping for mapping in mappings
    }
    segment_counts = Counter(int(mapping[0]) for mapping in mappings)
    directions = vehicle_direction_codes(
        (int(row[16]), int(row[0]), float(row[10]) * context.grid_meters)
        for row in rows
    )
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM core.processing_run WHERE id = %s FOR UPDATE",
                (context.run_id,),
            )
            run_status = cursor.fetchone()
            if run_status is None or run_status[0] != "processing":
                raise ValueError(
                    f"processing_run {context.run_id} 不是可寫入的 processing 狀態"
                )
            with cursor.copy(
                """
                COPY tracking.normalized_track (
                    run_id, vehicle_id, class_id, first_frame, last_frame,
                    observation_count, detected_observations,
                    interpolated_observations, duration_seconds,
                    displacement_meters, path_length_meters,
                    source_track_count, quality_score, quality_flags,
                    unusable_reason
                ) FROM STDIN
                """
            ) as copy:
                for track in tracks:
                    copy.write_row(
                        (
                            context.run_id,
                            int(track[0]),
                            int(track[1]),
                            int(track[2]),
                            int(track[3]),
                            int(track[4]),
                            int(track[5]),
                            int(track[6]),
                            float(track[7]),
                            float(track[8]),
                            float(track[10]),
                            int(track[11]),
                            float(track[12]),
                            Jsonb([]),
                            None,
                        )
                    )
            cursor.execute(
                "UPDATE tracking.carlist SET flag=-1,direction=NULL WHERE run_id=%s",
                (context.run_id,),
            )
            for row in rows:
                key = (int(row[0]), int(row[16]))
                source = source_by_sample[key]
                mapping = mapping_by_segment[(int(source[2]), int(source[3]))]
                synthetic = bool(source[4]) or float(row[6]) <= 0.0
                source_kind = "interpolated" if synthetic else (
                    "merged" if mapping[5] == "merged" else "detected"
                )
                cursor.execute(
                    """
                    UPDATE tracking.carlist
                    SET flag=%s,direction=%s,source_kind=%s,classid=%s,
                        bottom_center_x_m=%s,bottom_center_y_m=%s
                    WHERE run_id=%s AND raw_track_id=%s AND frameid=%s
                    """,
                    (int(row[16]), directions[int(row[16])], source_kind, int(row[1]),
                     float(row[9]) * context.grid_meters,
                     float(row[10]) * context.grid_meters,
                     context.run_id, int(source[2]), int(row[0])),
                )
                if cursor.rowcount != 1:
                    cursor.execute(
                        """
                        INSERT INTO tracking.carlist
                          (run_id,frameid,image_time_seconds,classid,confidence,
                           bottom_center_x_px,bottom_center_y_px,bottom_center_x_m,bottom_center_y_m,
                           latitude,longitude,raw_track_id,flag,direction,source_kind)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (context.run_id,int(row[0]),int(row[0]) / context.fps,int(row[1]),float(row[6]),
                         float(row[7]),float(row[8]),float(row[9]) * context.grid_meters,
                         float(row[10]) * context.grid_meters,float(row[11]),float(row[12]),
                         int(source[2]),int(row[16]),directions[int(row[16])],source_kind),
                    )
            with cursor.copy(
                """
                COPY tracking.track_identity_map (
                    run_id, raw_track_id, raw_segment_id, vehicle_id,
                    predecessor_raw_track_id, decision, match_cost,
                    reason, metadata
                ) FROM STDIN
                """
            ) as copy:
                for mapping in mappings:
                    raw_id = int(mapping[0])
                    action = str(mapping[5])
                    copy.write_row(
                        (
                            context.run_id,
                            raw_id,
                            str(mapping[1]),
                            int(mapping[4]) if mapping[4] is not None else None,
                            (
                                int(mapping[6])
                                if mapping[6] is not None
                                else None
                            ),
                            postgres_identity_decision(
                                action, segment_counts[raw_id]
                            ),
                            float(mapping[8]) if mapping[8] is not None else None,
                            str(mapping[9]) or None,
                            Jsonb(
                                {
                                    "first_frame": int(mapping[2]),
                                    "last_frame": int(mapping[3]),
                                    "predecessor_raw_segment_id": (
                                        str(mapping[7])
                                        if mapping[7] is not None
                                        else None
                                    ),
                                    "legacy_action": action,
                                    **(
                                        dict(mapping[10])
                                        if len(mapping) > 10
                                        else {}
                                    ),
                                }
                            ),
                        )
                    )
            cursor.execute(
                """
                SELECT
                    (SELECT count(*) FROM tracking.normalized_track
                     WHERE run_id = %s),
                    (SELECT count(*) FROM tracking.track_identity_map
                     WHERE run_id = %s)
                """,
                (context.run_id,) * 2,
            )
            actual_counts = tuple(int(value) for value in cursor.fetchone())
            expected_counts = (len(tracks), len(mappings))
            if actual_counts != expected_counts:
                raise RuntimeError(
                    f"PostgreSQL verify 筆數不符: expected={expected_counts}, "
                    f"actual={actual_counts}"
                )
            cursor.execute(
                """
                UPDATE core.run_stage
                SET status = 'succeeded', finished_at = now(),
                    quality_summary = %s
                WHERE run_id = %s AND name = 'verify' AND attempt = %s
                  AND status = 'running'
                """,
                (Jsonb(metadata), context.run_id, context.verify_attempt),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(
                    f"processing_run {context.run_id} 缺少 running verify stage "
                    f"attempt {context.verify_attempt}"
                )
            cursor.execute(
                """
                UPDATE core.processing_run
                SET parameters = parameters || %s
                WHERE id = %s
                """,
                (Jsonb({"verify": metadata}), context.run_id),
            )


def mark_postgres_verify_failed(
    dsn: str,
    context: PostgresVerifyContext,
    error: BaseException,
    *,
    password: str | None = None,
) -> None:
    summary = str(error).strip()[:2000] or type(error).__name__
    with _connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE core.run_stage
                SET status = 'failed', finished_at = now(), error = %s
                WHERE run_id = %s AND name = 'verify' AND attempt = %s
                  AND status = 'running'
                """,
                (
                    Jsonb({"message": summary, "type": type(error).__name__}),
                    context.run_id,
                    context.verify_attempt,
                ),
            )
            cursor.execute(
                """
                UPDATE core.processing_run
                SET status = 'failed', finished_at = now(), error_summary = %s
                WHERE id = %s
                  AND EXISTS (
                      SELECT 1 FROM core.run_stage
                      WHERE run_id = %s AND name = 'verify'
                        AND attempt = %s AND status = 'failed'
                  )
                """,
                (
                    summary,
                    context.run_id,
                    context.run_id,
                    context.verify_attempt,
                ),
            )


def verify(
    dsn: str,
    run_id: UUID,
    *,
    password: str | None = None,
    max_gap_seconds: float = 4.0,
    minimum_observations: int = 6,
    minimum_detected: int = 3,
    minimum_range_meters: float = 0.0,
    minimum_road_fraction: float = 0.25,
    motion_endpoint_window: int = 5,
    maximum_instantaneous_speed_mps: float = 30.0,
    dry_run: bool = False,
) -> dict[str, object]:
    context = prepare_postgres_verify(
        dsn, run_id, password=password, dry_run=dry_run
    )
    try:
        fps = context.fps
        max_gap_frames = max(1, int(round(max_gap_seconds * fps)))
        raw_rows = load_postgres_raw_rows(dsn, context, password=password)
        tracklets = build_tracklets(
            raw_rows,
            fps=fps,
            maximum_speed_mps=maximum_instantaneous_speed_mps,
            grid_meters=context.grid_meters,
        )
        matches = find_matches(
            tracklets,
            fps=fps,
            max_gap_frames=max_gap_frames,
            aerial_height=context.aerial_height,
            grid_meters=context.grid_meters,
        )
        chains, incoming = build_chains(tracklets, matches)

        output_rows: list[tuple[object, ...]] = []
        output_sources: list[tuple[int, int, int, int, int]] = []
        mappings_by_raw: dict[tuple[int, int], tuple[object, ...]] = {}
        output_tracks: list[tuple[object, ...]] = []
        normalized_id = 0
        rejected = 0
        rejection_reasons: Counter[str] = Counter()
        merged_tracklets = 0
        for chain in sorted(
            chains,
            key=lambda value: min(
                tracklets[index].first_frame for index in value
            ),
        ):
            group = tracklets[chain[0]].vehicle_group
            detected = sum(
                tracklets[index].detected_observations for index in chain
            )
            source_rows = sum(len(tracklets[index].rows) for index in chain)
            measured_by_frame: dict[int, tuple[object, ...]] = {}
            for index in chain:
                for row in tracklets[index].rows:
                    if float(row[6]) <= 0.0:
                        continue
                    frame = int(row[0])
                    previous = measured_by_frame.get(frame)
                    if previous is None or float(row[6]) > float(previous[6]):
                        measured_by_frame[frame] = row
            coordinates = np.asarray(
                [
                    (float(row[9]), float(row[10]))
                    for _, row in sorted(measured_by_frame.items())
                ],
                dtype=float,
            ).reshape(-1, 2)
            motion_audit = road_segment_y_motion_metrics(
                coordinates,
                grid_meters=context.grid_meters,
                aerial_height=context.aerial_height,
                minimum_range_meters=minimum_range_meters,
                minimum_road_fraction=minimum_road_fraction,
                endpoint_window=motion_endpoint_window,
            )
            range_meters = float(motion_audit["longitudinal_progress_meters"])
            road_axis_length_meters = float(motion_audit["road_axis_length_meters"])
            first_frame = min(tracklets[index].first_frame for index in chain)
            last_frame = max(tracklets[index].last_frame for index in chain)
            duration_seconds = (last_frame - first_frame) / fps
            range_rate_mps = (
                range_meters / duration_seconds
                if duration_seconds > 0
                else 0.0
            )
            reasons: list[str] = []
            if group not in ("motor_vehicle", "motorcycle"):
                reasons.append("not_motor_vehicle")
            if source_rows < minimum_observations:
                reasons.append("too_few_observations")
            if detected < minimum_detected:
                reasons.append("too_few_detected_observations")
            reasons.extend(
                motion_eligibility_reasons(
                    longitudinal_progress_meters=range_meters,
                    road_axis_length_meters=road_axis_length_meters,
                    minimum_range_meters=minimum_range_meters,
                    minimum_road_fraction=minimum_road_fraction,
                )
            )
            motion_audit.update(
                {
                    "duration_seconds": duration_seconds,
                    "longitudinal_progress_rate_mps_qa_only": range_rate_mps,
                }
            )
            if reasons:
                rejected += len(chain)
                rejection_reasons.update({reason: len(chain) for reason in reasons})
                for index in chain:
                    track = tracklets[index]
                    mappings_by_raw[(track.raw_id, track.segment_id)] = (
                        track.raw_id,
                        track.segment_id,
                        track.first_frame,
                        track.last_frame,
                        None,
                        "rejected",
                        None,
                        None,
                        None,
                        ",".join(reasons),
                        motion_audit,
                    )
                continue

            normalized_id += 1
            normalized_rows, sources = normalize_chain(
                chain,
                tracklets,
                normalized_id,
                max_gap_frames=max_gap_frames,
            )
            metrics = trajectory_metrics(
                normalized_rows, fps, grid_meters=context.grid_meters
            )
            output_rows.extend(normalized_rows)
            output_sources.extend(sources)
            merged_tracklets += max(0, len(chain) - 1)
            detected_rows = sum(float(row[6]) > 0.0 for row in normalized_rows)
            interpolated_rows = len(normalized_rows) - detected_rows
            quality = min(1.0, detected_rows / 20.0) * min(
                1.0, range_meters / 10.0
            )
            class_id = int(normalized_rows[0][1])
            output_tracks.append(
                (
                    normalized_id,
                    class_id,
                    int(normalized_rows[0][0]),
                    int(normalized_rows[-1][0]),
                    len(normalized_rows),
                    detected_rows,
                    interpolated_rows,
                    metrics["duration_seconds"],
                    metrics["displacement_meters"],
                    metrics["coordinate_range_meters"],
                    metrics["path_length_meters"],
                    len(chain),
                    quality,
                )
            )
            for position, index in enumerate(chain):
                track = tracklets[index]
                match = incoming.get(index)
                predecessor_raw = (
                    tracklets[match.predecessor].raw_id
                    if match is not None
                    else None
                )
                predecessor_segment = (
                    tracklets[match.predecessor].segment_id
                    if match is not None
                    else None
                )
                mappings_by_raw[(track.raw_id, track.segment_id)] = (
                    track.raw_id,
                    track.segment_id,
                    track.first_frame,
                    track.last_frame,
                    normalized_id,
                    "merged" if position > 0 else "accepted",
                    predecessor_raw,
                    predecessor_segment,
                    match.cost if match is not None else None,
                    "",
                    motion_audit,
                )

        output_rows.sort(key=lambda row: (int(row[0]), int(row[16])))
        output_sources.sort()
        mappings = [
            mappings_by_raw[(track.raw_id, track.segment_id)]
            for track in tracklets
        ]
        raw_ids = len({track.raw_id for track in tracklets})
        metadata: dict[str, object] = {
            "run_id": str(context.run_id),
            "source_table": "tracking.carlist",
        "output_tables": [
            "tracking.normalized_track",
            "tracking.track_identity_map",
        ],
            "fps": fps,
            "grid_meters": context.grid_meters,
            "max_gap_seconds": max_gap_seconds,
            "max_gap_frames": max_gap_frames,
            "minimum_observations": minimum_observations,
            "minimum_detected_observations": minimum_detected,
            "minimum_range_meters": minimum_range_meters,
            "minimum_road_fraction": minimum_road_fraction,
            "motion_endpoint_window": motion_endpoint_window,
            "aerial_height_meters": context.aerial_height * context.grid_meters,
            "road_segment_motion_axis": "y",
            "road_segment_eligibility_policy": "road-segment-y-quarter-v1",
            "maximum_instantaneous_speed_mps": (
                maximum_instantaneous_speed_mps
            ),
            "appearance_endpoint_window": APPEARANCE_ENDPOINT_WINDOW,
            "same_raw_prediction_allowance_meters": (
                SAME_RAW_PREDICTION_ALLOWANCE_METERS
            ),
            "same_raw_priority_max_cost_disadvantage": (
                SAME_RAW_PRIORITY_MAX_COST_DISADVANTAGE
            ),
            "aligned_prediction_allowance_meters": (
                ALIGNED_PREDICTION_ALLOWANCE_METERS
            ),
            "aligned_velocity_cosine": ALIGNED_VELOCITY_COSINE,
            "image_prediction_max_error_heights": (
                IMAGE_PREDICTION_MAX_ERROR_HEIGHTS
            ),
            "image_direct_max_distance_heights": (
                IMAGE_DIRECT_MAX_DISTANCE_HEIGHTS
            ),
            "same_raw_matching_priority": True,
            "raw_rows": len(raw_rows),
            "raw_ids": raw_ids,
            "raw_tracklets": len(tracklets),
            "teleport_splits": len(tracklets) - raw_ids,
            "candidate_matches_selected": len(matches),
            "accepted_vehicles": normalized_id,
            "accepted_rows": len(output_rows),
            "rejected_tracklets": rejected,
            "rejected_tracklets_by_reason": dict(sorted(rejection_reasons.items())),
            "merged_tracklets": merged_tracklets,
            "coordinate_system": (
                "PostgreSQL aerial meters; normalized from calibrated aerial grid"
            ),
            "time_system": "time_seconds=frame_number/fps",
        }
        if not dry_run:
            write_postgres_verified_tables(
                dsn,
                context,
                output_rows,
                output_sources,
                mappings,
                output_tracks,
                metadata,
                password=password,
            )
        return metadata
    except BaseException as error:
        if not dry_run:
            try:
                mark_postgres_verify_failed(
                    dsn, context, error, password=password
                )
            except Exception as marker_error:
                error.add_note(f"無法標記 verify stage 失敗: {marker_error}")
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "驗證 PostgreSQL raw tracks、合併斷軌並寫入 normalized/audit tables"
        )
    )
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("SSAS_DATABASE_DSN"),
        help="PostgreSQL DSN；也可用 SSAS_DATABASE_DSN",
    )
    parser.add_argument(
        "--prompt-postgres-password",
        action="store_true",
        help="以隱藏輸入方式讀取 PostgreSQL 密碼",
    )
    parser.add_argument("--max-gap-seconds", type=float, default=4.0)
    parser.add_argument("--minimum-observations", type=int, default=6)
    parser.add_argument("--minimum-detected", type=int, default=3)
    parser.add_argument(
        "--minimum-range-meters",
        type=float,
        default=0.0,
        help="相容用絕對下限；路段預設只採 Y 軸路長比例",
    )
    parser.add_argument("--minimum-road-fraction", type=float, default=0.25)
    parser.add_argument("--motion-endpoint-window", type=int, default=5)
    parser.add_argument(
        "--maximum-instantaneous-speed-mps", type=float, default=30.0
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        if not arguments.postgres_dsn:
            raise ValueError(
                "請提供 --postgres-dsn 或設定 SSAS_DATABASE_DSN"
            )
        if arguments.max_gap_seconds <= 0.0:
            raise ValueError("--max-gap-seconds 必須大於 0")
        if arguments.minimum_observations < 2 or arguments.minimum_detected < 1:
            raise ValueError("observation 門檻無效")
        if arguments.minimum_range_meters < 0.0:
            raise ValueError("--minimum-range-meters 不可小於 0")
        if not 0 < arguments.minimum_road_fraction <= 1:
            raise ValueError("--minimum-road-fraction 必須在 (0,1]")
        if arguments.motion_endpoint_window < 1:
            raise ValueError("--motion-endpoint-window 必須至少為 1")
        if arguments.maximum_instantaneous_speed_mps <= 0.0:
            raise ValueError("--maximum-instantaneous-speed-mps 必須大於 0")
        password = (
            getpass.getpass("PostgreSQL password: ")
            if arguments.prompt_postgres_password
            else None
        )
        result = verify(
            arguments.postgres_dsn,
            arguments.run_id,
            password=password,
            max_gap_seconds=arguments.max_gap_seconds,
            minimum_observations=arguments.minimum_observations,
            minimum_detected=arguments.minimum_detected,
            minimum_range_meters=arguments.minimum_range_meters,
            minimum_road_fraction=arguments.minimum_road_fraction,
            motion_endpoint_window=arguments.motion_endpoint_window,
            maximum_instantaneous_speed_mps=arguments.maximum_instantaneous_speed_mps,
            dry_run=arguments.dry_run,
        )
    except (OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if arguments.dry_run:
        print("dry-run：資料庫未修改")
    else:
        print(
            f"已寫入 PostgreSQL normalized/audit tables: run_id={arguments.run_id}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
