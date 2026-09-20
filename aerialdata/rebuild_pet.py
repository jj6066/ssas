#!/usr/bin/env python3
"""Recalculate only current PET from physical kinematics and current TTC."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import UUID

from fhwa_pet import METHOD as PET_METHOD, ttc_artifact_signature
from fhwa_ttc import METHOD as TTC_METHOD
from publish_safety_result import publish_result
from rebuild_physical_safety import connect, export_physical_csv, load_source, run_calculator
from safety_lineage import require_matching_physical_lineage


def _event_key(row: dict[str, Any]) -> str:
    participants = sorted(int(value) for value in row["participant_ids"])
    metadata = row.get("metadata") or {}
    return ":".join(
        str(value)
        for value in (
            participants[0],
            participants[1],
            metadata["begin_frame"],
            metadata["critical_frame"],
            metadata["end_frame"],
        )
    )


def compute(
    analysis_root: Path,
    source_csv: Path,
    ttc_result_dir: Path,
    qa_status_path: Path,
    output: Path,
    source: dict[str, Any],
    *,
    source_conflict_version: int,
) -> None:
    run_calculator(
        analysis_root,
        "fhwa_pet.py",
        "--normalized-csv",
        source_csv,
        "--ttc-result-dir",
        ttc_result_dir,
        "--fps",
        source["fps"],
        "--grid-meters",
        source["grid_meters"],
        "--source-conflict-version",
        source_conflict_version,
        "--qa-status-by-event",
        qa_status_path,
        "--output-dir",
        output / "pet",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--dry-run-publish", action="store_true")
    parser.add_argument("--reuse-output", action="store_true")
    arguments = parser.parse_args()
    if arguments.publish and arguments.dry_run_publish:
        parser.error("--publish and --dry-run-publish are mutually exclusive")

    analysis_root = Path(__file__).resolve().parent
    ttc_result_dir = arguments.ttc_result_dir.resolve()
    output = arguments.output_dir.resolve()
    if output.exists() and not arguments.reuse_output:
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)

    ttc_summary = json.loads(
        (ttc_result_dir / "summary.json").read_text(encoding="utf-8")
    )
    if ttc_summary.get("method") != TTC_METHOD:
        raise ValueError("PET rebuild requires current stable vehicle-pose TTC")

    with connect() as connection:
        source = load_source(connection, arguments.run_id)
        current = connection.execute(
            """
            SELECT conflict.id AS conflict_id,conflict.version AS conflict_version,
                   conflict.parameters AS conflict_parameters,
                   ttc.id AS ttc_id,ttc.method AS ttc_method,
                   ttc.source_signature AS ttc_source_signature,
                   ttc.parameters AS ttc_parameters
            FROM analysis.conflict_analysis_run AS conflict
            JOIN analysis.ttc_analysis_run AS ttc
              ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
             AND ttc.run_id=conflict.run_id AND ttc.status='succeeded'
            WHERE conflict.run_id=%s AND conflict.status='succeeded'
            ORDER BY conflict.version DESC LIMIT 1
            """,
            (arguments.run_id,),
        ).fetchone()
        if not current:
            raise ValueError("Run has no current succeeded TTC/Conflict result")
        if (
            current["ttc_method"] != ttc_summary["method"]
        ):
            raise ValueError("TTC calculation artifact does not use the current database method")
        require_matching_physical_lineage(
            ttc_summary,
            {"parameters": current["conflict_parameters"]},
            {"parameters": current["ttc_parameters"]},
        )

        event_rows = connection.execute(
            """
            SELECT event.metadata,event.qa_status,
                   array_agg(participant.vehicle_id ORDER BY participant.vehicle_id)
                       AS participant_ids
            FROM analysis.conflict_event AS event
            JOIN analysis.conflict_participant AS participant
              ON participant.event_id=event.id
            WHERE event.conflict_analysis_run_id=%s
            GROUP BY event.id,event.metadata,event.qa_status
            """,
            (current["conflict_id"],),
        ).fetchall()
        qa_status_by_event = {
            _event_key(row): row["qa_status"]
            for row in event_rows
        }
        qa_status_path = output / "qa-status-by-event.json"
        source_csv = output / "physical-kinematics.csv"
        required = (
            source_csv,
            qa_status_path,
            output / "pet" / "summary.json",
            output / "pet" / "results.json",
        )
        if arguments.reuse_output:
            missing = [str(path) for path in required if not path.is_file()]
            if missing:
                raise FileNotFoundError(
                    "--reuse-output requires complete prior output: " + ", ".join(missing)
                )
            exported = sum(1 for _ in source_csv.open(encoding="utf-8")) - 1
        else:
            qa_status_path.write_text(
                json.dumps(qa_status_by_event, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            exported = export_physical_csv(
                connection,
                arguments.run_id,
                source,
                source_csv,
            )
            compute(
                analysis_root,
                source_csv,
                ttc_result_dir,
                qa_status_path,
                output,
                source,
                source_conflict_version=int(current["conflict_version"]),
            )

        pet_summary = json.loads(
            (output / "pet" / "summary.json").read_text(encoding="utf-8")
        )
        result: dict[str, Any] = {
            "run_id": str(arguments.run_id),
            "source_conflict_analysis_run_id": str(current["conflict_id"]),
            "source_ttc_analysis_run_id": str(current["ttc_id"]),
            "source_ttc_database_signature": current["ttc_source_signature"],
            "source_ttc_artifact_signature": ttc_artifact_signature(ttc_result_dir),
            "physical_track_run_id": str(source["physical_track_run_id"]),
            "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
            "time_basis_id": str(source["time_basis_id"]),
            "exported_samples": exported,
            "pet_method": PET_METHOD,
            "pet": pet_summary,
        }
        if arguments.publish or arguments.dry_run_publish:
            with connection.transaction(force_rollback=arguments.dry_run_publish):
                publication = publish_result(
                    connection,
                    "pet",
                    arguments.run_id,
                    output / "pet",
                )
                result[
                    "publish_dry_run" if arguments.dry_run_publish else "published"
                ] = publication
        current_pet = connection.execute(
            """
            SELECT id,version,status,method,source_signature
            FROM analysis.pet_analysis_run
            WHERE run_id=%s
            """,
            (arguments.run_id,),
        ).fetchone()
        result["current_database_result"] = (
            dict(current_pet) if current_pet is not None else None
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
                "event_count": pet_summary["event_count"],
                "calculated_pet_total": pet_summary["calculated_pet_total"],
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
