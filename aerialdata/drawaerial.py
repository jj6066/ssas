#!/usr/bin/env python3
"""Render carlist tracks on aerialmap.jpg as a synchronized MP4."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Sequence

import cv2
import numpy as np

from drawids import track_color
from geocord import (
    CameraRegistration,
    GeoConfig,
    RoadTransformation,
    load_camera_registration,
    load_ini,
)


Observation = tuple[int, int, int]


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    frames: int

    @property
    def duration(self) -> float:
        return self.frames / self.fps if self.fps > 0 else 0.0


def video_info(path: Path) -> VideoInfo:
    """Read the video properties needed for synchronization checks."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {path}")
    result = VideoInfo(
        width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
        height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        fps=float(capture.get(cv2.CAP_PROP_FPS)),
        frames=int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
    )
    capture.release()
    if result.width <= 0 or result.height <= 0 or result.fps <= 0:
        raise RuntimeError(f"影片資訊無效: {path}: {result}")
    return result


def read_aerial_tracks(
    database: Path,
    *,
    table: str = "carlist",
    anchor: str = "box-center",
    registration: CameraRegistration | None = None,
) -> tuple[dict[int, list[Observation]], int, int]:
    """Read a selected trajectory table as frame -> (ID, aerial x, aerial y)."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
        raise ValueError(f"不安全的資料表名稱: {table!r}")
    if not database.is_file():
        raise FileNotFoundError(f"找不到案例資料庫: {database}")
    if anchor not in ("box-center", "bottom-center"):
        raise ValueError(f"不支援的車輛定位點: {anchor}")
    quoted_table = f'"{table}"'
    required = {"id", "flag"}
    if anchor == "box-center":
        required.update(("left", "top", "width", "height"))
    else:
        required.update(("aer_x", "aer_y"))
    with sqlite3.connect(database) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            raise ValueError(f"資料庫沒有資料表: {table}")
        columns = {
            str(row[1])
            for row in connection.execute(f"PRAGMA table_info({quoted_table})")
        }
        missing = required - columns
        if missing:
            raise ValueError(f"{table} 缺少欄位: {', '.join(sorted(missing))}")
        if anchor == "box-center":
            rows = connection.execute(
                "SELECT id,flag,left,top,width,height "
                f"FROM {quoted_table} ORDER BY id,flag"
            ).fetchall()
        else:
            rows = connection.execute(
                f"SELECT id,flag,aer_x,aer_y FROM {quoted_table} ORDER BY id,flag"
            ).fetchall()
    if not rows:
        raise ValueError(f"{table} 沒有任何軌跡資料")

    transformation = (
        RoadTransformation.from_database(database)
        if anchor == "box-center"
        else None
    )
    by_frame: dict[int, list[Observation]] = {}
    seen: set[tuple[int, int]] = set()
    stable_ids: set[int] = set()
    for row in rows:
        frame_id, stable_id = row[:2]
        if anchor == "box-center":
            _, _, left, top, box_width, box_height = row
            assert transformation is not None
            center_x = int(round(float(left) + float(box_width) / 2.0))
            center_y = int(round(float(top) + float(box_height) / 2.0))
            if registration is not None:
                matrix = np.asarray(
                    registration.matrix_for_frame(int(frame_id)),
                    dtype=np.float64,
                )
                point = matrix @ np.array(
                    (center_x, center_y, 1.0), dtype=np.float64
                )
                if abs(float(point[2])) >= 1e-12:
                    center_x = float(point[0] / point[2])
                    center_y = float(point[1] / point[2])
            aerial_x, aerial_y = transformation.image_to_aerial_index(
                center_x,
                center_y,
            )
        else:
            _, _, aerial_x, aerial_y = row
        frame_number = int(frame_id)
        track_id = int(stable_id)
        key = (frame_number, track_id)
        if key in seen:
            raise ValueError(
                f"stable ID {track_id} 在 frame {frame_number} 有多筆資料"
            )
        seen.add(key)
        stable_ids.add(track_id)
        by_frame.setdefault(frame_number, []).append(
            (track_id, int(aerial_x), int(aerial_y))
        )
    return by_frame, len(rows), len(stable_ids)


def draw_vehicle_marker(
    frame: np.ndarray,
    center: tuple[int, int],
    stable_id: int,
    marker_width: int,
    marker_height: int,
) -> None:
    """Draw a centered blue rectangle with a white stable ID."""
    frame_height, frame_width = frame.shape[:2]
    left = center[0] - marker_width // 2
    top = center[1] - marker_height // 2
    right = left + marker_width - 1
    bottom = top + marker_height - 1
    clipped_left = max(0, left)
    clipped_top = max(0, top)
    clipped_right = min(frame_width - 1, right)
    clipped_bottom = min(frame_height - 1, bottom)
    if clipped_left > clipped_right or clipped_top > clipped_bottom:
        return

    blue = (255, 0, 0)
    white = (255, 255, 255)
    cv2.rectangle(
        frame,
        (clipped_left, clipped_top),
        (clipped_right, clipped_bottom),
        blue,
        cv2.FILLED,
    )
    cv2.rectangle(
        frame,
        (clipped_left, clipped_top),
        (clipped_right, clipped_bottom),
        white,
        1,
    )

    label = str(stable_id)
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = 0.9
    thickness = 2
    (text_width, text_height), baseline = cv2.getTextSize(
        label, font, font_scale, thickness
    )
    text_x = center[0] - text_width // 2
    text_y = center[1] + (text_height - baseline) // 2
    text_x = max(clipped_left + 1, min(text_x, clipped_right - text_width))
    text_y = max(
        clipped_top + text_height,
        min(text_y, clipped_bottom - baseline),
    )
    cv2.putText(
        frame,
        label,
        (text_x, text_y),
        font,
        font_scale,
        white,
        thickness,
        cv2.LINE_AA,
    )


def draw_aerial_video(
    config: GeoConfig,
    output: Path,
    *,
    table: str = "carlist",
    aerialmap: Path | None = None,
    marker_width: int = 96,
    marker_height: int = 54,
    trail_width: int = 3,
    anchor: str = "box-center",
    codec: str = "mp4v",
    force: bool = False,
    max_frames: int | None = None,
) -> dict[str, int | float | str]:
    source = config.video
    background_path = aerialmap or config.case_path / "aerialmap.jpg"
    if not source.is_file():
        raise FileNotFoundError(f"找不到原始影片: {source}")
    if not background_path.is_file():
        raise FileNotFoundError(f"找不到 aerialmap: {background_path}")
    if output.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output}")
    if max_frames is not None and max_frames < 1:
        raise ValueError("--max-frames 必須大於 0")
    if marker_width < 1 or marker_height < 1:
        raise ValueError("--marker-width 與 --marker-height 必須大於 0")
    if trail_width < 1:
        raise ValueError("--trail-width 必須大於 0")
    if len(codec) != 4:
        raise ValueError("--codec 必須是四個字元，例如 mp4v")

    source_info = video_info(source)
    background = cv2.imread(str(background_path), cv2.IMREAD_COLOR)
    if background is None:
        raise RuntimeError(f"OpenCV 無法讀取 aerialmap: {background_path}")
    height, width = background.shape[:2]
    registration_path = config.case_path / "camera_registration.json"
    registration = (
        load_camera_registration(registration_path)
        if registration_path.is_file()
        else None
    )
    rows_by_frame, row_count, track_count = read_aerial_tracks(
        config.database,
        table=table,
        anchor=anchor,
        registration=registration,
    )
    target_frames = source_info.frames
    if max_frames is not None:
        target_frames = min(target_frames, max_frames)

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial{output.suffix}")
    temporary.unlink(missing_ok=True)
    writer = cv2.VideoWriter(
        str(temporary),
        cv2.VideoWriter_fourcc(*codec),
        source_info.fps,
        (width, height),
    )
    if not writer.isOpened():
        raise RuntimeError(f"無法建立輸出影片: {temporary}")
    active: dict[int, list[tuple[int, int]]] = {}
    started = time.monotonic()
    completed = False
    written = 0
    try:
        for frame_number in range(target_frames):
            observations = rows_by_frame.get(frame_number, ())
            current_ids = {stable_id for stable_id, _, _ in observations}
            for stable_id in tuple(active):
                if stable_id not in current_ids:
                    del active[stable_id]

            for stable_id, aerial_x, aerial_y in observations:
                point = (
                    max(0, min(aerial_x, width - 1)),
                    max(0, min(aerial_y, height - 1)),
                )
                active.setdefault(stable_id, []).append(point)

            frame = background.copy()
            for stable_id, trajectory in active.items():
                color = track_color(stable_id)
                if len(trajectory) > 1:
                    points = np.asarray(trajectory, dtype=np.int32).reshape((-1, 1, 2))
                    cv2.polylines(
                        frame, [points], False, color, trail_width, cv2.LINE_AA
                    )
                else:
                    cv2.circle(frame, trajectory[0], trail_width, color, cv2.FILLED)

            for stable_id, aerial_x, aerial_y in observations:
                point = (
                    max(0, min(aerial_x, width - 1)),
                    max(0, min(aerial_y, height - 1)),
                )
                draw_vehicle_marker(
                    frame,
                    point,
                    stable_id,
                    marker_width,
                    marker_height,
                )

            writer.write(frame)
            written += 1
            if written == 1 or written % 250 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                print(
                    f"\rDrawing aerial {written}/{target_frames} frames "
                    f"({written / elapsed:.2f} fps)",
                    end="",
                    flush=True,
                )
        completed = written == target_frames and written > 0
    finally:
        try:
            writer.release()
        finally:
            print()

    if not completed:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("aerial 軌跡影片沒有完整產生")
    os.replace(temporary, output)
    rendered_info = video_info(output)
    if (rendered_info.width, rendered_info.height) != (width, height):
        output.unlink(missing_ok=True)
        raise RuntimeError(
            f"輸出尺寸錯誤: {rendered_info.width}x{rendered_info.height}，"
            f"預期 {width}x{height}"
        )
    return {
        "input": str(source),
        "output": str(output),
        "aerialmap": str(background_path),
        "width": width,
        "height": height,
        "fps": rendered_info.fps,
        "frames": rendered_info.frames,
        "rows": row_count,
        "tracks": track_count,
        "table": table,
        "anchor": anchor,
        "registration": "enabled" if registration is not None else "none",
        "elapsed_seconds": time.monotonic() - started,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="把 carlist 的 aerial 座標、藍色 ID 矩形與軌跡畫成空拍俯視影片"
    )
    parser.add_argument("--json", type=Path, default=Path(__file__).with_name("ini.json"))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--table",
        default="carlist",
        help="要繪製的軌跡資料表，例如 carlist 或 carlist1",
    )
    parser.add_argument("--aerialmap", type=Path)
    parser.add_argument("--marker-width", type=int, default=96)
    parser.add_argument("--marker-height", type=int, default=54)
    parser.add_argument("--trail-width", type=int, default=3)
    parser.add_argument(
        "--anchor",
        choices=("box-center", "bottom-center"),
        default="box-center",
        help="比較影片預設使用車框中心；地面接觸點可選 bottom-center",
    )
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        config = load_ini(arguments.json)
        output = arguments.output or (
            config.videos_path / f"{config.casename}-{arguments.table}-aerial.mp4"
        )
        result = draw_aerial_video(
            config,
            output,
            table=arguments.table,
            aerialmap=arguments.aerialmap,
            marker_width=arguments.marker_width,
            marker_height=arguments.marker_height,
            trail_width=arguments.trail_width,
            anchor=arguments.anchor,
            codec=arguments.codec,
            force=arguments.force,
            max_frames=arguments.max_frames,
        )
        reference = config.videos_path / f"{config.casename}-{arguments.table}-ids.mp4"
        reference_info = video_info(reference) if reference.is_file() else None
    except (
        FileExistsError,
        FileNotFoundError,
        OSError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
    ) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸出: {result['output']}")
    print(
        f"尺寸={result['width']}x{result['height']}，fps={result['fps']:.6g}，"
        f"frames={result['frames']}"
    )
    print(
        f"資料表={result['table']}，軌跡={result['tracks']}，"
        f"資料={result['rows']} 筆"
    )
    print(f"車輛定位點: {result['anchor']}")
    print(f"相機 registration: {result['registration']}")
    print(f"耗時: {result['elapsed_seconds']:.2f} 秒")
    if reference_info is None:
        print(f"比較影片不存在: {reference}")
    else:
        frame_match = reference_info.frames == result["frames"]
        fps_match = abs(reference_info.fps - float(result["fps"])) < 1e-6
        print(
            f"比較 {reference.name}: {reference_info.width}x{reference_info.height}，"
            f"fps={reference_info.fps:.6g}，frames={reference_info.frames}"
        )
        print(f"時間同步: fps={'相同' if fps_match else '不同'}，frames={'相同' if frame_match else '不同'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
