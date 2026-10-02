#!/usr/bin/env python3
"""Rebuild conflict geometry and all eight SSMs from physical-time kinematics."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from conflict_geometry import publish_geometry
from conflict_zones import publish_conflict_zones
from publish_safety_result import publish_result


RUN_STATUSES = {"processing", "qa_required", "approved", "failed"}


def connect():
    dsn = os.environ.get("SSAS_DATABASE_DSN", "").strip()
    if not dsn:
        user = os.environ.get("SSAS_LOCAL_POSTGRES_USER", "postgres").strip()
        dsn = f"dbname=ssas host=127.0.0.1 user={user}"
    password = os.environ.get("SSAS_LOCAL_POSTGRES_PASSWORD") or os.environ.get("PGPASSWORD")
    kwargs: dict[str, Any] = {"row_factory": dict_row}
    if password:
        kwargs["password"] = password
    return psycopg.connect(dsn, **kwargs)


def load_source(connection: Any, run_id: UUID) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT run.status,video.fps,calibration.grid_meters,
               ptr.id AS physical_track_run_id,ptr.time_basis_id,
               pkr.id AS physical_kinematics_run_id,
               tb.source_kind AS time_source_kind,tb.actual_start_at,tb.actual_end_at,
               tb.seconds_per_frame,tb.uncertainty_seconds,
               tb.video_declared_fps AS media_fps,
               tb.container_duration_seconds AS media_duration_seconds,
               (
                   SELECT count(*) FROM tracking.safety_track_qualification q
                   WHERE q.physical_kinematics_run_id=pkr.id
               ) AS safety_qualified_tracks,
               (
                   SELECT count(*) FROM tracking.safety_track_qualification q
                   WHERE q.physical_kinematics_run_id=pkr.id
                     AND q.safety_eligible
               ) AS safety_eligible_tracks
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.video_asset AS video ON video.project_id=project.id
        JOIN core.calibration_version AS calibration ON calibration.id=run.calibration_id
        JOIN LATERAL (
            SELECT * FROM tracking.physical_track_run
            WHERE run_id=run.id AND status='succeeded'
            ORDER BY version DESC LIMIT 1
        ) AS ptr ON true
        JOIN LATERAL (
            SELECT * FROM tracking.physical_kinematics_run
            WHERE physical_track_run_id=ptr.id AND status='succeeded'
            ORDER BY version DESC LIMIT 1
        ) AS pkr ON true
        JOIN core.video_time_basis AS tb ON tb.id=ptr.time_basis_id
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if not row:
        raise ValueError("Run 缺少成功的 physical-track / physical-kinematics lineage")
    if row["status"] not in RUN_STATUSES:
        raise ValueError(f"Run status 不允許重算安全指標: {row['status']}")
    if int(row["safety_qualified_tracks"] or 0) == 0:
        raise ValueError("physical kinematics 缺少自動 safety-track qualification")
    if int(row["safety_eligible_tracks"] or 0) == 0:
        raise ValueError("沒有通過自動資格檢查的安全分析有效軌跡")
    return dict(row)


def export_physical_csv(connection: Any, run_id: UUID, source: dict[str, Any], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    query = """
        SELECT sample.flag AS vehicle_id,sample.frameid AS frame_number,sample.physical_time_seconds,
               sample.physical_time_seconds AS time_seconds,
               qualification.nominal_class_id AS class_id,
               sample.bottom_center_x_m,sample.bottom_center_y_m,
               sample.center_x_m,sample.center_y_m,
               sample.speed_mps,sample.safety_heading_rad AS heading_rad,sample.safety_heading_rad,
               '[]'::jsonb AS pose_quality_flags,sample.source_kind,
               sample.source_kind='interpolated' AS synthetic,
               basis.actual_start_at + sample.physical_time_seconds * interval '1 second' AS physical_timestamp,
               qualification.model_version AS safety_track_model_version,
               qualification.quality_flags AS safety_track_quality_flags,
               qualification.evidence AS safety_track_evidence
        FROM tracking.carlist AS sample
        JOIN tracking.physical_kinematics_run AS kinematics ON kinematics.id=%s
        JOIN tracking.physical_track_run AS ptr ON ptr.id=kinematics.physical_track_run_id
          AND ptr.run_id=sample.run_id
        JOIN core.video_time_basis AS basis ON basis.id=ptr.time_basis_id
        JOIN tracking.safety_track_qualification AS qualification
          ON qualification.physical_kinematics_run_id=kinematics.id
         AND qualification.vehicle_id=sample.flag
        WHERE sample.run_id=%s
          AND sample.flag>=0
          AND sample.physical_time_seconds IS NOT NULL
          AND sample.derivative_valid
          AND sample.center_x_m IS NOT NULL
          AND sample.center_y_m IS NOT NULL
          AND sample.safety_heading_rad IS NOT NULL
          AND qualification.safety_eligible
        ORDER BY sample.flag,sample.frameid
    """
    rows = connection.execute(
        query,
        (source["physical_kinematics_run_id"], run_id),
    )
    fields = (
        "vehicle_id", "frame_number", "physical_time_seconds", "time_seconds",
        "class_id", "bottom_center_x_m", "bottom_center_y_m", "center_x_m", "center_y_m",
        "speed_mps", "heading_rad", "safety_heading_rad", "pose_quality_flags",
        "source_kind", "synthetic", "safety_track_model_version",
        "safety_track_quality_flags", "safety_track_evidence",
        "input_adapter", "time_basis_id",
        "physical_track_run_id", "physical_kinematics_run_id", "time_source_kind",
        "actual_start_at", "actual_end_at", "seconds_per_frame",
        "time_uncertainty_seconds", "media_fps", "media_duration_seconds",
        "physical_timestamp",
    )
    count = 0
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                dict(row)
                | {
                    "input_adapter": "postgres_carlist_physical_csv_v1",
                    "time_basis_id": source["time_basis_id"],
                    "physical_track_run_id": source["physical_track_run_id"],
                    "physical_kinematics_run_id": source["physical_kinematics_run_id"],
                    "time_source_kind": source["time_source_kind"],
                    "actual_start_at": source["actual_start_at"],
                    "actual_end_at": source["actual_end_at"],
                    "seconds_per_frame": source["seconds_per_frame"],
                    "time_uncertainty_seconds": source["uncertainty_seconds"],
                    "media_fps": source["media_fps"],
                    "media_duration_seconds": source["media_duration_seconds"],
                }
            )
            count += 1
    if count == 0:
        probe = connection.execute(
            """
            SELECT count(*) AS total
            FROM tracking.carlist AS sample
            JOIN tracking.safety_track_qualification AS qualification
              ON qualification.physical_kinematics_run_id=%s
             AND qualification.vehicle_id=sample.flag
            WHERE sample.run_id=%s
              AND sample.flag>=0
              AND sample.derivative_valid
              AND qualification.safety_eligible
            """,
            (source["physical_kinematics_run_id"], run_id),
        ).fetchone()
        raise ValueError(
            "physical kinematics export 沒有可用資料: "
            f"run_id={run_id}, "
            f"physical_kinematics_run_id={source['physical_kinematics_run_id']}, "
            f"qualified_derivative_rows={probe['total']}"
        )
    return count


def run_calculator(analysis_root: Path, script: str, *arguments: object) -> None:
    command = [sys.executable, str(analysis_root / script), *(str(value) for value in arguments)]
    completed = subprocess.run(command, cwd=analysis_root, text=True, capture_output=True)
    if completed.returncode:
        raise RuntimeError(
            f"{script} failed: {(completed.stderr or completed.stdout)[-4000:]}"
        )


def register_safety_artifacts(
    connection: Any,
    run_id: UUID,
    output: Path,
) -> int:
    """Register the durable calculation evidence, including rejected TTC audit."""
    context = connection.execute(
        """
        SELECT project.site_id,run.project_id,run.calibration_id,run.created_by
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    root_row = connection.execute(
        "SELECT config_value FROM public._systeminfo WHERE config_key='root_path'"
    ).fetchone()
    if not context or not root_row:
        raise ValueError("Run 或 artifact root 不存在")
    data_root = Path(str(root_row["config_value"])).resolve()
    output = output.resolve()
    try:
        output.relative_to(data_root)
    except ValueError as exc:
        raise ValueError("正式 safety artifacts 必須位於系統 data root") from exc
    registered = 0
    for path in sorted(item for item in output.rglob("*") if item.is_file()):
        key = str(path.relative_to(data_root))
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        artifact_type = (
            "safety_analysis_input"
            if path.name == "physical-kinematics.csv"
            else "safety_analysis_result"
        )
        metadata = {
            "pipeline": "full-analysis-v3-qualified-conflict-zones",
            "method_family": "qualified-conflict-zones-v1",
            "relative_name": str(path.relative_to(output)),
            "current_state_rebuild": True,
        }
        if path.name == "rejected-events.json" and path.parent.name == "ttc":
            metadata |= {
                "publication_status": "audit_only",
                "downstream_eligible": False,
                "reason": "raw_solver_ttc_below_0.3_seconds",
            }
        inserted = connection.execute(
            """
            INSERT INTO storage.artifact (
                site_id,project_id,run_id,calibration_id,artifact_type,stage,
                storage_backend,storage_key,relative_path,checksum_sha256,
                size_bytes,mime_type,version,access_level,retention_class,
                metadata,created_by
            )
            SELECT %s,%s,%s,%s,%s,'candidate_descriptions','local',%s,%s,%s,%s,%s,
                   COALESCE((SELECT max(version)+1 FROM storage.artifact
                             WHERE storage_backend='local' AND storage_key=%s),1),
                   'workspace','derived',%s,%s
            WHERE NOT EXISTS (
                SELECT 1 FROM storage.artifact
                WHERE run_id=%s AND artifact_type=%s AND storage_key=%s
                  AND checksum_sha256=%s AND available
            )
            RETURNING id
            """,
            (
                context["site_id"],
                context["project_id"],
                run_id,
                context["calibration_id"],
                artifact_type,
                key,
                key,
                digest,
                path.stat().st_size,
                mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                key,
                Jsonb(metadata),
                context["created_by"],
                run_id,
                artifact_type,
                key,
                digest,
            ),
        ).fetchone()
        registered += int(inserted is not None)
    return registered


