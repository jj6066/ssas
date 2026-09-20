#!/usr/bin/env python3
"""Replace only the current vehicle-centre TTC and Conflict Point results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import UUID

from conflict_geometry import publish_geometry
from conflict_zones import publish_conflict_zones
from publish_safety_result import publish_result
from rebuild_physical_safety import connect, export_physical_csv, load_source, run_calculator


def compute(
    analysis_root: Path,
    source_csv: Path,
    output: Path,
    source: dict[str, Any],
    conflict_zone_directory: Path,
) -> None:
    run_calculator(
        analysis_root,
        "fhwa_ttc.py",
        "--normalized-csv",
        source_csv,
        "--fps",
        source["fps"],
        "--grid-meters",
        source["grid_meters"],
        "--conflict-zone-dir",
        conflict_zone_directory,
        "--output-dir",
        output / "ttc",
    )


def publish(connection: Any, run_id: UUID, output: Path) -> dict[str, Any]:
    original = connection.execute(
        "SELECT status,error_summary FROM core.processing_run WHERE id=%s FOR UPDATE",
        (run_id,),
    ).fetchone()
    if not original:
        raise ValueError("Run 不存在")
    connection.execute(
        "UPDATE core.processing_run SET status='processing' WHERE id=%s",
        (run_id,),
    )
    ttc = publish_result(connection, "ttc", run_id, output / "ttc")
    conflict = publish_geometry(connection, run_id, tolerance_m=1.0, window_seconds=3.0)
    final_status = "approved" if original["status"] == "approved" else "qa_required"
    connection.execute(
        """
        UPDATE core.processing_run
        SET status=%s,error_summary=NULL,finished_at=now()
        WHERE id=%s
        """,
        (final_status, run_id),
    )
    return {"ttc": ttc, "conflict_geometry": conflict}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--dry-run-publish", action="store_true")
    parser.add_argument("--reuse-output", action="store_true")
    args = parser.parse_args()
    if args.publish and args.dry_run_publish:
        parser.error("--publish and --dry-run-publish are mutually exclusive")

    analysis_root = Path(__file__).resolve().parent
    output = args.output_dir.resolve()
    if output.exists() and not args.reuse_output:
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)

    with connect() as connection:
        source = load_source(connection, args.run_id)
        source_csv = output / "physical-kinematics.csv"
        if args.reuse_output:
            if not source_csv.is_file() or not (output / "ttc" / "summary.json").is_file():
                raise FileNotFoundError("--reuse-output requires TTC output")
            if not (output / "conflict-zones" / "allowed-pairs.json").is_file():
                raise FileNotFoundError("--reuse-output requires Conflict Zone output")
            exported = sum(1 for _ in source_csv.open(encoding="utf-8")) - 1
        elif not (args.publish or args.dry_run_publish):
            exported = export_physical_csv(connection, args.run_id, source, source_csv)
            run_calculator(
                analysis_root,
                "conflict_zones.py",
                "--run-id", args.run_id,
                "--output-dir", output / "conflict-zones",
                "--spatial-tolerance", 1.0,
                "--dry-run",
            )
            compute(
                analysis_root,
                source_csv,
                output,
                source,
                output / "conflict-zones",
            )
        if args.publish or args.dry_run_publish:
            with connection.transaction(force_rollback=args.dry_run_publish):
                if not args.reuse_output:
                    exported = export_physical_csv(
                        connection, args.run_id, source, source_csv
                    )
                    publish_conflict_zones(
                        connection,
                        args.run_id,
                        output / "conflict-zones",
                        spatial_tolerance_m=1.0,
                    )
                    compute(
                        analysis_root,
                        source_csv,
                        output,
                        source,
                        output / "conflict-zones",
                    )
                result = {
                    "run_id": str(args.run_id),
                    "exported_samples": exported,
                    "ttc": json.loads(
                        (output / "ttc" / "summary.json").read_text()
                    ),
                }
                result["published"] = publish(connection, args.run_id, output)
        else:
            result = {
                "run_id": str(args.run_id),
                "exported_samples": exported,
                "ttc": json.loads((output / "ttc" / "summary.json").read_text()),
            }
        (output / "rebuild-summary.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    print(
        json.dumps(
            {
                "run_id": result["run_id"],
                "exported_samples": exported,
                "ttc_candidates": result["ttc"]["event_count"],
                "published": bool(args.publish),
                "publish_dry_run": bool(args.dry_run_publish),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
