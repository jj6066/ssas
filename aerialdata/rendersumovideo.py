#!/usr/bin/env python3
"""Render a corrected SUMO FCD replay directly to an aerial-map MP4."""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Sequence

import cv2
import numpy as np

from replaytrajectory import TYPE_PROPERTIES, deterministic_color, read_timesteps


GRID_METERS = 0.03
PAST_TRAJECTORY_COLOR = (0, 220, 0)
FUTURE_TRAJECTORY_COLOR = (0, 165, 255)
TRAJECTORY_OUTLINE_COLOR = (20, 20, 20)


def vehicle_polygon(
    front: tuple[float, float],
    angle: float,
    length: float,
    width: float,
    pixels_per_meter_x: float,
    pixels_per_meter_y: float,
) -> np.ndarray:
    radians = math.radians(angle)
    forward = np.array(
        [math.sin(radians) * pixels_per_meter_x,
         -math.cos(radians) * pixels_per_meter_y],
        dtype=np.float64,
    )
    right = np.array(
        [math.cos(radians) * pixels_per_meter_x,
         math.sin(radians) * pixels_per_meter_y],
        dtype=np.float64,
    )
    # SUMO x/y is the center of the front bumper, not the vehicle center.
    center_array = np.asarray(front, dtype=np.float64) - forward * length / 2
    corners = [
        center_array + forward * length / 2 + right * width / 2,
        center_array + forward * length / 2 - right * width / 2,
        center_array - forward * length / 2 - right * width / 2,
        center_array - forward * length / 2 + right * width / 2,
    ]
    return np.rint(corners).astype(np.int32)


def trajectory_point(
    x: float,
    y: float,
    *,
    source_height: int,
    scale_x: float,
    scale_y: float,
) -> tuple[int, int]:
    """Convert a SUMO FCD position to a pixel on the resized aerial map."""
    return (
        round(x / GRID_METERS * scale_x),
        round((source_height - 1 - y / GRID_METERS) * scale_y),
    )


def build_vehicle_paths(
    timesteps,
    *,
    source_height: int,
    scale_x: float,
    scale_y: float,
) -> dict[str, np.ndarray]:
    """Collect the complete, chronological pixel path for every vehicle."""
    paths: dict[str, list[tuple[int, int]]] = {}
    for timestep in timesteps:
        for state in timestep.vehicles:
            paths.setdefault(state.vehicle_id, []).append(
                trajectory_point(
                    state.x,
                    state.y,
                    source_height=source_height,
                    scale_x=scale_x,
                    scale_y=scale_y,
                )
            )
    return {
        vehicle_id: np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))
        for vehicle_id, points in paths.items()
    }


def draw_trajectory_segment(
    frame: np.ndarray,
    points: np.ndarray,
    color: tuple[int, int, int],
) -> None:
    """Draw an outlined trajectory segment so it remains visible on the map."""
    if len(points) < 2:
        return
    cv2.polylines(
        frame, [points], False, TRAJECTORY_OUTLINE_COLOR, 5, cv2.LINE_AA
    )
    cv2.polylines(frame, [points], False, color, 3, cv2.LINE_AA)


def draw_trajectory_legend(frame: np.ndarray) -> None:
    """Explain the fixed past/future colors without obscuring the roadway."""
    cv2.rectangle(frame, (8, 8), (176, 57), (20, 20, 20), cv2.FILLED)
    cv2.line(frame, (18, 24), (52, 24), PAST_TRAJECTORY_COLOR, 3, cv2.LINE_AA)
    cv2.putText(
        frame, "PAST", (61, 29), cv2.FONT_HERSHEY_SIMPLEX,
        0.48, (255, 255, 255), 1, cv2.LINE_AA,
    )
    cv2.line(frame, (18, 44), (52, 44), FUTURE_TRAJECTORY_COLOR, 3, cv2.LINE_AA)
    cv2.putText(
        frame, "FUTURE", (61, 49), cv2.FONT_HERSHEY_SIMPLEX,
        0.48, (255, 255, 255), 1, cv2.LINE_AA,
    )


