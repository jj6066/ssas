#!/usr/bin/env python3
"""Render calibrated tracked positions on a Calibration aerial map as MP4."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time
from typing import Sequence
from uuid import UUID

import cv2
import numpy as np
import psycopg
from psycopg.rows import dict_row


Observation = tuple[int, float, float]

# The original Calibration canvas is 912 px wide.  Keep the visual overlays
# legible when that tall canvas is fitted into a player, while retaining the
# exact calibrated image size and all measured positions.
OVERLAY_REFERENCE_MIN_DIMENSION = 912


def _worker_dsn() -> tuple[str, str | None]:
    dsn = (os.environ.get("SSAS_DATABASE_DSN") or os.environ.get(
        "AERIALDATA_POSTGRES_DSN", ""
    )).strip()
    password = os.environ.get("SSAS_LOCAL_POSTGRES_PASSWORD")
    if dsn:
        return dsn, password
    user = os.environ.get("SSAS_LOCAL_POSTGRES_USER", "postgres").strip()
    return f"dbname=ssas host=127.0.0.1 user={user}", password


def track_color(vehicle_id: int) -> tuple[int, int, int]:
    """Return a deterministic bright BGR colour for one tracked vehicle."""
    hue = int((vehicle_id * 137.508) % 180)
    hsv = np.uint8([[[hue, 230, 255]]])
    blue, green, red = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0]
    return int(blue), int(green), int(red)


def ground_to_pixel(
    x_m: float, y_m: float, grid_meters: float, width: int, height: int
) -> tuple[int, int] | None:
    """Convert calibrated ground metres to an in-bounds aerial-map pixel."""
    if grid_meters <= 0:
        raise ValueError("grid_meters 必須大於 0")
    x = int(round(x_m / grid_meters))
    y = int(round(y_m / grid_meters))
    if not (0 <= x < width and 0 <= y < height):
        return None
    return x, y


def overlay_scale(width: int, height: int) -> float:
    """Scale replay overlays from the Calibration canvas, never its geometry."""
    if width < 1 or height < 1:
        raise ValueError("aerial replay 畫布尺寸必須大於 0")
    return min(width, height) / OVERLAY_REFERENCE_MIN_DIMENSION


def draw_vehicle_overlay(
    frame: np.ndarray,
    vehicle_id: int,
    point: tuple[int, int],
    colour: tuple[int, int, int],
    *,
    scale: float,
) -> None:
    """Draw a measured position and an accessible red/white ID badge.

    The point remains the exact calibrated location.  Only its presentation
    grows with the canvas; the red badge is deliberately independent from the
    per-vehicle trajectory colour.
    """
    if scale <= 0:
        raise ValueError("overlay scale 必須大於 0")
    height, width = frame.shape[:2]
    radius = max(5, round(14 * scale))
    outline = max(1, round(2 * scale))
    cv2.circle(frame, point, radius, colour, cv2.FILLED, cv2.LINE_AA)
    cv2.circle(frame, point, radius, (255, 255, 255), outline, cv2.LINE_AA)

    font_scale = max(0.45, 0.72 * scale)
    text_thickness = max(1, round(2 * scale))
    text = str(vehicle_id)
    (text_width, text_height), baseline = cv2.getTextSize(
        text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_thickness
    )
    padding_x = max(5, round(7 * scale))
    padding_y = max(3, round(5 * scale))
    badge_width = text_width + padding_x * 2
    badge_height = text_height + baseline + padding_y * 2
    desired_left = point[0] + radius + max(4, round(6 * scale))
    desired_top = point[1] - radius - badge_height - max(3, round(5 * scale))
    left = max(0, min(width - badge_width, desired_left))
    top = max(0, min(height - badge_height, desired_top))
    right = left + badge_width - 1
    bottom = top + badge_height - 1
    border = max(1, round(2 * scale))
    cv2.rectangle(frame, (left, top), (right, bottom), (255, 255, 255), cv2.FILLED)
    cv2.rectangle(
        frame,
        (left + border, top + border),
        (right - border, bottom - border),
        (0, 0, 220),
        cv2.FILLED,
    )
    cv2.putText(
        frame,
        text,
        (left + padding_x, top + padding_y + text_height),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (255, 255, 255),
        text_thickness,
        cv2.LINE_AA,
    )


def load_tracks(
    dsn: str, password: str | None, run_id: UUID
) -> tuple[dict[int, list[Observation]], int, int]:
    """Load calibrated, verified tracking positions for one Processing Run."""
    kwargs = {"password": password} if password else {}
    by_frame: dict[int, list[Observation]] = {}
    rows = 0
    vehicles: set[int] = set()
    with psycopg.connect(dsn, row_factory=dict_row, **kwargs) as connection:
        with connection.cursor(name="aerial_replay_tracks") as cursor:
            cursor.execute(
                """
                SELECT flag AS vehicle_id,frameid AS frame_number,
                       bottom_center_x_m AS aerial_x_m,bottom_center_y_m AS aerial_y_m
                FROM tracking.carlist
                WHERE run_id=%s AND flag>=0 AND classid IS NOT NULL
                  AND bottom_center_x_m IS NOT NULL AND bottom_center_y_m IS NOT NULL
                ORDER BY frameid,flag
                """,
                (run_id,),
            )
            for row in cursor:
                frame = int(row["frame_number"])
                vehicle = int(row["vehicle_id"])
                by_frame.setdefault(frame, []).append(
                    (vehicle, float(row["aerial_x_m"]), float(row["aerial_y_m"]))
                )
                vehicles.add(vehicle)
                rows += 1
    if rows == 0:
        raise ValueError("processing run 沒有可供 aerial replay 使用的 calibrated tracks")
    return by_frame, rows, len(vehicles)


def render_aerial_replay(
    aerialmap: Path,
    output: Path,
    tracks_by_frame: dict[int, list[Observation]],
    *,
    grid_meters: float,
    fps: float,
    frame_count: int,
    codec: str = "mp4v",
    force: bool = False,
) -> dict[str, int | float | str]:
    """Write one frame per source frame, preserving tracking-video timing."""
    if not aerialmap.is_file():
        raise FileNotFoundError(f"找不到 Calibration aerial map: {aerialmap}")
    if fps <= 0 or frame_count < 1:
        raise ValueError("aerial replay 需要正確的 fps 與 frame_count")
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元")
    if output.exists() and not force:
        raise FileExistsError(f"aerial replay MP4 已存在: {output}")
    background = cv2.imread(str(aerialmap), cv2.IMREAD_COLOR)
    if background is None:
        raise RuntimeError(f"OpenCV 無法讀取 Calibration aerial map: {aerialmap}")
    height, width = background.shape[:2]
    visual_scale = overlay_scale(width, height)
    trail_thickness = max(2, round(3 * visual_scale))
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f".{output.stem}.partial{output.suffix}")
    partial.unlink(missing_ok=True)
    writer = cv2.VideoWriter(
        str(partial), cv2.VideoWriter_fourcc(*codec), fps, (width, height)
    )
    if not writer.isOpened():
        raise RuntimeError(f"無法建立 aerial replay MP4: {partial}")
    active: dict[int, list[tuple[int, int]]] = {}
    written = 0
    started = time.monotonic()
    try:
        for frame_number in range(frame_count):
            current: dict[int, tuple[int, int]] = {}
            for vehicle_id, x_m, y_m in tracks_by_frame.get(frame_number, ()):
                point = ground_to_pixel(x_m, y_m, grid_meters, width, height)
                if point is not None:
                    current[vehicle_id] = point
            for vehicle_id in tuple(active):
                if vehicle_id not in current:
                    del active[vehicle_id]
            for vehicle_id, point in current.items():
                active.setdefault(vehicle_id, []).append(point)
            frame = background.copy()
            for vehicle_id, trail in active.items():
                if len(trail) > 1:
                    points = np.asarray(trail, dtype=np.int32).reshape((-1, 1, 2))
                    cv2.polylines(
                        frame, [points], False, track_color(vehicle_id),
                        trail_thickness, cv2.LINE_AA,
                    )
            for vehicle_id, point in current.items():
                draw_vehicle_overlay(
                    frame, vehicle_id, point, track_color(vehicle_id),
                    scale=visual_scale,
                )
            writer.write(frame)
            written += 1
    finally:
        writer.release()
    if written != frame_count:
        partial.unlink(missing_ok=True)
        raise RuntimeError("aerial replay 沒有完整產生所有來源影片 frames")
    os.replace(partial, output)
    return {"aerialmap": str(aerialmap), "output": str(output), "width": width,
            "height": height, "fps": fps, "frames": written,
            "elapsed_seconds": time.monotonic() - started}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--aerialmap", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--frame-count", type=int, required=True)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        dsn, password = _worker_dsn()
        tracks, rows, vehicles = load_tracks(dsn, password, arguments.run_id)
        result = render_aerial_replay(
            arguments.aerialmap, arguments.output, tracks,
            grid_meters=arguments.grid_meters, fps=arguments.fps,
            frame_count=arguments.frame_count,
            force=arguments.force,
        )
    except (FileExistsError, FileNotFoundError, OSError, RuntimeError, ValueError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(f"aerial replay: {result['output']}; frames={result['frames']}; tracks={vehicles}; rows={rows}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
