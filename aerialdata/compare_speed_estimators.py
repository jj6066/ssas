#!/usr/bin/env python3
"""Compare Ultralytics SpeedEstimator math with calibrated road speed.

The comparison replays the installed Ultralytics ``SpeedEstimator`` formula on
the existing ``carlist`` boxes, so both methods use the same detection and raw
stable ID.  This isolates speed-estimation differences from tracker ID changes.

Ultralytics formula (8.4.126): bbox-center pixel displacement over the first
``max_hist`` samples, multiplied by one global ``meter_per_pixel``, divided by
frame delta / video FPS, converted to integer km/h, and then locked.

The calibrated reference uses registered bottom-center ground coordinates and
the burned-in recording clock.  A full-road benchmark separately divides the
WGS84 LT-RT/LB-RB distance by extrapolated line-crossing clock time.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import importlib.metadata
import json
import math
from pathlib import Path
import sqlite3

import cv2
import matplotlib.pyplot as plt
import numpy as np

from geocord import RoadTransformation, load_camera_registration, load_ini


@dataclass(frozen=True)
class TrackRow:
    frame: int
    left: float
    top: float
    width: float
    height: float
    bottom_x: float
    bottom_y: float
    aer_x: float
    aer_y: float

    @property
    def box_center(self) -> tuple[float, float]:
        return self.left + self.width / 2.0, self.top + self.height / 2.0


def load_track(database: Path, raw_id: int) -> list[TrackRow]:
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT id,left,top,width,height,ct_x,ct_y,aer_x,aer_y "
            "FROM carlist WHERE flag=? ORDER BY id",
            (raw_id,),
        ).fetchall()
    if not rows:
        raise ValueError(f"carlist 找不到 raw stable ID {raw_id}")
    return [TrackRow(*(float(value) for value in row)) for row in rows]


def clock_mask(
    image: np.ndarray,
    roi: tuple[int, int, int, int],
    bgr_min: tuple[int, int, int],
    bgr_max: tuple[int, int, int],
    *,
    cyan_contrast: int | None = None,
) -> np.ndarray:
    """Extract clock digits using an explicitly selected region and color."""
    left, top, width, height = roi
    if (left < 0 or top < 0 or width <= 0 or height <= 0
            or left + width > image.shape[1] or top + height > image.shape[0]):
        raise ValueError("clock-roi 必須完整位於影片內，且寬高大於 0")
    if (len(bgr_min) != 3 or len(bgr_max) != 3
            or any(not 0 <= low <= high <= 255 for low, high in zip(bgr_min, bgr_max))):
        raise ValueError("clock-bgr-min/max 必須為 0–255 且 min <= max")
    region = image[top:top + height, left:left + width]
    mask = cv2.inRange(region, np.asarray(bgr_min), np.asarray(bgr_max)) != 0
    if cyan_contrast is not None:
        blue, green, red = cv2.split(region)
        mask &= blue.astype(int) + green.astype(int) - 2 * red.astype(int) > cyan_contrast
    return mask


def detect_clock_transitions(
    video: Path,
    first_frame: int,
    last_frame: int,
    *,
    roi: tuple[int, int, int, int],
    bgr_min: tuple[int, int, int],
    bgr_max: tuple[int, int, int],
    cyan_contrast: int | None = None,
    gap_range: tuple[int, int] | None = None,
    padding: int | None = None,
    difference_threshold: int = 40,
) -> list[int]:
    if gap_range is not None and not 0 < gap_range[0] <= gap_range[1]:
        raise ValueError("clock-gap-range 必須為正值且 min <= max")
    if difference_threshold < 0 or (padding is not None and padding < 0):
        raise ValueError("clock-difference-threshold/padding 不可小於 0")
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise OSError(f"無法開啟影片: {video}")
    if padding is None:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or fps <= 0:
            capture.release()
            raise ValueError("影片 FPS 無效；請明確指定 clock-padding")
        padding = math.ceil(fps)
    start = max(0, first_frame - padding)
    stop = last_frame + padding + 1
    capture.set(cv2.CAP_PROP_POS_FRAMES, start)
    transitions: list[int] = []
    previous: np.ndarray | None = None
    try:
        for frame in range(start, stop):
            success, image = capture.read()
            if not success:
                break
            mask = clock_mask(image, roi, bgr_min, bgr_max, cyan_contrast=cyan_contrast)
            if (
                previous is not None
                and int(np.count_nonzero(mask != previous)) > difference_threshold
            ):
                transitions.append(frame)
            previous = mask
    finally:
        capture.release()
    if len(transitions) < 3:
        raise ValueError("偵測不到足夠的燒錄時鐘跳秒")
    gaps = np.diff(transitions)
    if gap_range is not None and np.any((gaps < gap_range[0]) | (gaps > gap_range[1])):
        raise ValueError(
            "燒錄時鐘跳秒偵測不穩定；transition frames="
            f"{transitions}。請調整 --clock-difference-threshold"
        )
    return transitions


def frames_to_clock_seconds(
    frames: np.ndarray,
    transitions: list[int],
) -> np.ndarray:
    """Interpolate real elapsed seconds between burned-clock digit changes."""
    boundaries = np.asarray(transitions, dtype=float) - 0.5
    seconds = np.arange(len(transitions), dtype=float)
    if frames[0] < boundaries[0] or frames[-1] > boundaries[-1]:
        raise ValueError("時鐘跳秒範圍沒有包住完整軌跡")
    return np.interp(frames, boundaries, seconds)


def apply_registration(
    x: float,
    y: float,
    frame: int,
    registration,
) -> tuple[float, float]:
    matrix = np.asarray(registration.matrix_for_frame(frame), dtype=float)
    homogeneous = matrix @ np.asarray((x, y, 1.0), dtype=float)
    if abs(float(homogeneous[2])) < 1e-12:
        raise ValueError("camera registration 投影到無限遠")
    return (
        float(homogeneous[0] / homogeneous[2]),
        float(homogeneous[1] / homogeneous[2]),
    )


def bottom_center_ground_points(
    rows: list[TrackRow],
    transformation: RoadTransformation,
    registration,
) -> np.ndarray:
    points = []
    for row in rows:
        x, y = apply_registration(
            row.bottom_x, row.bottom_y, int(row.frame), registration
        )
        points.append(transformation.image_to_ground(x, y))
    return np.asarray(points, dtype=float)


def ultralytics_formula(
    rows: list[TrackRow],
    *,
    fps: float,
    meter_per_pixel: float,
    max_hist: int,
    max_speed: float,
) -> dict[str, float | int]:
    if len(rows) < max_hist:
        raise ValueError(f"軌跡不足 Ultralytics max_hist={max_hist}")
    sample = rows[:max_hist]
    first = sample[0]
    last = sample[-1]
    pixel_distance = math.dist(first.box_center, last.box_center)
    frame_delta = last.frame - first.frame
    seconds = frame_delta / fps
    raw_speed = pixel_distance * meter_per_pixel / seconds * 3.6
    return {
        "first_frame": int(first.frame),
        "last_frame": int(last.frame),
        "pixel_distance": pixel_distance,
        "seconds_from_fps": seconds,
        "raw_speed_kph": raw_speed,
        "locked_integer_speed_kph": int(min(raw_speed, max_speed)),
    }


def line_crossing_benchmark(
    rows: list[TrackRow],
    clock_seconds: np.ndarray,
    transformation: RoadTransformation,
    *,
    endpoint_points: int = 7,
) -> dict[str, float]:
    if len(rows) < endpoint_points * 2:
        raise ValueError("軌跡太短，無法外推兩條控制線")
    aerial_y = np.asarray([row.aer_y for row in rows], dtype=float)
    upper = np.polyfit(clock_seconds[:endpoint_points], aerial_y[:endpoint_points], 1)
    lower = np.polyfit(clock_seconds[-endpoint_points:], aerial_y[-endpoint_points:], 1)
    minimum_y = float(transformation.aerial_bounds[2])
    maximum_y = float(transformation.aerial_bounds[3])
    first_target = minimum_y if aerial_y[0] < aerial_y[-1] else maximum_y
    last_target = maximum_y if aerial_y[0] < aerial_y[-1] else minimum_y
    first_crossing = float((first_target - upper[1]) / upper[0])
    last_crossing = float((last_target - lower[1]) / lower[0])
    elapsed = abs(last_crossing - first_crossing)
    distance = transformation.physical_height_centimeters / 100.0
    return {
        "distance_meters": distance,
        "first_crossing_clock_seconds": first_crossing,
        "last_crossing_clock_seconds": last_crossing,
        "elapsed_clock_seconds": elapsed,
        "average_speed_kph": distance / elapsed * 3.6,
    }


def write_csv(path: Path, result: dict[str, object]) -> None:
    comparison = result["comparison"]
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(("method", "speed_kph", "time_source", "distance_source"))
        for key in (
            "ultralytics_official_locked",
            "ultralytics_default_scale_actual_clock",
            "ultralytics_locally_calibrated_fps",
            "homography_first_window_actual_clock",
            "control_lines_actual_clock",
        ):
            item = comparison[key]
            writer.writerow((key, item["speed_kph"], item["time_source"], item["distance_source"]))


def draw_comparison(path: Path, raw_id: int, result: dict[str, object]) -> None:
    comparison = result["comparison"]
    keys = (
        "ultralytics_official_locked",
        "ultralytics_default_scale_actual_clock",
        "ultralytics_locally_calibrated_fps",
        "homography_first_window_actual_clock",
        "control_lines_actual_clock",
    )
    labels = (
        "YOLO official\ndefault scale + FPS",
        "YOLO pixels\ndefault scale + clock",
        "YOLO formula\nlocal scale + FPS",
        "Homography\nfirst window + clock",
        "Control lines\nfull road + clock",
    )
    values = [float(comparison[key]["speed_kph"]) for key in keys]
    colors = ("#d73027", "#fc8d59", "#fee08b", "#91bfdb", "#4575b4")
    figure, axis = plt.subplots(figsize=(12, 7), constrained_layout=True)
    bars = axis.bar(labels, values, color=colors, width=0.72)
    for bar, value in zip(bars, values):
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            value + max(values) * 0.015,
            f"{value:.1f}",
            ha="center",
            va="bottom",
            fontsize=11,
            fontweight="bold",
        )
    axis.set_title(f"Raw Stable ID {raw_id}: Speed Method Comparison", fontsize=16, fontweight="bold")
    axis.set_ylabel("Speed (km/h)")
    axis.set_ylim(0, max(values) * 1.2)
    axis.grid(axis="y", alpha=0.3)
    axis.text(
        0.01,
        0.98,
        "First four bars use the first max_hist samples; control-line bar uses the full road segment.",
        transform=axis.transAxes,
        ha="left",
        va="top",
        fontsize=9,
        color="#555555",
    )
    figure.savefig(path, dpi=180, facecolor="white")
    plt.close(figure)


def compare(
    json_path: Path,
    raw_id: int,
    *,
    clock_roi: tuple[int, int, int, int],
    clock_bgr_min: tuple[int, int, int],
    clock_bgr_max: tuple[int, int, int],
    clock_cyan_contrast: int | None = None,
    clock_gap_range: tuple[int, int] | None = None,
    clock_padding: int | None = None,
    meter_per_pixel: float = 0.05,
    max_hist: int = 5,
    max_speed: float = 120.0,
    clock_difference_threshold: int = 40,
) -> dict[str, object]:
    config = load_ini(json_path)
    rows = load_track(config.database, raw_id)
    frames = np.asarray([row.frame for row in rows], dtype=float)
    capture = cv2.VideoCapture(str(config.video))
    if not capture.isOpened():
        raise OSError(f"無法開啟影片: {config.video}")
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    capture.release()
    if fps <= 0:
        raise ValueError("影片 FPS 無效")

    effective_clock_padding = math.ceil(fps) if clock_padding is None else clock_padding
    transitions = detect_clock_transitions(
        config.video,
        int(frames[0]),
        int(frames[-1]),
        roi=clock_roi,
        bgr_min=clock_bgr_min,
        bgr_max=clock_bgr_max,
        cyan_contrast=clock_cyan_contrast,
        gap_range=clock_gap_range,
        padding=effective_clock_padding,
        difference_threshold=clock_difference_threshold,
    )
    clock_seconds = frames_to_clock_seconds(frames, transitions)
    official = ultralytics_formula(
        rows,
        fps=fps,
        meter_per_pixel=meter_per_pixel,
        max_hist=max_hist,
        max_speed=max_speed,
    )

    transformation = RoadTransformation.from_database(config.database)
    registration = load_camera_registration(config.case_path / "camera_registration.json")
    ground = bottom_center_ground_points(rows, transformation, registration)
    first_window_ground_distance = float(math.dist(ground[0], ground[max_hist - 1]))
    first_window_clock_seconds = float(clock_seconds[max_hist - 1] - clock_seconds[0])
    homography_speed = first_window_ground_distance / first_window_clock_seconds * 3.6
    effective_mpp = first_window_ground_distance / float(official["pixel_distance"])
    default_actual_clock_speed = (
        float(official["pixel_distance"])
        * meter_per_pixel
        / first_window_clock_seconds
        * 3.6
    )
    locally_calibrated_fps_speed = (
        float(official["pixel_distance"])
        * effective_mpp
        / float(official["seconds_from_fps"])
        * 3.6
    )
    line = line_crossing_benchmark(rows, clock_seconds, transformation)

    comparison = {
        "ultralytics_official_locked": {
            "speed_kph": float(official["locked_integer_speed_kph"]),
            "unrounded_speed_kph": float(official["raw_speed_kph"]),
            "time_source": "frame_delta / container_fps",
            "distance_source": f"bbox_center_pixels * {meter_per_pixel:g} m/pixel",
        },
        "ultralytics_default_scale_actual_clock": {
            "speed_kph": default_actual_clock_speed,
            "time_source": "burned-in clock transitions",
            "distance_source": f"bbox_center_pixels * {meter_per_pixel:g} m/pixel",
        },
        "ultralytics_locally_calibrated_fps": {
            "speed_kph": locally_calibrated_fps_speed,
            "time_source": "frame_delta / container_fps",
            "distance_source": f"bbox pixels * local effective {effective_mpp:.6f} m/pixel",
        },
        "homography_first_window_actual_clock": {
            "speed_kph": homography_speed,
            "time_source": "burned-in clock transitions",
            "distance_source": "registered bbox bottom-center homography",
        },
        "control_lines_actual_clock": {
            "speed_kph": float(line["average_speed_kph"]),
            "time_source": "burned-in clock line-crossing time",
            "distance_source": "WGS84-calibrated LT-RT/LB-RB distance",
        },
    }
    target_scales = {
        str(target): target
        * float(official["seconds_from_fps"])
        / (float(official["pixel_distance"]) * 3.6)
        for target in (30, 40, 50, 60)
    }
    return {
        "raw_id": raw_id,
        "ultralytics_version": importlib.metadata.version("ultralytics"),
        "official_configuration": {
            "fps": fps,
            "max_hist": max_hist,
            "meter_per_pixel": meter_per_pixel,
            "max_speed": max_speed,
        },
        "official_formula_details": official,
        "clock_transition_frames": transitions,
        "clock_detection": {
            "roi_left_top_width_height": clock_roi,
            "bgr_min": clock_bgr_min,
            "bgr_max": clock_bgr_max,
            "cyan_contrast": clock_cyan_contrast,
            "gap_range_frames": clock_gap_range,
            "padding_frames": effective_clock_padding,
            "difference_threshold": clock_difference_threshold,
        },
        "first_window_actual_clock_seconds": first_window_clock_seconds,
        "first_window_ground_distance_meters": first_window_ground_distance,
        "local_effective_meter_per_pixel": effective_mpp,
        "line_crossing_benchmark": line,
        "meter_per_pixel_needed_for_yolo_target_kph": target_scales,
        "comparison": comparison,
    }


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--raw-id", type=int, required=True)
    parser.add_argument("--meter-per-pixel", type=float, default=0.05)
    parser.add_argument("--max-hist", type=int, default=5)
    parser.add_argument("--max-speed", type=float, default=120.0)
    parser.add_argument("--clock-difference-threshold", type=int, default=40)
    parser.add_argument("--clock-roi", type=int, nargs=4, required=True,
                        metavar=("LEFT", "TOP", "WIDTH", "HEIGHT"))
    parser.add_argument("--clock-bgr-min", type=int, nargs=3, required=True,
                        metavar=("BLUE", "GREEN", "RED"))
    parser.add_argument("--clock-bgr-max", type=int, nargs=3, required=True,
                        metavar=("BLUE", "GREEN", "RED"))
    parser.add_argument("--clock-cyan-contrast", type=int,
                        help="可選的 B+G-2R 最小對比，未指定時只使用 BGR 範圍")
    parser.add_argument("--clock-gap-range", type=int, nargs=2, metavar=("MIN", "MAX"),
                        help="可選的跳秒幀距範圍，未指定時不假定影片的跳秒幀距")
    parser.add_argument("--clock-padding", type=int,
                        help="時鐘偵測前後擴展幀數；預設由影片 FPS 推導一秒的幀數")
    parser.add_argument("--output-prefix", type=Path, required=True)
    return parser.parse_args(argv)


def main() -> int:
    arguments = parse_arguments()
    try:
        if arguments.meter_per_pixel <= 0 or arguments.max_hist < 2 or arguments.max_speed <= 0:
            raise ValueError("meter-per-pixel/max-speed 必須大於 0，max-hist 至少為 2")
        result = compare(
            arguments.json,
            arguments.raw_id,
            clock_roi=tuple(arguments.clock_roi),
            clock_bgr_min=tuple(arguments.clock_bgr_min),
            clock_bgr_max=tuple(arguments.clock_bgr_max),
            clock_cyan_contrast=arguments.clock_cyan_contrast,
            clock_gap_range=(tuple(arguments.clock_gap_range)
                             if arguments.clock_gap_range is not None else None),
            clock_padding=arguments.clock_padding,
            meter_per_pixel=arguments.meter_per_pixel,
            max_hist=arguments.max_hist,
            max_speed=arguments.max_speed,
            clock_difference_threshold=arguments.clock_difference_threshold,
        )
        prefix = arguments.output_prefix
        prefix.parent.mkdir(parents=True, exist_ok=True)
        json_path = prefix.with_suffix(".json")
        csv_path = prefix.with_suffix(".csv")
        png_path = prefix.with_suffix(".png")
        json_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        write_csv(csv_path, result)
        draw_comparison(png_path, arguments.raw_id, result)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"比較失敗: {error}")
        return 1
    print(json.dumps(result["comparison"], ensure_ascii=False, indent=2))
    print(f"輸出: {json_path}, {csv_path}, {png_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
