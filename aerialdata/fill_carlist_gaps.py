#!/usr/bin/env python3
"""Fill short internal gaps in finalized carlist tracks."""

from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

from track_oc import interpolate_carlist_gaps


def replace_legacy_carlist(
    database: Path, rows: list[tuple[object, ...]]
) -> None:
    """Replace the legacy SQLite table used only by this maintenance tool."""
    with sqlite3.connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM carlist")
        connection.executemany(
            "INSERT INTO carlist VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--max-gap", type=int, default=11)
    parser.add_argument("--backup", type=Path)
    arguments = parser.parse_args()

    if arguments.max_gap < 1:
        raise ValueError("--max-gap must be at least 1")
    if arguments.backup:
        arguments.backup.parent.mkdir(parents=True, exist_ok=True)
        if arguments.backup.exists():
            raise FileExistsError(f"backup already exists: {arguments.backup}")
        shutil.copy2(arguments.database, arguments.backup)

    with sqlite3.connect(arguments.database) as connection:
        rows = connection.execute(
            "SELECT * FROM carlist ORDER BY id, flag"
        ).fetchall()
    filled, inserted = interpolate_carlist_gaps(rows, max_gap=arguments.max_gap)
    replace_legacy_carlist(arguments.database, filled)
    print(f"original={len(rows)} interpolated={inserted} final={len(filled)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
