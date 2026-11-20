#!/usr/bin/env python3
"""Extract reviewable road-marking candidates; never publish them as lane geometry.

This is an offline rendering tool. It does not update a Calibration, run tracking,
write analysis rows, or produce a routable SUMO network. Sample count and calibration
are explicit inputs. Candidate lines retain observed endpoints: no extrapolation,
lane-count assumption, gap filling, or snapping of vehicle positions is performed.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from typing import Sequence

import cv2
import numpy as np

from rendersumonetvideo import ROAD_COLOR, LANE_MARKING_COLOR


@dataclass(frozen=True)
class Canvas:
    width: int
    height: int
    grid_meters: float
    homography: np.ndarray

    @classmethod
    def from_dict(cls, value: dict) -> "Canvas":
        width, height = value["width"], value["height"]
        if (isinstance(width, bool) or isinstance(height, bool)
                or not isinstance(width, int) or not isinstance(height, int)
                or width < 1 or height < 1):
            raise ValueError("Calibration width/height must be positive integers")
        grid = float(value["grid_meters"])
        if not math.isfinite(grid) or grid <= 0:
            raise ValueError("Calibration grid_meters must be finite and positive")
        matrix = np.asarray(value["homography"], dtype=np.float64)
        if (matrix.shape != (3, 3) or not np.isfinite(matrix).all()
                or np.linalg.matrix_rank(matrix) != 3):
            raise ValueError("Calibration homography must be finite and invertible")
        return cls(width, height, grid, matrix)

    def as_dict(self) -> dict:
        return {"width": self.width, "height": self.height,
                "grid_meters": self.grid_meters,
                "homography": self.homography.tolist()}


def sample_indices(frame_count: int, sample_count: int) -> list[int]:
    if frame_count < 1 or sample_count < 1 or sample_count > frame_count:
        raise ValueError("sample_count must be in 1..source frame_count")
    # Selection spans the supplied video, not an example case's chosen frames.
    return np.rint(np.linspace(0, frame_count - 1, sample_count)).astype(int).tolist()


def temporal_background(video: Path, canvas: Canvas, *, sample_count: int, project_to_canvas: bool = True) -> tuple[np.ndarray, dict]:
    """Median of explicitly requested samples in the unchanged Calibration plane.

    Disk-backed samples and row-wise reduction avoid holding every HD frame in RAM.
    Camera motion is not corrected here: the caller must supply a fixed-camera video
    matching the calibration. Motion/occlusion limitations remain in the QA manifest.
    """
    if not video.is_file():
        raise FileNotFoundError(f"Source video not found: {video}")
    capture = cv2.VideoCapture(str(video))
    samples = None
    try:
        if not capture.isOpened():
            raise RuntimeError("Cannot open source video")
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("Source video FPS must be finite and positive")
        indices = sample_indices(count, sample_count)
        metadata = {"source_video": str(video.resolve()), "source_frame_count": count,
                    "source_fps": fps, "sample_frames": indices,
                    "source_width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    "source_height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))}
        width = canvas.width if project_to_canvas else metadata["source_width"]
        height = canvas.height if project_to_canvas else metadata["source_height"]
        metadata["sampling_plane"] = "calibration" if project_to_canvas else "source"
        with tempfile.TemporaryDirectory(prefix="ssas-road-samples-") as work:
            samples = np.memmap(Path(work) / "samples.dat", mode="w+", dtype=np.uint8,
                                shape=(len(indices), height, width, 3))
            for position, index in enumerate(indices):
                if not capture.set(cv2.CAP_PROP_POS_FRAMES, index):
                    raise RuntimeError(f"Cannot seek source frame {index}")
                ok, frame = capture.read()
                if not ok or frame is None:
                    raise RuntimeError(f"Cannot decode source frame {index}")
                # A decoder silently returning a different frame invalidates lineage.
                actual = int(round(capture.get(cv2.CAP_PROP_POS_FRAMES))) - 1
                if actual != index:
                    raise RuntimeError(f"Requested frame {index}, decoded frame {actual}")
                if frame.shape[:2] != (metadata["source_height"], metadata["source_width"]):
                    raise ValueError("Decoded video dimensions changed")
                samples[position] = (cv2.warpPerspective(
                    frame, canvas.homography, (width, height),
                    flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                ) if project_to_canvas else frame)
            result = np.empty((height, width, 3), dtype=np.uint8)
            for row in range(height):
                result[row] = np.median(samples[:, row], axis=0).astype(np.uint8)
            del samples
            samples = None
        return result, metadata
    finally:
        if samples is not None:
            del samples
        capture.release()


def marking_candidates(background: np.ndarray, canvas: Canvas) -> list[dict]:
    """Statistically significant image segments, NOT semantic lane boundaries.

    Otsu selects contrast from this image; the morphology scale is derived from
    canvas resolution. OpenCV LSD supplies line support width. No lane dimensions,
    frame IDs, geographic region, or vehicle data are built into the detector.
    """
    if background.dtype != np.uint8 or background.shape != (canvas.height, canvas.width, 3):
        raise ValueError("Background does not match the Calibration canvas")
    scale = math.ceil(math.sqrt(min(canvas.width, canvas.height))) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (scale, scale))
    # The minimum channel emphasizes neutral bright paint over colored vegetation.
    neutral = np.min(background, axis=2)
    contrast = cv2.morphologyEx(neutral, cv2.MORPH_TOPHAT, kernel)
    _, mask = cv2.threshold(contrast, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    lines, widths, _, significance = cv2.createLineSegmentDetector(cv2.LSD_REFINE_ADV).detect(mask)
    if lines is None:
        return []
    result = []
    for line, width, nfa in zip(lines.reshape(-1, 4), widths.reshape(-1), significance.reshape(-1)):
        endpoints = line.reshape(2, 2).astype(float)
        if np.linalg.norm(endpoints[1] - endpoints[0]) < scale:
            continue
        if (endpoints < 0).any() or (endpoints[:, 0] >= canvas.width).any() or (endpoints[:, 1] >= canvas.height).any():
            continue
        metres = endpoints * canvas.grid_meters
        # SUMO uses Y-up; Calibration and all existing overlays remain Y-down.
        sumo = metres.copy()
        sumo[:, 1] = (canvas.height - 1) * canvas.grid_meters - metres[:, 1]
        result.append({"pixel_points": endpoints.tolist(), "aerial_points_m": metres.tolist(),
                       "sumo_points_m": sumo.tolist(), "support_width_px": float(width),
                       "log_nfa": float(nfa), "semantic_status": "unclassified"})
    return result


def draw_candidates(canvas: Canvas, candidates: Sequence[dict]) -> np.ndarray:
    """Use the existing SUMO palette at the original scale, origin and orientation."""
    image = np.full((canvas.height, canvas.width, 3), ROAD_COLOR, dtype=np.uint8)
    for candidate in candidates:
        points = np.rint(candidate["pixel_points"]).astype(np.int32)
        cv2.line(image, tuple(points[0]), tuple(points[1]), LANE_MARKING_COLOR,
                 max(1, round(candidate["support_width_px"])), cv2.LINE_AA)
    return image


def _save_image(path: Path, value: np.ndarray) -> None:
    if not cv2.imwrite(str(path), value):
        raise RuntimeError(f"Cannot write preview image: {path}")


def create_preview(video: Path, canvas: Canvas, output: Path, *, sample_count: int) -> dict:
    """Write a new, explicitly named preview directory; never overwrite live media."""
    if output.exists():
        raise FileExistsError(f"Preview output already exists: {output}")
    background, source = temporal_background(video, canvas, sample_count=sample_count)
    candidates = marking_candidates(background, canvas)
    if not candidates:
        raise ValueError("No marking candidates found; no road background was generated")
    drawing = draw_candidates(canvas, candidates)
    overlay = background.copy()
    for candidate in candidates:
        points = np.rint(candidate["pixel_points"]).astype(np.int32)
        cv2.line(overlay, tuple(points[0]), tuple(points[1]), LANE_MARKING_COLOR,
                 max(1, round(candidate["support_width_px"])), cv2.LINE_AA)
    manifest = {"status": "needs_review", "published": False,
                "coordinate_system": "calibration_x_right_y_down",
                "calibration": canvas.as_dict(), "source": source, "candidates": candidates,
                "limitations": ["Candidates include poles, signs and other non-road edges.",
                                "No lane topology, road/island polygons or lane count inferred.",
                                "Stationary objects and camera motion can remain in the median.",
                                "Not a routable SUMO net.xml; not eligible for automatic publication."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".road-preview-", dir=output.parent))
    try:
        _save_image(staging / "source-median.png", background)
        _save_image(staging / "candidate-background.png", drawing)
        _save_image(staging / "candidate-overlay.png", overlay)
        manifest["checksums"] = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(staging.glob("*.png"))
        }
        (staging / "geometry.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
        os.rename(staging, output)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--calibration-json", type=Path, required=True,
                        help="Explicit width, height, grid_meters and image-to-aerial homography")
    parser.add_argument("--sample-count", type=int, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        canvas = Canvas.from_dict(json.loads(args.calibration_json.read_text()))
        result = create_preview(args.video, canvas, args.output_dir, sample_count=args.sample_count)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, cv2.error) as exc:
        parser.exit(2, f"Road preview failed: {exc}\n")
    print(json.dumps({"status": result["status"], "published": False,
                      "candidate_count": len(result["candidates"]),
                      "output": str(args.output_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
