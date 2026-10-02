#!/usr/bin/env python3
"""Track people, cars and motorcycles in a video with YOLO26m + ByteTrack."""

from __future__ import annotations

import argparse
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


DEFAULT_MODEL = "yolo26m.pt"
DEFAULT_TRACKER = str(Path(__file__).with_name("road_bytetrack.yaml"))
COCO_CLASS_NAMES = {
    0: "person",
    2: "car",
    3: "motorcycle",
}
TWO_WHEEL_CLASSES = {1, 3}  # bicycle, motorcycle


def tracking_category(class_id: int) -> str:
    """Collapse every on-road YOLO class into a tracked road-user category."""
    if class_id == 0:
        return "person"
    if class_id in TWO_WHEEL_CLASSES:
        return "motorcycle"
    return "car"


def default_output_path(video: Path) -> Path:
    return video.with_name(f"{video.stem}2{video.suffix}")


def default_database_path(video: Path, data_root: Path) -> Path:
    case_name = video.stem
    return data_root / case_name / f"{case_name}.db"


def load_road_mask(database: Path, width: int, height: int) -> tuple[np.ndarray, int]:
    """Load valid camera pixels from aerialdata into a boolean image mask."""
    if not database.is_file():
        raise FileNotFoundError(f"找不到路段資料庫: {database}")

    mask = np.zeros((height, width), dtype=bool)
    valid_rows = 0
    with sqlite3.connect(database) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='aerialdata'"
        ).fetchone()
        if table is None:
            raise ValueError(f"資料庫沒有 aerialdata 表: {database}")

        cursor = connection.execute("SELECT image_x, image_y FROM aerialdata")
        while rows := cursor.fetchmany(100_000):
            coordinates = np.asarray(rows, dtype=np.int64)
            xs = coordinates[:, 0]
            ys = coordinates[:, 1]
            inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
            mask[ys[inside], xs[inside]] = True
            valid_rows += int(inside.sum())

    if not mask.any():
        raise ValueError(
            f"aerialdata 沒有落在影片 {width}x{height} 範圍內的 image_x/image_y"
        )
    return mask, valid_rows


def keep_boxes_on_road(boxes, road_mask: np.ndarray) -> int:
    """Keep boxes whose bottom-centre camera pixel exists in aerialdata."""
    if boxes is None or len(boxes) == 0:
        return 0

    xyxy = boxes.xyxy.detach().cpu().numpy()
    image_x = np.rint((xyxy[:, 0] + xyxy[:, 2]) / 2.0).astype(np.int64)
    image_y = np.rint(xyxy[:, 3]).astype(np.int64)
    height, width = road_mask.shape
    in_image = (
        (image_x >= 0)
        & (image_x < width)
        & (image_y >= 0)
        & (image_y < height)
    )
    keep = np.zeros(len(boxes), dtype=bool)
    keep[in_image] = road_mask[image_y[in_image], image_x[in_image]]
    removed = int((~keep).sum())
    boxes.data = boxes.data[
        torch.as_tensor(keep, dtype=torch.bool, device=boxes.data.device)
    ]
    return removed


