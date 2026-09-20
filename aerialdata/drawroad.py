#!/usr/bin/env python3
"""Backward-compatible aerialmap-only wrapper around :mod:`geocord`."""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys
from typing import Sequence

from geocord import RoadTransformation, draw_aerialmap


DEFAULT_ROOT_PATH = Path("/home/eric/data/trans")
DEFAULT_CASE_NAME = "ShixianRoadSection"
DEFAULT_VIDEO = Path("/home/eric/data/videos/ShixianRoadSection.mp4")


def draw_road(
    database: Path,
    video: Path,
    output: Path,
    *,
    table: str = "aerialdata",
    jpeg_quality: int = 95,
    batch_size: int = 50_000,
) -> dict[str, int | float | str]:
    """Preserve the former drawroad.py programmatic API."""
    transformation = RoadTransformation.from_database(database)
    return draw_aerialmap(
        transformation,
        database,
        video,
        output,
        table=table,
        jpeg_quality=jpeg_quality,
        batch_size=batch_size,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="只使用既有 aerialdata 產生 aerialmap.jpg；完整流程請用 geocord.py"
    )
    parser.add_argument("-r", "--root-path", type=Path, default=DEFAULT_ROOT_PATH)
    parser.add_argument("-c", "--case-name", default=DEFAULT_CASE_NAME)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--video", type=Path, default=DEFAULT_VIDEO)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--table", default="aerialdata")
    parser.add_argument("--jpeg-quality", type=int, default=95, choices=range(1, 101))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    case_directory = arguments.root_path.expanduser() / arguments.case_name
    database = (
        arguments.database.expanduser()
        if arguments.database is not None
        else case_directory / f"{arguments.case_name}.db"
    )
    output = (
        arguments.output.expanduser()
        if arguments.output is not None
        else database.parent / "aerialmap.jpg"
    )
    try:
        result = draw_road(
            database,
            arguments.video.expanduser(),
            output,
            table=arguments.table,
            jpeg_quality=arguments.jpeg_quality,
        )
    except (FileNotFoundError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"aerialmap: {result['aerial_width']}x{result['aerial_height']}")
    print(f"aerialdata rows: {result['mapping_rows']}")
    print(f"輸出: {result['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
