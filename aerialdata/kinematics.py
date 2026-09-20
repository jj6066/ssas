#!/usr/bin/env python3
"""Calculate auditable vehicle kinematics from ``carlist1``.

The verified source trajectory is never modified.  A weighted local quadratic
fit smooths each stable ID in metric aerial coordinates and provides analytic
velocity and acceleration derivatives.  Results are versioned by ``run_id`` so
that different smoothing parameters can be compared and reproduced.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Iterable

import numpy as np

from geocord import load_ini


# Per-sample and per-track quality_flags bit mask.
QUALITY_TRACK_INTERPOLATED = 1
QUALITY_VERIFY_INTERPOLATED = 2
QUALITY_SHORT_TRACK = 4
QUALITY_INTERPOLATION_OVER_25 = 8
QUALITY_INTERPOLATION_OVER_50 = 16
QUALITY_EDGE_DERIVATIVE = 32
QUALITY_SPEED_OUTLIER = 64
QUALITY_ACCELERATION_OUTLIER = 128
QUALITY_SMOOTHING_FAILURE = 256
QUALITY_COORDINATE_ERROR = 512

SOURCE_DETECTED = 0
SOURCE_TRACK_INTERPOLATED = 1
SOURCE_VERIFY_INTERPOLATED = 2


@dataclass(frozen=True)
class SourceSample:
    frame: int
    flag: int
    aer_x: float
    aer_y: float
    confidence: float
    synthetic: int

    @property
    def source_kind(self) -> int:
        if self.confidence > 0.0:
            return SOURCE_DETECTED
        if self.synthetic:
            return SOURCE_VERIFY_INTERPOLATED
        return SOURCE_TRACK_INTERPOLATED


@dataclass(frozen=True)
class KinematicsParameters:
    fps: float
    grid_meters: float
    window_frames: int = 7
    polynomial_order: int = 2
    interpolated_weight: float = 0.25
    maximum_speed_mps: float = 30.0
    maximum_acceleration_mps2: float = 10.0

    def validate(self) -> None:
        if self.fps <= 0.0:
            raise ValueError("fps 必須大於 0")
        if self.grid_meters <= 0.0:
            raise ValueError("grid_meters 必須大於 0")
        if self.window_frames < 5 or self.window_frames % 2 == 0:
            raise ValueError("window_frames 必須是大於等於 5 的奇數")
        if self.polynomial_order != 2:
            raise ValueError("目前只支援二次局部多項式")
        if not 0.0 < self.interpolated_weight <= 1.0:
            raise ValueError("interpolated_weight 必須在 (0,1] 之間")
        if self.maximum_speed_mps <= 0.0:
            raise ValueError("maximum_speed_mps 必須大於 0")
        if self.maximum_acceleration_mps2 <= 0.0:
            raise ValueError("maximum_acceleration_mps2 必須大於 0")


def _meta_value(connection: sqlite3.Connection, key: str) -> object:
    row = connection.execute(
        "SELECT value FROM carlist1_meta WHERE key=?", (key,)
    ).fetchone()
    if row is None:
        raise ValueError(f"carlist1_meta 缺少 {key}")
    return json.loads(str(row[0]))


def read_source(
    database: Path,
) -> tuple[list[SourceSample], float, float, str]:
    with sqlite3.connect(database) as connection:
        required = {"id", "flag", "aer_x", "aer_y", "confidence"}
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(carlist1)")
        }
        if not required.issubset(columns):
            raise ValueError(f"carlist1 缺少欄位: {sorted(required - columns)}")
        source_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(carlist1_sources)")
        }
        if "synthetic" not in source_columns:
            raise ValueError("carlist1_sources 缺少 synthetic 欄位")

        fps = float(_meta_value(connection, "fps"))
        grid_meters = float(_meta_value(connection, "grid_meters"))
        rows = connection.execute(
            "SELECT c.id,c.flag,c.aer_x,c.aer_y,c.confidence,"
            "COALESCE(s.synthetic,0) "
            "FROM carlist1 AS c LEFT JOIN carlist1_sources AS s "
            "ON s.id=c.id AND s.flag=c.flag ORDER BY c.flag,c.id"
        ).fetchall()

    if not rows:
        raise ValueError("carlist1 沒有資料")

    digest = hashlib.sha256()
    samples: list[SourceSample] = []
    for row in rows:
        if row[2] is None or row[3] is None:
            raise ValueError(f"flag={row[1]} frame={row[0]} 的 aerial 座標為空")
        sample = SourceSample(
            frame=int(row[0]),
            flag=int(row[1]),
            aer_x=float(row[2]),
            aer_y=float(row[3]),
            confidence=float(row[4]),
            synthetic=int(row[5]),
        )
        samples.append(sample)
        digest.update(
            f"{sample.frame},{sample.flag},{sample.aer_x:.12g},"
            f"{sample.aer_y:.12g},{sample.confidence:.12g},"
            f"{sample.synthetic}\n".encode("ascii")
        )
    return samples, fps, grid_meters, digest.hexdigest()


def group_samples(samples: Iterable[SourceSample]) -> list[list[SourceSample]]:
    tracks: list[list[SourceSample]] = []
    current: list[SourceSample] = []
    current_flag: int | None = None
    for sample in samples:
        if current_flag is not None and sample.flag != current_flag:
            tracks.append(current)
            current = []
        current.append(sample)
        current_flag = sample.flag
    if current:
        tracks.append(current)
    return tracks


def effective_window(track_length: int, requested: int) -> int:
    window = min(track_length, requested)
    if window % 2 == 0:
        window -= 1
    if window < 5:
        raise ValueError("軌跡至少需要 5 點才能做局部二次平滑")
    return window


def _nullable(value: float, valid: bool) -> float | None:
    return float(value) if valid and math.isfinite(float(value)) else None


def calculate_track(
    samples: list[SourceSample],
    parameters: KinematicsParameters,
) -> tuple[list[tuple[object, ...]], tuple[object, ...]]:
    parameters.validate()
    if not samples:
        raise ValueError("空軌跡")
    flag = samples[0].flag
    if any(sample.flag != flag for sample in samples):
        raise ValueError("同一軌跡包含不同 flag")

    frames = np.asarray([sample.frame for sample in samples], dtype=float)
    if len(np.unique(frames)) != len(frames) or np.any(np.diff(frames) <= 0):
        raise ValueError(f"flag={flag} 的 frame 不唯一或未遞增")
    coordinates = np.asarray(
        [(sample.aer_x, sample.aer_y) for sample in samples], dtype=float
    ) * parameters.grid_meters
    if not np.isfinite(coordinates).all():
        raise ValueError(f"flag={flag} 有無效座標")

    kinds = np.asarray([sample.source_kind for sample in samples], dtype=int)
    weights = np.where(kinds == SOURCE_DETECTED, 1.0, parameters.interpolated_weight)
    window = effective_window(len(samples), parameters.window_frames)
    half = window // 2
    interpolation_ratio = float(np.mean(kinds != SOURCE_DETECTED))
    track_flags = 0
    if len(samples) < parameters.window_frames:
        track_flags |= QUALITY_SHORT_TRACK
    if interpolation_ratio > 0.25:
        track_flags |= QUALITY_INTERPOLATION_OVER_25
    if interpolation_ratio > 0.50:
        track_flags |= QUALITY_INTERPOLATION_OVER_50

    result_rows: list[tuple[object, ...]] = []
    valid_speeds: list[float] = []
    valid_accelerations: list[float] = []
    valid_longitudinal_accelerations: list[float] = []
    smooth_positions: list[np.ndarray] = []
    smoothing_failed = False

    for position, sample in enumerate(samples):
        start = min(max(0, position - half), len(samples) - window)
        stop = start + window
        indices = np.arange(start, stop)
        times = (frames[indices] - frames[position]) / parameters.fps
        design = np.column_stack((np.ones(window), times, times * times))
        weighted_design = design * np.sqrt(weights[indices])[:, None]
        weighted_coordinates = coordinates[indices] * np.sqrt(weights[indices])[:, None]
        quality = track_flags
        if sample.source_kind == SOURCE_TRACK_INTERPOLATED:
            quality |= QUALITY_TRACK_INTERPOLATED
        elif sample.source_kind == SOURCE_VERIFY_INTERPOLATED:
            quality |= QUALITY_VERIFY_INTERPOLATED

        symmetric = position - half >= 0 and position + half < len(samples)
        if not symmetric:
            quality |= QUALITY_EDGE_DERIVATIVE
        fit_ok = True
        try:
            coefficients, _, rank, _ = np.linalg.lstsq(
                weighted_design, weighted_coordinates, rcond=None
            )
            if rank < 3 or not np.isfinite(coefficients).all():
                fit_ok = False
        except np.linalg.LinAlgError:
            fit_ok = False

        if fit_ok:
            smooth = coefficients[0]
            velocity = coefficients[1]
            acceleration = 2.0 * coefficients[2]
            speed = float(np.linalg.norm(velocity))
            acceleration_magnitude = float(np.linalg.norm(acceleration))
            heading = math.atan2(float(velocity[1]), float(velocity[0]))
        else:
            quality |= QUALITY_SMOOTHING_FAILURE
            smoothing_failed = True
            smooth = coordinates[position]
            velocity = np.asarray([math.nan, math.nan])
            acceleration = np.asarray([math.nan, math.nan])
            speed = math.nan
            acceleration_magnitude = math.nan
            heading = math.nan

        smooth_positions.append(np.asarray(smooth, dtype=float))
        derivative_valid = fit_ok and symmetric
        if derivative_valid and speed > parameters.maximum_speed_mps:
            quality |= QUALITY_SPEED_OUTLIER
        if (
            derivative_valid
            and acceleration_magnitude > parameters.maximum_acceleration_mps2
        ):
            quality |= QUALITY_ACCELERATION_OUTLIER

        if derivative_valid:
            valid_speeds.append(speed)
            valid_accelerations.append(acceleration_magnitude)
            if speed > 0.1:
                valid_longitudinal_accelerations.append(
                    float(np.dot(acceleration, velocity / speed))
                )

        result_rows.append(
            (
                flag,
                sample.frame,
                sample.frame / parameters.fps,
                float(smooth[0]),
                float(smooth[1]),
                _nullable(velocity[0], derivative_valid),
                _nullable(velocity[1], derivative_valid),
                _nullable(speed, derivative_valid),
                _nullable(acceleration[0], derivative_valid),
                _nullable(acceleration[1], derivative_valid),
                _nullable(acceleration_magnitude, derivative_valid),
                _nullable(heading, derivative_valid),
                sample.source_kind,
                float(weights[position]),
                int(derivative_valid),
                int(derivative_valid),
                quality,
            )
        )

    path_length = float(
        np.linalg.norm(np.diff(np.asarray(smooth_positions), axis=0), axis=1).sum()
    )
    speed_array = np.asarray(valid_speeds, dtype=float)
    acceleration_array = np.asarray(valid_accelerations, dtype=float)
    if len(speed_array) and np.any(speed_array > parameters.maximum_speed_mps):
        track_flags |= QUALITY_SPEED_OUTLIER
    if len(acceleration_array) and np.any(
        acceleration_array > parameters.maximum_acceleration_mps2
    ):
        track_flags |= QUALITY_ACCELERATION_OUTLIER
    if smoothing_failed:
        track_flags |= QUALITY_SMOOTHING_FAILURE
    derivative_support = min(1.0, len(valid_accelerations) / 5.0)
    quality_score = (1.0 - interpolation_ratio) * derivative_support
    if track_flags & (QUALITY_SPEED_OUTLIER | QUALITY_ACCELERATION_OUTLIER):
        quality_score *= 0.5
    track_row = (
        flag,
        len(samples),
        int(np.sum(kinds == SOURCE_DETECTED)),
        int(np.sum(kinds != SOURCE_DETECTED)),
        interpolation_ratio,
        len(valid_speeds),
        len(valid_accelerations),
        int(bool(valid_speeds)),
        int(bool(valid_accelerations)),
        None if valid_accelerations else "no_symmetric_smoothing_window",
        (frames[-1] - frames[0]) / parameters.fps,
        path_length,
        float(np.mean(speed_array)) if len(speed_array) else None,
        float(np.median(speed_array)) if len(speed_array) else None,
        float(np.percentile(speed_array, 85)) if len(speed_array) else None,
        float(np.max(speed_array)) if len(speed_array) else None,
        float(np.mean(acceleration_array)) if len(acceleration_array) else None,
        float(np.max(acceleration_array)) if len(acceleration_array) else None,
        min(valid_longitudinal_accelerations)
        if valid_longitudinal_accelerations
        else None,
        max(0.0, quality_score),
        track_flags,
    )
    return result_rows, track_row


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS kinematics_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            source_table TEXT NOT NULL DEFAULT 'carlist1',
            source_rows INTEGER NOT NULL,
            source_vehicles INTEGER NOT NULL,
            fps REAL NOT NULL,
            grid_meters REAL NOT NULL,
            smoothing_method TEXT NOT NULL,
            window_frames INTEGER NOT NULL,
            polynomial_order INTEGER NOT NULL,
            derivative_method TEXT NOT NULL,
            parameters_json TEXT NOT NULL,
            source_signature TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('running','complete','failed'))
        );

        CREATE TABLE IF NOT EXISTS kinematics_tracks (
            run_id INTEGER NOT NULL,
            flag INTEGER NOT NULL,
            total_points INTEGER NOT NULL,
            detected_points INTEGER NOT NULL,
            interpolated_points INTEGER NOT NULL,
            interpolation_ratio REAL NOT NULL,
            speed_points INTEGER NOT NULL,
            acceleration_points INTEGER NOT NULL,
            speed_usable INTEGER NOT NULL,
            acceleration_usable INTEGER NOT NULL,
            unusable_reason TEXT,
            duration_seconds REAL,
            smoothed_distance_m REAL,
            mean_speed_mps REAL,
            median_speed_mps REAL,
            p85_speed_mps REAL,
            maximum_speed_mps REAL,
            mean_acceleration_mps2 REAL,
            maximum_acceleration_mps2 REAL,
            minimum_longitudinal_acceleration_mps2 REAL,
            quality_score REAL,
            quality_flags INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (run_id,flag),
            FOREIGN KEY (run_id) REFERENCES kinematics_runs(run_id)
        );

        CREATE TABLE IF NOT EXISTS kinematics_samples (
            run_id INTEGER NOT NULL,
            flag INTEGER NOT NULL,
            id INTEGER NOT NULL,
            time_seconds REAL NOT NULL,
            x_smooth_m REAL,
            y_smooth_m REAL,
            vx_mps REAL,
            vy_mps REAL,
            speed_mps REAL,
            ax_mps2 REAL,
            ay_mps2 REAL,
            acceleration_mps2 REAL,
            heading_rad REAL,
            source_kind INTEGER NOT NULL,
            position_weight REAL NOT NULL,
            speed_valid INTEGER NOT NULL DEFAULT 0,
            acceleration_valid INTEGER NOT NULL DEFAULT 0,
            quality_flags INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (run_id,flag,id),
            FOREIGN KEY (run_id,flag)
                REFERENCES kinematics_tracks(run_id,flag)
        );

        CREATE INDEX IF NOT EXISTS kinematics_samples_frame
            ON kinematics_samples(run_id,id);
        CREATE INDEX IF NOT EXISTS kinematics_samples_valid
            ON kinematics_samples(run_id,speed_valid,acceleration_valid);
        """
    )
    connection.execute("DROP VIEW IF EXISTS current_kinematics_samples")
    connection.execute(
        "CREATE VIEW current_kinematics_samples AS "
        "SELECT s.* FROM kinematics_samples AS s "
        "JOIN (SELECT MAX(run_id) AS run_id FROM kinematics_runs "
        "WHERE status='complete') AS r ON r.run_id=s.run_id"
    )
    connection.execute("DROP VIEW IF EXISTS current_kinematics_tracks")
    connection.execute(
        "CREATE VIEW current_kinematics_tracks AS "
        "SELECT t.* FROM kinematics_tracks AS t "
        "JOIN (SELECT MAX(run_id) AS run_id FROM kinematics_runs "
        "WHERE status='complete') AS r ON r.run_id=t.run_id"
    )


