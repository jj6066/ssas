#!/usr/bin/env python3
"""Recalculate only current SGAP from physical vehicle-pose and current TTC events."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import UUID

from publish_safety_result import publish_result
from rebuild_physical_safety import (
    connect,
    export_physical_csv,
    load_source,
    run_calculator,
)


def compute(
    analysis_root: Path,
    source_csv: Path,
    output: Path,
    source: dict[str, Any],
    *,
    source_conflict_version: int,
) -> None:
    common = (
        "--normalized-csv",
        source_csv,
        "--fps",
        source["fps"],
        "--grid-meters",
        source["grid_meters"],
    )
    ttc_source = output / "ttc-source"
    run_calculator(
        analysis_root,
        "fhwa_ttc.py",
        *common,
        "--output-dir",
        ttc_source,
    )
    run_calculator(
        analysis_root,
        "video_sgap.py",
        *common,
        "--ttc-result-dir",
        ttc_source,
        "--source-conflict-version",
        source_conflict_version,
        "--output-dir",
        output / "sgap",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--dry-run-publish", action="store_true")
    parser.add_argument("--reuse-output", action="store_true")
    arguments = parser.parse_args()
    if arguments.publish and arguments.dry_run_publish:
        parser.error("--publish and --dry-run-publish are mutually exclusive")

    analysis_root = Path(__file__).resolve().parent
    output = arguments.output_dir.resolve()
    if output.exists() and not arguments.reuse_output:
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)

    with connect() as connection:
        source = load_source(connection, arguments.run_id)
        conflict = connection.execute(
            """
            SELECT id,version
            FROM analysis.conflict_analysis_run
            WHERE run_id=%s AND status='succeeded'
            ORDER BY version DESC LIMIT 1
            """,
            (arguments.run_id,),
        ).fetchone()
        if not conflict:
            raise ValueError("Run has no current succeeded TTC/Conflict candidate result")

        source_csv = output / "physical-kinematics.csv"
        required = (
            source_csv,
            output / "ttc-source" / "summary.json",
            output / "ttc-source" / "events.json",
            output / "ttc-source" / "samples.json",
            output / "sgap" / "summary.json",
            output / "sgap" / "results.json",
            output / "sgap" / "samples.json",
        )
        if arguments.reuse_output:
            missing = [str(path) for path in required if not path.is_file()]
            if missing:
                raise FileNotFoundError(
                    "--reuse-output requires complete prior output: " + ", ".join(missing)
                )
            exported = sum(1 for _ in source_csv.open(encoding="utf-8")) - 1
        else:
            exported = export_physical_csv(
                connection,
                arguments.run_id,
                source,
                source_csv,
            )
            compute(
                analysis_root,
                source_csv,
                output,
                source,
                source_conflict_version=int(conflict["version"]),
            )

        result: dict[str, Any] = {
            "run_id": str(arguments.run_id),
            "source_conflict_analysis_run_id": str(conflict["id"]),
            "physical_track_run_id": str(source["physical_track_run_id"]),
            "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
            "time_basis_id": str(source["time_basis_id"]),
            "exported_samples": exported,
            "sgap": json.loads(
                (output / "sgap" / "summary.json").read_text(encoding="utf-8")
            ),
        }
        if arguments.publish or arguments.dry_run_publish:
            with connection.transaction(force_rollback=arguments.dry_run_publish):
                result["published"] = publish_result(
                    connection,
                    "sgap",
                    arguments.run_id,
                    output / "sgap",
                )
        (output / "rebuild-summary.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    print(
        json.dumps(
            {
                "run_id": result["run_id"],
                "exported_samples": result["exported_samples"],
                "event_count": result["sgap"]["event_count"],
                "computed_event_total": result["sgap"]["computed_event_total"],
                "published": bool(arguments.publish),
                "publish_dry_run": bool(arguments.dry_run_publish),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
