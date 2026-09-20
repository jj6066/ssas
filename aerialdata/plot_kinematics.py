#!/usr/bin/env python3
"""Plot smooth speed and longitudinal-acceleration curves for one stable ID."""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3

import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import numpy as np

from geocord import load_ini


def cubic_hermite_curve(
    time: np.ndarray,
    values: np.ndarray,
    *,
    points_per_interval: int = 12,
) -> tuple[np.ndarray, np.ndarray]:
    """Return a C1-continuous curve through ordered samples without SciPy."""
    if len(time) < 3 or len(time) != len(values):
        raise ValueError("平滑曲線至少需要 3 個等長的時間與數值樣本")
    if np.any(np.diff(time) <= 0.0):
        raise ValueError("時間必須嚴格遞增")
    slopes = np.gradient(values, time)
    curve_time: list[np.ndarray] = []
    curve_values: list[np.ndarray] = []
    for index in range(len(time) - 1):
        interval = time[index + 1] - time[index]
        fraction = np.linspace(
            0.0, 1.0, points_per_interval, endpoint=False, dtype=float
        )
        f2 = fraction * fraction
        f3 = f2 * fraction
        h00 = 2.0 * f3 - 3.0 * f2 + 1.0
        h10 = f3 - 2.0 * f2 + fraction
        h01 = -2.0 * f3 + 3.0 * f2
        h11 = f3 - f2
        curve_time.append(time[index] + fraction * interval)
        curve_values.append(
            h00 * values[index]
            + h10 * interval * slopes[index]
            + h01 * values[index + 1]
            + h11 * interval * slopes[index + 1]
        )
    curve_time.append(time[-1:])
    curve_values.append(values[-1:])
    return np.concatenate(curve_time), np.concatenate(curve_values)


def video_time_label(seconds: float, _position: float | None = None) -> str:
    total_seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, second = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{second:02d}"
    return f"{minutes:02d}:{second:02d}"


def read_vehicle(database: Path, stable_id: int) -> dict[str, np.ndarray]:
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT id,time_seconds,speed_mps,vx_mps,vy_mps,ax_mps2,ay_mps2,"
            "source_kind,quality_flags FROM current_kinematics_samples "
            "WHERE flag=? AND speed_valid=1 ORDER BY id",
            (stable_id,),
        ).fetchall()
    if len(rows) < 3:
        raise ValueError(f"stable ID {stable_id} 沒有足夠的有效運動學資料")
    data = np.asarray(rows, dtype=float)
    speed = data[:, 2]
    longitudinal_acceleration = np.zeros_like(speed)
    moving = speed > 0.1
    longitudinal_acceleration[moving] = (
        data[moving, 5] * data[moving, 3]
        + data[moving, 6] * data[moving, 4]
    ) / speed[moving]
    return {
        "frame": data[:, 0],
        "time": data[:, 1],
        "speed_kph": speed * 3.6,
        "longitudinal_acceleration": longitudinal_acceleration,
        "source_kind": data[:, 7].astype(int),
        "quality_flags": data[:, 8].astype(int),
    }


def plot_vehicle(
    database: Path,
    stable_id: int,
    output: Path,
    *,
    title: str | None = None,
) -> Path:
    data = read_vehicle(database, stable_id)
    dense_time, dense_speed = cubic_hermite_curve(data["time"], data["speed_kph"])
    _, dense_acceleration = cubic_hermite_curve(
        data["time"], data["longitudinal_acceleration"]
    )
    dense_speed = np.maximum(dense_speed, 0.0)

    figure, (speed_axis, acceleration_axis) = plt.subplots(
        2,
        1,
        figsize=(14, 8),
        sharex=True,
        gridspec_kw={"height_ratios": (1.05, 1.0)},
        constrained_layout=True,
    )
    figure.suptitle(
        title or f"Normalized Stable ID {stable_id} — Speed and Longitudinal Acceleration",
        fontsize=16,
        fontweight="bold",
    )

    speed_axis.plot(
        dense_time,
        dense_speed,
        color="#1769aa",
        linewidth=2.2,
        antialiased=True,
        label="Smoothed speed",
    )
    speed_axis.set_ylabel("Speed (km/h)")
    speed_axis.set_ylim(bottom=0.0)
    speed_axis.grid(True, color="#d7dde5", linewidth=0.7, alpha=0.8)
    speed_axis.legend(loc="upper left", frameon=False)

    acceleration_axis.axhline(0.0, color="#333333", linewidth=0.9)
    acceleration_axis.plot(
        dense_time,
        dense_acceleration,
        color="#6c4ab6",
        linewidth=1.9,
        antialiased=True,
        label="Longitudinal acceleration",
    )
    acceleration_axis.fill_between(
        dense_time,
        0.0,
        dense_acceleration,
        where=dense_acceleration >= 0.0,
        color="#2ca25f",
        alpha=0.24,
        interpolate=True,
        label="Acceleration",
    )
    acceleration_axis.fill_between(
        dense_time,
        0.0,
        dense_acceleration,
        where=dense_acceleration < 0.0,
        color="#de2d26",
        alpha=0.24,
        interpolate=True,
        label="Deceleration",
    )
    acceleration_axis.set_ylabel("Acceleration (m/s²)")
    acceleration_axis.set_xlabel("Actual elapsed video time (MM:SS)")
    acceleration_axis.grid(True, color="#d7dde5", linewidth=0.7, alpha=0.8)
    acceleration_axis.legend(loc="upper left", ncol=3, frameon=False)
    acceleration_axis.xaxis.set_major_formatter(FuncFormatter(video_time_label))

    interpolated = data["source_kind"] != 0
    for axis in (speed_axis, acceleration_axis):
        for time in data["time"][interpolated]:
            axis.axvspan(
                time - 0.5 / 3.75,
                time + 0.5 / 3.75,
                color="#f6c85f",
                alpha=0.16,
                linewidth=0,
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output, dpi=180, facecolor="white")
    plt.close(figure)
    return output


def normalized_id_for_raw(database: Path, raw_id: int) -> int:
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT DISTINCT flag FROM carlist1_id_map "
            "WHERE raw_flag=? AND flag IS NOT NULL ORDER BY flag",
            (raw_id,),
        ).fetchall()
    normalized_ids = [int(row[0]) for row in rows]
    if not normalized_ids:
        raise ValueError(f"raw stable ID {raw_id} 沒有通過 verify 或沒有對應 ID")
    if len(normalized_ids) > 1:
        raise ValueError(
            f"raw stable ID {raw_id} 對應多個 normalized ID: {normalized_ids}"
        )
    return normalized_ids[0]


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--json", type=Path, help="案例 JSON")
    source.add_argument("--database", type=Path, help="直接指定 SQLite DB")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--id", type=int, help="carlist1 normalized stable ID")
    target.add_argument("--raw-id", type=int, help="carlist raw stable ID")
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    try:
        database = (
            arguments.database
            if arguments.database is not None
            else load_ini(arguments.json).database
        )
        if arguments.raw_id is not None:
            stable_id = normalized_id_for_raw(database, arguments.raw_id)
            title = (
                f"Raw Stable ID {arguments.raw_id} (Normalized ID {stable_id}) "
                "— Speed and Longitudinal Acceleration"
            )
        else:
            stable_id = arguments.id
            title = None
        output = plot_vehicle(database, stable_id, arguments.output, title=title)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"繪圖失敗: {error}")
        return 1
    print(f"繪圖完成: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
