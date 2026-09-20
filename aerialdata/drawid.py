#!/usr/bin/env python3
"""Draw one stable vehicle ID and its trajectory on the original video."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sqlite3
import sys
from typing import Sequence

import cv2
import numpy as np

from geocord import GeoConfig, load_ini


def point_in_polygon(
    point: tuple[float, float],
    polygon: Sequence[tuple[float, float]],
) -> bool:
    """Return True when a point is inside or on the polygon boundary."""
    x, y = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current
        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross) <= 1e-9:
            dot = (x - x1) * (x - x2) + (y - y1) * (y - y2)
            if dot <= 1e-9:
                return True
        if (y1 > y) != (y2 > y):
            intersection_x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < intersection_x:
                inside = not inside
        previous = current
    return inside


def read_track_rows(
    database: Path, stable_id: int, *, table: str = "carlist"
) -> dict[int, tuple[int, int, int, int, int, int]]:
    """Read one stable ID, keyed by zero-based source-video frame number."""
    if not database.is_file():
        raise FileNotFoundError(f"找不到案例資料庫: {database}")
    expected = {
        "id", "left", "top", "width", "height", "ct_x", "ct_y", "flag"
    }
    quoted_table = '"' + table.replace('"', '""') + '"'
    with sqlite3.connect(database) as connection:
        columns = {
            str(row[1])
            for row in connection.execute(f"PRAGMA table_info({quoted_table})")
        }
        if not columns:
            raise ValueError(f"找不到資料表: {table}")
        missing = expected - columns
        if missing:
            raise ValueError(f"{table} 缺少欄位: {', '.join(sorted(missing))}")
        rows = connection.execute(
            "SELECT id,left,top,width,height,ct_x,ct_y "
            f"FROM {quoted_table} WHERE flag=? ORDER BY id",
            (stable_id,),
        ).fetchall()
    if not rows:
        raise ValueError(f"{table} 找不到 stable ID {stable_id}")

    by_frame: dict[int, tuple[int, int, int, int, int, int]] = {}
    for frame_id, left, top, width, height, center_x, center_y in rows:
        frame_number = int(frame_id)
        if frame_number in by_frame:
            raise ValueError(
                f"stable ID {stable_id} 在 frame {frame_number} 有多筆資料"
            )
        by_frame[frame_number] = (
            int(left),
            int(top),
            int(width),
            int(height),
            int(center_x),
            int(center_y),
        )
    return by_frame


def draw_id_video(
    config: GeoConfig,
    stable_id: int,
    output: Path,
    *,
    table: str = "carlist",
    codec: str = "mp4v",
    force: bool = False,
) -> dict[str, int | float | str]:
    video = config.video
    database = config.database
    if not video.is_file():
        raise FileNotFoundError(f"找不到原始影片: {video}")
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元，例如 mp4v")
    if output.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output}")

    rows = read_track_rows(database, stable_id, table=table)
    first_frame = min(rows)
    last_frame = max(rows)
    polygon = tuple(config.image_points)  # LT, RT, RB, LB

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    if width <= 0 or height <= 0 or fps <= 0:
        capture.release()
        raise RuntimeError(
            f"影片資訊無效: width={width}, height={height}, fps={fps}"
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial{output.suffix}")
    temporary.unlink(missing_ok=True)
    writer = cv2.VideoWriter(
        str(temporary),
        cv2.VideoWriter_fourcc(*codec),
        fps,
        (width, height),
    )
    if not writer.isOpened():
        capture.release()
        raise RuntimeError(f"無法建立輸出影片: {temporary}")

    capture.set(cv2.CAP_PROP_POS_FRAMES, first_frame)
    trajectory: list[tuple[int, int]] = []
    source_frame = first_frame
    written_frames = 0
    stopped_outside = False
    completed = False
    try:
        while source_frame <= last_frame:
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            observation = rows.get(source_frame)
            if observation is not None:
                left, top, box_width, box_height, center_x, center_y = observation
                if not point_in_polygon((center_x, center_y), polygon):
                    stopped_outside = True
                    completed = True
                    break
                trajectory.append((center_x, center_y))

                right = min(width - 1, max(0, left + box_width))
                bottom = min(height - 1, max(0, top + box_height))
                left = min(width - 1, max(0, left))
                top = min(height - 1, max(0, top))
                cv2.rectangle(frame, (left, top), (right, bottom), (0, 255, 0), 2)
                cv2.putText(
                    frame,
                    f"ID {stable_id}",
                    (left, max(20, top - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 0),
                    2,
                    cv2.LINE_AA,
                )

            if len(trajectory) >= 2:
                points = np.asarray(trajectory, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(
                    frame,
                    [points],
                    False,
                    (0, 0, 255),
                    2,
                    cv2.LINE_AA,
                )
            if trajectory:
                cv2.circle(frame, trajectory[-1], 4, (0, 255, 255), cv2.FILLED)

            writer.write(frame)
            written_frames += 1
            source_frame += 1
        else:
            completed = True
    finally:
        capture.release()
        writer.release()

    if not completed or written_frames == 0:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("ID 影片沒有成功產生任何 frame")
    os.replace(temporary, output)
    return {
        "input": str(video),
        "output": str(output),
        "stable_id": stable_id,
        "table": table,
        "first_source_frame": first_frame,
        "last_source_frame": source_frame - 1,
        "written_frames": written_frames,
        "fps": fps,
        "stopped_outside": int(stopped_outside),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="在原始影片中只畫指定 stable ID 的框與軌跡"
    )
    parser.add_argument("--json", type=Path, required=True, help="路段 JSON 設定檔")
    parser.add_argument(
        "--id",
        type=int,
        dest="stable_id",
        help="stable ID；未指定時由終端輸入",
    )
    parser.add_argument(
        "--table",
        default="carlist",
        metavar="TABLENAME",
        help="軌跡資料表（預設: carlist）",
    )
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        config = load_ini(arguments.json)
        stable_id = arguments.stable_id
        if stable_id is None:
            value = input("請輸入要繪製的 stable ID: ").strip()
            stable_id = int(value)
        if stable_id < 1:
            raise ValueError("stable ID 必須大於 0")
        output = config.videos_path / f"{config.casename}-{stable_id}.mp4"
        result = draw_id_video(
            config,
            stable_id,
            output,
            table=arguments.table,
            codec=arguments.codec,
            force=arguments.force,
        )
    except (
        EOFError,
        FileExistsError,
        FileNotFoundError,
        OSError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
    ) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸入: {result['input']}")
    print(f"stable ID: {result['stable_id']}")
    print(f"資料表: {result['table']}")
    print(
        f"來源 frames: {result['first_source_frame']}.."
        f"{result['last_source_frame']}，輸出 {result['written_frames']} frames"
    )
    if result["stopped_outside"]:
        print("ID bottom-center 已超出路段邊界，影片已停止")
    else:
        print("影片於此 ID 最後一筆追蹤資料停止")
    print(f"輸出: {result['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
