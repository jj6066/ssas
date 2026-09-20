#!/usr/bin/env python3
"""Detect objects in a video with Ultralytics YOLO.

The default output is written beside the input video with ``1`` appended to
its stem, for example ``ShixianRoadSection.mp4`` becomes
``ShixianRoadSection1.mp4``.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time
from typing import Sequence

import cv2
import torch


# The normal ~/.config location is not writable in every execution context.
os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/ultralytics-config")

from ultralytics import YOLO  # noqa: E402  (environment must be set first)


DEFAULT_VIDEO = Path("/home/eric/data/videos/songshan12.mp4")
DEFAULT_MODEL = "yolo26m.pt"


def default_output_path(video: Path) -> Path:
    return video.with_name(f"{video.stem}1{video.suffix}")


def detect_video(
    video: Path,
    output: Path,
    *,
    model_name: str,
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
    detections: dict[str, int] = {}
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

            result = model.predict(
                source=frame,
                conf=confidence,
                iou=iou,
                imgsz=inference_size,
                device=device,
                verbose=False,
            )[0]

            if result.boxes is not None and result.boxes.cls is not None:
                for class_id in result.boxes.cls.int().cpu().tolist():
                    name = result.names[class_id]
                    detections[name] = detections.get(name, 0) + 1

            annotated = result.plot()
            if annotated.shape[1] != width or annotated.shape[0] != height:
                annotated = cv2.resize(annotated, (width, height))
            writer.write(annotated)
            frames_processed += 1

            if frames_processed == 1 or frames_processed % 100 == 0:
                elapsed = max(time.monotonic() - started, 1e-9)
                speed = frames_processed / elapsed
                target = min(total_frames, max_frames) if max_frames else total_frames
                print(
                    f"\r處理 {frames_processed}/{target} frames "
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

    # os.replace keeps an existing requested output intact until processing is
    # complete, then atomically replaces it when --force is used.
    os.replace(temporary, output)
    elapsed = time.monotonic() - started
    return {
        "input": str(video),
        "output": str(output),
        "model": model_name,
        "device": device,
        "width": width,
        "height": height,
        "inference_size": str(inference_size),
        "fps": fps,
        "frames": frames_processed,
        "elapsed_seconds": elapsed,
        "detections": detections,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="以 YOLO 偵測影片中的所有物件，使用 YOLO 預設標籤框"
    )
    parser.add_argument("video", nargs="?", type=Path, default=DEFAULT_VIDEO)
    parser.add_argument("--output", type=Path, help="預設為輸入檔名後加 1")
    parser.add_argument("--model", default=DEFAULT_MODEL)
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
    device = arguments.device or ("0" if torch.cuda.is_available() else "cpu")

    try:
        result = detect_video(
            video,
            output,
            model_name=arguments.model,
            confidence=arguments.conf,
            iou=arguments.iou,
            image_size=arguments.imgsz,
            device=device,
            codec=arguments.codec,
            max_frames=arguments.max_frames,
            force=arguments.force,
        )
    except (FileNotFoundError, FileExistsError, RuntimeError, ValueError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"輸入: {result['input']}")
    print(f"輸出: {result['output']}")
    print(f"模型: {result['model']}，device={result['device']}")
    print(
        f"影片: {result['width']}x{result['height']}, "
        f"{result['fps']:.6g} fps, {result['frames']} frames，"
        f"推論尺寸={result['inference_size']}"
    )
    print(f"耗時: {result['elapsed_seconds']:.2f} 秒")
    detections = result["detections"]
    total_detections = sum(detections.values())
    summary = ", ".join(
        f"{name}={count}"
        for name, count in sorted(
            detections.items(), key=lambda item: (-item[1], item[0])
        )
    )
    print(f"偵測框總數: {total_detections}")
    print(f"各類別: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
