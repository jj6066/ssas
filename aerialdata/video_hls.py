#!/usr/bin/env python3
"""Atomically publish a local MP4 as an nginx-served HLS VOD stream."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import uuid
from typing import Sequence


DEFAULT_HLS_ROOT = Path("/var/lib/nginx/hls")


def default_hls_playlist(
    casename: str,
    video: Path,
    *,
    hls_root: Path = DEFAULT_HLS_ROOT,
) -> Path:
    """Keep every case/video stream separate to prevent segment collisions."""
    if not casename or casename in (".", "..") or "/" in casename:
        raise ValueError(f"無效案例名稱: {casename!r}")
    return hls_root / casename / video.stem / "index.m3u8"


def _validate_published_playlist(playlist: Path) -> list[str]:
    if not playlist.is_file():
        raise RuntimeError(f"FFmpeg 沒有產生 HLS playlist: {playlist}")
    lines = playlist.read_text(encoding="utf-8").splitlines()
    segments = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    if not segments:
        raise RuntimeError(f"HLS playlist 沒有任何 segment: {playlist}")
    missing = [name for name in segments if not (playlist.parent / name).is_file()]
    if missing:
        raise RuntimeError(f"HLS playlist 缺少 segment: {', '.join(missing[:3])}")
    if "#EXT-X-ENDLIST" not in lines:
        raise RuntimeError(f"HLS VOD playlist 缺少 EXT-X-ENDLIST: {playlist}")
    return segments


def publish_hls_video(
    input_video: Path,
    playlist: Path,
    *,
    segment_seconds: float = 10.0,
    force: bool = False,
) -> dict[str, object]:
    """Transcode one video and atomically replace its complete HLS directory."""
    input_video = input_video.expanduser().resolve()
    playlist = playlist.expanduser().resolve()
    if not input_video.is_file():
        raise FileNotFoundError(f"找不到 MP4: {input_video}")
    if playlist.name != "index.m3u8":
        raise ValueError("HLS 輸出檔名必須是 index.m3u8")
    if segment_seconds <= 0:
        raise ValueError("HLS segment 秒數必須大於 0")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("找不到 ffmpeg")

    target_directory = playlist.parent
    if target_directory.exists() and not force:
        raise FileExistsError(f"HLS 已存在；如要覆蓋請加 --force: {playlist}")
    target_directory.parent.mkdir(parents=True, exist_ok=True)

    token = uuid.uuid4().hex
    staging = target_directory.parent / f".{target_directory.name}.partial-{token}"
    backup = target_directory.parent / f".{target_directory.name}.backup-{token}"
    staging.mkdir()
    staging_playlist = staging / "index.m3u8"
    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_video),
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-sc_threshold",
        "0",
        "-force_key_frames",
        f"expr:gte(t,n_forced*{segment_seconds:g})",
        "-f",
        "hls",
        "-hls_time",
        f"{segment_seconds:g}",
        "-hls_list_size",
        "0",
        "-hls_playlist_type",
        "vod",
        "-hls_flags",
        "independent_segments+temp_file",
        "-hls_segment_filename",
        str(staging / "segment_%05d.ts"),
        str(staging_playlist),
    ]

    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            detail = completed.stderr.strip() or "未知 FFmpeg 錯誤"
            raise RuntimeError(f"FFmpeg HLS 轉檔失敗 ({completed.returncode}): {detail}")
        segments = _validate_published_playlist(staging_playlist)

        if target_directory.exists():
            target_directory.rename(backup)
        try:
            staging.rename(target_directory)
        except Exception:
            if backup.exists() and not target_directory.exists():
                backup.rename(target_directory)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise

    relative_parts = target_directory.parts
    try:
        root_index = relative_parts.index("hls")
        url = "/" + "/".join(relative_parts[root_index:]) + "/index.m3u8"
    except ValueError:
        url = str(playlist)
    return {
        "input": str(input_video),
        "playlist": str(playlist),
        "segments": len(segments),
        "segment_seconds": segment_seconds,
        "url": url,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="來源 MP4")
    parser.add_argument("--output", type=Path, required=True, help="HLS index.m3u8")
    parser.add_argument("--segment-seconds", type=float, default=10.0)
    parser.add_argument("--force", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        result = publish_hls_video(
            arguments.input,
            arguments.output,
            segment_seconds=arguments.segment_seconds,
            force=arguments.force,
        )
    except (FileExistsError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
        print(f"錯誤: {exc}")
        return 2
    print(
        f"HLS: {result['playlist']}，segments={result['segments']}，"
        f"URL={result['url']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
