#!/usr/bin/env python3
"""Export tracked aerial vehicles as SUMO FCD trajectories and route skeletons."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import statistics
import sys
from typing import TYPE_CHECKING, Iterable, Sequence
from xml.sax.saxutils import quoteattr

import numpy as np

if TYPE_CHECKING:
    from geocord import CameraRegistration, RoadTransformation


@dataclass(frozen=True)
class Observation:
    frame: int
    stable_id: int
    class_id: int
    aerial_x: float
    aerial_y: float


@dataclass(frozen=True)
class Lane:
    edge_id: str
    lane_id: str
    index: int
    width: float
    shape: tuple[tuple[float, float], ...]

    @property
    def length(self) -> float:
        return sum(
            math.hypot(x2 - x1, y2 - y1)
            for (x1, y1), (x2, y2) in zip(self.shape, self.shape[1:])
        )


VEHICLE_TYPES = {
    2: "passenger",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

VEHICLE_LENGTHS = {
    "passenger": 4.5,
    "motorcycle": 2.1,
    "bus": 12.0,
    "truck": 8.0,
}


def read_type_overrides(path: Path | None) -> dict[int, str]:
    if path is None:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("vehicle type overrides 必須是 JSON object")
    result: dict[int, str] = {}
    for stable_id, vehicle_type in raw.items():
        numeric_id = int(stable_id)
        if vehicle_type not in VEHICLE_LENGTHS:
            raise ValueError(f"ID {stable_id} 的 vehicle type 無效: {vehicle_type}")
        result[numeric_id] = str(vehicle_type)
    return result


def front_bumper_point(
    observation: Observation,
    *,
    aerial_height: int,
    grid_meters: float,
    edge_id: str,
    up_edge: str,
    vehicle_type: str,
) -> tuple[float, float]:
    """Convert the image-ground anchor to SUMO's front-bumper reference."""
    x = observation.aerial_x * grid_meters
    y = (aerial_height - 1 - observation.aerial_y) * grid_meters
    if edge_id == up_edge:
        y += VEHICLE_LENGTHS[vehicle_type]
    return x, y


def quote_identifier(identifier: str) -> str:
    if not identifier:
        raise ValueError("資料表名稱不可為空")
    return '"' + identifier.replace('"', '""') + '"'