def compute_all(
    analysis_root: Path,
    source_csv: Path,
    output: Path,
    *,
    fps: float,
    grid_meters: float,
    source_conflict_version: int,
    conflict_zone_directory: Path,
) -> None:
    common = ("--normalized-csv", source_csv, "--fps", fps, "--grid-meters", grid_meters)
    ttc = output / "ttc"
    run_calculator(
        analysis_root,
        "fhwa_ttc.py",
        *common,
        "--output-dir",
        ttc,
    )
    pet = output / "pet"
    run_calculator(
        analysis_root, "fhwa_pet.py", *common, "--ttc-result-dir", ttc,
        "--output-dir", pet, "--source-conflict-version", source_conflict_version,
        "--qa-status-snapshot", "needs_review",
    )
    ppet = output / "ppet"
    run_calculator(
        analysis_root, "fhwa_ppet.py", *common, "--pet-result-dir", pet,
        "--output-dir", ppet,
    )
    sgap = output / "sgap"
    run_calculator(
        analysis_root, "video_sgap.py", *common, "--ttc-result-dir", ttc,
        "--output-dir", sgap, "--source-conflict-version", source_conflict_version,
    )
    run_calculator(
        analysis_root, "video_tgap.py", *common, "--sgap-result-dir", sgap,
        "--output-dir", output / "tgap",
    )
    drac = output / "drac"
    run_calculator(
        analysis_root, "fhwa_drac.py", *common, "--ttc-result-dir", ttc,
        "--sgap-result-dir", sgap, "--output-dir", drac,
        "--source-conflict-version", source_conflict_version,
    )
    run_calculator(
        analysis_root, "fhwa_mdrac.py", *common, "--ttc-result-dir", ttc,
        "--sgap-result-dir", sgap, "--drac-result-dir", drac,
        "--output-dir", output / "mdrac",
        "--source-conflict-version", source_conflict_version,
    )
    run_calculator(
        analysis_root, "video_br.py", *common, "--ttc-result-dir", ttc,
        "--output-dir", output / "br", "--source-conflict-version", source_conflict_version,
    )


