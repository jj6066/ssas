#!/usr/bin/env python3
"""Variable-time vehicle kinematics for post-verify physical tracks."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
from uuid import UUID

import numpy as np
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from vehicle_pose import PoseSourcePoint, canonical_vehicle_pose
from safety_track_qualification import (
    MODEL_VERSION as SAFETY_TRACK_MODEL_VERSION,
    ClassObservation,
    assess_safety_track,
)


QUALITY_EDGE_DERIVATIVE = "edge_derivative"
QUALITY_SMOOTHING_FAILURE = "smoothing_failure"
QUALITY_SPEED_OUTLIER = "speed_outlier"
QUALITY_ACCELERATION_OUTLIER = "acceleration_outlier"

VEHICLE_LENGTH_M_BY_CLASS = {2: 4.5, 3: 2.1, 5: 12.0, 7: 8.0}


@dataclass(frozen=True)
class TimedPosition:
    vehicle_id: int
    frame_number: int
    physical_time_seconds: float
    aerial_x_m: float
    aerial_y_m: float
    source_kind: str = "detected"
    synthetic: bool = False


@dataclass(frozen=True)
class PhysicalKinematicsSample:
    vehicle_id: int
    frame_number: int
    physical_time_seconds: float
    x_smooth_m: float
    y_smooth_m: float
    vx_mps: float | None
    vy_mps: float | None
    speed_mps: float | None
    ax_mps2: float | None
    ay_mps2: float | None
    acceleration_mps2: float | None
    longitudinal_acceleration_mps2: float | None
    heading_rad: float | None
    derivative_valid: bool
    quality_flags: tuple[str, ...]


def _window_size(track_length: int, requested: int) -> int:
    if requested < 5 or requested % 2 == 0:
        raise ValueError("window_points 必須是大於等於 5 的奇數")
    window = min(track_length, requested)
    if window % 2 == 0:
        window -= 1
    if window < 5:
        raise ValueError("軌跡至少需要 5 點才能計算物理運動學")
    return window


def calculate_physical_track(
    samples: list[TimedPosition],
    *,
    window_points: int = 7,
    interpolated_weight: float = 0.25,
    maximum_speed_mps: float = 30.0,
    maximum_acceleration_mps2: float = 10.0,
) -> list[PhysicalKinematicsSample]:
    if not samples:
        raise ValueError("空軌跡")
    if not 0 < interpolated_weight <= 1:
        raise ValueError("interpolated_weight 必須在 (0,1]")
    vehicle_id = samples[0].vehicle_id
    if any(sample.vehicle_id != vehicle_id for sample in samples):
        raise ValueError("同一軌跡包含不同 vehicle_id")
    frames = np.asarray([sample.frame_number for sample in samples], dtype=float)
    times = np.asarray([sample.physical_time_seconds for sample in samples], dtype=float)
    coordinates = np.asarray(
        [(sample.aerial_x_m, sample.aerial_y_m) for sample in samples], dtype=float
    )
    if (
        not np.isfinite(times).all()
        or not np.isfinite(coordinates).all()
        or np.any(np.diff(frames) <= 0)
        or np.any(np.diff(times) <= 0)
    ):
        raise ValueError("frame、物理時間與道路座標必須有效且嚴格遞增")

    window = _window_size(len(samples), window_points)
    half = window // 2
    weights = np.asarray(
        [1.0 if not sample.synthetic else interpolated_weight for sample in samples],
        dtype=float,
    )
    output: list[PhysicalKinematicsSample] = []
    for position, sample in enumerate(samples):
        start = min(max(0, position - half), len(samples) - window)
        stop = start + window
        indices = np.arange(start, stop)
        local_time = times[indices] - times[position]
        design = np.column_stack((np.ones(window), local_time, local_time**2))
        weighted_design = design * np.sqrt(weights[indices])[:, None]
        weighted_coordinates = coordinates[indices] * np.sqrt(weights[indices])[:, None]
        flags: list[str] = []
        symmetric = position - half >= 0 and position + half < len(samples)
        if not symmetric:
            flags.append(QUALITY_EDGE_DERIVATIVE)
        try:
            coefficients, _, rank, _ = np.linalg.lstsq(
                weighted_design, weighted_coordinates, rcond=None
            )
            fit_ok = rank == 3 and np.isfinite(coefficients).all()
        except np.linalg.LinAlgError:
            fit_ok = False
            coefficients = np.full((3, 2), np.nan)
        if not fit_ok:
            flags.append(QUALITY_SMOOTHING_FAILURE)
        smooth = coefficients[0] if fit_ok else coordinates[position]
        velocity = coefficients[1] if fit_ok else np.full(2, np.nan)
        acceleration = 2 * coefficients[2] if fit_ok else np.full(2, np.nan)
        valid = bool(fit_ok and symmetric)
        speed = float(np.linalg.norm(velocity)) if valid else None
        acceleration_magnitude = (
            float(np.linalg.norm(acceleration)) if valid else None
        )
        if speed is not None and speed > maximum_speed_mps:
            flags.append(QUALITY_SPEED_OUTLIER)
        if (
            acceleration_magnitude is not None
            and acceleration_magnitude > maximum_acceleration_mps2
        ):
            flags.append(QUALITY_ACCELERATION_OUTLIER)
        longitudinal = None
        if valid and speed is not None and speed > 0.1:
            longitudinal = float(np.dot(acceleration, velocity / speed))
        output.append(
            PhysicalKinematicsSample(
                vehicle_id=vehicle_id,
                frame_number=sample.frame_number,
                physical_time_seconds=sample.physical_time_seconds,
                x_smooth_m=float(smooth[0]),
                y_smooth_m=float(smooth[1]),
                vx_mps=float(velocity[0]) if valid else None,
                vy_mps=float(velocity[1]) if valid else None,
                speed_mps=speed,
                ax_mps2=float(acceleration[0]) if valid else None,
                ay_mps2=float(acceleration[1]) if valid else None,
                acceleration_mps2=acceleration_magnitude,
                longitudinal_acceleration_mps2=longitudinal,
                heading_rad=(
                    math.atan2(float(velocity[1]), float(velocity[0]))
                    if valid
                    else None
                ),
                derivative_valid=valid,
                quality_flags=tuple(flags),
            )
        )
    return output


def load_physical_track_csv(path: Path) -> dict[int, list[TimedPosition]]:
    tracks: dict[int, list[TimedPosition]] = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            sample = TimedPosition(
                vehicle_id=int(row["vehicle_id"]),
                frame_number=int(row["frame_number"]),
                physical_time_seconds=float(row["physical_time_seconds"]),
                aerial_x_m=float(row["aerial_x_m"]),
                aerial_y_m=float(row["aerial_y_m"]),
                source_kind=row["source_kind"],
                synthetic=bool(int(row["synthetic"])),
            )
            tracks.setdefault(sample.vehicle_id, []).append(sample)
    if not tracks:
        raise ValueError("physical track CSV 沒有資料")
    for samples in tracks.values():
        samples.sort(key=lambda item: item.frame_number)
    return tracks


def calculate_all_tracks(
    tracks: dict[int, list[TimedPosition]],
    **parameters: object,
) -> tuple[list[PhysicalKinematicsSample], int]:
    output: list[PhysicalKinematicsSample] = []
    short_tracks = 0
    for vehicle_id in sorted(tracks):
        samples = tracks[vehicle_id]
        if len(samples) < 5:
            short_tracks += 1
            continue
        output.extend(calculate_physical_track(samples, **parameters))
    if not output:
        raise ValueError("沒有足夠長的軌跡可計算物理運動學")
    return output, short_tracks


def write_kinematics_csv(path: Path, samples: list[PhysicalKinematicsSample]) -> None:
    fields = tuple(PhysicalKinematicsSample.__dataclass_fields__)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for sample in samples:
            row = {field: getattr(sample, field) for field in fields}
            row["quality_flags"] = json.dumps(row["quality_flags"], ensure_ascii=False)
            writer.writerow(row)


def compare_legacy_sqlite(
    database: Path,
    legacy_run_id: int,
    physical: list[PhysicalKinematicsSample],
) -> dict[str, object]:
    with sqlite3.connect(database) as connection:
        legacy = {
            (int(vehicle_id), int(frame_number)): float(speed)
            for vehicle_id, frame_number, speed in connection.execute(
                """
                SELECT flag,id,speed_mps FROM kinematics_samples
                WHERE run_id=? AND speed_valid=1 AND speed_mps IS NOT NULL
                """,
                (legacy_run_id,),
            )
        }
    physical_speeds = [
        sample.speed_mps
        for sample in physical
        if sample.derivative_valid and sample.speed_mps is not None
    ]
    pairs = [
        (legacy[(sample.vehicle_id, sample.frame_number)], sample.speed_mps)
        for sample in physical
        if sample.derivative_valid
        and sample.speed_mps is not None
        and (sample.vehicle_id, sample.frame_number) in legacy
        and legacy[(sample.vehicle_id, sample.frame_number)] > 0.1
    ]
    ratios = np.asarray([physical_speed / old_speed for old_speed, physical_speed in pairs])
    return {
        "legacy_run_id": legacy_run_id,
        "valid_physical_samples": len(physical_speeds),
        "matched_samples_legacy_speed_above_0_1_mps": len(pairs),
        "legacy_mean_speed_mps": float(np.mean([item[0] for item in pairs])),
        "physical_mean_speed_mps": float(np.mean([item[1] for item in pairs])),
        "physical_over_legacy_speed_ratio_p05": float(np.percentile(ratios, 5)),
        "physical_over_legacy_speed_ratio_p50": float(np.percentile(ratios, 50)),
        "physical_over_legacy_speed_ratio_p95": float(np.percentile(ratios, 95)),
    }


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def physical_track_checksum(tracks: dict[int, list[TimedPosition]]) -> str:
    digest = hashlib.sha256()
    count = 0
    for vehicle_id in sorted(tracks):
        for sample in tracks[vehicle_id]:
            digest.update(
                (
                    f"{sample.vehicle_id},{sample.frame_number},"
                    f"{sample.physical_time_seconds:.12g},"
                    f"{sample.aerial_x_m:.12g},{sample.aerial_y_m:.12g},"
                    f"{sample.source_kind},{int(sample.synthetic)}\n"
                ).encode("utf-8")
            )
            count += 1
    if count == 0:
        raise ValueError("physical tracks 沒有資料")
    return digest.hexdigest()


def publish_physical_kinematics(
    dsn: str,
    physical_track_run_id: UUID,
    *,
    window_points: int = 7,
    interpolated_weight: float = 0.25,
    dry_run: bool = False,
) -> dict[str, object]:
    with connect(dsn, row_factory=dict_row) as connection:
        publication = connection.execute(
            """
            SELECT track.id,track.run_id,basis.seconds_per_frame
            FROM tracking.physical_track_run AS track
            JOIN core.video_time_basis AS basis ON basis.id=track.time_basis_id
            WHERE track.id=%s AND track.status='succeeded'
            """,
            (physical_track_run_id,),
        ).fetchone()
        if not publication:
            raise ValueError("找不到已成功的 physical-track publication")
        rows = connection.execute(
            """
            SELECT vehicle_id,frame_number,physical_time_seconds,
                   aerial_x_m,aerial_y_m,source_kind,synthetic
            FROM tracking.physical_track_sample
            WHERE physical_track_run_id=%s
            ORDER BY vehicle_id,frame_number
            """,
            (physical_track_run_id,),
        ).fetchall()
        tracks: dict[int, list[TimedPosition]] = {}
        for row in rows:
            sample = TimedPosition(**row)
            tracks.setdefault(sample.vehicle_id, []).append(sample)
        physical, short_tracks = calculate_all_tracks(
            tracks,
            window_points=window_points,
            interpolated_weight=interpolated_weight,
        )
        checksum = physical_track_checksum(tracks)
        class_rows = connection.execute(
            """
            SELECT vehicle_id,class_id FROM tracking.normalized_track
            WHERE run_id=%s
            """,
            (publication["run_id"],),
        ).fetchall()
        classes = {int(row["vehicle_id"]): int(row["class_id"]) for row in class_rows}
        class_evidence_rows = connection.execute(
            """
            SELECT source.vehicle_id,raw.class_id,count(*)::integer AS votes,
                   sum(raw.confidence)::double precision AS confidence_sum
            FROM tracking.track_sample_source AS source
            JOIN tracking.raw_track_sample AS raw
              ON raw.run_id=source.run_id
             AND raw.raw_track_id=source.raw_track_id
             AND raw.frame_number=source.frame_number
            WHERE source.run_id=%s AND NOT source.synthetic
              AND raw.class_id IN (2,3,5,7) AND raw.confidence>0
            GROUP BY source.vehicle_id,raw.class_id
            ORDER BY source.vehicle_id,raw.class_id
            """,
            (publication["run_id"],),
        ).fetchall()
        class_evidence: dict[int, list[ClassObservation]] = defaultdict(list)
        for row in class_evidence_rows:
            class_evidence[int(row["vehicle_id"])].append(
                ClassObservation(
                    class_id=int(row["class_id"]),
                    votes=int(row["votes"]),
                    confidence_sum=float(row["confidence_sum"]),
                )
            )
        physical_by_vehicle: dict[int, list[PhysicalKinematicsSample]] = {}
        for sample in physical:
            physical_by_vehicle.setdefault(sample.vehicle_id, []).append(sample)
        canonical_poses = {}
        nominal_classes: dict[int, int] = {}
        for vehicle_id, samples in physical_by_vehicle.items():
            ranked_class_evidence = sorted(
                class_evidence.get(vehicle_id, ()),
                key=lambda item: (-item.confidence_sum, item.class_id),
            )
            class_id = (
                ranked_class_evidence[0].class_id
                if ranked_class_evidence
                else classes.get(vehicle_id)
            )
            if class_id not in VEHICLE_LENGTH_M_BY_CLASS:
                raise ValueError(f"vehicle {vehicle_id} 缺少支援的車種尺寸")
            nominal_classes[vehicle_id] = class_id
            canonical_poses[vehicle_id] = canonical_vehicle_pose(
                [
                    PoseSourcePoint(
                        time_seconds=sample.physical_time_seconds,
                        bottom_center_x_m=sample.x_smooth_m,
                        bottom_center_y_m=sample.y_smooth_m,
                        speed_mps=sample.speed_mps,
                    )
                    for sample in samples
                ],
                class_id=class_id,
                length_m=VEHICLE_LENGTH_M_BY_CLASS[class_id],
            )
        assessments = {}
        for vehicle_id, samples in physical_by_vehicle.items():
            assessments[vehicle_id] = assess_safety_track(
                vehicle_id=vehicle_id,
                normalized_class_id=classes.get(vehicle_id),
                source_samples=tracks[vehicle_id],
                kinematics_samples=samples,
                pose_quality_flags=[
                    pose.quality_flags for pose in canonical_poses[vehicle_id]
                ],
                class_observations=class_evidence.get(vehicle_id, ()),
                observation_interval_seconds=float(publication["seconds_per_frame"]),
            )
        qualification_reasons = Counter(
            reason
            for assessment in assessments.values()
            for reason in assessment.reasons
        )
        summary = {
            "samples": len(physical),
            "vehicles": len(tracks) - short_tracks,
            "valid_derivative_samples": sum(item.derivative_valid for item in physical),
            "short_tracks_skipped": short_tracks,
            "source_checksum_sha256": checksum,
            "source_anchor": "registered_detection_box_bottom_center",
            "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
            "safety_coordinate_reference": "canonical_vehicle_pose_v3",
            "safety_track_qualification_model": SAFETY_TRACK_MODEL_VERSION,
            "safety_eligible_vehicles": sum(
                assessment.safety_eligible for assessment in assessments.values()
            ),
            "safety_ineligible_vehicles": sum(
                not assessment.safety_eligible for assessment in assessments.values()
            ),
            "safety_ineligibility_reason_counts": dict(
                sorted(qualification_reasons.items())
            ),
            "nominal_class_changed_from_normalized": sum(
                nominal_classes[vehicle_id] != classes.get(vehicle_id)
                for vehicle_id in nominal_classes
            ),
        }
        if dry_run:
            connection.rollback()
            return {"status": "dry_run", **summary}
        parameters = {
            "method": "weighted_local_quadratic_physical_time",
            "window_points": window_points,
            "polynomial_order": 2,
            "interpolated_weight": interpolated_weight,
            "maximum_speed_mps": 30.0,
            "maximum_acceleration_mps2": 10.0,
            "edge_policy": "derivative_invalid_without_symmetric_window",
            "source_anchor": "registered_detection_box_bottom_center",
            "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
            "safety_coordinate_reference": "canonical_vehicle_pose_v3",
            "safety_track_qualification_model": SAFETY_TRACK_MODEL_VERSION,
            "safety_track_qualification_semantics": (
                "automatic_pre_conflict_gate_without_manual_review"
            ),
        }
        with connection.transaction():
            version = connection.execute(
                """
                SELECT COALESCE(max(version),0)+1 AS version
                FROM tracking.physical_kinematics_run
                WHERE physical_track_run_id=%s
                """,
                (physical_track_run_id,),
            ).fetchone()["version"]
            run = connection.execute(
                """
                INSERT INTO tracking.physical_kinematics_run (
                    physical_track_run_id,version,status,source_checksum_sha256,
                    formula_version,parameters
                ) VALUES (%s,%s,'running',%s,%s,%s)
                RETURNING id
                """,
                (
                    physical_track_run_id,
                    version,
                    checksum,
                    "physical-variable-time-local-quadratic-safety-qualified-v3",
                    Jsonb(parameters),
                ),
            ).fetchone()
            kinematics_run_id = run["id"]
            with connection.cursor().copy(
                """
                COPY tracking.physical_kinematics_sample (
                    physical_kinematics_run_id,physical_track_run_id,
                    vehicle_id,frame_number,physical_time_seconds,
                    x_smooth_m,y_smooth_m,bottom_center_x_m,bottom_center_y_m,
                    center_x_m,center_y_m,
                    vx_mps,vy_mps,speed_mps,
                    ax_mps2,ay_mps2,acceleration_mps2,
                    longitudinal_acceleration_mps2,heading_rad,safety_heading_rad,
                    pose_quality_flags,
                    derivative_valid,quality_flags
                ) FROM STDIN
                """
            ) as copy:
                pose_indices: dict[int, int] = {}
                for sample in physical:
                    pose_index = pose_indices.get(sample.vehicle_id, 0)
                    pose = canonical_poses[sample.vehicle_id][pose_index]
                    pose_indices[sample.vehicle_id] = pose_index + 1
                    copy.write_row(
                        (
                            kinematics_run_id,
                            physical_track_run_id,
                            sample.vehicle_id,
                            sample.frame_number,
                            sample.physical_time_seconds,
                            sample.x_smooth_m,
                            sample.y_smooth_m,
                            sample.x_smooth_m,
                            sample.y_smooth_m,
                            pose.center_x_m,
                            pose.center_y_m,
                            sample.vx_mps,
                            sample.vy_mps,
                            sample.speed_mps,
                            sample.ax_mps2,
                            sample.ay_mps2,
                            sample.acceleration_mps2,
                            sample.longitudinal_acceleration_mps2,
                            sample.heading_rad,
                            pose.heading_rad,
                            Jsonb(list(pose.quality_flags)),
                            sample.derivative_valid,
                            Jsonb(list(sample.quality_flags)),
                        )
                    )
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO tracking.safety_track_qualification (
                        physical_kinematics_run_id,physical_track_run_id,
                        run_id,vehicle_id,model_version,nominal_class_id,
                        safety_eligible,reasons,quality_flags,
                        class_distribution,evidence
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    [
                        (
                            kinematics_run_id,
                            physical_track_run_id,
                            publication["run_id"],
                            vehicle_id,
                            SAFETY_TRACK_MODEL_VERSION,
                            assessment.nominal_class_id,
                            assessment.safety_eligible,
                            Jsonb(list(assessment.reasons)),
                            Jsonb(list(assessment.quality_flags)),
                            Jsonb(list(assessment.class_distribution)),
                            Jsonb(assessment.evidence),
                        )
                        for vehicle_id, assessment in sorted(assessments.items())
                    ],
                )
            connection.execute(
                """
                UPDATE tracking.physical_kinematics_run
                SET status='succeeded',summary=%s,finished_at=now()
                WHERE id=%s
                """,
                (Jsonb(summary), kinematics_run_id),
            )
        return {
            "status": "succeeded",
            "physical_kinematics_run_id": str(kinematics_run_id),
            "version": int(version),
            **summary,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="依 post-verify 物理時間重算運動學")
    parser.add_argument("--physical-tracks", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--legacy-sqlite", type=Path)
    parser.add_argument("--legacy-run-id", type=int)
    parser.add_argument("--window-points", type=int, default=7)
    parser.add_argument("--interpolated-weight", type=float, default=0.25)
    parser.add_argument("--dsn", default=os.environ.get("SSAS_DATABASE_DSN"))
    parser.add_argument("--physical-track-run-id", type=UUID)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    if arguments.physical_track_run_id is not None:
        if not arguments.dsn:
            parser.error("publish 模式需要 --dsn 或 SSAS_DATABASE_DSN")
        result = publish_physical_kinematics(
            arguments.dsn,
            arguments.physical_track_run_id,
            window_points=arguments.window_points,
            interpolated_weight=arguments.interpolated_weight,
            dry_run=arguments.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if arguments.physical_tracks is None or arguments.output is None:
        parser.error("CSV 比較模式需要 --physical-tracks 與 --output")
    if (arguments.legacy_sqlite is None) != (arguments.legacy_run_id is None):
        parser.error("--legacy-sqlite 與 --legacy-run-id 必須一起指定")
    tracks = load_physical_track_csv(arguments.physical_tracks)
    physical, short_tracks = calculate_all_tracks(
        tracks,
        window_points=arguments.window_points,
        interpolated_weight=arguments.interpolated_weight,
    )
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    write_kinematics_csv(arguments.output, physical)
    summary: dict[str, object] = {
        "status": "comparison_written",
        "output": str(arguments.output),
        "physical_track_source_sha256": file_sha256(arguments.physical_tracks),
        "samples": len(physical),
        "vehicles": len(tracks) - short_tracks,
        "short_tracks_skipped": short_tracks,
        "parameters": {
            "method": "weighted_local_quadratic_physical_time",
            "window_points": arguments.window_points,
            "interpolated_weight": arguments.interpolated_weight,
        },
    }
    if arguments.legacy_sqlite is not None:
        summary["legacy_comparison"] = compare_legacy_sqlite(
            arguments.legacy_sqlite,
            arguments.legacy_run_id,
            physical,
        )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
