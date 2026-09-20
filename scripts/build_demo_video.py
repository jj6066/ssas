#!/usr/bin/env python3
"""Assemble the recorded AI-SSAS browser frames into a captioned demo draft."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import glob
import subprocess

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont


ROOT = Path("/home/eric/Projects/aerialdata8/artifacts/demo-video")
FRAMES = ROOT / "frames"
WORK = ROOT / "build"
OUTPUT = ROOT / "ai-ssas-demo-draft.mp4"
FONT_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


@dataclass(frozen=True)
class Shot:
    path: Path
    duration: float
    caption: str


def frame(name: str) -> Path:
    matches = sorted(FRAMES.glob(f"*-{name}.png"))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one frame for {name!r}, found {len(matches)}")
    return matches[0]


def series(pattern: str, duration: float, caption: str) -> list[Shot]:
    paths = [Path(item) for item in sorted(glob.glob(str(FRAMES / pattern)))]
    if not paths:
        raise RuntimeError(f"No frames match {pattern!r}")
    return [Shot(path, duration, caption) for path in paths]


def fit_screen(image: Image.Image) -> Image.Image:
    canvas = Image.new("RGB", (1920, 1080), "#142238")
    copy = image.convert("RGB")
    copy.thumbnail((1920, 1080), Image.Resampling.LANCZOS)
    left = (1920 - copy.width) // 2
    top = (1080 - copy.height) // 2
    canvas.paste(copy, (left, top))
    return canvas


def centered_text(draw: ImageDraw.ImageDraw, text: str, y: int, font: ImageFont.FreeTypeFont, fill: str) -> None:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((1920 - (box[2] - box[0])) / 2, y), text, font=font, fill=fill)


def make_card(source: Path, destination: Path, *, title: str, subtitle: str, outro: bool = False) -> None:
    background = fit_screen(Image.open(source)).filter(ImageFilter.GaussianBlur(13))
    background = ImageEnhance.Brightness(background).enhance(0.3)
    overlay = Image.new("RGBA", background.size, (10, 27, 48, 175))
    background = Image.alpha_composite(background.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(background)
    bold = ImageFont.truetype(FONT_BOLD, 82 if not outro else 66)
    regular = ImageFont.truetype(FONT_REGULAR, 34)
    accent = "#72D5E8"
    draw.rounded_rectangle((820, 305, 1100, 313), radius=4, fill=accent)
    centered_text(draw, title, 380, bold, "white")
    centered_text(draw, subtitle, 510, regular, "#D7E5F2")
    if not outro:
        small = ImageFont.truetype(FONT_REGULAR, 24)
        centered_text(draw, "交通影像・車輛軌跡・道路安全分析", 620, small, "#A9C1D3")
    destination.parent.mkdir(parents=True, exist_ok=True)
    background.convert("RGB").save(destination, quality=96)


def srt_timestamp(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    title = WORK / "title.png"
    outro = WORK / "outro.png"
    make_card(frame("dashboard"), title, title="AI-SSAS", subtitle="AI 交通替代安全評估系統")
    make_card(
        frame("analysis-report-section-5"),
        outro,
        title="從影像到可查核的安全成果",
        subtitle="影像 → 軌跡 → 交通分析 → 安全指標 → 報告",
        outro=True,
    )

    shots: list[Shot] = [
        Shot(title, 5.0, "AI-SSAS｜AI 交通替代安全評估系統"),
        Shot(frame("dashboard"), 4.0, "從儀表板進入調查地點"),
        Shot(frame("sites-list"), 4.0, "選擇臺北市松山路"),
        Shot(frame("site-detail"), 4.0, "每個地點集中管理校正、影片與分析成果"),
        Shot(frame("calibration-top"), 6.0, "查閱影片控制點與衛星地圖對照"),
        Shot(frame("calibration-table-birdseye"), 5.0, "像素座標 → 地面座標 → 鳥瞰結果"),
        Shot(frame("projects-ready-for-upload"), 3.0, "進入專案分析，新增一支交通影片"),
        Shot(frame("upload-dialog"), 3.0, "選擇 MinshengSouthRoad.mp4"),
    ]
    shots += [
        Shot(frame("upload-started"), 0.8, "建立縮圖並在背景上傳，頁面仍可繼續操作"),
        *series("0140-upload-progress-*.png", 0.7, "背景上傳進度即時顯示"),
        *series("0141-upload-progress-*.png", 0.7, "背景上傳進度即時顯示"),
        *series("0142-upload-progress-*.png", 0.7, "背景上傳進度即時顯示"),
        Shot(frame("analysis-overview-loaded"), 3.0, "後續展示使用已完成分析的 songshan13.mp4"),
        *series("*-overview-playing-*.png", 0.18, "原始辨識影片與道路網路重播同步播放"),
        Shot(frame("overview-timeline-advanced"), 2.0, "共用時間軸可同步定位兩個畫面"),
        *series("*-overview-after-timeline-*.png", 0.18, "拖曳後仍保持影像與路網時間一致"),
        Shot(frame("vehicle-trajectory-top"), 3.0, "進入車輛軌跡並選擇單一車輛"),
        Shot(frame("vehicle-trajectory-v0004"), 3.0, "查閱車輛 V0004 的影片位置與完整軌跡"),
        *series("*-vehicle-v0004-playing-*.png", 0.18, "影片、車輛 ID 與鳥瞰軌跡同步"),
        Shot(frame("vehicle-birdseye-zoom"), 3.0, "鳥瞰圖可縮放查閱軌跡細節"),
        Shot(frame("traffic-analysis-top"), 3.0, "交通總覽：交通量、平均速度與候選事件"),
        Shot(FRAMES / "0086-traffic--.png", 3.0, "流量與車種分析"),
        Shot(FRAMES / "0087-traffic--.png", 3.0, "速度與加速度分析"),
        Shot(FRAMES / "0088-traffic--.png", 3.0, "旅行時間與延誤分析"),
        Shot(FRAMES / "0089-traffic--.png", 3.0, "車道、跟車與排隊分析"),
        Shot(frame("safety-conflicts-top"), 4.0, "安全衝突：候選、幾何驗證、人工 QA 與最終有效事件"),
        Shot(frame("conflict-cf-be20423f"), 3.0, "選擇事件並定位對應影片與兩車軌跡"),
        *series("*-conflict-event-playing-*.png", 0.18, "播放事件片段，核對兩車是否到達同一衝突位置"),
        Shot(FRAMES / "0118-conflict--.png", 2.0, "切換制動需求指標"),
        Shot(FRAMES / "0119-conflict--.png", 2.0, "切換空間間距指標"),
        Shot(FRAMES / "0120-conflict--.png", 2.0, "切換時間裕度指標"),
        Shot(FRAMES / "0121-surrogate-ttc.png", 3.5, "替代安全指標：選擇指標並查閱事件計算說明"),
        Shot(frame("surrogate-pet"), 2.0, "PET｜後侵入時間"),
        Shot(frame("surrogate-ppet"), 2.0, "PPET｜預測後侵入時間"),
        Shot(frame("surrogate-tgap"), 2.0, "TGAP｜時間車頭距"),
        Shot(frame("surrogate-sgap"), 2.0, "SGAP｜空間間距"),
        Shot(frame("surrogate-drac"), 2.0, "DRAC｜避免碰撞所需減速度"),
        Shot(frame("surrogate-mdrac"), 2.0, "MDRAC｜修正避撞所需減速度"),
        Shot(frame("surrogate-br"), 2.0, "BR｜煞車率"),
        Shot(FRAMES / "0129-surrogate-ttc.png", 2.0, "TTC｜碰撞時間"),
        Shot(frame("surrogate-event-selected"), 4.0, "選取事件後，只顯示目前指標的計算與判讀說明"),
        Shot(frame("analysis-report-top"), 4.0, "線上分析報告整合場域、影片、交通與安全資料"),
        Shot(frame("analysis-report-section-1"), 3.0, "交通量、車種與運行圖表"),
        Shot(frame("analysis-report-section-2"), 3.0, "車輛軌跡與空間分析"),
        Shot(frame("analysis-report-section-3"), 3.0, "安全衝突與替代安全指標"),
        Shot(frame("analysis-report-section-4"), 3.0, "主要衝突事件"),
        Shot(frame("analysis-report-section-5"), 3.0, "限制、結論與人工審查依據"),
        Shot(outro, 5.0, "影像 → 軌跡 → 交通分析 → 安全指標 → 人工審查 → 報告"),
    ]

    missing = [str(shot.path) for shot in shots if not shot.path.is_file()]
    if missing:
        raise FileNotFoundError("Missing recorded frames:\n" + "\n".join(missing))

    input_fps = 15
    caption_font = ImageFont.truetype(FONT_REGULAR, 31)
    encoded_frames: dict[tuple[Path, str], bytes] = {}

    def encode_frame(shot: Shot) -> bytes:
        key = (shot.path, shot.caption)
        if key in encoded_frames:
            return encoded_frames[key]
        image = fit_screen(Image.open(shot.path)).convert("RGBA")
        if shot.caption:
            overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            text_box = draw.textbbox((0, 0), shot.caption, font=caption_font)
            text_width = text_box[2] - text_box[0]
            left = max(170, (1920 - text_width) // 2 - 32)
            right = min(1750, (1920 + text_width) // 2 + 32)
            draw.rounded_rectangle((left, 970, right, 1040), radius=16, fill=(13, 31, 50, 220))
            draw.text(((1920 - text_width) / 2, 986), shot.caption, font=caption_font, fill="white")
            image = Image.alpha_composite(image, overlay)
        encoded = image.convert("RGB").tobytes()
        encoded_frames[key] = encoded
        return encoded

    total_frames = sum(max(1, round(shot.duration * input_fps)) for shot in shots)
    duration_seconds = total_frames / input_fps
    command = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s:v",
        "1920x1080",
        "-r",
        str(input_fps),
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo",
        "-vf",
        "fps=30",
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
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
        "-t",
        f"{duration_seconds:.6f}",
        "-movflags",
        "+faststart",
        str(OUTPUT),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    assert process.stdin is not None
    for shot in shots:
        encoded = encode_frame(shot)
        for _ in range(max(1, round(shot.duration * input_fps))):
            process.stdin.write(encoded)
    process.stdin.close()
    return_code = process.wait()
    if return_code:
        raise subprocess.CalledProcessError(return_code, command)
    print(f"output={OUTPUT}")
    print(f"duration_seconds={duration_seconds:.3f}")
    print(f"shots={len(shots)}")


if __name__ == "__main__":
    main()