def publish_all(connection: Any, run_id: UUID, output: Path, expected_conflict_version: int) -> dict[str, Any]:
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
    summaries: dict[str, Any] = {}
    summaries["ttc"] = publish_result(connection, "ttc", run_id, output / "ttc")
    summaries["conflict_geometry"] = publish_geometry(
        connection, run_id, tolerance_m=1.0, window_seconds=3.0
    )
    if int(summaries["conflict_geometry"]["version"]) != expected_conflict_version:
        raise RuntimeError("published conflict version changed during physical safety rebuild")
    for metric in ("pet", "ppet", "sgap", "tgap", "drac", "mdrac", "br"):
        summaries[metric] = publish_result(connection, metric, run_id, output / metric)
    final_status = "qa_required" if original["status"] == "failed" else original["status"]
    final_error = None if original["status"] == "failed" else original["error_summary"]
    connection.execute(
        "UPDATE core.processing_run SET status=%s,error_summary=%s WHERE id=%s",
        (final_status, final_error, run_id),
    )
    return summaries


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
        expected_conflict_version = 1
        source_csv = output / "physical-kinematics.csv"
        if args.reuse_output:
            if not source_csv.is_file() or not all(
                (output / metric / "summary.json").is_file()
                for metric in ("ttc", "pet", "ppet", "sgap", "tgap", "drac", "mdrac", "br")
            ):
                raise FileNotFoundError("--reuse-output requires a complete prior computation")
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
            compute_all(
                analysis_root,
                source_csv,
                output,
                fps=float(source["fps"]),
                grid_meters=float(source["grid_meters"]),
                source_conflict_version=expected_conflict_version,
                conflict_zone_directory=output / "conflict-zones",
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
                    compute_all(
                        analysis_root,
                        source_csv,
                        output,
                        fps=float(source["fps"]),
                        grid_meters=float(source["grid_meters"]),
                        source_conflict_version=expected_conflict_version,
                        conflict_zone_directory=output / "conflict-zones",
                    )
                result = {
                    "run_id": str(args.run_id),
                    "physical_track_run_id": str(source["physical_track_run_id"]),
                    "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
                    "time_basis_id": str(source["time_basis_id"]),
                    "exported_samples": exported,
                    "expected_conflict_version": expected_conflict_version,
                    "summaries": {
                        metric: json.loads(
                            (output / metric / "summary.json").read_text()
                        )
                        for metric in (
                            "ttc", "pet", "ppet", "sgap", "tgap", "drac", "mdrac", "br"
                        )
                    },
                }
                result["published"] = publish_all(
                    connection, args.run_id, output, expected_conflict_version
                )
                (output / "rebuild-summary.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
                    encoding="utf-8",
                )
                if args.publish:
                    register_safety_artifacts(connection, args.run_id, output)
        else:
            result = {
                "run_id": str(args.run_id),
                "physical_track_run_id": str(source["physical_track_run_id"]),
                "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
                "time_basis_id": str(source["time_basis_id"]),
                "exported_samples": exported,
                "expected_conflict_version": expected_conflict_version,
                "summaries": {
                    metric: json.loads((output / metric / "summary.json").read_text())
                    for metric in ("ttc", "pet", "ppet", "sgap", "tgap", "drac", "mdrac", "br")
                },
            }
            (output / "rebuild-summary.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
                encoding="utf-8",
            )
    print(json.dumps({
        "run_id": result["run_id"],
        "exported_samples": exported,
        "ttc_candidates": result["summaries"]["ttc"]["event_count"],
        "published": bool(args.publish),
        "publish_dry_run": bool(args.dry_run_publish),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