def register_image_point(
    x: float,
    y: float,
    frame: int,
    registration: CameraRegistration | None,
) -> tuple[float, float]:
    if registration is None:
        return x, y
    matrix = registration.matrix_for_frame(frame)
    denominator = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2]
    if abs(denominator) < 1e-12:
        raise ValueError(f"frame {frame} 的 camera registration 投影無效")
    return (
        (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / denominator,
        (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / denominator,
    )


def read_observations(
    database: Path,
    table: str,
    *,
    anchor: str = "bottom-center",
    transformation: RoadTransformation | None = None,
    registration: CameraRegistration | None = None,
) -> list[Observation]:
    import sqlite3

    if not database.is_file():
        raise FileNotFoundError(f"找不到案例資料庫: {database}")
    if anchor not in ("box-center", "bottom-center"):
        raise ValueError(f"不支援的車輛定位點: {anchor}")
    if anchor == "box-center" and transformation is None:
        raise ValueError("box-center 轉換需要 RoadTransformation")
    quoted_table = quote_identifier(table)
    required = {"id", "flag", "classid"}
    if anchor == "box-center":
        required.update(("left", "top", "width", "height"))
    else:
        required.update(("aer_x", "aer_y"))
    with sqlite3.connect(database) as connection:
        columns = {
            str(row[1])
            for row in connection.execute(f"PRAGMA table_info({quoted_table})")
        }
        if not columns:
            raise ValueError(f"找不到資料表: {table}")
        missing = required - columns
        if missing:
            raise ValueError(f"{table} 缺少欄位: {', '.join(sorted(missing))}")
        if anchor == "box-center":
            rows = connection.execute(
                f"SELECT id,flag,classid,left,top,width,height FROM {quoted_table} "
                "WHERE flag>0 ORDER BY id,flag"
            ).fetchall()
        else:
            rows = connection.execute(
                f"SELECT id,flag,classid,aer_x,aer_y FROM {quoted_table} "
                "WHERE flag>0 AND aer_x IS NOT NULL AND aer_y IS NOT NULL "
                "ORDER BY id,flag"
            ).fetchall()

    observations = []
    for row in rows:
        frame, stable_id, class_id = (int(value) for value in row[:3])
        if anchor == "box-center":
            _, _, _, left, top, width, height = row
            # Match drawaerial.py exactly so the SUMO replay and aerial
            # renderer use the same pixel anchor before registration.
            image_x = int(round(float(left) + float(width) / 2.0))
            image_y = int(round(float(top) + float(height) / 2.0))
            reference_x, reference_y = register_image_point(
                image_x, image_y, frame, registration
            )
            assert transformation is not None
            aerial_x, aerial_y = transformation.image_to_aerial_index(
                reference_x, reference_y
            )
        else:
            aerial_x, aerial_y = (float(value) for value in row[3:5])
        observations.append(
            Observation(
                frame=frame,
                stable_id=stable_id,
                class_id=class_id,
                aerial_x=float(aerial_x),
                aerial_y=float(aerial_y),
            )
        )
    if not observations:
        raise ValueError(f"{table} 沒有可匯出的 stable-ID 軌跡")
    return observations


def video_fps(video: Path) -> float:
    import cv2

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
    finally:
        capture.release()
    if fps <= 0:
        raise RuntimeError(f"影片 FPS 無效: {fps}")
    return fps


def video_frame_count(video: Path) -> int:
    import cv2

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")
    try:
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        capture.release()
    if frame_count <= 0:
        raise RuntimeError(f"影片 frame count 無效: {frame_count}")
    return frame_count


def parse_shape(value: str) -> tuple[tuple[float, float], ...]:
    points = []
    for token in value.split():
        coordinates = token.split(",")
        if len(coordinates) < 2:
            raise ValueError(f"無效的 SUMO shape 座標: {token}")
        points.append((float(coordinates[0]), float(coordinates[1])))
    if len(points) < 2:
        raise ValueError("SUMO lane shape 至少需要兩點")
    return tuple(points)


def read_network_lanes(network: Path) -> dict[str, tuple[Lane, ...]]:
    import xml.etree.ElementTree as ET

    if not network.is_file():
        raise FileNotFoundError(f"找不到 SUMO network: {network}")
    root = ET.parse(network).getroot()
    lanes_by_edge: dict[str, tuple[Lane, ...]] = {}
    for edge_element in root.findall("edge"):
        edge_id = edge_element.get("id", "")
        if not edge_id or edge_id.startswith(":"):
            continue
        lanes = []
        for lane_element in edge_element.findall("lane"):
            shape_value = lane_element.get("shape")
            if not shape_value:
                continue
            lanes.append(
                Lane(
                    edge_id=edge_id,
                    lane_id=lane_element.get("id", ""),
                    index=int(lane_element.get("index", "0")),
                    width=float(lane_element.get("width", "3.2")),
                    shape=parse_shape(shape_value),
                )
            )
        if lanes:
            lanes_by_edge[edge_id] = tuple(sorted(lanes, key=lambda lane: lane.index))
    if not lanes_by_edge:
        raise ValueError(f"SUMO network 沒有可用 lane: {network}")
    return lanes_by_edge


def project_to_lane(lane: Lane, point: tuple[float, float]) -> tuple[float, float]:
    """Return perpendicular distance and longitudinal lane position."""
    point_x, point_y = point
    best_distance = math.inf
    best_position = 0.0
    traversed = 0.0
    for (x1, y1), (x2, y2) in zip(lane.shape, lane.shape[1:]):
        dx = x2 - x1
        dy = y2 - y1
        squared_length = dx * dx + dy * dy
        if squared_length <= 1e-12:
            continue
        fraction = max(
            0.0,
            min(1.0, ((point_x - x1) * dx + (point_y - y1) * dy) / squared_length),
        )
        projected_x = x1 + fraction * dx
        projected_y = y1 + fraction * dy
        distance = math.hypot(point_x - projected_x, point_y - projected_y)
        segment_length = math.sqrt(squared_length)
        if distance < best_distance:
            best_distance = distance
            best_position = traversed + fraction * segment_length
        traversed += segment_length
    return best_distance, best_position


def nearest_lane(
    lanes: Iterable[Lane], point: tuple[float, float]
) -> tuple[Lane, float, float]:
    candidates = []
    for lane in lanes:
        distance, position = project_to_lane(lane, point)
        candidates.append((distance, lane.index, lane, position))
    if not candidates:
        raise ValueError("沒有候選 SUMO lane")
    distance, _, lane, position = min(candidates, key=lambda item: item[:2])
    return lane, distance, position


def group_tracks(
    observations: Sequence[Observation],
) -> dict[int, list[Observation]]:
    tracks: dict[int, list[Observation]] = {}
    seen: set[tuple[int, int]] = set()
    for observation in observations:
        key = (observation.frame, observation.stable_id)
        if key in seen:
            raise ValueError(
                f"stable ID {observation.stable_id} 在 frame "
                f"{observation.frame} 有多筆資料"
            )
        seen.add(key)
        tracks.setdefault(observation.stable_id, []).append(observation)
    return tracks


def contiguous_track_ranges(track: Sequence[Observation]) -> list[tuple[int, int]]:
    if not track:
        return []
    ranges = []
    start = 0
    for index in range(1, len(track)):
        if track[index].frame != track[index - 1].frame + 1:
            ranges.append((start, index))
            start = index
    ranges.append((start, len(track)))
    return ranges


def smooth_tracks(
    tracks: dict[int, list[Observation]],
    *,
    grid_meters: float,
    window_frames: int,
    outlier_radius_meters: float,
) -> tuple[dict[int, list[Observation]], dict[str, int | float]]:
    """Suppress short position spikes, then apply a local quadratic fit."""
    if window_frames < 3 or window_frames % 2 == 0:
        raise ValueError("smooth window 必須是大於等於 3 的奇數")
    if outlier_radius_meters <= 0:
        raise ValueError("smooth outlier radius 必須大於 0")
    outlier_radius_pixels = outlier_radius_meters / grid_meters
    result: dict[int, list[Observation]] = {}
    outlier_count = 0
    smoothed_count = 0
    smoothed_track_count = 0

    for stable_id, track in tracks.items():
        corrected = list(track)
        track_changed = False
        for start, stop in contiguous_track_ranges(track):
            segment = track[start:stop]
            coordinates = np.asarray(
                [(row.aerial_x, row.aerial_y) for row in segment], dtype=float
            )
            cleaned = coordinates.copy()

            # A centered five-frame median removes one- and two-frame detector
            # jumps while preserving monotonic vehicle motion.
            for index in range(2, len(segment) - 2):
                sample = coordinates[index - 2 : index + 3]
                median = np.median(sample, axis=0)
                if np.linalg.norm(coordinates[index] - median) > outlier_radius_pixels:
                    cleaned[index] = median
                    outlier_count += 1

            smooth = cleaned.copy()
            effective_window = min(window_frames, len(segment))
            if effective_window % 2 == 0:
                effective_window -= 1
            effective_half = effective_window // 2
            for index in range(len(segment)):
                if effective_window < 3:
                    continue
                window_start = min(
                    max(0, index - effective_half), len(segment) - effective_window
                )
                window_stop = window_start + effective_window
                offsets = np.arange(window_start, window_stop, dtype=float) - index
                design = np.column_stack(
                    (np.ones(len(offsets)), offsets, offsets * offsets)
                )
                try:
                    coefficients, _, rank, _ = np.linalg.lstsq(
                        design,
                        cleaned[window_start:window_stop],
                        rcond=None,
                    )
                except np.linalg.LinAlgError:
                    continue
                if rank == 3 and np.isfinite(coefficients).all():
                    smooth[index] = coefficients[0]

            for offset, row in enumerate(segment):
                x, y = smooth[offset]
                replacement = Observation(
                    frame=row.frame,
                    stable_id=row.stable_id,
                    class_id=row.class_id,
                    aerial_x=float(x),
                    aerial_y=float(y),
                )
                corrected[start + offset] = replacement
                if not np.allclose(coordinates[offset], smooth[offset], atol=1e-9):
                    smoothed_count += 1
                    track_changed = True
        result[stable_id] = corrected
        smoothed_track_count += int(track_changed)

    return result, {
        "smoothing_method": "median_outlier_then_local_quadratic",
        "smooth_window_frames": window_frames,
        "smooth_outlier_radius_meters": outlier_radius_meters,
        "smoothed_tracks": smoothed_track_count,
        "smoothed_observations": smoothed_count,
        "suppressed_outliers": outlier_count,
    }


def contiguous_segments(
    indices: Iterable[int], *, minimum_length: int, merge_gap: int
) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    start: int | None = None
    prior: int | None = None
    for index in sorted(indices):
        if start is None:
            start = prior = index
        elif prior is not None and index == prior + 1:
            prior = index
        else:
            if start is not None and prior is not None:
                if prior - start + 1 >= minimum_length:
                    segments.append((start, prior))
            start = prior = index
    if start is not None and prior is not None:
        if prior - start + 1 >= minimum_length:
            segments.append((start, prior))

    merged: list[tuple[int, int]] = []
    for start, end in segments:
        if merged and start - merged[-1][1] - 1 <= merge_gap:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def merge_nearby_stop_segments(
    segments: Sequence[tuple[int, int]],
    track: Sequence[Observation],
    *,
    maximum_gap: int,
    maximum_distance_pixels: float,
) -> list[tuple[int, int]]:
    """Merge nearby stop candidates only when their physical locations agree."""
    merged: list[tuple[int, int]] = []
    for start, end in segments:
        if not merged:
            merged.append((start, end))
            continue
        previous_start, previous_end = merged[-1]
        gap = start - previous_end - 1
        previous_x = statistics.median(
            row.aerial_x for row in track[previous_start : previous_end + 1]
        )
        previous_y = statistics.median(
            row.aerial_y for row in track[previous_start : previous_end + 1]
        )
        current_x = statistics.median(
            row.aerial_x for row in track[start : end + 1]
        )
        current_y = statistics.median(
            row.aerial_y for row in track[start : end + 1]
        )
        distance = math.hypot(current_x - previous_x, current_y - previous_y)
        combined = track[previous_start : end + 1]
        combined_x = statistics.median(row.aerial_x for row in combined)
        combined_y = statistics.median(row.aerial_y for row in combined)
        combined_radius = max(
            math.hypot(row.aerial_x - combined_x, row.aerial_y - combined_y)
            for row in combined
        )
        if (
            gap <= maximum_gap
            and distance <= maximum_distance_pixels
            and combined_radius <= maximum_distance_pixels
        ):
            merged[-1] = (previous_start, end)
        else:
            merged.append((start, end))
    return merged


def stabilize_stop_tracks(
    tracks: dict[int, list[Observation]],
    *,
    grid_meters: float,
    window_frames: int,
    radius_meters: float,
    minimum_frames: int,
    merge_gap_frames: int,
    fps: float = 18.0,
    maximum_speed_mps: float = 0.5,
) -> tuple[dict[int, list[Observation]], dict[str, int | float]]:
    """Freeze x/y inside locally stationary track segments."""
    if window_frames < 3 or window_frames % 2 == 0:
        raise ValueError("stop window 必須是大於等於 3 的奇數")
    if radius_meters <= 0:
        raise ValueError("stop radius 必須大於 0")
    if minimum_frames < 1:
        raise ValueError("stop minimum frames 必須大於 0")
    if merge_gap_frames < 0:
        raise ValueError("stop merge gap 不可小於 0")
    if fps <= 0 or maximum_speed_mps < 0:
        raise ValueError("stop fps 必須大於 0 且速度門檻不可小於 0")

    half_window = window_frames // 2
    radius_pixels = radius_meters / grid_meters
    stabilized: dict[int, list[Observation]] = {}
    segment_count = 0
    stabilized_rows = 0
    stabilized_track_count = 0

    for stable_id, track in tracks.items():
        candidates: set[int] = set()
        for center in range(half_window, len(track) - half_window):
            sample = track[center - half_window : center + half_window + 1]
            if sample[-1].frame - sample[0].frame != window_frames - 1:
                continue
            median_x = statistics.median(row.aerial_x for row in sample)
            median_y = statistics.median(row.aerial_y for row in sample)
            radius = max(
                math.hypot(row.aerial_x - median_x, row.aerial_y - median_y)
                for row in sample
            )
            seconds = (sample[-1].frame - sample[0].frame) / fps
            endpoint_speed = (
                math.hypot(
                    sample[-1].aerial_x - sample[0].aerial_x,
                    sample[-1].aerial_y - sample[0].aerial_y,
                )
                * grid_meters
                / seconds
            )
            if radius <= radius_pixels and endpoint_speed <= maximum_speed_mps:
                candidates.add(center)

        segments = contiguous_segments(
            candidates,
            minimum_length=minimum_frames,
            merge_gap=0,
        )
        segments = merge_nearby_stop_segments(
            segments,
            track,
            maximum_gap=merge_gap_frames,
            maximum_distance_pixels=radius_pixels,
        )
        if not segments:
            stabilized[stable_id] = list(track)
            continue

        corrected = list(track)
        stabilized_track_count += 1
        for candidate_start, candidate_end in segments:
            start = max(0, candidate_start - half_window)
            end = min(len(track) - 1, candidate_end + half_window)
            median_x = float(
                statistics.median(row.aerial_x for row in track[start : end + 1])
            )
            median_y = float(
                statistics.median(row.aerial_y for row in track[start : end + 1])
            )
            for index in range(start, end + 1):
                row = corrected[index]
                corrected[index] = Observation(
                    frame=row.frame,
                    stable_id=row.stable_id,
                    class_id=row.class_id,
                    aerial_x=median_x,
                    aerial_y=median_y,
                )
            segment_count += 1
            stabilized_rows += end - start + 1
        stabilized[stable_id] = corrected

    return stabilized, {
        "stop_window_frames": window_frames,
        "stop_radius_meters": radius_meters,
        "stop_minimum_frames": minimum_frames,
        "stop_merge_gap_frames": merge_gap_frames,
        "stop_maximum_speed_mps": maximum_speed_mps,
        "stabilized_stop_tracks": stabilized_track_count,
        "stabilized_stop_segments": segment_count,
        "stabilized_observations": stabilized_rows,
    }


def robust_endpoint_y(track: Sequence[Observation], *, first: bool) -> float:
    sample_size = min(5, len(track))
    values = [
        observation.aerial_y
        for observation in (track[:sample_size] if first else track[-sample_size:])
    ]
    values.sort()
    return values[len(values) // 2]


def track_edge(
    track: Sequence[Observation],
    lanes_by_edge: dict[str, tuple[Lane, ...]],
    *,
    down_edge: str,
    up_edge: str,
    grid_meters: float,
    aerial_height: int,
    direction_threshold_meters: float,
) -> tuple[str, bool]:
    if down_edge not in lanes_by_edge:
        raise ValueError(f"network 找不到下行 edge: {down_edge}")
    if up_edge not in lanes_by_edge:
        raise ValueError(f"network 找不到上行 edge: {up_edge}")
    ordered_x = sorted(observation.aerial_x for observation in track)
    ordered_y = sorted(observation.aerial_y for observation in track)
    point = (
        ordered_x[len(ordered_x) // 2] * grid_meters,
        (aerial_height - 1 - ordered_y[len(ordered_y) // 2]) * grid_meters,
    )
    down_distance = nearest_lane(lanes_by_edge[down_edge], point)[1]
    up_distance = nearest_lane(lanes_by_edge[up_edge], point)[1]
    location_edge = down_edge if down_distance <= up_distance else up_edge

    delta_aerial_y = robust_endpoint_y(track, first=False) - robust_endpoint_y(
        track, first=True
    )
    displacement = delta_aerial_y * grid_meters
    motion_edge: str | None = None
    if displacement >= direction_threshold_meters:
        motion_edge = down_edge
    elif displacement <= -direction_threshold_meters:
        motion_edge = up_edge

    # A directional carriageway is authoritative. Motion is a consistency
    # check because parked vehicles and tracker drift can create a false sign.
    ambiguous = motion_edge is None or motion_edge != location_edge
    return location_edge, ambiguous


def observation_kinematics(
    track: Sequence[Observation], index: int, fps: float, grid_meters: float
) -> tuple[float, float]:
    if len(track) == 1:
        return 0.0, 0.0
    if index == 0:
        first, second = track[0], track[1]
    elif index == len(track) - 1:
        first, second = track[-2], track[-1]
    else:
        first, second = track[index - 1], track[index + 1]
    frame_delta = second.frame - first.frame
    if frame_delta <= 0:
        return 0.0, 0.0
    seconds = frame_delta / fps
    dx = (second.aerial_x - first.aerial_x) * grid_meters
    # Aerial y is downward; SUMO y is upward.
    dy = -(second.aerial_y - first.aerial_y) * grid_meters
    speed = math.hypot(dx, dy) / seconds
    angle = math.degrees(math.atan2(dx, dy)) % 360.0
    return speed, angle


def mode_class_id(track: Sequence[Observation]) -> int:
    counts = Counter(observation.class_id for observation in track)
    return min(counts, key=lambda value: (-counts[value], value))


def retain_vehicle_tracks(
    tracks: dict[int, list[Observation]],
) -> tuple[dict[int, list[Observation]], int]:
    """Exclude people and unrelated COCO classes from a SUMO road replay."""
    retained = {
        stable_id: track
        for stable_id, track in tracks.items()
        if mode_class_id(track) in VEHICLE_TYPES
    }
    return retained, len(tracks) - len(retained)


def write_fcd(
    output: Path,
    observations: Sequence[Observation],
    tracks: dict[int, list[Observation]],
    track_edges: dict[int, str],
    lanes_by_edge: dict[str, tuple[Lane, ...]],
    *,
    fps: float,
    grid_meters: float,
    aerial_height: int,
    up_edge: str,
    type_overrides: dict[int, str],
    total_frames: int | None = None,
) -> dict[str, float | int | str]:
    indices = {
        (observation.frame, observation.stable_id): index
        for track in tracks.values()
        for index, observation in enumerate(track)
    }
    all_lanes = tuple(
        lane for edge_lanes in lanes_by_edge.values() for lane in edge_lanes
    )
    track_types = {
        stable_id: type_overrides.get(
            stable_id, VEHICLE_TYPES.get(mode_class_id(track), "passenger")
        )
        for stable_id, track in tracks.items()
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.partial")
    max_speed = 0.0
    max_lane_distance = 0.0
    observations_by_frame: dict[int, list[Observation]] = {}
    for observation in observations:
        observations_by_frame.setdefault(observation.frame, []).append(observation)
    if total_frames is not None and total_frames <= 0:
        raise ValueError("total_frames 必須大於 0")
    frame_numbers: Iterable[int] = (
        range(total_frames)
        if total_frames is not None
        else sorted(observations_by_frame)
    )
    timestep_count = 0
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        stream.write(
            '<fcd-export xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="http://sumo.dlr.de/xsd/fcd_file.xsd">\n'
        )
        for frame in frame_numbers:
            timestep_count += 1
            stream.write(f'    <timestep time="{frame / fps:.6f}">\n')
            for observation in observations_by_frame.get(frame, ()):
                track = tracks[observation.stable_id]
                index = indices[(observation.frame, observation.stable_id)]
                speed, angle = observation_kinematics(track, index, fps, grid_meters)
                vehicle_type = track_types[observation.stable_id]
                point = front_bumper_point(
                    observation,
                    aerial_height=aerial_height,
                    grid_meters=grid_meters,
                    edge_id=track_edges[observation.stable_id],
                    up_edge=up_edge,
                    vehicle_type=vehicle_type,
                )
                lane, lane_distance, position = nearest_lane(all_lanes, point)
                # This fixed-camera case has two straight directional edges and no
                # turns. Detector-center jitter must not rotate a stopped vehicle.
                (x1, y1), (x2, y2) = lane.shape[0], lane.shape[-1]
                angle = math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360.0
                max_speed = max(max_speed, speed)
                max_lane_distance = max(max_lane_distance, lane_distance)
                stream.write(
                    "        <vehicle"
                    f" id={quoteattr('veh_' + str(observation.stable_id))}"
                    f" x={quoteattr(f'{point[0]:.3f}')}"
                    f" y={quoteattr(f'{point[1]:.3f}')}"
                    f" angle={quoteattr(f'{angle:.3f}')}"
                    f" type={quoteattr(vehicle_type)}"
                    f" speed={quoteattr(f'{speed:.3f}')}"
                    f" lane={quoteattr(lane.lane_id)}"
                    f" pos={quoteattr(f'{position:.3f}')}"
                    " slope=\"0.000\"/>\n"
                )
            stream.write("    </timestep>\n")
        stream.write("</fcd-export>\n")
    os.replace(temporary, output)
    return {
        "output": str(output),
        "frames_with_observations": len(observations_by_frame),
        "timesteps": timestep_count,
        "observations": len(observations),
        "max_raw_speed_mps": max_speed,
        "max_lane_center_distance_m": max_lane_distance,
    }


def write_routes(
    output: Path,
    tracks: dict[int, list[Observation]],
    track_edges: dict[int, str],
    lanes_by_edge: dict[str, tuple[Lane, ...]],
    *,
    fps: float,
    grid_meters: float,
    aerial_height: int,
    up_edge: str,
    type_overrides: dict[int, str],
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.partial")
    ordered_tracks = sorted(tracks.items(), key=lambda item: (item[1][0].frame, item[0]))
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        stream.write(
            '<routes xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="http://sumo.dlr.de/xsd/routes_file.xsd">\n'
        )
        stream.write(
            '    <vType id="passenger" vClass="passenger" length="4.5" width="1.8"/>\n'
            '    <vType id="motorcycle" vClass="motorcycle" length="2.1" width="0.8"/>\n'
            '    <vType id="bus" vClass="bus" length="12.0" width="2.5"/>\n'
            '    <vType id="truck" vClass="truck" length="8.0" width="2.5"/>\n'
        )
        for edge_id in sorted(set(track_edges.values())):
            stream.write(
                f"    <route id={quoteattr('route_' + edge_id)} "
                f"edges={quoteattr(edge_id)}/>\n"
            )
        for stable_id, track in ordered_tracks:
            first = track[0]
            edge_id = track_edges[stable_id]
            vehicle_type = type_overrides.get(
                stable_id, VEHICLE_TYPES.get(mode_class_id(track), "passenger")
            )
            point = front_bumper_point(
                first,
                aerial_height=aerial_height,
                grid_meters=grid_meters,
                edge_id=edge_id,
                up_edge=up_edge,
                vehicle_type=vehicle_type,
            )
            lane, _, position = nearest_lane(lanes_by_edge[edge_id], point)
            speed, _ = observation_kinematics(track, 0, fps, grid_meters)
            stream.write(
                "    <vehicle"
                f" id={quoteattr('veh_' + str(stable_id))}"
                f" type={quoteattr(vehicle_type)}"
                f" route={quoteattr('route_' + edge_id)}"
                f" depart={quoteattr(f'{first.frame / fps:.6f}')}"
                f" departLane={quoteattr(str(lane.index))}"
                f" departPos={quoteattr(f'{position:.3f}')}"
                f" departSpeed={quoteattr(f'{min(speed, 13.89):.3f}')}"
                "/>\n"
            )
        stream.write("</routes>\n")
    os.replace(temporary, output)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="將 stable-ID aerial 軌跡匯出為 SUMO FCD trajectory"
    )
    parser.add_argument("--json", type=Path, required=True, help="路段 JSON 設定檔")
    parser.add_argument("--network", type=Path, required=True, help="SUMO net.xml")
    parser.add_argument("--table", default="carlist", metavar="TABLENAME")
    parser.add_argument(
        "--anchor",
        choices=("box-center", "bottom-center"),
        default="bottom-center",
        help="接地點預設使用 bottom-center；box-center 僅供視覺比較",
    )
    parser.add_argument("--type-overrides", type=Path, help="stable ID 車種修正 JSON")
    parser.add_argument("--output", type=Path, required=True, help="FCD trajectory XML")
    parser.add_argument("--routes-output", type=Path, help="選擇性 route skeleton XML")
    parser.add_argument("--down-edge", default="down")
    parser.add_argument("--up-edge", default="up")
    parser.add_argument("--direction-threshold", type=float, default=1.0, metavar="METERS")
    parser.add_argument("--smooth-trajectories", action="store_true")
    parser.add_argument("--smooth-window", type=int, default=7, metavar="FRAMES")
    parser.add_argument(
        "--smooth-outlier-radius", type=float, default=0.45, metavar="METERS"
    )
    parser.add_argument("--stabilize-stops", action="store_true")
    parser.add_argument("--stop-window", type=int, default=7, metavar="FRAMES")
    parser.add_argument("--stop-radius", type=float, default=0.45, metavar="METERS")
    parser.add_argument("--stop-min-frames", type=int, default=3, metavar="FRAMES")
    parser.add_argument("--stop-merge-gap", type=int, default=15, metavar="FRAMES")
    parser.add_argument("--summary", type=Path, help="匯出摘要 JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    from geocord import RoadTransformation, load_camera_registration, load_ini

    arguments = build_parser().parse_args(argv)
    try:
        if arguments.direction_threshold < 0:
            raise ValueError("--direction-threshold 不可小於 0")
        config = load_ini(arguments.json)
        transformation = RoadTransformation.from_database(config.database)
        grid_meters = transformation.grid_centimeters / 100.0
        fps = video_fps(config.video)
        total_frames = video_frame_count(config.video)
        type_overrides = read_type_overrides(arguments.type_overrides)
        registration_path = config.case_path / "camera_registration.json"
        registration = (
            load_camera_registration(registration_path)
            if arguments.anchor == "box-center" and registration_path.is_file()
            else None
        )
        observations = read_observations(
            config.database,
            arguments.table,
            anchor=arguments.anchor,
            transformation=transformation,
            registration=registration,
        )
        tracks = group_tracks(observations)
        tracks, excluded_non_vehicle_tracks = retain_vehicle_tracks(tracks)
        observations = sorted(
            (row for track in tracks.values() for row in track),
            key=lambda row: (row.frame, row.stable_id),
        )
        smoothing_result: dict[str, int | float | str] = {
            "smoothing_method": "none",
            "smooth_window_frames": arguments.smooth_window,
            "smooth_outlier_radius_meters": arguments.smooth_outlier_radius,
            "smoothed_tracks": 0,
            "smoothed_observations": 0,
            "suppressed_outliers": 0,
        }
        if arguments.smooth_trajectories:
            tracks, smoothing_result = smooth_tracks(
                tracks,
                grid_meters=grid_meters,
                window_frames=arguments.smooth_window,
                outlier_radius_meters=arguments.smooth_outlier_radius,
            )
            observations = sorted(
                (row for track in tracks.values() for row in track),
                key=lambda row: (row.frame, row.stable_id),
            )
        stabilization_result: dict[str, int | float] = {
            "stabilized_stop_tracks": 0,
            "stabilized_stop_segments": 0,
            "stabilized_observations": 0,
        }
        if arguments.stabilize_stops:
            tracks, stabilization_result = stabilize_stop_tracks(
                tracks,
                grid_meters=grid_meters,
                window_frames=arguments.stop_window,
                radius_meters=arguments.stop_radius,
                minimum_frames=arguments.stop_min_frames,
                merge_gap_frames=arguments.stop_merge_gap,
                fps=fps,
            )
            observations = sorted(
                (row for track in tracks.values() for row in track),
                key=lambda row: (row.frame, row.stable_id),
            )
        lanes_by_edge = read_network_lanes(arguments.network)
        track_edges: dict[int, str] = {}
        ambiguous_tracks = 0
        for stable_id, track in tracks.items():
            edge_id, ambiguous = track_edge(
                track,
                lanes_by_edge,
                down_edge=arguments.down_edge,
                up_edge=arguments.up_edge,
                grid_meters=grid_meters,
                aerial_height=transformation.aerial_height,
                direction_threshold_meters=arguments.direction_threshold,
            )
            track_edges[stable_id] = edge_id
            ambiguous_tracks += int(ambiguous)

        result = write_fcd(
            arguments.output,
            observations,
            tracks,
            track_edges,
            lanes_by_edge,
            fps=fps,
            grid_meters=grid_meters,
            aerial_height=transformation.aerial_height,
            up_edge=arguments.up_edge,
            type_overrides=type_overrides,
            total_frames=total_frames,
        )
        if arguments.routes_output is not None:
            write_routes(
                arguments.routes_output,
                tracks,
                track_edges,
                lanes_by_edge,
                fps=fps,
                grid_meters=grid_meters,
                aerial_height=transformation.aerial_height,
                up_edge=arguments.up_edge,
                type_overrides=type_overrides,
            )
        edge_counts = Counter(track_edges.values())
        result.update(
            {
                "database": str(config.database),
                "network": str(arguments.network),
                "table": arguments.table,
                "anchor": arguments.anchor,
                "camera_registration": (
                    str(registration_path) if registration is not None else ""
                ),
                "type_overrides": {
                    str(key): value for key, value in sorted(type_overrides.items())
                },
                "fps": fps,
                "tracks": len(tracks),
                "excluded_non_vehicle_tracks": excluded_non_vehicle_tracks,
                "ambiguous_direction_tracks": ambiguous_tracks,
                "edge_tracks": dict(sorted(edge_counts.items())),
                "routes_output": (
                    str(arguments.routes_output)
                    if arguments.routes_output is not None
                    else ""
                ),
            }
        )
        result.update(stabilization_result)
        result.update(smoothing_result)
        if arguments.summary is not None:
            arguments.summary.parent.mkdir(parents=True, exist_ok=True)
            arguments.summary.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except (
        FileNotFoundError,
        OSError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
    ) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸出 trajectory: {result['output']}")
    if result["routes_output"]:
        print(f"輸出 routes: {result['routes_output']}")
    print(
        f"tracks={result['tracks']}，observations={result['observations']}，"
        f"frames={result['timesteps']}，fps={result['fps']:.6g}"
    )
    print(
        f"方向={result['edge_tracks']}，"
        f"方向不明而以最近 edge 判定={result['ambiguous_direction_tracks']}"
    )
    if result["stabilized_observations"]:
        print(
            f"停止校正: tracks={result['stabilized_stop_tracks']}，"
            f"segments={result['stabilized_stop_segments']}，"
            f"observations={result['stabilized_observations']}"
        )
    if result["smoothed_observations"]:
        print(
            f"軌跡平滑: tracks={result['smoothed_tracks']}，"
            f"observations={result['smoothed_observations']}，"
            f"outliers={result['suppressed_outliers']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
