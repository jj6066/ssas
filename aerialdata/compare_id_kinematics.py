#!/usr/bin/env python3
"""Compare kinematics.py and SUMO built-in speed/acceleration for one ID."""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
import sqlite3
import sys
from typing import Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from replaytrajectory import import_traci, infer_step_length, read_timesteps


def read_kinematics(
    database: Path, stable_id: int, run_id: int | None
) -> tuple[int, dict[int, dict[str, float | None]]]:
    with sqlite3.connect(database) as connection:
        if run_id is None:
            row = connection.execute(
                "SELECT MAX(run_id) FROM kinematics_runs WHERE status='complete'"
            ).fetchone()
            run_id = int(row[0]) if row and row[0] is not None else 0
        if run_id <= 0:
            raise ValueError("找不到完成的 kinematics run")
        rows = connection.execute(
            "SELECT id,time_seconds,speed_mps,vx_mps,vy_mps,ax_mps2,ay_mps2,"
            "acceleration_mps2,speed_valid,acceleration_valid "
            "FROM kinematics_samples WHERE run_id=? AND flag=? ORDER BY id",
            (run_id, stable_id),
        ).fetchall()
    if not rows:
        raise ValueError(f"kinematics run {run_id} 沒有 ID {stable_id}")
    result = {}
    for frame, time_value, speed, vx, vy, ax, ay, magnitude, speed_valid, accel_valid in rows:
        longitudinal = None
        if accel_valid and None not in (speed, vx, vy, ax, ay) and float(speed) > 0.1:
            longitudinal = (float(vx) * float(ax) + float(vy) * float(ay)) / float(speed)
        result[int(frame)] = {
            "time": float(time_value),
            "speed": float(speed) if speed_valid and speed is not None else None,
            "acceleration": longitudinal,
            "acceleration_magnitude": (
                float(magnitude) if accel_valid and magnitude is not None else None
            ),
        }
    return run_id, result


def save_plot(
    output: Path,
    rows: list[dict[str, float | int | None]],
    *,
    field_kinematics: str,
    field_sumo: str,
    ylabel: str,
    title: str,
) -> None:
    times = [float(row["time_s"]) for row in rows]
    relative = [value - times[0] for value in times]
    kinematics = [row[field_kinematics] for row in rows]
    sumo = [row[field_sumo] for row in rows]
    figure, axis = plt.subplots(figsize=(12, 5.5), constrained_layout=True)
    axis.plot(relative, kinematics, label="kinematics.py (local quadratic)", linewidth=1.8)
    axis.plot(
        relative,
        sumo,
        label="SUMO built-in (free simulation)",
        linewidth=1.25,
        alpha=0.85,
    )
    axis.axhline(0.0, color="black", linewidth=0.6, alpha=0.4)
    axis.set_xlabel(f"Time since ID appearance (s), absolute start={times[0]:.3f}s")
    axis.set_ylabel(ylabel)
    axis.set_title(title)
    axis.grid(True, alpha=0.25)
    axis.legend()
    figure.savefig(output, dpi=160)
    plt.close(figure)


def simulate_sumo_vehicle(
    network: Path,
    initial_state,
    *,
    step_length: float,
    maximum_samples: int,
) -> list[tuple[float, float]]:
    """Let SUMO calculate speed/acceleration without trajectory speed commands."""
    traci = import_traci()
    command = [
        "sumo",
        "--net-file",
        str(network.resolve()),
        "--step-length",
        f"{step_length:.9f}",
        "--no-step-log",
        "true",
        "--no-warnings",
        "true",
        "--time-to-teleport",
        "-1",
    ]
    traci.start(command)
    values: list[tuple[float, float]] = []
    try:
        route_id = "id_kinematics_analysis"
        traci.route.add(route_id, [initial_state.edge_id])
        traci.vehicle.add(
            initial_state.vehicle_id,
            route_id,
            typeID="DEFAULT_VEHTYPE",
            depart="now",
            departLane=str(initial_state.lane_index),
            departPos=str(initial_state.lane_position),
            departSpeed=str(initial_state.speed),
        )
        for _ in range(maximum_samples):
            traci.simulationStep()
            if initial_state.vehicle_id not in traci.vehicle.getIDList():
                break
            values.append(
                (
                    float(traci.vehicle.getSpeed(initial_state.vehicle_id)),
                    float(traci.vehicle.getAcceleration(initial_state.vehicle_id)),
                )
            )
    finally:
        traci.close()
    return values


