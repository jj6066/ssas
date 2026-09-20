#!/usr/bin/env python3
"""Render SUMO FCD trajectories on a schematic SUMO network background."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Sequence
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from rendersumovideo import (
    FUTURE_TRAJECTORY_COLOR,
    PAST_TRAJECTORY_COLOR,
    draw_trajectory_segment,
    vehicle_polygon,
)
from replaytrajectory import TYPE_PROPERTIES, deterministic_color, read_timesteps
from video_overlay import (
    DEFAULT_FONT,
    alpha_blend_bgra,
    draw_id_badge,
    id_badge,
    rectangle_overlap_area,
)


BACKGROUND_COLOR = (30, 33, 36)
ROAD_COLOR = (72, 75, 79)
ROAD_EDGE_COLOR = (190, 190, 190)
LANE_MARKING_COLOR = (205, 205, 205)
JUNCTION_COLOR = (82, 85, 89)
DEFAULT_CAR_ICON = Path("/home/eric/data/trans/car.png")
DEFAULT_MOTORCYCLE_ICON = Path("/home/eric/data/trans/motorcycle.png")


@dataclass(frozen=True)
class NetworkLane:
    lane_id: str
    edge_id: str
    width: float
    shape: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class NetworkGeometry:
    lanes: tuple[NetworkLane, ...]
    junctions: tuple[tuple[tuple[float, float], ...], ...]
    minimum_x: float
    minimum_y: float
    maximum_x: float
    maximum_y: float


@dataclass(frozen=True)
class NetworkTransform:
    scale: float
    offset_x: float
    offset_y: float
    maximum_y: float

    def point(self, x: float, y: float) -> tuple[int, int]:
        return (
            round(self.offset_x + x * self.scale),
            round(self.offset_y + (self.maximum_y - y) * self.scale),
        )


@dataclass
class VehicleIconAtlas:
    """Lane-scaled, heading-aware cache of transparent vehicle PNGs."""

    car: np.ndarray
    motorcycle: np.ndarray
    cache: dict[tuple[str, int, int], np.ndarray]

    @classmethod
    def load(cls, car_path: Path, motorcycle_path: Path) -> "VehicleIconAtlas":
        return cls(
            car=read_bgra_icon(car_path),
            motorcycle=read_bgra_icon(motorcycle_path),
            cache={},
        )

    def icon(
        self,
        vehicle_type: str,
        *,
        lane_width_m: float,
        lane_width_pixels: float,
        angle: float,
    ) -> np.ndarray:
        _, _, vehicle_width_m = TYPE_PROPERTIES.get(
            vehicle_type, TYPE_PROPERTIES["passenger"]
        )
        if lane_width_m <= 0 or lane_width_pixels <= 0:
            raise ValueError("車道寬度必須大於 0")
        # The rendered icon width is derived from the physical vehicle/lane
        # width ratio.  This keeps a 1.8 m car at about 56% of a 3.2 m lane
        # while a 0.8 m motorcycle occupies about 25%.
        icon_size = max(
            8,
            round(lane_width_pixels * vehicle_width_m / lane_width_m),
        )
        kind = "motorcycle" if vehicle_type == "motorcycle" else "car"
        angle_key = round(float(angle)) % 360
        key = (kind, icon_size, angle_key)
        cached = self.cache.get(key)
        if cached is not None:
            return cached

        source = self.motorcycle if kind == "motorcycle" else self.car
        resized = cv2.resize(
            source,
            (icon_size, icon_size),
            interpolation=cv2.INTER_AREA if icon_size < source.shape[1] else cv2.INTER_CUBIC,
        )
        # SUMO angle is clockwise from north. car.png points north;
        # motorcycle.png points east in its source artwork.
        base_heading = 90.0 if kind == "motorcycle" else 0.0
        rotated = rotate_bgra(resized, base_heading - angle_key)
        self.cache[key] = rotated
        return rotated


def read_bgra_icon(path: Path) -> np.ndarray:
    if not path.is_file():
        raise FileNotFoundError(f"找不到車輛 PNG: {path}")
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise RuntimeError(f"OpenCV 無法讀取車輛 PNG: {path}")
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGRA)
    elif image.shape[2] == 2:
        gray, alpha = cv2.split(image)
        image = cv2.merge((gray, gray, gray, alpha))
    elif image.shape[2] == 3:
        alpha = np.where(np.max(image, axis=2) > 0, 255, 0).astype(np.uint8)
        image = np.dstack((image, alpha))
    elif image.shape[2] != 4:
        raise ValueError(f"不支援的 PNG channel 數: {path} -> {image.shape}")
    alpha = image[:, :, 3]
    nonzero = cv2.findNonZero(alpha)
    if nonzero is None:
        raise ValueError(f"車輛 PNG 完全透明: {path}")
    x, y, width, height = cv2.boundingRect(nonzero)
    return np.ascontiguousarray(image[y : y + height, x : x + width])


def rotate_bgra(image: np.ndarray, degrees: float) -> np.ndarray:
    height, width = image.shape[:2]
    center = (width / 2.0, height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, degrees, 1.0)
    cosine = abs(matrix[0, 0])
    sine = abs(matrix[0, 1])
    target_width = max(1, math.ceil(height * sine + width * cosine))
    target_height = max(1, math.ceil(height * cosine + width * sine))
    matrix[0, 2] += target_width / 2.0 - center[0]
    matrix[1, 2] += target_height / 2.0 - center[1]
    return cv2.warpAffine(
        image,
        matrix,
        (target_width, target_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )


def parse_shape(value: str | None) -> tuple[tuple[float, float], ...]:
    if not value:
        return ()
    points = []
    for token in value.split():
        x_text, separator, y_text = token.partition(",")
        if not separator:
            raise ValueError(f"無效的 SUMO shape 座標: {token}")
        points.append((float(x_text), float(y_text)))
    return tuple(points)


def read_network(network: Path) -> NetworkGeometry:
    if not network.is_file():
        raise FileNotFoundError(f"找不到 SUMO network: {network}")
    root = ET.parse(network).getroot()
    lanes = []
    boundary_points: list[tuple[float, float]] = []
    maximum_half_width = 0.0
    for edge in root.findall("edge"):
        edge_id = edge.get("id", "")
        if edge_id.startswith(":") or edge.get("function") == "internal":
            continue
        for lane_element in edge.findall("lane"):
            shape = parse_shape(lane_element.get("shape"))
            if len(shape) < 2:
                continue
            lane_width = float(lane_element.get("width", "3.2"))
            lanes.append(
                NetworkLane(
                    lane_id=lane_element.get("id", ""),
                    edge_id=edge_id,
                    width=lane_width,
                    shape=shape,
                )
            )
            boundary_points.extend(shape)
            maximum_half_width = max(maximum_half_width, lane_width / 2)
    if not lanes:
        raise ValueError(f"SUMO network 沒有可繪製的 lane: {network}")

    junctions = []
    for junction_element in root.findall("junction"):
        shape = parse_shape(junction_element.get("shape"))
        if len(shape) >= 3:
            junctions.append(shape)
            boundary_points.extend(shape)

    minimum_x = min(point[0] for point in boundary_points) - maximum_half_width
    maximum_x = max(point[0] for point in boundary_points) + maximum_half_width
    minimum_y = min(point[1] for point in boundary_points) - maximum_half_width
    maximum_y = max(point[1] for point in boundary_points) + maximum_half_width
    return NetworkGeometry(
        lanes=tuple(lanes),
        junctions=tuple(junctions),
        minimum_x=minimum_x,
        minimum_y=minimum_y,
        maximum_x=maximum_x,
        maximum_y=maximum_y,
    )


def make_transform(
    geometry: NetworkGeometry,
    *,
    width: int,
    height: int,
    margin: int,
) -> NetworkTransform:
    network_width = geometry.maximum_x - geometry.minimum_x
    network_height = geometry.maximum_y - geometry.minimum_y
    if network_width <= 0 or network_height <= 0:
        raise ValueError("SUMO network 邊界無效")
    usable_width = width - 2 * margin
    usable_height = height - 2 * margin
    if usable_width <= 0 or usable_height <= 0:
        raise ValueError("畫面尺寸不足以容納指定 margin")
    scale = min(usable_width / network_width, usable_height / network_height)
    rendered_width = network_width * scale
    rendered_height = network_height * scale
    left = (width - rendered_width) / 2
    top = (height - rendered_height) / 2
    return NetworkTransform(
        scale=scale,
        offset_x=left - geometry.minimum_x * scale,
        offset_y=top,
        maximum_y=geometry.maximum_y,
    )


def polyline_points(
    shape: Sequence[tuple[float, float]], transform: NetworkTransform
) -> np.ndarray:
    return np.asarray(
        [transform.point(x, y) for x, y in shape], dtype=np.int32
    ).reshape((-1, 1, 2))


def draw_dashed_polyline(
    image: np.ndarray,
    points: np.ndarray,
    color: tuple[int, int, int],
    *,
    thickness: int,
    dash_length: float = 10.0,
    gap_length: float = 9.0,
) -> None:
    flat_points = points.reshape((-1, 2)).astype(np.float64)
    for start, end in zip(flat_points, flat_points[1:]):
        delta = end - start
        length = float(np.linalg.norm(delta))
        if length <= 0:
            continue
        direction = delta / length
        distance = 0.0
        while distance < length:
            dash_end = min(distance + dash_length, length)
            first = np.rint(start + direction * distance).astype(int)
            second = np.rint(start + direction * dash_end).astype(int)
            cv2.line(
                image, tuple(first), tuple(second), color, thickness, cv2.LINE_AA
            )
            distance += dash_length + gap_length


def draw_direction_arrow(
    image: np.ndarray,
    lane: NetworkLane,
    transform: NetworkTransform,
) -> None:
    start = np.asarray(lane.shape[0], dtype=np.float64)
    end = np.asarray(lane.shape[-1], dtype=np.float64)
    delta = end - start
    length = float(np.linalg.norm(delta))
    if length <= 0:
        return
    direction = delta / length
    center = (start + end) / 2
    arrow_start = center - direction * 1.0
    arrow_end = center + direction * 1.0
    cv2.arrowedLine(
        image,
        transform.point(float(arrow_start[0]), float(arrow_start[1])),
        transform.point(float(arrow_end[0]), float(arrow_end[1])),
        (235, 235, 235),
        2,
        cv2.LINE_AA,
        tipLength=0.35,
    )


def render_network_background(
    geometry: NetworkGeometry,
    transform: NetworkTransform,
    *,
    width: int,
    height: int,
) -> np.ndarray:
    image = np.full((height, width, 3), BACKGROUND_COLOR, dtype=np.uint8)
    for lane in geometry.lanes:
        points = polyline_points(lane.shape, transform)
        road_thickness = max(3, round(lane.width * transform.scale))
        cv2.polylines(
            image,
            [points],
            False,
            ROAD_EDGE_COLOR,
            road_thickness + 2,
            cv2.LINE_AA,
        )
        cv2.polylines(
            image, [points], False, ROAD_COLOR, road_thickness, cv2.LINE_AA
        )

    for shape in geometry.junctions:
        cv2.fillPoly(
            image, [polyline_points(shape, transform)], JUNCTION_COLOR, cv2.LINE_AA
        )

    for lane in geometry.lanes:
        points = polyline_points(lane.shape, transform)
        draw_dashed_polyline(image, points, LANE_MARKING_COLOR, thickness=1)
        draw_direction_arrow(image, lane, transform)
    return image


def default_network_background_output(video_output: Path) -> Path:
    """Derive the stable frontend background name from a net-replay MP4."""
    stem = video_output.stem
    if stem.endswith("-net-replay"):
        stem = f"{stem[:-len('-net-replay')]}-net-background"
    else:
        stem = f"{stem}-background"
    return video_output.with_name(f"{stem}.png")


def save_network_background(
    background: np.ndarray,
    output: Path,
    *,
    force: bool,
) -> Path:
    """Atomically persist the vehicle-free SUMO network canvas as PNG."""
    output = output.expanduser().resolve()
    if output.exists() and not force:
        raise FileExistsError(f"SUMO net 底圖已存在；如要覆蓋請加 --force: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial.png")
    temporary.unlink(missing_ok=True)
    try:
        if not cv2.imwrite(str(temporary), background):
            raise RuntimeError(f"無法寫入 SUMO net 底圖: {temporary}")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def build_vehicle_paths(timesteps, transform: NetworkTransform) -> dict[str, np.ndarray]:
    paths: dict[str, list[tuple[int, int]]] = {}
    for timestep in timesteps:
        for state in timestep.vehicles:
            paths.setdefault(state.vehicle_id, []).append(
                transform.point(state.x, state.y)
            )
    return {
        vehicle_id: np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))
        for vehicle_id, points in paths.items()
    }


def draw_sumo_vehicle_icon(
    frame: np.ndarray,
    *,
    front: tuple[int, int],
    angle: float,
    vehicle_type: str,
    vehicle_id: str,
    pixels_per_meter: float,
    lane_width_m: float = 3.2,
    icon_atlas: VehicleIconAtlas | None = None,
) -> tuple[int, int]:
    _, length, width = TYPE_PROPERTIES.get(
        vehicle_type, TYPE_PROPERTIES["passenger"]
    )
    polygon = vehicle_polygon(
        front, angle, length, width, pixels_per_meter, pixels_per_meter
    )
    center = np.mean(polygon, axis=0)
    center_point = round(float(center[0])), round(float(center[1]))
    if icon_atlas is None:
        red, green, blue, _ = deterministic_color(vehicle_id)
        cv2.fillConvexPoly(frame, polygon, (blue, green, red), cv2.LINE_AA)
        cv2.polylines(frame, [polygon], True, (245, 245, 245), 2, cv2.LINE_AA)
        return center_point

    icon = icon_atlas.icon(
        vehicle_type,
        lane_width_m=lane_width_m,
        lane_width_pixels=lane_width_m * pixels_per_meter,
        angle=angle,
    )
    icon_height, icon_width = icon.shape[:2]
    left = center_point[0] - icon_width // 2
    top = center_point[1] - icon_height // 2
    # A dark halo keeps white icons visible over lane markings.
    alpha = icon[:, :, 3]
    halo_alpha = cv2.dilate(alpha, np.ones((5, 5), dtype=np.uint8), iterations=1)
    halo = np.zeros_like(icon)
    halo[:, :, 3] = np.rint(halo_alpha.astype(np.float32) * 0.72).astype(np.uint8)
    alpha_blend_bgra(frame, halo, left=left, top=top)
    alpha_blend_bgra(frame, icon, left=left, top=top)
    return center_point


def draw_vehicle_labels(
    frame: np.ndarray,
    labels: list[tuple[str, tuple[int, int]]],
    *,
    font_size: int,
    font_path: Path,
) -> None:
    """Place large labels near vehicles with deterministic overlap avoidance."""
    frame_height, frame_width = frame.shape[:2]
    occupied: list[tuple[int, int, int, int]] = []
    for label, center in sorted(
        labels,
        key=lambda item: int(item[0]) if item[0].isdigit() else item[0],
    ):
        badge = id_badge(label, font_size, str(font_path))
        badge_height, badge_width = badge.shape[:2]
        gap = max(12, font_size // 5)
        cx, cy = center
        right_first = int(label) % 2 == 0 if label.isdigit() else True
        right_x = cx + gap
        left_x = cx - gap - badge_width
        horizontal = [right_x, left_x] if right_first else [left_x, right_x]
        candidates: list[tuple[int, int]] = []
        # Try nearby corners first, then progressively stack labels farther
        # above/below the vehicle. Dense stopped traffic commonly needs the
        # second or third ring to keep three-digit badges legible.
        for ring in range(3):
            vertical_offset = gap + ring * (badge_height + gap // 2)
            candidates.extend(
                (
                    (horizontal[0], cy - vertical_offset - badge_height),
                    (horizontal[1], cy - vertical_offset - badge_height),
                    (horizontal[0], cy + vertical_offset),
                    (horizontal[1], cy + vertical_offset),
                )
            )
        candidates.extend(
            (
                (cx + gap + badge_width, cy - badge_height // 2),
                (cx - gap - badge_width * 2, cy - badge_height // 2),
                (horizontal[0], cy - badge_height // 2),
                (horizontal[1], cy - badge_height // 2),
            )
        )
        scored = []
        for order, (left, top) in enumerate(candidates):
            left = max(0, min(frame_width - badge_width, left))
            top = max(0, min(frame_height - badge_height, top))
            rectangle = (left, top, left + badge_width, top + badge_height)
            overlap = sum(rectangle_overlap_area(rectangle, old) for old in occupied)
            scored.append((overlap, order, rectangle))
        _, _, rectangle = min(scored)
        left, top, right, bottom = rectangle
        target = (
            max(left, min(right, cx)),
            max(top, min(bottom, cy)),
        )
        cv2.line(frame, center, target, (20, 20, 20), 6, cv2.LINE_AA)
        cv2.line(frame, center, target, (255, 255, 255), 3, cv2.LINE_AA)
        placed = draw_id_badge(
            frame,
            label,
            left=left,
            top=top,
            font_size=font_size,
            font_path=font_path,
        )
        occupied.append(placed)


def draw_legend(frame: np.ndarray) -> None:
    cv2.rectangle(frame, (8, 8), (204, 78), (15, 17, 19), cv2.FILLED)
    cv2.putText(
        frame, "SUMO NETWORK", (18, 27), cv2.FONT_HERSHEY_SIMPLEX,
        0.48, (255, 255, 255), 1, cv2.LINE_AA,
    )
    cv2.line(frame, (18, 44), (52, 44), PAST_TRAJECTORY_COLOR, 3, cv2.LINE_AA)
    cv2.putText(
        frame, "PAST", (61, 49), cv2.FONT_HERSHEY_SIMPLEX,
        0.48, (255, 255, 255), 1, cv2.LINE_AA,
    )
    cv2.line(frame, (18, 64), (52, 64), FUTURE_TRAJECTORY_COLOR, 3, cv2.LINE_AA)
    cv2.putText(
        frame, "FUTURE", (61, 69), cv2.FONT_HERSHEY_SIMPLEX,
        0.48, (255, 255, 255), 1, cv2.LINE_AA,
    )


def render_video(
    network: Path,
    trajectory: Path,
    output: Path,
    *,
    width: int,
    height: int,
    margin: int,
    car_icon: Path,
    motorcycle_icon: Path,
    label_font: Path,
    label_font_size: int,
    max_frames: int | None,
    begin: float | None,
    background_output: Path | None = None,
    force: bool,
) -> dict[str, int | float | str]:
    background_output = background_output or default_network_background_output(output)
    if output.exists() and not force:
        raise FileExistsError(f"影片已存在；如要覆蓋請加 --force: {output}")
    if background_output.exists() and not force:
        raise FileExistsError(
            f"SUMO net 底圖已存在；如要覆蓋請加 --force: {background_output}"
        )
    if width < 2 or height < 2 or width % 2 or height % 2:
        raise ValueError("影片寬高必須是大於 1 的偶數")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("找不到 ffmpeg")

    geometry = read_network(network)
    transform = make_transform(
        geometry, width=width, height=height, margin=margin
    )
    background = render_network_background(
        geometry, transform, width=width, height=height
    )
    timesteps = read_timesteps(trajectory)
    if begin is not None:
        timesteps = [timestep for timestep in timesteps if timestep.time >= begin]
    if max_frames is not None:
        if max_frames < 1:
            raise ValueError("max_frames 必須大於 0")
        timesteps = timesteps[:max_frames]
    if len(timesteps) < 2:
        raise ValueError("影片至少需要兩個 trajectory timestep")
    step_length = timesteps[1].time - timesteps[0].time
    fps = 1.0 / step_length
    vehicle_paths = build_vehicle_paths(timesteps, transform)
    rendered_observations: dict[str, int] = {}
    lanes_by_id = {lane.lane_id: lane for lane in geometry.lanes}
    icon_atlas = VehicleIconAtlas.load(car_icon, motorcycle_icon)

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.resolve().with_name(f".{output.stem}.partial.mp4")
    temporary.unlink(missing_ok=True)
    process = subprocess.Popen(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pixel_format", "bgr24",
            "-video_size", f"{width}x{height}",
            "-framerate", f"{fps:.9f}", "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(temporary),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    started = time.monotonic()
    completed = False
    try:
        if process.stdin is None:
            raise RuntimeError("ffmpeg stdin 不可用")
        for index, timestep in enumerate(timesteps):
            frame = background.copy()
            for state in timestep.vehicles:
                position = rendered_observations.get(state.vehicle_id, 0)
                path = vehicle_paths[state.vehicle_id]
                draw_trajectory_segment(
                    frame, path[position:], FUTURE_TRAJECTORY_COLOR
                )
                draw_trajectory_segment(
                    frame, path[: position + 1], PAST_TRAJECTORY_COLOR
                )

            labels = []
            for state in timestep.vehicles:
                center = draw_sumo_vehicle_icon(
                    frame,
                    front=transform.point(state.x, state.y),
                    angle=state.angle,
                    vehicle_type=state.vehicle_type,
                    vehicle_id=state.vehicle_id,
                    pixels_per_meter=transform.scale,
                    lane_width_m=(
                        lanes_by_id[state.lane_id].width
                        if state.lane_id in lanes_by_id
                        else 3.2
                    ),
                    icon_atlas=icon_atlas,
                )
                labels.append((state.vehicle_id.removeprefix("veh_"), center))
                rendered_observations[state.vehicle_id] = (
                    rendered_observations.get(state.vehicle_id, 0) + 1
                )

            draw_vehicle_labels(
                frame,
                labels,
                font_size=label_font_size,
                font_path=label_font,
            )
            draw_legend(frame)
            process.stdin.write(frame.tobytes())
            if index == 0 or (index + 1) % 250 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                print(
                    f"\rRendering {index + 1}/{len(timesteps)} frames "
                    f"({(index + 1) / elapsed:.1f} fps)",
                    end="", flush=True,
                )

        process.stdin.close()
        return_code = process.wait()
        error = (
            process.stderr.read().decode("utf-8", errors="replace").strip()
            if process.stderr is not None else ""
        )
        if return_code != 0:
            raise RuntimeError(f"ffmpeg 編碼失敗 ({return_code}): {error}")
        saved_background = save_network_background(
            background,
            background_output,
            force=force,
        )
        os.replace(temporary, output)
        completed = True
    finally:
        print()
        if not completed:
            if process.poll() is None:
                process.terminate()
                process.wait()
            temporary.unlink(missing_ok=True)

    return {
        "output": str(output.resolve()),
        "background_output": str(saved_background),
        "width": width,
        "height": height,
        "fps": fps,
        "frames": len(timesteps),
        "duration": len(timesteps) / fps,
        "elapsed": time.monotonic() - started,
        "lanes": len(geometry.lanes),
        "vehicles": len(vehicle_paths),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="以 SUMO net.xml 為底圖渲染 FCD trajectory MP4"
    )
    parser.add_argument("--network", type=Path, required=True)
    parser.add_argument("--trajectory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--background-output",
        type=Path,
        help="不含車輛與軌跡的 SUMO net PNG；預設與 MP4 同目錄的 *-net-background.png",
    )
    parser.add_argument("--width", type=int, default=464)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--margin", type=int, default=24)
    parser.add_argument("--car-icon", type=Path, default=DEFAULT_CAR_ICON)
    parser.add_argument(
        "--motorcycle-icon", type=Path, default=DEFAULT_MOTORCYCLE_ICON
    )
    parser.add_argument("--label-font", type=Path, default=DEFAULT_FONT)
    parser.add_argument("--label-font-size", type=int, default=76)
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--begin", type=float)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        result = render_video(
            arguments.network,
            arguments.trajectory,
            arguments.output,
            width=arguments.width,
            height=arguments.height,
            margin=arguments.margin,
            car_icon=arguments.car_icon,
            motorcycle_icon=arguments.motorcycle_icon,
            label_font=arguments.label_font,
            label_font_size=arguments.label_font_size,
            max_frames=arguments.max_frames,
            begin=arguments.begin,
            background_output=arguments.background_output,
            force=arguments.force,
        )
    except (ET.ParseError, FileExistsError, FileNotFoundError, OSError,
            RuntimeError, ValueError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(
        f"影片: {result['output']}\n"
        f"SUMO net 底圖: {result['background_output']}\n"
        f"{result['width']}x{result['height']}，{result['fps']:.6g} FPS，"
        f"{result['frames']} frames，{result['duration']:.1f}s，"
        f"{result['lanes']} lanes，{result['vehicles']} vehicles，"
        f"渲染 {result['elapsed']:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