def render_video(
    trajectory: Path,
    aerialmap: Path,
    output: Path,
    *,
    width: int,
    height: int,
    force: bool,
) -> dict[str, int | float | str]:
    if not aerialmap.is_file():
        raise FileNotFoundError(f"找不到 aerialmap: {aerialmap}")
    if output.exists() and not force:
        raise FileExistsError(f"影片已存在；如要覆蓋請加 --force: {output}")
    if width < 2 or height < 2 or width % 2 or height % 2:
        raise ValueError("影片寬高必須是大於 1 的偶數")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("找不到 ffmpeg")

    timesteps = read_timesteps(trajectory)
    if len(timesteps) < 2:
        raise ValueError("影片至少需要兩個 trajectory timestep")
    step_length = timesteps[1].time - timesteps[0].time
    fps = 1.0 / step_length

    source = cv2.imread(str(aerialmap), cv2.IMREAD_COLOR)
    if source is None:
        raise RuntimeError(f"OpenCV 無法讀取 aerialmap: {aerialmap}")
    source_height, source_width = source.shape[:2]
    background = cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)
    scale_x = width / source_width
    scale_y = height / source_height
    pixels_per_meter_x = scale_x / GRID_METERS
    pixels_per_meter_y = scale_y / GRID_METERS
    vehicle_paths = build_vehicle_paths(
        timesteps,
        source_height=source_height,
        scale_x=scale_x,
        scale_y=scale_y,
    )
    rendered_observations: dict[str, int] = {}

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
            labels: list[tuple[str, tuple[int, int]]] = []

            # Draw complete paths below the vehicle bodies. The current point
            # belongs to both segments, producing one continuous trajectory.
            for state in timestep.vehicles:
                current_position = rendered_observations.get(state.vehicle_id, 0)
                path = vehicle_paths[state.vehicle_id]
                draw_trajectory_segment(
                    frame,
                    path[current_position:],
                    FUTURE_TRAJECTORY_COLOR,
                )
                draw_trajectory_segment(
                    frame,
                    path[: current_position + 1],
                    PAST_TRAJECTORY_COLOR,
                )

            for state in timestep.vehicles:
                front = trajectory_point(
                    state.x,
                    state.y,
                    source_height=source_height,
                    scale_x=scale_x,
                    scale_y=scale_y,
                )
                _, length, vehicle_width = TYPE_PROPERTIES.get(
                    state.vehicle_type, TYPE_PROPERTIES["passenger"]
                )
                polygon = vehicle_polygon(
                    front,
                    state.angle,
                    length,
                    vehicle_width,
                    pixels_per_meter_x,
                    pixels_per_meter_y,
                )
                red, green, blue, _ = deterministic_color(state.vehicle_id)
                color = (blue, green, red)
                cv2.fillConvexPoly(frame, polygon, color, cv2.LINE_AA)
                cv2.polylines(frame, [polygon], True, (255, 255, 255), 1, cv2.LINE_AA)
                label_center = np.mean(polygon, axis=0)
                labels.append(
                    (
                        state.vehicle_id.removeprefix("veh_"),
                        (round(float(label_center[0])), round(float(label_center[1]))),
                    )
                )
                rendered_observations[state.vehicle_id] = (
                    rendered_observations.get(state.vehicle_id, 0) + 1
                )

            for label, center in labels:
                font = cv2.FONT_HERSHEY_SIMPLEX
                font_scale = 0.55
                thickness = 2
                (text_width, text_height), _ = cv2.getTextSize(
                    label, font, font_scale, thickness
                )
                origin = (
                    max(0, min(width - text_width, center[0] - text_width // 2)),
                    max(text_height, min(height - 2, center[1] - 12)),
                )
                cv2.putText(
                    frame, label, origin, font, font_scale,
                    (255, 0, 0), thickness, cv2.LINE_AA,
                )

            draw_trajectory_legend(frame)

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
        "width": width,
        "height": height,
        "fps": fps,
        "frames": len(timesteps),
        "duration": len(timesteps) / fps,
        "elapsed": time.monotonic() - started,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="將校正後 SUMO FCD 在 aerialmap 上渲染為 MP4"
    )
    parser.add_argument("--trajectory", type=Path, required=True)
    parser.add_argument("--aerialmap", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=464)
    parser.add_argument("--height", type=int, default=1280)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        result = render_video(
            arguments.trajectory,
            arguments.aerialmap,
            arguments.output,
            width=arguments.width,
            height=arguments.height,
            force=arguments.force,
        )
    except (FileExistsError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(
        f"影片: {result['output']}\n"
        f"{result['width']}x{result['height']}，{result['fps']:.6g} FPS，"
        f"{result['frames']} frames，{result['duration']:.1f}s，"
        f"渲染 {result['elapsed']:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