def compare(
    database: Path,
    network: Path,
    trajectory: Path,
    output_directory: Path,
    *,
    stable_id: int,
    run_id: int | None,
) -> dict[str, object]:
    selected_run, kinematics = read_kinematics(database, stable_id, run_id)
    timesteps = read_timesteps(trajectory)
    vehicle_id = f"veh_{stable_id}"
    target_timesteps = [
        timestep
        for timestep in timesteps
        if any(state.vehicle_id == vehicle_id for state in timestep.vehicles)
    ]
    if not target_timesteps:
        raise ValueError(f"FCD 沒有 {vehicle_id}")

    step_length = infer_step_length(timesteps)
    initial_state = next(
        state
        for state in target_timesteps[0].vehicles
        if state.vehicle_id == vehicle_id
    )
    sumo_values = simulate_sumo_vehicle(
        network,
        initial_state,
        step_length=step_length,
        maximum_samples=len(target_timesteps),
    )

    frames = sorted(kinematics)
    if not frames:
        raise RuntimeError("kinematics 沒有可輸出的 frame")
    rows = []
    for sample_index, frame in enumerate(frames):
        values = kinematics[frame]
        if sample_index < len(sumo_values):
            sumo_speed, sumo_acceleration = sumo_values[sample_index]
        else:
            sumo_speed, sumo_acceleration = None, None
        rows.append(
            {
                "frame": frame,
                "time_s": values["time"],
                "kinematics_speed_mps": values["speed"],
                "kinematics_speed_kmh": (
                    float(values["speed"]) * 3.6
                    if values["speed"] is not None
                    else None
                ),
                "kinematics_longitudinal_acceleration_mps2": values["acceleration"],
                "kinematics_acceleration_magnitude_mps2": values["acceleration_magnitude"],
                "sumo_speed_mps": sumo_speed,
                "sumo_speed_kmh": sumo_speed * 3.6 if sumo_speed is not None else None,
                "sumo_acceleration_mps2": sumo_acceleration,
            }
        )

    output_directory.mkdir(parents=True, exist_ok=True)
    csv_path = output_directory / f"id{stable_id}_kinematics_vs_sumo_calculated.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    speed_plot = output_directory / f"id{stable_id}_speed_calculated.png"
    acceleration_plot = output_directory / f"id{stable_id}_acceleration_calculated.png"
    save_plot(
        speed_plot,
        rows,
        field_kinematics="kinematics_speed_mps",
        field_sumo="sumo_speed_mps",
        ylabel="Speed (m/s)",
        title=f"ID {stable_id}: measured speed vs SUMO free simulation",
    )
    save_plot(
        acceleration_plot,
        rows,
        field_kinematics="kinematics_longitudinal_acceleration_mps2",
        field_sumo="sumo_acceleration_mps2",
        ylabel="Longitudinal acceleration (m/s²)",
        title=f"ID {stable_id}: measured acceleration vs SUMO free simulation",
    )
    return {
        "run_id": selected_run,
        "rows": len(rows),
        "sumo_rows": len(sumo_values),
        "csv": csv_path,
        "speed_plot": speed_plot,
        "acceleration_plot": acceleration_plot,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--network", type=Path, required=True)
    parser.add_argument("--trajectory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--id", type=int, required=True, dest="stable_id")
    parser.add_argument("--run-id", type=int)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        result = compare(
            arguments.database,
            arguments.network,
            arguments.trajectory,
            arguments.output_directory,
            stable_id=arguments.stable_id,
            run_id=arguments.run_id,
        )
    except (FileNotFoundError, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(
        f"kinematics run={result['run_id']}，觀測 samples={result['rows']}，"
        f"SUMO 自由模擬 samples={result['sumo_rows']}"
    )
    print(f"CSV: {result['csv']}")
    print(f"速度圖: {result['speed_plot']}")
    print(f"加速度圖: {result['acceleration_plot']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
