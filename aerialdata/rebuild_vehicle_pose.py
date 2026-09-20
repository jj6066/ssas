#!/usr/bin/env python3
"""Rebuild the current physical-kinematics safety pose in place.

Source bottom-center coordinates and physical kinematics remain unchanged.
Only their deterministic canonical vehicle-centre/safety-heading projection is
replaced, so TTC and Conflict Point consume one shared pose definition.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from physical_kinematics import VEHICLE_LENGTH_M_BY_CLASS
from vehicle_pose import PoseSourcePoint, angular_difference, canonical_vehicle_pose


POSE_MODEL = "canonical_vehicle_pose_v3"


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


def rebuild(connection: Any, run_id: UUID, *, publish: bool) -> dict[str, Any]:
    source = connection.execute(
        """
        SELECT kinematics.id AS physical_kinematics_run_id,
               kinematics.parameters,kinematics.summary
        FROM tracking.physical_track_run physical_track
        JOIN LATERAL (
            SELECT * FROM tracking.physical_kinematics_run
            WHERE physical_track_run_id=physical_track.id AND status='succeeded'
            ORDER BY version DESC LIMIT 1
        ) kinematics ON true
        WHERE physical_track.run_id=%s AND physical_track.status='succeeded'
        ORDER BY physical_track.version DESC LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not source:
        raise ValueError("Run lacks a succeeded physical-kinematics source")
    rows = connection.execute(
        """
        SELECT sample.vehicle_id,sample.frame_number,sample.physical_time_seconds,
               sample.bottom_center_x_m,sample.bottom_center_y_m,sample.speed_mps,
               track.class_id
        FROM tracking.physical_kinematics_sample sample
        JOIN tracking.physical_kinematics_run kinematics
          ON kinematics.id=sample.physical_kinematics_run_id
        JOIN tracking.physical_track_run physical_track
          ON physical_track.id=kinematics.physical_track_run_id
        JOIN tracking.normalized_track track
          ON track.run_id=physical_track.run_id AND track.vehicle_id=sample.vehicle_id
        WHERE sample.physical_kinematics_run_id=%s
        ORDER BY sample.vehicle_id,sample.frame_number
        """,
        (source["physical_kinematics_run_id"],),
    ).fetchall()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["vehicle_id"]), []).append(dict(row))

    updates = []
    flags: Counter[str] = Counter()
    maximum_yaw_rate = 0.0
    for vehicle_id, samples in grouped.items():
        class_ids = {int(sample["class_id"]) for sample in samples}
        if len(class_ids) != 1:
            raise ValueError(f"vehicle {vehicle_id} has inconsistent class")
        class_id = class_ids.pop()
        length_m = VEHICLE_LENGTH_M_BY_CLASS.get(class_id)
        if length_m is None:
            raise ValueError(f"vehicle {vehicle_id} has unsupported class {class_id}")
        poses = canonical_vehicle_pose(
            [
                PoseSourcePoint(
                    time_seconds=float(sample["physical_time_seconds"]),
                    bottom_center_x_m=float(sample["bottom_center_x_m"]),
                    bottom_center_y_m=float(sample["bottom_center_y_m"]),
                    speed_mps=(
                        float(sample["speed_mps"])
                        if sample["speed_mps"] is not None
                        else None
                    ),
                )
                for sample in samples
            ],
            class_id=class_id,
            length_m=length_m,
        )
        for index, (sample, pose) in enumerate(zip(samples, poses)):
            offset = math.hypot(
                pose.center_x_m - float(sample["bottom_center_x_m"]),
                pose.center_y_m - float(sample["bottom_center_y_m"]),
            )
            if not math.isclose(offset, length_m / 2.0, abs_tol=1e-9):
                raise RuntimeError(f"vehicle {vehicle_id} pose offset mismatch")
            flags.update(pose.quality_flags)
            if index:
                dt = float(sample["physical_time_seconds"]) - float(
                    samples[index - 1]["physical_time_seconds"]
                )
                maximum_yaw_rate = max(
                    maximum_yaw_rate,
                    abs(math.degrees(angular_difference(pose.heading_rad, poses[index - 1].heading_rad))) / dt,
                )
            updates.append(
                (
                    pose.center_x_m,
                    pose.center_y_m,
                    pose.heading_rad,
                    Jsonb(list(pose.quality_flags)),
                    source["physical_kinematics_run_id"],
                    vehicle_id,
                    sample["frame_number"],
                )
            )
    summary = {
        "pose_model": POSE_MODEL,
        "vehicles": len(grouped),
        "samples": len(updates),
        "maximum_yaw_rate_degrees_per_second": maximum_yaw_rate,
        "pose_quality_flag_counts": dict(sorted(flags.items())),
        "source_anchor": "registered_detection_box_bottom_center",
        "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
    }
    if not publish:
        return {"status": "dry_run", **summary}

    with connection.transaction(), connection.cursor() as cursor:
        locked = cursor.execute(
            "SELECT id,status,parameters,summary FROM tracking.physical_kinematics_run WHERE id=%s FOR UPDATE",
            (source["physical_kinematics_run_id"],),
        ).fetchone()
        if not locked or locked["status"] != "succeeded":
            raise RuntimeError("physical kinematics source changed during pose rebuild")
        cursor.executemany(
            """
            UPDATE tracking.physical_kinematics_sample
            SET center_x_m=%s,center_y_m=%s,safety_heading_rad=%s,pose_quality_flags=%s
            WHERE physical_kinematics_run_id=%s AND vehicle_id=%s AND frame_number=%s
            """,
            updates,
        )
        parameters = dict(locked.get("parameters") or {}) | {
            "source_anchor": "registered_detection_box_bottom_center",
            "centre_reference_model": "stable_heading_front_or_rear_half_length_v3",
            "safety_coordinate_reference": POSE_MODEL,
        }
        complete_summary = dict(locked.get("summary") or {}) | summary
        cursor.execute(
            "UPDATE tracking.physical_kinematics_run SET parameters=%s,summary=%s WHERE id=%s",
            (Jsonb(parameters), Jsonb(complete_summary), source["physical_kinematics_run_id"]),
        )
    return {
        "status": "published",
        "physical_kinematics_run_id": str(source["physical_kinematics_run_id"]),
        **summary,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument("--publish", action="store_true")
    arguments = parser.parse_args()
    with connect() as connection:
        result = rebuild(connection, arguments.run_id, publish=arguments.publish)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