def draw_track_ids(frame: np.ndarray, boxes) -> np.ndarray:
    """Draw tracking boxes with only the numeric track ID as the label."""
    annotated = frame.copy()
    if boxes is None or not boxes.is_track or boxes.id is None:
        return annotated

    height, width = annotated.shape[:2]
    coordinates = boxes.xyxy.detach().cpu().numpy()
    track_ids = boxes.id.int().detach().cpu().tolist()
    color = (0, 255, 0)
    font = cv2.FONT_HERSHEY_SIMPLEX

    for xyxy, track_id in zip(coordinates, track_ids):
        x1, y1, x2, y2 = np.rint(xyxy).astype(int)
        x1 = max(0, min(x1, width - 1))
        x2 = max(0, min(x2, width - 1))
        y1 = max(0, min(y1, height - 1))
        y2 = max(0, min(y2, height - 1))
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)

        label = str(track_id)
        (text_width, text_height), baseline = cv2.getTextSize(
            label, font, 0.5, 1
        )
        label_top = max(0, y1 - text_height - baseline - 4)
        cv2.rectangle(
            annotated,
            (x1, label_top),
            (min(width - 1, x1 + text_width + 4), y1),
            color,
            cv2.FILLED,
        )
        cv2.putText(
            annotated,
            label,
            (x1 + 2, max(text_height, y1 - baseline - 2)),
            font,
            0.5,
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
    image_size: int | tuple[int, int] | None,
    device: str,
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
    if image_size is None:
        stride = int(model.model.stride.max().item())
        inference_size: int | tuple[int, int] = (
            ((height + stride - 1) // stride) * stride,
            ((width + stride - 1) // stride) * stride,
        )
    else:
        inference_size = image_size

    road_mask, road_pixels = load_road_mask(database, width, height)
    outside_boxes_ignored = 0

    def filter_detections_before_tracking(predictor) -> None:
        """Remove off-road detections before ByteTrack receives them."""
        nonlocal outside_boxes_ignored
        for prediction_result in predictor.results:
            outside_boxes_ignored += keep_boxes_on_road(
                prediction_result.boxes, road_mask
            )

    # This callback is registered before Ultralytics appends its tracker callback,
    # so ByteTrack never receives detections outside aerialdata.
    model.add_callback("on_predict_postprocess_end", filter_detections_before_tracking)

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
    tracked_boxes = {name: 0 for name in COCO_CLASS_NAMES.values()}
    unique_ids = {name: set() for name in COCO_CLASS_NAMES.values()}
    frames_with_tracks = 0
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
                device=device,
                verbose=False,
            )[0]

            frame_has_track = False
            boxes = result.boxes
            if (
                boxes is not None
                and boxes.is_track
                and boxes.id is not None
                and boxes.cls is not None
            ):
                track_ids = boxes.id.int().cpu().tolist()
                class_ids = boxes.cls.int().cpu().tolist()
                for class_id, track_id in zip(class_ids, track_ids):
                    name = tracking_category(class_id)
                    tracked_boxes[name] += 1
                    unique_ids[name].add(track_id)
                    frame_has_track = True
            if frame_has_track:
                frames_with_tracks += 1

            annotated = draw_track_ids(frame, boxes)
            if annotated.shape[1] != width or annotated.shape[0] != height:
                annotated = cv2.resize(annotated, (width, height))
            writer.write(annotated)
            frames_processed += 1

            if frames_processed == 1 or frames_processed % 100 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                speed = frames_processed / elapsed
                target = min(total_frames, max_frames) if max_frames else total_frames
                print(
                    f"\r追蹤 {frames_processed}/{target} frames "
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

    os.replace(temporary, output)
    elapsed = time.monotonic() - started
    return {
        "input": str(video),
        "output": str(output),
        "database": str(database),
        "road_pixels": road_pixels,
        "model": model_name,
        "tracker": tracker,
        "device": device,
        "width": width,
        "height": height,
        "inference_size": str(inference_size),
        "fps": fps,
        "frames": frames_processed,
        "frames_with_tracks": frames_with_tracks,
        "elapsed_seconds": elapsed,
        "person_boxes": tracked_boxes["person"],
        "car_boxes": tracked_boxes["car"],
        "motorcycle_boxes": tracked_boxes["motorcycle"],
        "unique_person": len(unique_ids["person"]),
        "unique_car": len(unique_ids["car"]),
        "unique_motorcycle": len(unique_ids["motorcycle"]),
        "outside_boxes_ignored": outside_boxes_ignored,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="以 YOLO26m 追蹤影片中的 person、car、motorcycle"
    )
    parser.add_argument("video", type=Path, help="本次要追蹤的來源影片，必須明確指定")
    parser.add_argument("--output", type=Path, help="預設為輸入檔名後加 2")
    database_source = parser.add_mutually_exclusive_group(required=True)
    database_source.add_argument(
        "--database",
        type=Path,
        help="本次路段的 SQLite 資料庫",
    )
    database_source.add_argument("--data-root", type=Path,
                                 help="明確指定案例資料根目錄，依來源影片名稱尋找 SQLite")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--tracker", default=DEFAULT_TRACKER)
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--iou", type=float, default=0.70)
    parser.add_argument(
        "--imgsz",
        type=int,
        help="推論長邊尺寸；預設使用影片原始寬高，不縮小",
    )
    parser.add_argument("--device", help="例如 cpu、0；預設自動判斷")
    parser.add_argument("--codec", default="mp4v")
    parser.add_argument("--max-frames", type=int, help="只處理前 N 幀，方便測試")
    parser.add_argument("--force", action="store_true", help="覆蓋已存在的輸出")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    video = arguments.video.expanduser()
    output = (
        arguments.output.expanduser()
        if arguments.output is not None
        else default_output_path(video)
    )
    database = (
        arguments.database.expanduser()
        if arguments.database is not None
        else default_database_path(video, arguments.data_root.expanduser())
    )
    device = arguments.device or ("0" if torch.cuda.is_available() else "cpu")

    try:
        result = track_video(
            video,
            output,
            database=database,
            model_name=arguments.model,
            tracker=arguments.tracker,
            confidence=arguments.conf,
            iou=arguments.iou,
            image_size=arguments.imgsz,
            device=device,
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
        f"路段資料庫: {result['database']}，"
        f"有效 aerialdata pixels={result['road_pixels']}"
    )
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
        f"耗時: {result['elapsed_seconds']:.2f} 秒，"
        f"有追蹤目標的 frames={result['frames_with_tracks']}"
    )
    print(
        "追蹤框累計: "
        f"person={result['person_boxes']}, "
        f"car={result['car_boxes']}, "
        f"motorcycle={result['motorcycle_boxes']}"
    )
    print(f"忽略路段外偵測框: {result['outside_boxes_ignored']}")
    print(
        "唯一 track ID: "
        f"person={result['unique_person']}, "
        f"car={result['unique_car']}, "
        f"motorcycle={result['unique_motorcycle']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
