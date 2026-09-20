#!/usr/bin/env python3
"""Experimental full-resolution YOLO + OC-SORT road tracking.

Every on-road YOLO detection is drawn as a box without a class/confidence
label. Confirmed tracker IDs are stabilized with top-down road coordinates,
so tracker fragmentation does not immediately produce a new displayed ID.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Sequence

import cv2
import numpy as np
import torch


os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/ultralytics-config")

from ultralytics import YOLO  # noqa: E402
from geocord import (  # noqa: E402
    RoadTransformation,
    draw_aerialmap,
    load_ini,
    prepare_case_database,
    probe_video,
    rebuild_mapping_table,
    save_program_info,
)
from track import keep_boxes_on_road, load_road_mask  # noqa: E402


DEFAULT_MODEL = "yolo26m.pt"
DEFAULT_TRACKER = str(Path(__file__).with_name("road_ocsort.yaml"))
DEFAULT_DEVICE = "0"


def default_output_path(video: Path) -> Path:
    return video.with_name(f"{video.stem}_oc{video.suffix}")


def prepare_tracking_case(config) -> dict[str, int | str] | None:
    """Initialize geocoding for a new case; leave existing cases untouched."""
    if not config.video.is_file():
        raise FileNotFoundError(f"找不到輸入影片: {config.video}")
    new_case = prepare_case_database(config)
    if not new_case:
        return None

    try:
        transformation = RoadTransformation.from_control_points(
            config.image_points,
            config.geographic_points,
        )
        metadata = probe_video(config.video)
        if metadata is None:
            raise RuntimeError("新案例無法讀取影片尺寸")
        save_program_info(config, config.database)
        mapping_rows = rebuild_mapping_table(
            transformation,
            config.database,
            image_width=int(metadata["width"]),
            image_height=int(metadata["height"]),
        )
        aerialmap = config.case_path / "aerialmap.jpg"
        draw_aerialmap(
            transformation,
            config.database,
            config.video,
            aerialmap,
        )
        return {
            "database": str(config.database),
            "aerialmap": str(aerialmap),
            "mapping_rows": mapping_rows,
        }
    except Exception:
        # Only clean files belonging to the case directory created above, so
        # a failed initialization can be retried as a new case.
        for path in (
            config.case_path / "aerialmap.jpg",
            config.case_path / "aerialmap.backup.jpg",
            config.database,
            Path(str(config.database) + "-wal"),
            Path(str(config.database) + "-shm"),
            Path(str(config.database) + "-journal"),
        ):
            path.unlink(missing_ok=True)
        try:
            config.case_path.rmdir()
        except OSError:
            pass
        raise


def load_aerial_coordinate_maps(
    database: Path, width: int, height: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Load camera pixels' aerial coordinates and latitude/longitude."""
    aerial_x = np.full((height, width), -1, dtype=np.int32)
    aerial_y = np.full((height, width), -1, dtype=np.int32)
    latitude = np.full((height, width), np.nan, dtype=np.float64)
    longitude = np.full((height, width), np.nan, dtype=np.float64)
    with sqlite3.connect(database) as connection:
        cursor = connection.execute(
            "SELECT image_x,image_y,x,y,lat,lon FROM aerialdata"
        )
        while rows := cursor.fetchmany(100_000):
            values = np.asarray(rows, dtype=np.float64)
            ix = values[:, 0].astype(np.int32)
            iy = values[:, 1].astype(np.int32)
            ax = values[:, 2].astype(np.int32)
            ay = values[:, 3].astype(np.int32)
            inside = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
            aerial_x[iy[inside], ix[inside]] = ax[inside]
            aerial_y[iy[inside], ix[inside]] = ay[inside]
            latitude[iy[inside], ix[inside]] = values[inside, 4]
            longitude[iy[inside], ix[inside]] = values[inside, 5]
    return aerial_x, aerial_y, latitude, longitude


