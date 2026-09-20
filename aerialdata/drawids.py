#!/usr/bin/env python3
"""Draw the active stable-ID trajectories on a case video."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from typing import Sequence

import cv2
import numpy as np
import psycopg

from geocord import GeoConfig, load_ini
from video_overlay import DEFAULT_FONT, draw_id_badge, id_badge


Observation = tuple[int, int, int]


def track_color(stable_id: int) -> tuple[int, int, int]:
    """Return a deterministic bright BGR color for one stable ID."""
    hue = int((stable_id * 137.508) % 180)
    hsv = np.uint8([[[hue, 230, 255]]])
    blue, green, red = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0]
    return int(blue), int(green), int(red)


def read_all_tracks(
    database: Path,
    *,
    table: str = "carlist",
    anchor: str = "box-center",
) -> tuple[dict[int, list[Observation]], int, int]:
    """Read all stable IDs as frame -> (stable ID, center x, center y)."""
    if not database.is_file():
        raise FileNotFoundError(f"找不到案例資料庫: {database}")
    if anchor not in ("box-center", "bottom-center"):
        raise ValueError(f"不支援的車輛定位點: {anchor}")
    expected = {"id", "flag"}
    if anchor == "box-center":
        expected.update(("left", "top", "width", "height"))
    else:
        expected.update(("ct_x", "ct_y"))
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
        if anchor == "box-center":
            rows = connection.execute(
                "SELECT id,flag,left,top,width,height "
                f"FROM {quoted_table} ORDER BY id,flag"
            ).fetchall()
        else:
            rows = connection.execute(
                f"SELECT id,flag,ct_x,ct_y FROM {quoted_table} ORDER BY id,flag"
            ).fetchall()
    if not rows:
        raise ValueError(f"{table} 沒有任何軌跡資料")

    by_frame: dict[int, list[Observation]] = {}
    seen: set[tuple[int, int]] = set()
    stable_ids: set[int] = set()
    for row in rows:
        frame_id, stable_id = row[:2]
        if anchor == "box-center":
            _, _, left, top, box_width, box_height = row
            center_x = int(round(float(left) + float(box_width) / 2.0))
            center_y = int(round(float(top) + float(box_height) / 2.0))
        else:
            _, _, center_x, center_y = row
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
            (track_id, int(center_x), int(center_y))
        )
    return by_frame, len(rows), len(stable_ids)


def _interpolate_missing_image_points(
    samples: list[tuple[int, int, float | None, float | None]],
) -> list[tuple[int, int, int, int]]:
    """Fill image locations for normalized synthetic samples per vehicle."""
    by_vehicle: dict[int, list[tuple[int, float | None, float | None]]] = {}
    for stable_id, frame_number, center_x, center_y in samples:
        by_vehicle.setdefault(stable_id, []).append(
            (frame_number, center_x, center_y)
        )

    completed: list[tuple[int, int, int, int]] = []
    for stable_id, track_samples in by_vehicle.items():
        track_samples.sort(key=lambda item: item[0])
        known = [
            (frame, float(x), float(y))
            for frame, x, y in track_samples
            if x is not None and y is not None
        ]
        if not known:
            continue
        known_frames = np.asarray([item[0] for item in known], dtype=np.float64)
        known_x = np.asarray([item[1] for item in known], dtype=np.float64)
        known_y = np.asarray([item[2] for item in known], dtype=np.float64)
        frames = np.asarray([item[0] for item in track_samples], dtype=np.float64)
        interpolated_x = np.interp(frames, known_frames, known_x)
        interpolated_y = np.interp(frames, known_frames, known_y)
        completed.extend(
            (
                int(frame),
                stable_id,
                int(round(center_x)),
                int(round(center_y)),
            )
            for (frame, _, _), center_x, center_y in zip(
                track_samples, interpolated_x, interpolated_y
            )
        )
    return completed


def read_postgres_normalized_tracks(
    dsn: str,
    run_id: str,
    *,
    password: str | None,
    physical_track_run_id: str | None = None,
) -> tuple[dict[int, list[Observation]], int, int]:
    """Read current-run normalized IDs and reconstruct source-image centers."""
    keyword_arguments = {"password": password} if password is not None else {}
    with psycopg.connect(dsn, **keyword_arguments) as connection:
        physical_join = (
            """
            JOIN tracking.physical_track_sample AS physical
              ON physical.run_id=normalized.run_id
             AND physical.vehicle_id=normalized.vehicle_id
             AND physical.frame_number=normalized.frame_number
             AND physical.physical_track_run_id=%s
            """
            if physical_track_run_id is not None
            else ""
        )
        parameters = (
            (physical_track_run_id, run_id)
            if physical_track_run_id is not None
            else (run_id,)
        )
        rows = connection.execute(
            f"""
            SELECT normalized.vehicle_id,
                   normalized.frame_number,
                   AVG((raw.bbox_x1 + raw.bbox_x2) / 2.0)
                       FILTER (WHERE raw.bbox_x1 IS NOT NULL
                                     AND raw.bbox_x2 IS NOT NULL) AS center_x,
                   AVG((raw.bbox_y1 + raw.bbox_y2) / 2.0)
                       FILTER (WHERE raw.bbox_y1 IS NOT NULL
                                     AND raw.bbox_y2 IS NOT NULL) AS center_y
            FROM tracking.normalized_track_sample AS normalized
            {physical_join}
            LEFT JOIN tracking.track_sample_source AS source
              ON source.run_id = normalized.run_id
             AND source.vehicle_id = normalized.vehicle_id
             AND source.frame_number = normalized.frame_number
            LEFT JOIN tracking.raw_track_sample AS raw
              ON raw.run_id = source.run_id
             AND raw.raw_track_id = source.raw_track_id
             AND raw.frame_number = source.frame_number
            WHERE normalized.run_id = %s
            GROUP BY normalized.vehicle_id, normalized.frame_number
            ORDER BY normalized.vehicle_id, normalized.frame_number
            """,
            parameters,
        ).fetchall()
    if not rows:
        raise ValueError(f"PostgreSQL run 沒有 normalized track samples: {run_id}")
    samples = [
        (
            int(vehicle_id),
            int(frame_number),
            float(center_x) if center_x is not None else None,
            float(center_y) if center_y is not None else None,
        )
        for vehicle_id, frame_number, center_x, center_y in rows
    ]
    completed = _interpolate_missing_image_points(samples)
    by_frame: dict[int, list[Observation]] = {}
    stable_ids: set[int] = set()
    for frame_number, stable_id, center_x, center_y in completed:
        stable_ids.add(stable_id)
        by_frame.setdefault(frame_number, []).append(
            (stable_id, center_x, center_y)
        )
    return by_frame, len(completed), len(stable_ids)


def draw_all_ids_video(
    config: GeoConfig,
    output: Path,
    *,
    table: str = "carlist",
    codec: str = "mp4v",
    anchor: str = "box-center",
    postgres_dsn: str | None = None,
    postgres_password: str | None = None,
    run_id: str | None = None,
    physical_track_run_id: str | None = None,
    label_font: Path = DEFAULT_FONT,
    label_font_size: int = 30,
    force: bool = False,
    max_frames: int | None = None,
) -> dict[str, int | float | str]:
    video = config.video
    if not video.is_file():
        raise FileNotFoundError(f"找不到原始影片: {video}")
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元，例如 mp4v")
    if max_frames is not None and max_frames < 1:
        raise ValueError("--max-frames 必須大於 0")
    if output.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output}")

    if physical_track_run_id is not None and run_id is None:
        raise ValueError("指定 --physical-track-run-id 時也必須指定 --run-id")
    if run_id is not None:
        if not postgres_dsn:
            raise ValueError("指定 --run-id 時也必須指定 --postgres-dsn")
        rows_by_frame, row_count, track_count = read_postgres_normalized_tracks(
            postgres_dsn,
            run_id,
            password=postgres_password,
            physical_track_run_id=physical_track_run_id,
        )
        source_name = (
            f"tracking.physical_track_sample:{physical_track_run_id}"
            if physical_track_run_id is not None
            else f"tracking.normalized_track_sample:{run_id}"
        )
    else:
        rows_by_frame, row_count, track_count = read_all_tracks(
            config.database,
            table=table,
            anchor=anchor,
        )
        source_name = table
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"OpenCV 無法開啟影片: {video}")
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if width <= 0 or height <= 0 or fps <= 0:
        capture.release()
        raise RuntimeError(
            f"影片資訊無效: width={width}, height={height}, fps={fps}"
        )

    target_frames = total_frames
    if max_frames is not None:
        target_frames = min(target_frames, max_frames)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial{output.suffix}")
    temporary.unlink(missing_ok=True)
    writer: cv2.VideoWriter | None = None
    encoder: subprocess.Popen[bytes] | None = None
    if codec.lower() == "h264":
        encoder = subprocess.Popen(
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
    else:
        if len(codec) != 4:
            capture.release()
            raise ValueError("codec 必須是 h264 或四個字元，例如 mp4v")
        writer = cv2.VideoWriter(
            str(temporary),
            cv2.VideoWriter_fourcc(*codec),
            fps,
            (width, height),
        )
        if not writer.isOpened():
            capture.release()
            raise RuntimeError(f"無法建立輸出影片: {temporary}")

    active_trajectories: dict[int, list[tuple[int, int]]] = {}
    frame_number = 0
    started = time.monotonic()
    completed = False
    try:
        while frame_number < target_frames:
            ok, frame = capture.read()
            if not ok or frame is None:
                break

            observations = rows_by_frame.get(frame_number, ())
            current_ids = {stable_id for stable_id, _, _ in observations}
            for stable_id in tuple(active_trajectories):
                if stable_id not in current_ids:
                    del active_trajectories[stable_id]

            for stable_id, center_x, center_y in observations:
                point = (
                    max(0, min(center_x, width - 1)),
                    max(0, min(center_y, height - 1)),
                )
                active_trajectories.setdefault(stable_id, []).append(point)

            for stable_id, trajectory in active_trajectories.items():
                color = track_color(stable_id)
                if len(trajectory) >= 2:
                    points = np.asarray(trajectory, dtype=np.int32).reshape((-1, 1, 2))
                    cv2.polylines(
                        frame,
                        [points],
                        False,
                        color,
                        2,
                        cv2.LINE_AA,
                    )
                else:
                    cv2.circle(frame, trajectory[0], 3, color, cv2.FILLED)

            for stable_id, center_x, center_y in observations:
                badge = id_badge(str(stable_id), label_font_size, str(label_font))
                badge_height, _ = badge.shape[:2]
                draw_id_badge(
                    frame,
                    str(stable_id),
                    left=center_x + 7,
                    top=center_y - badge_height - 7,
                    font_size=label_font_size,
                    font_path=label_font,
                )

            if encoder is not None:
                if encoder.stdin is None:
                    raise RuntimeError("ffmpeg stdin 不可用")
                encoder.stdin.write(frame.tobytes())
            else:
                assert writer is not None
                writer.write(frame)
            frame_number += 1
            if frame_number == 1 or frame_number % 500 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                print(
                    f"\rDrawing {frame_number}/{target_frames} frames "
                    f"({frame_number / elapsed:.2f} fps)",
                    end="",
                    flush=True,
                )
        else:
            completed = True
    finally:
        capture.release()
        if writer is not None:
            writer.release()
        if encoder is not None and encoder.stdin is not None:
            encoder.stdin.close()
            return_code = encoder.wait()
            error = (
                encoder.stderr.read().decode("utf-8", errors="replace").strip()
                if encoder.stderr is not None else ""
            )
            if return_code != 0:
                completed = False
                temporary.unlink(missing_ok=True)
                raise RuntimeError(f"ffmpeg 編碼失敗 ({return_code}): {error}")
        print()

    if not completed or frame_number == 0:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("所有 ID 軌跡影片沒有完整產生")
    os.replace(temporary, output)
    return {
        "input": str(video),
        "output": str(output),
        "frames": frame_number,
        "fps": fps,
        "rows": row_count,
        "tracks": track_count,
        "table": source_name,
        "anchor": anchor,
        "elapsed_seconds": time.monotonic() - started,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="在原始影片上繪製目前仍存在的所有 stable ID 軌跡"
    )
    parser.add_argument("--json", type=Path, required=True, help="路段 JSON 設定檔")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--table",
        default="carlist",
        metavar="TABLENAME",
        help="軌跡資料表（預設: carlist）",
    )
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument(
        "--anchor",
        choices=("box-center", "bottom-center"),
        default="box-center",
    )
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--postgres-dsn", default=os.environ.get("SSAS_DATABASE_DSN"))
    parser.add_argument("--postgres-password")
    parser.add_argument("--run-id")
    parser.add_argument(
        "--physical-track-run-id",
        help="只繪製指定 immutable physical-track publication 內的有效軌跡",
    )
    parser.add_argument("--label-font", type=Path, default=DEFAULT_FONT)
    parser.add_argument("--label-font-size", type=int, default=30)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        config = load_ini(arguments.json)
        output = arguments.output or (
            config.videos_path / f"{config.casename}-{arguments.table}-ids.mp4"
        )
        result = draw_all_ids_video(
            config,
            output,
            table=arguments.table,
            codec=arguments.codec,
            anchor=arguments.anchor,
            postgres_dsn=arguments.postgres_dsn,
            postgres_password=arguments.postgres_password,
            run_id=arguments.run_id,
            physical_track_run_id=arguments.physical_track_run_id,
            label_font=arguments.label_font,
            label_font_size=arguments.label_font_size,
            force=arguments.force,
            max_frames=arguments.max_frames,
        )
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

    print(f"輸入: {result['input']}")
    print(f"資料表: {result['table']}")
    print(f"輸出: {result['output']}")
    print(
        f"軌跡={result['tracks']}，資料={result['rows']} 筆，"
        f"frames={result['frames']}，fps={result['fps']:.6g}"
    )
    print(f"車輛定位點: {result['anchor']}")
    print(f"耗時: {result['elapsed_seconds']:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