def calculate_kinematics(
    database: Path,
    *,
    window_frames: int = 7,
    interpolated_weight: float = 0.25,
    maximum_speed_mps: float = 30.0,
    maximum_acceleration_mps2: float = 10.0,
) -> dict[str, object]:
    samples, fps, grid_meters, signature = read_source(database)
    parameters = KinematicsParameters(
        fps=fps,
        grid_meters=grid_meters,
        window_frames=window_frames,
        interpolated_weight=interpolated_weight,
        maximum_speed_mps=maximum_speed_mps,
        maximum_acceleration_mps2=maximum_acceleration_mps2,
    )
    parameters.validate()

    sample_rows: list[tuple[object, ...]] = []
    track_rows: list[tuple[object, ...]] = []
    for track in group_samples(samples):
        calculated_samples, calculated_track = calculate_track(track, parameters)
        sample_rows.extend(calculated_samples)
        track_rows.append(calculated_track)

    parameter_values = {
        "interpolated_weight": interpolated_weight,
        "maximum_speed_mps": maximum_speed_mps,
        "maximum_acceleration_mps2": maximum_acceleration_mps2,
        "edge_policy": "NULL unless a symmetric local window is available",
        "source_kind": {
            "0": "detected",
            "1": "tracker interpolation",
            "2": "verify interpolation",
        },
        "quality_flags": {
            "1": "tracker interpolation",
            "2": "verify interpolation",
            "4": "short track; reduced smoothing window",
            "8": "interpolation ratio > 25%",
            "16": "interpolation ratio > 50%",
            "32": "edge derivative unavailable",
            "64": "speed threshold exceeded",
            "128": "acceleration threshold exceeded",
            "256": "smoothing failure",
            "512": "coordinate error",
        },
    }

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        create_schema(connection)
        cursor = connection.execute(
            "INSERT INTO kinematics_runs "
            "(source_table,source_rows,source_vehicles,fps,grid_meters,"
            "smoothing_method,window_frames,polynomial_order,derivative_method,"
            "parameters_json,source_signature,status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,'complete')",
            (
                "carlist1",
                len(samples),
                len(track_rows),
                fps,
                grid_meters,
                "weighted_local_polynomial",
                window_frames,
                2,
                "analytic_first_and_second_derivative",
                json.dumps(parameter_values, ensure_ascii=False, sort_keys=True),
                signature,
            ),
        )
        run_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO kinematics_tracks VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(run_id,) + row for row in track_rows],
        )
        connection.executemany(
            "INSERT INTO kinematics_samples VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(run_id,) + row for row in sample_rows],
        )

    usable_speed = sum(int(row[7]) for row in track_rows)
    usable_acceleration = sum(int(row[8]) for row in track_rows)
    return {
        "run_id": run_id,
        "source_rows": len(samples),
        "vehicles": len(track_rows),
        "sample_rows": len(sample_rows),
        "speed_usable_vehicles": usable_speed,
        "acceleration_usable_vehicles": usable_acceleration,
        "fps": fps,
        "grid_meters": grid_meters,
        "source_signature": signature,
    }


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--json", type=Path, help="案例 JSON")
    source.add_argument("--database", type=Path, help="直接指定 SQLite DB")
    parser.add_argument("--window-frames", type=int, default=7)
    parser.add_argument("--interpolated-weight", type=float, default=0.25)
    parser.add_argument("--maximum-speed-mps", type=float, default=30.0)
    parser.add_argument("--maximum-acceleration-mps2", type=float, default=10.0)
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    try:
        if arguments.database is not None:
            database = arguments.database
        else:
            database = load_ini(arguments.json).database
        result = calculate_kinematics(
            database,
            window_frames=arguments.window_frames,
            interpolated_weight=arguments.interpolated_weight,
            maximum_speed_mps=arguments.maximum_speed_mps,
            maximum_acceleration_mps2=arguments.maximum_acceleration_mps2,
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"kinematics 失敗: {error}")
        return 1
    print(
        "kinematics 完成: "
        f"run_id={result['run_id']}，vehicles={result['vehicles']}，"
        f"rows={result['sample_rows']}，"
        f"speed usable={result['speed_usable_vehicles']}，"
        f"acceleration usable={result['acceleration_usable_vehicles']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
