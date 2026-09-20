#!/usr/bin/env python3
"""Create the requested double-speed AI-SSAS demo variant."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont


ROOT = Path("/home/eric/Projects/aerialdata8/artifacts/demo-video")
SOURCE = ROOT / "ai-ssas-demo-draft.mp4"
FRAME = ROOT / "frames/0001-dashboard.png"
TITLE = ROOT / "build/title-fast.png"
OUTPUT = ROOT / "ai-ssas-demo-draft-2x.mp4"
FONT_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
SOURCE_TITLE_SECONDS = 5.0
FAST_TITLE_SECONDS = SOURCE_TITLE_SECONDS / 2.0


def center_text(draw: ImageDraw.ImageDraw, text: str, y: int, font: ImageFont.FreeTypeFont, fill: str) -> None:
    box = draw.textbbox((0, 0), text, font=font)
    width = box[2] - box[0]
    draw.text(((1920 - width) / 2, y), text, font=font, fill=fill)


def make_title() -> None:
    source = Image.open(FRAME).convert("RGB")
    canvas = Image.new("RGB", (1920, 1080), "#142238")
    source.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
    canvas.paste(source, ((1920 - source.width) // 2, (1080 - source.height) // 2))
    canvas = canvas.filter(ImageFilter.GaussianBlur(13))
    canvas = ImageEnhance.Brightness(canvas).enhance(0.28).convert("RGBA")
    canvas = Image.alpha_composite(canvas, Image.new("RGBA", canvas.size, (10, 27, 48, 180)))
    draw = ImageDraw.Draw(canvas)
    main_font = ImageFont.truetype(FONT_BOLD, 72)
    subtitle_font = ImageFont.truetype(FONT_REGULAR, 36)
    draw.rounded_rectangle((820, 326, 1100, 334), radius=4, fill="#72D5E8")
    center_text(draw, "AI 道路衝突與安全評估平台", 398, main_font, "white")
    center_text(
        draw,
        "軌跡 → 交通分析 → 安全指標 → 報告 → 改善",
        535,
        subtitle_font,
        "#D7E5F2",
    )
    TITLE.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(TITLE, format="PNG", optimize=True)


def source_duration() -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(SOURCE),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(json.loads(result.stdout)["format"]["duration"])


def main() -> None:
    if not SOURCE.is_file() or not FRAME.is_file():
        raise FileNotFoundError("Demo source video or title reference frame is missing")
    make_title()
    output_duration = FAST_TITLE_SECONDS + (source_duration() - SOURCE_TITLE_SECONDS) / 2.0
    filter_complex = (
        f"[0:v]trim=duration={FAST_TITLE_SECONDS},setpts=PTS-STARTPTS,"
        "fps=30,format=yuv420p[v0];"
        f"[1:v]trim=start={SOURCE_TITLE_SECONDS},setpts=0.5*(PTS-STARTPTS),"
        "fps=30,format=yuv420p[v1];"
        "[v0][v1]concat=n=2:v=1:a=0[v]"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-framerate",
            "30",
            "-i",
            str(TITLE),
            "-i",
            str(SOURCE),
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "2:a:0",
            "-t",
            f"{output_duration:.6f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(OUTPUT),
        ],
        check=True,
    )
    print(f"output={OUTPUT}")
    print(f"duration_seconds={output_duration:.3f}")


if __name__ == "__main__":
    main()
