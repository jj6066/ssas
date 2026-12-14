"""Offline association for a calibrated SSAS run, before carlist publication."""
from contextlib import closing
import json
from pathlib import Path

import cv2
import numpy as np

from .common import anchor
from .passes import project

# IDs are the persisted values in migration 056. Missing run metadata is legacy.
LOW, HIGH = 1, 2
CONFIGS = {LOW: "camera_tracking/low.json", HIGH: "camera_tracking/high.json"}


def config_name(mode):
    if type(mode) is not int or mode not in CONFIGS:
        raise ValueError(f"Unsupported tracking_mode_id {mode!r}")
    return CONFIGS[mode]


def load_config(mode):
    return json.loads((Path(__file__).parent.parent / config_name(mode)).read_text())


class RoadRegion:
    """Perform inclusion and gate checks in reference pixels, retain raw boxes."""

    def __init__(self, image_points, road_mask, registration):
        self.height, self.width = road_mask.shape
        points = np.asarray(image_points, dtype=float)
        if points.shape != (4, 2) or not np.isfinite(points).all():
            raise ValueError("Missing calibration quadrilateral")
        self.polygon = np.rint(points).astype(np.int32)
        if not cv2.isContourConvex(self.polygon):
            raise ValueError("Invalid calibration quadrilateral")
        roi = np.zeros(road_mask.shape, np.uint8)
        cv2.fillPoly(roi, [self.polygon], 1)
        self.mask = road_mask & roi.astype(bool)
        self.unit = cv2.getPerspectiveTransform(
            np.float32(self.polygon), np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
        )
        self.registration = registration
        self.ignored = 0

    def reference(self, frame, point):
        if self.registration is None:
            return point
        return project(np.asarray(self.registration.matrix_for_frame(frame)), point)

    def project(self, frame, point):
        return project(self.unit, self.reference(frame, point))

    def contains(self, frame, box):
        x, y = self.reference(frame, anchor(box))
        if np.isfinite([x, y]).all():
            i, j = round(float(x)), round(float(y))
            if 0 <= i < self.width and 0 <= j < self.height and self.mask[j, i]:
                return True
        self.ignored += 1
        return False

    def raw_polygon(self, frame):
        if self.registration is None:
            return self.polygon
        inverse = np.linalg.inv(self.registration.matrix_for_frame(frame))
        raw = cv2.perspectiveTransform(np.float64([self.polygon]), inverse)[0]
        return np.rint(raw).astype(np.int32)


def read_video(video, limit):
    cap = cv2.VideoCapture(str(video))
    try:
        if not cap.isOpened():
            raise ValueError(f"Cannot decode {video}")
        frame = 0
        while limit is None or frame < limit:
            ok, image = cap.read()
            if not ok:
                break
            yield frame, image
            frame += 1
    finally:
        cap.release()


def track(mode, model, video, limit, fps, region, device):
    cfg = load_config(mode)
    cfg["device"] = device
    with closing(read_video(video, limit)) as images:
        if mode == LOW:
            from .low import track_low
            frames, size = track_low(model, images, fps, region, cfg)
        else:
            from .high import track_high
            frames, size = track_high(model, images, fps, region, cfg, video)
    if not frames:
        raise RuntimeError("No video frames decoded during tracking")
    for index, rows in enumerate(frames):
        ids = [row.identity for row in rows if row.identity is not None]
        if len(ids) != len(set(ids)):
            raise RuntimeError(f"Nonexclusive tracking assignments in frame {index}")
    return frames, size
