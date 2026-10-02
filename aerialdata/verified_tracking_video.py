#!/usr/bin/env python3
"""Render verified carlist vehicle IDs over the unannotated source video."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Iterable, Sequence
from uuid import UUID

import cv2
import numpy as np
import psycopg
from psycopg.rows import dict_row

from aerial_replay import _worker_dsn
from video_overlay import DEFAULT_FONT, draw_id_badge, id_badge


@dataclass(frozen=True)
class Observation:
    vehicle_id: int
    raw_track_id: int | None
    x: float
    y: float
    box: tuple[float, float, float, float] | None


def group_observations(records: Iterable[dict]) -> dict[int, list[Observation]]:
    """Keep verified rows only; display their final flag, never raw tracker ID."""
    frames: dict[int, list[Observation]] = {}
    for row in records:
        vehicle = row["flag"]
        if vehicle is None or int(vehicle) < 0:
            continue
        x, y = row["bottom_center_x_px"], row["bottom_center_y_px"]
        if x is None or y is None or not all(math.isfinite(v) for v in (x, y)):
            raise ValueError("有效車輛缺少有限的影像座標")
        values = tuple(row.get(key) for key in
                       ("bbox_left", "bbox_top", "bbox_width", "bbox_height"))
        box = None
        if all(value is not None and math.isfinite(value) for value in values):
            if values[2] > 0 and values[3] > 0:
                box = values
        raw_id = row.get("raw_track_id")
        frames.setdefault(int(row["frameid"]), []).append(Observation(
            int(vehicle), int(raw_id) if raw_id is not None else None,
            float(x), float(y), box,
        ))
    for observations in frames.values():
        observations.sort(key=lambda item: item.vehicle_id)
        if len({item.vehicle_id for item in observations}) != len(observations):
            raise ValueError("同一 frame 有重複的有效車輛 ID")
    return frames


def load_observations(dsn: str, password: str | None, run_id: UUID):
    kwargs = {"password": password} if password else {}
    with psycopg.connect(dsn, row_factory=dict_row, **kwargs) as connection:
        with connection.cursor(name="verified_tracking_video") as cursor:
            cursor.execute(
                """SELECT flag,raw_track_id,frameid,bottom_center_x_px,
                          bottom_center_y_px,bbox_left,bbox_top,bbox_width,bbox_height
                   FROM tracking.carlist WHERE run_id=%s AND flag>=0
                   ORDER BY frameid,flag""", (run_id,),
            )
            return group_observations(cursor)


def draw_verified_frame(frame: np.ndarray, observations: Sequence[Observation]):
    """Draw measured boxes or a point for generated rows lacking a box."""
    annotated = frame.copy()
    height, width = frame.shape[:2]
    for item in observations:
        if item.vehicle_id < 0:
            continue
        if item.box is not None:
            left, top, box_width, box_height = item.box
            x1, y1 = max(0, round(left)), max(0, round(top))
            x2 = min(width-1, round(left+box_width))
            y2 = min(height-1, round(top+box_height))
            if x2 <= x1 or y2 <= y1:
                raise ValueError("有效車輛框不在影片範圍內")
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
        else:
            x1, y1 = round(item.x), round(item.y)
            if not (0 <= x1 < width and 0 <= y1 < height):
                raise ValueError("有效車輛座標不在影片範圍內")
            cv2.circle(annotated, (x1, y1), 5, (0, 255, 0), 2)
        label = str(item.vehicle_id)
        badge_height = id_badge(label, 30, str(DEFAULT_FONT)).shape[0]
        draw_id_badge(annotated, label, left=x1, top=y1-badge_height-4,
                      font_size=30, font_path=DEFAULT_FONT)
    cv2.rectangle(annotated, (14, height-46), (350, height-10), (20, 20, 20), -1)
    cv2.putText(annotated, "Verified vehicle IDs", (24, height-21),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 1, cv2.LINE_AA)
    return annotated


def render_verified_tracking(
    source: Path, output: Path, observations: dict[int, list[Observation]], *,
    fps: float, frame_count: int, snapshots: Path | None = None,
    snapshot_frames: Sequence[int] | None = None,
    force: bool = False,
) -> dict:
    if not source.is_file():
        raise FileNotFoundError(source)
    if fps <= 0 or frame_count < 1:
        raise ValueError("需要正確的 fps 與 frame_count")
    if output.exists() and not force:
        raise FileExistsError(output)
    if any(frame < 0 or frame >= frame_count for frame in observations):
        raise ValueError("軌跡 frame 超出來源影片")
    if snapshot_frames is None:
        snapshot_frames = (min(observations), max(observations)) if observations else ()
    snapshot_frames = set(snapshot_frames)
    if any(frame < 0 or frame >= frame_count for frame in snapshot_frames):
        raise ValueError("抽圖 frame 超出來源影片")
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise RuntimeError(f"無法開啟來源影片: {source}")
    width, height = (int(capture.get(key)) for key in
                     (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
    if not math.isclose(capture.get(cv2.CAP_PROP_FPS), fps, abs_tol=1e-6):
        capture.release()
        raise ValueError("來源影片 fps 與資料庫不一致")
    output.parent.mkdir(parents=True, exist_ok=True)
    if snapshots:
        snapshots.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f".{output.stem}.partial.mp4")
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
               "-r", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
               "-threads", "4", "-preset", "veryfast", "-crf", "20",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(partial)]
    written = 0
    images = []
    vehicle_ids: set[int] = set()
    raw_ids: set[int] = set()
    started = time.monotonic()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=errors)
        try:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                current = observations.get(written, ())
                annotated = draw_verified_frame(frame, current)
                vehicle_ids.update(item.vehicle_id for item in current)
                raw_ids.update(item.raw_track_id for item in current
                               if item.raw_track_id is not None)
                process.stdin.write(annotated.tobytes())
                if snapshots and written in snapshot_frames:
                    path = snapshots / f"tracking-frame-{written:06d}.jpg"
                    if not cv2.imwrite(str(path), annotated,
                                       [cv2.IMWRITE_JPEG_QUALITY, 95]):
                        raise RuntimeError(f"無法寫入圖片: {path}")
                    images.append({"name": path.name, "frame": written,
                                   "vehicle_ids": [item.vehicle_id for item in current]})
                written += 1
                if written == 1 or written % 1000 == 0:
                    print(f"Verified tracking {written}/{frame_count} "
                          f"({written/max(time.monotonic()-started,1e-9):.1f} fps)",
                          flush=True)
            process.stdin.close()
            result = process.wait()
            if result:
                errors.seek(0)
                raise RuntimeError(errors.read().decode("utf-8", "replace")[-2000:])
            if written != frame_count:
                raise RuntimeError(f"影片幀數不符: {written} != {frame_count}")
            partial.replace(output)
        except BaseException:
            if process.poll() is None:
                process.kill()
                process.wait()
            partial.unlink(missing_ok=True)
            raise
        finally:
            capture.release()
    return {"id_source": "tracking.carlist.flag", "valid_only": True,
            "frames": written, "fps": fps, "width": width, "height": height,
            "observations": sum(map(len, observations.values())),
            "vehicle_ids": sorted(vehicle_ids), "raw_track_ids": sorted(raw_ids),
            "snapshots": images}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--frame-count", type=int, required=True)
    parser.add_argument("--snapshots", type=Path)
    parser.add_argument("--snapshot-frame", type=int, action="append",
                        help="明確指定抽圖幀，可重複；未指定時使用有效軌跡的起訖幀")
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--observations-json", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.observations_json:
        observations = group_observations(json.loads(args.observations_json.read_text()))
    else:
        observations = load_observations(*_worker_dsn(), args.run_id)
    summary = render_verified_tracking(
        args.source, args.output, observations, fps=args.fps,
        frame_count=args.frame_count, snapshots=args.snapshots,
        snapshot_frames=args.snapshot_frame, force=args.force,
    )
    summary["run_id"] = str(args.run_id)
    if args.summary:
        args.summary.write_text(json.dumps(summary, indent=2)+"\n")
    print(json.dumps({key: summary[key] for key in
                      ("run_id", "id_source", "valid_only", "frames", "fps",
                       "width", "height", "observations")} |
                     {"vehicle_count": len(summary["vehicle_ids"]),
                      "snapshot_count": len(summary["snapshots"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