def lookup_aerial_data(
    aerial_x: np.ndarray,
    aerial_y: np.ndarray,
    latitude: np.ndarray,
    longitude: np.ndarray,
    image_x: int,
    image_y: int,
) -> tuple[int, int, float, float] | None:
    """Find the exact or nearest mapped road pixel within five pixels."""
    height, width = aerial_x.shape
    if 0 <= image_x < width and 0 <= image_y < height:
        if aerial_x[image_y, image_x] >= 0 and aerial_y[image_y, image_x] >= 0:
            return (
                int(aerial_x[image_y, image_x]),
                int(aerial_y[image_y, image_x]),
                float(latitude[image_y, image_x]),
                float(longitude[image_y, image_x]),
            )

    for radius in range(1, 6):
        x1, x2 = max(0, image_x - radius), min(width, image_x + radius + 1)
        y1, y2 = max(0, image_y - radius), min(height, image_y + radius + 1)
        if x1 >= x2 or y1 >= y2:
            continue
        valid = (aerial_x[y1:y2, x1:x2] >= 0) & (
            aerial_y[y1:y2, x1:x2] >= 0
        )
        if valid.any():
            row, column = np.argwhere(valid)[0]
            mapped_x, mapped_y = x1 + int(column), y1 + int(row)
            return (
                int(aerial_x[mapped_y, mapped_x]),
                int(aerial_y[mapped_y, mapped_x]),
                float(latitude[mapped_y, mapped_x]),
                float(longitude[mapped_y, mapped_x]),
            )
    return None


