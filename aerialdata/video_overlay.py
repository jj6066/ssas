#!/usr/bin/env python3
"""Reusable high-contrast overlays for generated traffic videos."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


DEFAULT_FONT = Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf")
LABEL_FILL_RGBA = (211, 28, 36, 255)
LABEL_BORDER_RGBA = (255, 255, 255, 255)


def alpha_blend_bgra(
    frame: np.ndarray,
    overlay: np.ndarray,
    *,
    left: int,
    top: int,
) -> None:
    """Alpha-blend a BGRA overlay onto a BGR OpenCV frame in place."""
    if overlay.ndim != 3 or overlay.shape[2] != 4:
        raise ValueError("overlay 必須是 BGRA 影像")
    frame_height, frame_width = frame.shape[:2]
    overlay_height, overlay_width = overlay.shape[:2]
    x1 = max(0, left)
    y1 = max(0, top)
    x2 = min(frame_width, left + overlay_width)
    y2 = min(frame_height, top + overlay_height)
    if x1 >= x2 or y1 >= y2:
        return

    source = overlay[
        y1 - top : y2 - top,
        x1 - left : x2 - left,
    ]
    alpha = source[:, :, 3:4].astype(np.float32) / 255.0
    destination = frame[y1:y2, x1:x2]
    destination[:] = np.rint(
        source[:, :, :3].astype(np.float32) * alpha
        + destination.astype(np.float32) * (1.0 - alpha)
    ).astype(np.uint8)


@lru_cache(maxsize=4096)
def id_badge(
    label: str,
    font_size: int,
    font_path: str = str(DEFAULT_FONT),
    padding_x: int | None = None,
    padding_y: int | None = None,
    border_width: int | None = None,
) -> np.ndarray:
    """Create one cached red, white-bordered BGRA numeric ID badge."""
    if not label or not label.isdigit():
        raise ValueError(f"ID 標籤必須只有數字: {label!r}")
    if font_size < 8:
        raise ValueError("font_size 必須至少為 8")
    font = ImageFont.truetype(font_path, font_size)
    padding_x = padding_x if padding_x is not None else max(8, font_size // 4)
    padding_y = padding_y if padding_y is not None else max(5, font_size // 8)
    border_width = (
        border_width if border_width is not None else max(3, font_size // 18)
    )
    probe = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    text_box = probe_draw.textbbox((0, 0), label, font=font, stroke_width=0)
    text_width = text_box[2] - text_box[0]
    text_height = text_box[3] - text_box[1]
    width = text_width + padding_x * 2 + border_width * 2
    height = text_height + padding_y * 2 + border_width * 2
    radius = max(7, height // 5)

    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, width - 1, height - 1),
        radius=radius,
        fill=LABEL_FILL_RGBA,
        outline=LABEL_BORDER_RGBA,
        width=border_width,
    )
    text_x = border_width + padding_x - text_box[0]
    text_y = border_width + padding_y - text_box[1]
    draw.text((text_x, text_y), label, font=font, fill=(255, 255, 255, 255))
    rgba = np.asarray(image, dtype=np.uint8)
    return np.ascontiguousarray(rgba[:, :, [2, 1, 0, 3]])


def draw_id_badge(
    frame: np.ndarray,
    label: str,
    *,
    left: int,
    top: int,
    font_size: int,
    font_path: Path = DEFAULT_FONT,
) -> tuple[int, int, int, int]:
    """Draw one badge and return its clipped placement rectangle."""
    badge = id_badge(label, font_size, str(font_path))
    frame_height, frame_width = frame.shape[:2]
    badge_height, badge_width = badge.shape[:2]
    actual_left = max(0, min(frame_width - badge_width, left))
    actual_top = max(0, min(frame_height - badge_height, top))
    alpha_blend_bgra(frame, badge, left=actual_left, top=actual_top)
    return (
        actual_left,
        actual_top,
        actual_left + badge_width,
        actual_top + badge_height,
    )


def rectangle_overlap_area(
    first: tuple[int, int, int, int],
    second: tuple[int, int, int, int],
) -> int:
    """Return the pixel overlap area between two rectangles."""
    width = max(0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0, min(first[3], second[3]) - max(first[1], second[1]))
    return width * height
