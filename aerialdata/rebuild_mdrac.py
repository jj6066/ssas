#!/usr/bin/env python3
"""Recalculate only current MDRAC from current physical TTC/SGAP/DRAC lineage."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import UUID

from fhwa_drac import METHOD as DRAC_METHOD, SGAP_METHOD
from fhwa_mdrac import METHOD as MDRAC_METHOD
from fhwa_ttc import METHOD as TTC_METHOD
from publish_safety_result import publish_result
from rebuild_physical_safety import connect, export_physical_csv, load_source, run_calculator


def compute(
    analysis_root: Path,
    source_csv: Path,
    ttc_result_dir: Path,
    sgap_result_dir: Path,
    drac_result_dir: Path,
    output: Path,
    source: dict[str, Any],
    *,
    source_conflict_version: int,
) -> None:
    run_calculator(
        analysis_root,
        "fhwa_mdrac.py",
        "--normalized-csv",
        source_csv,
        "--ttc-result-dir",
        ttc_result_dir,
        "--sgap-result-dir",
        sgap_result_dir,
        "--drac-result-dir",
        drac_result_dir,
        "--fps",
        source["fps"],
        "--grid-meters",
        source["grid_meters"],
        "--source-conflict-version",
        source_conflict_version,
        "--output-dir",
        output / "mdrac",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--sgap-result-dir", type=Path, required=True)
    parser.add_argument("--drac-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--dry-run-publish", action="store_true")
    parser.add_argument("--reuse-output", action="store_true")
    arguments = parser.parse_args()
    if arguments.publish and arguments.dry_run_publish:
        parser.error("--publish and --dry-run-publish are mutually exclusive")

    analysis_root = Path(__file__).resolve().parent
    ttc_result_dir = arguments.ttc_result_dir.resolve()
    sgap_result_dir = arguments.sgap_result_dir.resolve()
    drac_result_dir = arguments.drac_result_dir.resolve()
    output = arguments.output_dir.resolve()
    if output.exists() and not arguments.reuse_output:
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)

    ttc_summary = json.loads((ttc_result_dir / "summary.json").read_text(encoding="utf-8"))
    sgap_summary = json.loads((sgap_result_dir / "summary.json").read_text(encoding="utf-8"))
    drac_summary = json.loads((drac_result_dir / "summary.json").read_text(encoding="utf-8"))
    if ttc_summary.get("method") != TTC_METHOD:
        raise ValueError("MDRAC rebuild requires current stable vehicle-pose TTC")
    if sgap_summary.get("method") != SGAP_METHOD:
        raise ValueError("MDRAC rebuild requires current physical vehicle-center SGAP")
    if drac_summary.get("method") != DRAC_METHOD:
        raise ValueError("MDRAC rebuild requires current physical stable-pose DRAC")

    with connect() as connection:
        source = load_source(connection, arguments.run_id)
        current = connection.execute(
            """
            SELECT conflict.id AS conflict_id,conflict.version AS conflict_version,
                   ttc.id AS ttc_id,ttc.method AS ttc_method,
                   sgap.id AS sgap_id,sgap.method AS sgap_method,
                   sgap.source_signature AS sgap_source_signature,
                   drac.id AS drac_id,drac.method AS drac_method,
                   drac.source_signature AS drac_source_signature,
                   drac.source_ttc_analysis_run_id AS drac_ttc_id,
                   drac.source_sgap_analysis_run_id AS drac_sgap_id
            FROM analysis.conflict_analysis_run AS conflict
            JOIN analysis.ttc_analysis_run AS ttc
              ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
             AND ttc.run_id=conflict.run_id AND ttc.status='succeeded'
            JOIN analysis.sgap_analysis_run AS sgap
              ON sgap.source_conflict_analysis_run_id=conflict.id
             AND sgap.run_id=conflict.run_id AND sgap.status='succeeded'
            JOIN analysis.drac_analysis_run AS drac
              ON drac.source_conflict_analysis_run_id=conflict.id
             AND drac.run_id=conflict.run_id AND drac.status='succeeded'
            WHERE conflict.run_id=%s AND conflict.status='succeeded'
            ORDER BY conflict.version DESC LIMIT 1
            """,
            (arguments.run_id,),
        ).fetchone()
        if not current:
            raise ValueError("Run has no current succeeded TTC/Conflict/SGAP/DRAC result")
        if current["ttc_method"] != ttc_summary["method"]:
            raise ValueError("TTC calculation artifact is not the current database method")
        if (
            current["sgap_method"] != sgap_summary["method"]
            or current["sgap_source_signature"] != sgap_summary["source_signature"]
            or int(current["conflict_version"]) != int(sgap_summary["source_conflict_version"])
        ):
            raise ValueError("SGAP calculation artifact is not the current database result")
        if (
            current["drac_method"] != drac_summary["method"]
            or current["drac_source_signature"] != drac_summary["source_signature"]
            or str(current["drac_ttc_id"]) != str(current["ttc_id"])
            or str(current["drac_sgap_id"]) != str(current["sgap_id"])
        ):
            raise ValueError("DRAC calculation artifact is not the current database result")

        source_csv = output / "physical-kinematics.csv"
        required = (
            source_csv,
            output / "mdrac" / "summary.json",
            output / "mdrac" / "results.json",
            output / "mdrac" / "samples.json",
        )
        if arguments.reuse_output:
            missing = [str(path) for path in required if not path.is_file()]
            if missing:
                raise FileNotFoundError(
                    "--reuse-output requires complete prior output: " + ", ".join(missing)
                )
            exported = sum(1 for _ in source_csv.open(encoding="utf-8")) - 1
        else:
            exported = export_physical_csv(connection, arguments.run_id, source, source_csv)
            compute(
                analysis_root,
                source_csv,
                ttc_result_dir,
                sgap_result_dir,
                drac_result_dir,
                output,
                source,
                source_conflict_version=int(current["conflict_version"]),
            )

        result: dict[str, Any] = {
            "run_id": str(arguments.run_id),
            "source_conflict_analysis_run_id": str(current["conflict_id"]),
            "source_ttc_analysis_run_id": str(current["ttc_id"]),
            "source_sgap_analysis_run_id": str(current["sgap_id"]),
            "source_drac_analysis_run_id": str(current["drac_id"]),
            "physical_track_run_id": str(source["physical_track_run_id"]),
            "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
            "time_basis_id": str(source["time_basis_id"]),
            "exported_samples": exported,
            "mdrac_method": MDRAC_METHOD,
            "mdrac": json.loads((output / "mdrac" / "summary.json").read_text(encoding="utf-8")),
        }
        if arguments.publish or arguments.dry_run_publish:
            with connection.transaction(force_rollback=arguments.dry_run_publish):
                result["published"] = publish_result(
                    connection,
                    "mdrac",
                    arguments.run_id,
                    output / "mdrac",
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
                "event_count": result["mdrac"]["event_count"],
                "finite_event_total": result["mdrac"]["finite_event_total"],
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