def replace_carlist(database: Path, rows: list[tuple[object, ...]]) -> None:
    """Atomically replace carlist after successful video processing."""
    expected_schema = (
        ("id", "INTEGER"),
        ("classid", "INTEGER"),
        ("left", "INTEGER"),
        ("top", "INTEGER"),
        ("width", "INTEGER"),
        ("height", "INTEGER"),
        ("confidence", "REAL"),
        ("ct_x", "INTEGER"),
        ("ct_y", "INTEGER"),
        ("aer_x", "INTEGER"),
        ("aer_y", "INTEGER"),
        ("lat_ct", "REAL"),
        ("lon_ct", "REAL"),
        ("area", "INTEGER"),
        ("mean", "REAL"),
        ("sqrtt", "REAL"),
        ("flag", "INTEGER"),
        ("direction", "TEXT"),
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS carlist ("
            "id INTEGER, classid INTEGER, left INTEGER, top INTEGER, "
            "width INTEGER, height INTEGER, confidence REAL, "
            "ct_x INTEGER, ct_y INTEGER, aer_x INTEGER, aer_y INTEGER, "
            "lat_ct REAL, lon_ct REAL, area INTEGER, mean REAL, sqrtt REAL, "
            "flag INTEGER, direction TEXT)"
        )
        schema = tuple(
            (str(row[1]), str(row[2]).upper())
            for row in connection.execute("PRAGMA table_info(carlist)")
        )
        if schema != expected_schema:
            raise ValueError(
                f"carlist 欄位名稱與型別必須為 {expected_schema}，目前是 {schema}"
            )
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM carlist")
        connection.executemany(
            "INSERT INTO carlist VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )


def box_iou(first: np.ndarray, second: np.ndarray) -> float:
    left = max(float(first[0]), float(second[0]))
    top = max(float(first[1]), float(second[1]))
    right = min(float(first[2]), float(second[2]))
    bottom = min(float(first[3]), float(second[3]))
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    first_area = max(0.0, float(first[2] - first[0])) * max(
        0.0, float(first[3] - first[1])
    )
    second_area = max(0.0, float(second[2] - second[0])) * max(
        0.0, float(second[3] - second[1])
    )
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def box_containment(first: np.ndarray, second: np.ndarray) -> float:
    """Return intersection divided by the smaller box area."""
    left = max(float(first[0]), float(second[0]))
    top = max(float(first[1]), float(second[1]))
    right = min(float(first[2]), float(second[2]))
    bottom = min(float(first[3]), float(second[3]))
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    first_area = max(0.0, float(first[2] - first[0])) * max(
        0.0, float(first[3] - first[1])
    )
    second_area = max(0.0, float(second[2] - second[0])) * max(
        0.0, float(second[3] - second[1])
    )
    smaller_area = min(first_area, second_area)
    return intersection / smaller_area if smaller_area > 0 else 0.0


@dataclass
class StableTrack:
    stable_id: int
    bbox: np.ndarray
    ground: np.ndarray
    last_frame: int
    velocity: np.ndarray = field(default_factory=lambda: np.zeros(2, dtype=float))
    stopped_frames: int = 0
    raw_ids: set[int] = field(default_factory=set)


class StableIdPostprocessor:
    """Repair tracker ID fragmentation using fixed-camera road coordinates."""

    def __init__(
        self,
        aerial_x: np.ndarray,
        aerial_y: np.ndarray,
        *,
        hold_frames: int = 12,
        moving_hold_frames: int = 6,
    ) -> None:
        self.aerial_x = aerial_x
        self.aerial_y = aerial_y
        self.hold_frames = hold_frames
        self.moving_hold_frames = min(moving_hold_frames, hold_frames)
        self.next_id = 1
        self.tracks: dict[int, StableTrack] = {}
        self.raw_to_stable: dict[int, int] = {}
        self.id_aliases: dict[int, int] = {}

        valid = (aerial_x >= 0) & (aerial_y >= 0)
        if valid.any():
            self.ground_y_min = float(aerial_y[valid].min())
            self.ground_y_max = float(aerial_y[valid].max())
        else:
            self.ground_y_min = 0.0
            self.ground_y_max = 0.0
        self.exit_margin = max(30.0, (self.ground_y_max - self.ground_y_min) * 0.04)

    def resolve_id(self, stable_id: int) -> int:
        """Resolve stable-ID aliases created by duplicate-track merging."""
        path: list[int] = []
        while stable_id in self.id_aliases:
            path.append(stable_id)
            stable_id = self.id_aliases[stable_id]
        for alias in path:
            self.id_aliases[alias] = stable_id
        return stable_id

    def _merge_stable_ids(self, duplicate_id: int, canonical_id: int) -> None:
        duplicate_id = self.resolve_id(duplicate_id)
        canonical_id = self.resolve_id(canonical_id)
        if duplicate_id == canonical_id:
            return
        duplicate = self.tracks.pop(duplicate_id, None)
        canonical = self.tracks.get(canonical_id)
        if duplicate is not None and canonical is not None:
            canonical.raw_ids.update(duplicate.raw_ids)
        self.id_aliases[duplicate_id] = canonical_id
        self.raw_to_stable = {
            raw_id: canonical_id if self.resolve_id(stable_id) == duplicate_id else self.resolve_id(stable_id)
            for raw_id, stable_id in self.raw_to_stable.items()
        }

    def deduplicate(
        self,
        boxes: np.ndarray,
        raw_ids: list[int],
        confidences: list[float],
    ) -> tuple[list[int], list[tuple[int, int]]]:
        """Remove two tracker outputs that describe the same physical object."""
        grounds = [self._ground_point(box) for box in boxes]
        order = sorted(
            range(len(boxes)),
            key=lambda index: (
                raw_ids[index] in self.raw_to_stable,
                confidences[index],
            ),
            reverse=True,
        )
        kept: list[int] = []
        aliases: list[tuple[int, int]] = []
        for index in order:
            duplicate_of: int | None = None
            for selected in kept:
                overlap = box_iou(boxes[index], boxes[selected])
                containment = box_containment(boxes[index], boxes[selected])
                ground_distance = float("inf")
                if grounds[index] is not None and grounds[selected] is not None:
                    ground_distance = float(np.linalg.norm(grounds[index] - grounds[selected]))
                if (
                    overlap >= 0.85
                    or containment >= 0.70
                    or (overlap >= 0.30 and ground_distance <= 10.0)
                ):
                    duplicate_of = selected
                    break
            if duplicate_of is None:
                kept.append(index)
            else:
                aliases.append((raw_ids[index], raw_ids[duplicate_of]))
        kept.sort()
        return kept, aliases

    def register_duplicate_aliases(self, aliases: list[tuple[int, int]]) -> None:
        """Make duplicate raw tracker IDs resolve to one stable ID."""
        for duplicate_raw, canonical_raw in aliases:
            canonical_id = self.raw_to_stable.get(canonical_raw)
            if canonical_id is None:
                continue
            canonical_id = self.resolve_id(canonical_id)
            duplicate_id = self.raw_to_stable.get(duplicate_raw)
            if duplicate_id is not None:
                duplicate_id = self.resolve_id(duplicate_id)
                if duplicate_id != canonical_id:
                    self._merge_stable_ids(duplicate_id, canonical_id)
            self.raw_to_stable[duplicate_raw] = canonical_id

    def _moving_out_of_road(self, record: StableTrack) -> bool:
        y = float(record.ground[1])
        vy = float(record.velocity[1])
        return (
            y <= self.ground_y_min + self.exit_margin and vy < -2.0
        ) or (
            y >= self.ground_y_max - self.exit_margin and vy > 2.0
        )

    def _ground_point(self, bbox: np.ndarray) -> np.ndarray | None:
        height, width = self.aerial_x.shape
        ix = int(round((float(bbox[0]) + float(bbox[2])) / 2.0))
        iy = int(round(float(bbox[3])))
        if not (0 <= ix < width and 0 <= iy < height):
            return None
        ax = int(self.aerial_x[iy, ix])
        ay = int(self.aerial_y[iy, ix])
        if ax >= 0 and ay >= 0:
            return np.array((ax, ay), dtype=float)

        # Kalman-smoothed boxes can move a few pixels outside the exact mask.
        for radius in range(1, 6):
            x1, x2 = max(0, ix - radius), min(width, ix + radius + 1)
            y1, y2 = max(0, iy - radius), min(height, iy + radius + 1)
            valid = (self.aerial_x[y1:y2, x1:x2] >= 0) & (
                self.aerial_y[y1:y2, x1:x2] >= 0
            )
            if valid.any():
                row, column = np.argwhere(valid)[0]
                return np.array(
                    (
                        self.aerial_x[y1 + row, x1 + column],
                        self.aerial_y[y1 + row, x1 + column],
                    ),
                    dtype=float,
                )
        return None

    def _cost(
        self,
        record: StableTrack,
        bbox: np.ndarray,
        ground: np.ndarray,
        raw_id: int,
        frame_id: int,
    ) -> float | None:
        gap = max(1, frame_id - record.last_frame)
        if gap > self.hold_frames:
            return None
        if record.stopped_frames < 5 and gap > self.moving_hold_frames:
            return None
        predicted = record.ground + record.velocity * min(gap, 12)
        lateral = abs(float(ground[0] - predicted[0]))
        longitudinal = abs(float(ground[1] - predicted[1]))

        # aerialdata uses a 3 cm grid. Keep matches in the same lane and allow
        # more longitudinal movement as the observation gap grows.
        lateral_gate = 75.0 + min(gap, 30) * 1.5
        longitudinal_gate = 90.0 + min(gap, 30) * 28.0
        if record.stopped_frames >= 5:
            lateral_gate = min(lateral_gate, 45.0)
            longitudinal_gate = min(longitudinal_gate, 65.0 + gap * 8.0)
        overlap = box_iou(record.bbox, bbox)
        containment = box_containment(record.bbox, bbox)

        # Detectors often alternate between a whole-truck box and a box for
        # its cab or cargo body. Permit that short, strongly-contained box
        # transition without relaxing matching after a longer occlusion.
        component_transition = gap <= 2 and containment >= 0.70
        if component_transition:
            lateral_gate = max(lateral_gate, 180.0)
            longitudinal_gate = max(longitudinal_gate, 240.0)
        if lateral > lateral_gate or longitudinal > longitudinal_gate:
            return None
        if (
            gap <= 2
            and overlap < 0.02
            and not component_transition
            and longitudinal > 100.0
        ):
            return None

        cost = (
            2.2 * lateral / lateral_gate
            + longitudinal / longitudinal_gate
            + 0.45 * (1.0 - overlap)
        )
        if raw_id in record.raw_ids:
            cost -= 0.65
        if component_transition:
            cost -= 0.55 * containment
        return cost

    def update(
        self, boxes: np.ndarray, raw_ids: list[int], frame_id: int
    ) -> list[int | None]:
        stale = [
            stable_id
            for stable_id, record in self.tracks.items()
            if frame_id - record.last_frame > (
                self.hold_frames
                if record.stopped_frames >= 5
                else self.moving_hold_frames
            )
        ]
        for stable_id in stale:
            del self.tracks[stable_id]
        self.raw_to_stable = {
            raw_id: stable_id
            for raw_id, stable_id in self.raw_to_stable.items()
            if stable_id in self.tracks
        }

        grounds = [self._ground_point(box) for box in boxes]
        assignments: dict[int, int] = {}
        used_stable_ids: set[int] = set()
        candidates: list[tuple[float, int, int]] = []

        # A live raw tracker ID owns its stable ID before spatial recovery is
        # attempted. This prevents nearby stopped vehicles from stealing IDs.
        for detection_index, (bbox, ground, raw_id) in enumerate(
            zip(boxes, grounds, raw_ids)
        ):
            stable_id = self.raw_to_stable.get(raw_id)
            if stable_id is None or ground is None:
                continue
            stable_id = self.resolve_id(stable_id)
            record = self.tracks.get(stable_id)
            if record is None or stable_id in used_stable_ids:
                continue
            if self._cost(record, bbox, ground, raw_id, frame_id) is None:
                continue
            assignments[detection_index] = stable_id
            used_stable_ids.add(stable_id)

        for detection_index, (bbox, ground, raw_id) in enumerate(
            zip(boxes, grounds, raw_ids)
        ):
            if detection_index in assignments:
                continue
            if ground is None:
                continue
            for stable_id, record in self.tracks.items():
                stable_id = self.resolve_id(stable_id)
                if stable_id in used_stable_ids:
                    continue
                cost = self._cost(record, bbox, ground, raw_id, frame_id)
                if cost is not None:
                    candidates.append((cost, detection_index, stable_id))

        # If two stopped/nearby tracks are almost equally plausible, omit the
        # observation. Missing a few frames is safer than an identity switch.
        by_detection: dict[int, list[float]] = {}
        for cost, detection_index, _ in candidates:
            by_detection.setdefault(detection_index, []).append(cost)
        ambiguous = {
            detection_index
            for detection_index, costs in by_detection.items()
            if len(costs) >= 2 and sorted(costs)[1] - sorted(costs)[0] < 0.18
        }

        # Global lowest-cost greedy matching prevents a stable ID from being
        # assigned to two detections in a dense stopped queue.
        for _, detection_index, stable_id in sorted(candidates):
            if (
                detection_index in ambiguous
                or detection_index in assignments
                or stable_id in used_stable_ids
            ):
                continue
            assignments[detection_index] = stable_id
            used_stable_ids.add(stable_id)

        stable_ids: list[int | None] = []
        for detection_index, (bbox, ground, raw_id) in enumerate(
            zip(boxes, grounds, raw_ids)
        ):
            stable_id = assignments.get(detection_index)
            if stable_id is None:
                if detection_index in ambiguous or ground is None:
                    stable_ids.append(None)
                    continue
                stable_id = self.next_id
                self.next_id += 1
                effective_ground = (
                    ground
                    if ground is not None
                    else np.array(
                        ((bbox[0] + bbox[2]) / 2.0, bbox[3]), dtype=float
                    )
                )
                self.tracks[stable_id] = StableTrack(
                    stable_id=stable_id,
                    bbox=bbox.copy(),
                    ground=effective_ground.copy(),
                    last_frame=frame_id,
                )
            else:
                record = self.tracks[stable_id]
                effective_ground = ground if ground is not None else record.ground
                gap = max(1, frame_id - record.last_frame)
                measured_velocity = (effective_ground - record.ground) / gap
                speed = float(np.linalg.norm(measured_velocity))
                if speed < 2.0:
                    record.stopped_frames += 1
                    measured_velocity[:] = 0.0
                else:
                    record.stopped_frames = 0
                record.velocity = 0.75 * record.velocity + 0.25 * measured_velocity
                record.bbox = bbox.copy()
                record.ground = effective_ground.copy()
                record.last_frame = frame_id

            record = self.tracks[stable_id]
            record.raw_ids.add(raw_id)
            if len(record.raw_ids) > 8:
                record.raw_ids = {raw_id}
            self.raw_to_stable[raw_id] = stable_id
            stable_ids.append(stable_id)

        # Once a vehicle is moving through lt-rt or lb-rb and is no longer
        # observed, retire it immediately so a later entrant cannot reuse it.
        assigned_now = {stable_id for stable_id in stable_ids if stable_id is not None}
        exiting = [
            stable_id
            for stable_id, record in self.tracks.items()
            if stable_id not in assigned_now
            and record.last_frame < frame_id
            and self._moving_out_of_road(record)
        ]
        for stable_id in exiting:
            del self.tracks[stable_id]
        if exiting:
            exiting_set = set(exiting)
            self.raw_to_stable = {
                raw_id: stable_id
                for raw_id, stable_id in self.raw_to_stable.items()
                if self.resolve_id(stable_id) not in exiting_set
            }
        return stable_ids


def draw_tracking_frame(
    frame: np.ndarray,
    raw_data: torch.Tensor,
    tracked_coordinates: np.ndarray,
    stable_ids: list[int | None],
) -> np.ndarray:
    """Draw unmatched detections once and confirmed tracks once."""
    annotated = frame.copy()
    raw_boxes = (
        raw_data[:, :4].detach().cpu().numpy()
        if len(raw_data)
        else np.empty((0, 4), dtype=float)
    )
    # Gray boxes are detector-only observations that do not yet have an ID.
    for raw_box in raw_boxes:
        if any(box_iou(raw_box, tracked) >= 0.45 for tracked in tracked_coordinates):
            continue
        x1, y1, x2, y2 = np.rint(raw_box).astype(int)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (160, 160, 160), 1)

    height, width = frame.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX

    for xyxy, stable_id in zip(tracked_coordinates, stable_ids):
        if stable_id is None:
            continue
        x1, y1, x2, y2 = np.rint(xyxy).astype(int)
        x1 = max(0, min(x1, width - 1))
        x2 = max(0, min(x2, width - 1))
        y1 = max(0, min(y1, height - 1))
        y2 = max(0, min(y2, height - 1))
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
        label = f"ID {stable_id}"
        (text_width, text_height), baseline = cv2.getTextSize(
            label, font, 0.45, 1
        )
        label_top = max(0, y1 - text_height - baseline - 4)
        cv2.rectangle(
            annotated,
            (x1, label_top),
            (min(width - 1, x1 + text_width + 4), y1),
            (0, 255, 0),
            cv2.FILLED,
        )
        cv2.putText(
            annotated,
            label,
            (x1 + 2, max(text_height, y1 - baseline - 2)),
            font,
            0.45,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )
    return annotated


def track_video(
    video: Path,
    output: Path,
    *,
    database: Path,
    model_name: str,
    tracker: str,
    confidence: float,
    iou: float,
    codec: str,
    max_frames: int | None,
    force: bool,
) -> dict[str, int | float | str]:
    if not video.is_file():
        raise FileNotFoundError(f"找不到輸入影片: {video}")
    if video.resolve() == output.resolve():
        raise ValueError("輸入影片與輸出影片不能是同一個檔案")
    if output.exists() and not force:
        raise FileExistsError(f"輸出已存在；如要覆蓋請加 --force: {output}")
    if len(codec) != 4:
        raise ValueError("codec 必須是四個字元，例如 mp4v")

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.partial{output.suffix}")
    if temporary.exists():
        temporary.unlink()

    model = YOLO(model_name)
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

    stride = int(model.model.stride.max().item())
    inference_size = (
        ((height + stride - 1) // stride) * stride,
        ((width + stride - 1) // stride) * stride,
    )
    road_mask, road_pixels = load_road_mask(database, width, height)
    aerial_x, aerial_y, latitude, longitude = load_aerial_coordinate_maps(
        database, width, height
    )
    stable_id_postprocessor = StableIdPostprocessor(
        aerial_x,
        aerial_y,
        hold_frames=max(3, round(fps * 3.0)),
        moving_hold_frames=max(2, round(fps * 1.5)),
    )

    captured_detections: list[torch.Tensor] = []
    ignored_boxes = 0

    def retain_and_capture_detections(predictor) -> None:
        """Filter before OC-SORT, while retaining boxes for rendering."""
        nonlocal ignored_boxes
        captured_detections.clear()
        for prediction_result in predictor.results:
            ignored_boxes += keep_boxes_on_road(
                prediction_result.boxes, road_mask
            )
            captured_detections.append(
                prediction_result.boxes.data.detach().clone()
            )

    # Registered before Ultralytics installs its tracker callback.
    model.add_callback(
        "on_predict_postprocess_end", retain_and_capture_detections
    )

    writer = cv2.VideoWriter(
        str(temporary),
        cv2.VideoWriter_fourcc(*codec),
        fps,
        (width, height),
    )
    if not writer.isOpened():
        capture.release()
        raise RuntimeError(f"無法建立輸出影片，codec={codec}: {temporary}")

    frames_processed = 0
    detection_boxes = 0
    confirmed_track_boxes = 0
    unique_ids: set[int] = set()
    frames_with_detections = 0
    carlist_rows: list[tuple[object, ...]] = []
    missing_geographic_points = 0
    started = time.monotonic()
    completed = False

    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                completed = True
                break
            if max_frames is not None and frames_processed >= max_frames:
                completed = True
                break

            result = model.track(
                source=frame,
                persist=True,
                tracker=tracker,
                conf=confidence,
                iou=iou,
                imgsz=inference_size,
                agnostic_nms=True,
                device=DEFAULT_DEVICE,
                verbose=False,
            )[0]

            raw_data = captured_detections[0]
            detection_boxes += len(raw_data)
            if len(raw_data):
                frames_with_detections += 1

            tracked_boxes = result.boxes
            coordinates = np.empty((0, 4), dtype=float)
            stable_ids: list[int | None] = []
            if (
                tracked_boxes is not None
                and tracked_boxes.is_track
                and tracked_boxes.id is not None
            ):
                all_raw_ids = tracked_boxes.id.int().cpu().tolist()
                all_coordinates = tracked_boxes.xyxy.detach().cpu().numpy()
                all_class_ids = tracked_boxes.cls.int().cpu().tolist()
                all_confidences = tracked_boxes.conf.detach().cpu().tolist()
                keep_indices, duplicate_aliases = stable_id_postprocessor.deduplicate(
                    all_coordinates,
                    all_raw_ids,
                    all_confidences,
                )
                coordinates = all_coordinates[keep_indices]
                raw_ids = [all_raw_ids[index] for index in keep_indices]
                class_ids = [all_class_ids[index] for index in keep_indices]
                confidences = [all_confidences[index] for index in keep_indices]
                stable_ids = stable_id_postprocessor.update(
                    coordinates, raw_ids, frames_processed
                )
                stable_id_postprocessor.register_duplicate_aliases(duplicate_aliases)
                stable_ids = [
                    stable_id_postprocessor.resolve_id(stable_id)
                    if stable_id is not None
                    else None
                    for stable_id in stable_ids
                ]
                confirmed_track_boxes += sum(
                    stable_id is not None for stable_id in stable_ids
                )
                unique_ids.update(
                    stable_id for stable_id in stable_ids if stable_id is not None
                )
                for bbox, class_id, detection_confidence, stable_id in zip(
                    coordinates, class_ids, confidences, stable_ids
                ):
                    if stable_id is None:
                        continue
                    left, top, right, bottom = np.rint(bbox).astype(int)
                    left = int(max(0, min(left, width - 1)))
                    right = int(max(0, min(right, width)))
                    top = int(max(0, min(top, height - 1)))
                    bottom = int(max(0, min(bottom, height)))
                    box_width = int(max(0, right - left))
                    box_height = int(max(0, bottom - top))
                    if box_width == 0 or box_height == 0:
                        continue

                    center_x = max(
                        0, min(width - 1, int(round((left + right) / 2.0)))
                    )
                    center_y = max(0, min(height - 1, bottom))
                    geographic = lookup_aerial_data(
                        aerial_x,
                        aerial_y,
                        latitude,
                        longitude,
                        center_x,
                        center_y,
                    )
                    if geographic is None:
                        aer_x_value, aer_y_value = 0, 0
                        latitude_value, longitude_value = 0.0, 0.0
                        missing_geographic_points += 1
                    else:
                        (
                            aer_x_value,
                            aer_y_value,
                            latitude_value,
                            longitude_value,
                        ) = geographic

                    crop = frame[top:bottom, left:right].astype(np.float64)
                    pixel_mean = float(np.mean(crop))
                    pixel_rms = float(np.sqrt(np.mean(np.square(crop))))
                    record = stable_id_postprocessor.tracks[stable_id]
                    longitudinal_velocity = float(record.velocity[1])
                    if record.stopped_frames >= 5 or abs(longitudinal_velocity) < 0.5:
                        direction = ""
                    elif longitudinal_velocity < 0.0:
                        direction = "u"
                    else:
                        direction = "d"

                    carlist_rows.append(
                        (
                            frames_processed,
                            int(class_id),
                            left,
                            top,
                            box_width,
                            box_height,
                            float(detection_confidence),
                            center_x,
                            center_y,
                            aer_x_value,
                            aer_y_value,
                            latitude_value,
                            longitude_value,
                            box_width * box_height,
                            pixel_mean,
                            pixel_rms,
                            stable_id,
                            direction,
                        )
                    )

            annotated = draw_tracking_frame(
                frame, raw_data, coordinates, stable_ids
            )

            writer.write(annotated)
            frames_processed += 1

            if frames_processed == 1 or frames_processed % 100 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                speed = frames_processed / elapsed
                target = min(total_frames, max_frames) if max_frames else total_frames
                print(
                    f"\rOC tracking {frames_processed}/{target} frames "
                    f"({speed:.2f} fps)",
                    end="",
                    flush=True,
                )
    finally:
        capture.release()
        writer.release()
        print()

    if not completed or frames_processed == 0:
        raise RuntimeError("影片處理未完成或沒有讀到任何 frame")

    # Duplicate raw tracks can be recognized only after both have accumulated
    # history. Resolve those aliases retroactively, and retain one row per
    # physical vehicle per frame (the higher-confidence observation).
    resolved_rows: dict[tuple[int, int], tuple[object, ...]] = {}
    for row in carlist_rows:
        stable_id = stable_id_postprocessor.resolve_id(int(row[16]))
        resolved = row[:16] + (stable_id,) + row[17:]
        key = (int(resolved[0]), stable_id)
        previous = resolved_rows.get(key)
        if previous is None or float(resolved[6]) > float(previous[6]):
            resolved_rows[key] = resolved
    carlist_rows = sorted(resolved_rows.values(), key=lambda row: (row[0], row[16]))
    unique_ids = {int(row[16]) for row in carlist_rows}

    replace_carlist(database, carlist_rows)
    os.replace(temporary, output)
    elapsed = time.monotonic() - started
    return {
        "input": str(video),
        "output": str(output),
        "database": str(database),
        "road_pixels": road_pixels,
        "model": model_name,
        "tracker": tracker,
        "device": DEFAULT_DEVICE,
        "width": width,
        "height": height,
        "inference_size": str(inference_size),
        "fps": fps,
        "frames": frames_processed,
        "frames_with_detections": frames_with_detections,
        "detection_boxes": detection_boxes,
        "confirmed_track_boxes": confirmed_track_boxes,
        "unique_ids": len(unique_ids),
        "carlist_rows": len(carlist_rows),
        "missing_geographic_points": missing_geographic_points,
        "ignored_boxes": ignored_boxes,
        "elapsed_seconds": elapsed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="原尺寸 YOLO detection + OC-SORT 穩定 ID 實驗"
    )
    parser.add_argument(
        "--json",
        type=Path,
        required=True,
        help="本次路段的 JSON 設定檔",
    )
    parser.add_argument("--output", type=Path, help="預設為輸入檔名後加 _oc")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--tracker", default=DEFAULT_TRACKER)
    parser.add_argument("--conf", type=float, default=0.10)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        config = load_ini(arguments.json)
    except (FileNotFoundError, OSError, ValueError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    video = config.video
    output = (
        arguments.output.expanduser()
        if arguments.output is not None
        else default_output_path(video)
    )
    database = config.database

    print(f"設定檔: {arguments.json.expanduser()}")
    print(f"案例: {config.casename}")
    print(f"資料庫: {database}")

    try:
        initialized = prepare_tracking_case(config)
    except (FileNotFoundError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"錯誤: 新案例初始化失敗: {exc}", file=sys.stderr)
        return 2
    if initialized is None:
        print("既有案例：沿用 geocord 與資料庫")
    else:
        print(
            f"新案例：已建立 {initialized['database']}，"
            f"aerialdata={initialized['mapping_rows']} 筆"
        )
        print(f"新案例 aerialmap: {initialized['aerialmap']}")

    try:
        result = track_video(
            video,
            output,
            database=database,
            model_name=arguments.model,
            tracker=arguments.tracker,
            confidence=arguments.conf,
            iou=arguments.iou,
            codec=arguments.codec,
            max_frames=arguments.max_frames,
            force=arguments.force,
        )
    except (
        FileNotFoundError,
        FileExistsError,
        RuntimeError,
        ValueError,
        sqlite3.Error,
    ) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸入: {result['input']}")
    print(f"輸出: {result['output']}")
    print(
        f"模型: {result['model']}，tracker={result['tracker']}，"
        f"device={result['device']}"
    )
    print(
        f"影片: {result['width']}x{result['height']}, "
        f"{result['fps']:.6g} fps, {result['frames']} frames，"
        f"推論尺寸={result['inference_size']}"
    )
    print(
        f"YOLO 框={result['detection_boxes']}，"
        f"確認 ID 框={result['confirmed_track_boxes']}，"
        f"唯一 ID={result['unique_ids']}，"
        f"路外忽略={result['ignored_boxes']}"
    )
    print(
        f"carlist 寫入={result['carlist_rows']} 筆，"
        f"無地理座標={result['missing_geographic_points']} 筆"
    )
    print(f"耗時: {result['elapsed_seconds']:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
