#!/usr/bin/env python3
"""Replay SUMO FCD observations exactly with TraCI moveToXY."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import colorsys
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Callable, Iterator, Sequence
import xml.etree.ElementTree as ET


def import_traci():
    try:
        import traci  # type: ignore[import-not-found]

        return traci
    except ImportError:
        sumo_home = os.environ.get("SUMO_HOME")
        candidates = []
        if sumo_home:
            candidates.append(Path(sumo_home) / "tools")
        candidates.append(Path("/usr/share/sumo/tools"))
        for candidate in candidates:
            if candidate.is_dir():
                sys.path.append(str(candidate))
                try:
                    import traci  # type: ignore[import-not-found]

                    return traci
                except ImportError:
                    continue
        raise RuntimeError(
            "找不到 SUMO TraCI Python module；請設定 SUMO_HOME 或安裝 SUMO tools"
        )


@dataclass(frozen=True)
class VehicleState:
    vehicle_id: str
    x: float
    y: float
    angle: float
    vehicle_type: str
    speed: float
    lane_id: str
    lane_index: int
    edge_id: str
    lane_position: float


@dataclass(frozen=True)
class Timestep:
    time: float
    vehicles: tuple[VehicleState, ...]


TYPE_PROPERTIES = {
    "passenger": ("passenger", 4.5, 1.8),
    "motorcycle": ("motorcycle", 2.1, 0.8),
    "bus": ("bus", 12.0, 2.5),
    "truck": ("truck", 8.0, 2.5),
}


def parse_xrandr_screen_geometry(output: str) -> tuple[int, int, int, int] | None:
    """Return width, height, x and y for the primary X11 display."""
    for line in output.splitlines():
        if " connected primary " not in line:
            continue
        match = re.search(r"\b(\d+)x(\d+)([+-]\d+)([+-]\d+)\b", line)
        if match is not None:
            width, height, x, y = (int(value) for value in match.groups())
            if width > 0 and height > 0:
                return width, height, x, y

    # Single-display setups may not mark an output as primary. In that case,
    # use the complete desktop geometry.
    match = re.search(r"\bcurrent\s+(\d+)\s+x\s+(\d+)\b", output)
    if match is None:
        return None
    width, height = (int(value) for value in match.groups())
    return (width, height, 0, 0) if width > 0 and height > 0 else None


def detect_screen_geometry() -> tuple[int, int, int, int] | None:
    """Detect the primary X11 display without requiring a window-manager tool."""
    if not os.environ.get("DISPLAY") or shutil.which("xrandr") is None:
        return None
    try:
        result = subprocess.run(
            ["xrandr", "--current"],
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return parse_xrandr_screen_geometry(result.stdout)


def parse_lane(lane_id: str) -> tuple[str, int]:
    edge_id, separator, index_text = lane_id.rpartition("_")
    if not separator or not edge_id:
        raise ValueError(f"無法由 lane ID 解析 edge/index: {lane_id}")
    try:
        lane_index = int(index_text)
    except ValueError as exc:
        raise ValueError(f"lane index 不是整數: {lane_id}") from exc
    return edge_id, lane_index


def read_timesteps(trajectory: Path) -> list[Timestep]:
    if not trajectory.is_file():
        raise FileNotFoundError(f"找不到 FCD trajectory: {trajectory}")
    timesteps = []
    for _, element in ET.iterparse(trajectory, events=("end",)):
        if element.tag != "timestep":
            continue
        time_value = float(element.attrib["time"])
        vehicles = []
        for vehicle in element.findall("vehicle"):
            lane_id = vehicle.attrib["lane"]
            edge_id, lane_index = parse_lane(lane_id)
            vehicles.append(
                VehicleState(
                    vehicle_id=vehicle.attrib["id"],
                    x=float(vehicle.attrib["x"]),
                    y=float(vehicle.attrib["y"]),
                    angle=float(vehicle.attrib.get("angle", "0")),
                    vehicle_type=vehicle.attrib.get("type", "passenger"),
                    speed=float(vehicle.attrib.get("speed", "0")),
                    lane_id=lane_id,
                    lane_index=lane_index,
                    edge_id=edge_id,
                    lane_position=float(vehicle.attrib.get("pos", "0")),
                )
            )
        timesteps.append(Timestep(time=time_value, vehicles=tuple(vehicles)))
        element.clear()
    if not timesteps:
        raise ValueError(f"FCD trajectory 沒有 timestep: {trajectory}")
    for previous, current in zip(timesteps, timesteps[1:]):
        if current.time <= previous.time:
            raise ValueError("FCD timestep 必須嚴格遞增")
    return timesteps


def infer_step_length(timesteps: Sequence[Timestep]) -> float:
    if len(timesteps) < 2:
        raise ValueError("至少需要兩個 timestep 才能推導 step length")
    differences = [
        current.time - previous.time
        for previous, current in zip(timesteps[:20], timesteps[1:21])
    ]
    differences.sort()
    step_length = differences[len(differences) // 2]
    if step_length <= 0:
        raise ValueError(f"無效的 step length: {step_length}")
    return step_length


def select_timesteps(
    timesteps: Sequence[Timestep],
    *,
    begin: float | None,
    end: float | None,
    max_steps: int | None,
) -> list[Timestep]:
    selected = [
        timestep
        for timestep in timesteps
        if (begin is None or timestep.time >= begin - 1e-9)
        and (end is None or timestep.time <= end + 1e-9)
    ]
    if max_steps is not None:
        selected = selected[:max_steps]
    if not selected:
        raise ValueError("指定的時間範圍沒有 trajectory timestep")
    return selected


def deterministic_color(vehicle_id: str) -> tuple[int, int, int, int]:
    try:
        numeric_id = int(vehicle_id.rsplit("_", 1)[-1])
    except ValueError:
        numeric_id = sum(ord(character) for character in vehicle_id)
    hue = (numeric_id * 0.618033988749895) % 1.0
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.8, 1.0)
    return round(red * 255), round(green * 255), round(blue * 255), 255


def stable_id_label(vehicle_id: str) -> str:
    prefix = "veh_"
    return vehicle_id[len(prefix) :] if vehicle_id.startswith(prefix) else vehicle_id


def ensure_vehicle_type(traci, vehicle_type: str, known_types: set[str]) -> str:
    if vehicle_type in known_types:
        return vehicle_type
    traci.vehicletype.copy("DEFAULT_VEHTYPE", vehicle_type)
    vehicle_class, length, width = TYPE_PROPERTIES.get(
        vehicle_type, ("passenger", 4.5, 1.8)
    )
    traci.vehicletype.setVehicleClass(vehicle_type, vehicle_class)
    traci.vehicletype.setLength(vehicle_type, length)
    traci.vehicletype.setWidth(vehicle_type, width)
    traci.vehicletype.setMaxSpeed(vehicle_type, 70.0)
    known_types.add(vehicle_type)
    return vehicle_type


def ensure_route(traci, edge_id: str, known_routes: set[str]) -> str:
    route_id = f"replay_{edge_id}"
    if route_id not in known_routes:
        traci.route.add(route_id, [edge_id])
        known_routes.add(route_id)
    return route_id


def force_position(traci, state: VehicleState, *, match_threshold: float) -> None:
    traci.vehicle.moveToXY(
        state.vehicle_id,
        state.edge_id,
        state.lane_index,
        state.x,
        state.y,
        state.angle,
        keepRoute=2,
        matchThreshold=match_threshold,
    )


def add_vehicle(
    traci,
    state: VehicleState,
    *,
    known_routes: set[str],
    known_types: set[str],
    match_threshold: float,
) -> None:
    route_id = ensure_route(traci, state.edge_id, known_routes)
    type_id = ensure_vehicle_type(traci, state.vehicle_type, known_types)
    traci.vehicle.add(
        state.vehicle_id,
        route_id,
        typeID=type_id,
        depart="now",
        departLane=str(state.lane_index),
        departPos=str(state.lane_position),
        departSpeed=str(state.speed),
    )
    force_position(traci, state, match_threshold=match_threshold)
    traci.vehicle.setSpeedMode(state.vehicle_id, 0)
    traci.vehicle.setLaneChangeMode(state.vehicle_id, 0)
    traci.vehicle.setColor(state.vehicle_id, deterministic_color(state.vehicle_id))
    traci.vehicle.setParameter(
        state.vehicle_id, "stable_id", stable_id_label(state.vehicle_id)
    )
    traci.vehicle.setSpeed(state.vehicle_id, state.speed)


def polyline_midpoint(
    shape: Sequence[tuple[float, float]],
) -> tuple[float, float, float]:
    return polyline_position(shape, polyline_length(shape) / 2.0)


def polyline_length(shape: Sequence[tuple[float, float]]) -> float:
    return sum(
        math.hypot(x2 - x1, y2 - y1)
        for (x1, y1), (x2, y2) in zip(shape, shape[1:])
    )


def polyline_position(
    shape: Sequence[tuple[float, float]], position: float
) -> tuple[float, float, float]:
    segments = []
    total_length = 0.0
    for (x1, y1), (x2, y2) in zip(shape, shape[1:]):
        length = math.hypot(x2 - x1, y2 - y1)
        if length > 0:
            segments.append((x1, y1, x2, y2, length))
            total_length += length
    if not segments:
        raise ValueError("SUMO lane shape 沒有有效線段")
    target = max(0.0, min(position, total_length))
    traversed = 0.0
    for x1, y1, x2, y2, length in segments:
        if traversed + length >= target:
            fraction = (target - traversed) / length
            x = x1 + fraction * (x2 - x1)
            y = y1 + fraction * (y2 - y1)
            angle = math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360.0
            return x, y, angle
        traversed += length
    x1, y1, x2, y2, _ = segments[-1]
    return x2, y2, math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360.0


def replay(
    network: Path,
    timesteps: Sequence[Timestep],
    *,
    step_length: float,
    gui: bool,
    gui_settings: Path | None,
    maximize_window: bool,
    delay: float,
    match_threshold: float,
    fcd_output: Path | None,
    verbose: bool,
    sample_callback: Callable[[Timestep, Any], None] | None = None,
) -> dict[str, float | int | str]:
    traci = import_traci()
    binary = "sumo-gui" if gui else "sumo"
    command = [
        binary,
        "--net-file",
        str(network.resolve()),
        "--begin",
        f"{timesteps[0].time:.6f}",
        "--step-length",
        f"{step_length:.9f}",
        "--collision.action",
        "none",
        "--time-to-teleport",
        "-1",
        "--no-step-log",
        "true",
        "--no-warnings",
        "true",
    ]
    if gui:
        command.extend(["--start", "--delay", f"{delay:.3f}"])
        if maximize_window:
            screen_geometry = detect_screen_geometry()
            if screen_geometry is not None:
                width, height, x, y = screen_geometry
                command.extend(
                    [
                        "--window-pos",
                        f"{x},{y}",
                        "--window-size",
                        f"{width},{height}",
                    ]
                )
        if gui_settings is not None:
            command.extend(["--gui-settings-file", str(gui_settings.resolve())])
    if fcd_output is not None:
        fcd_output.parent.mkdir(parents=True, exist_ok=True)
        command.extend(
            [
                "--fcd-output",
                str(fcd_output.resolve()),
                "--precision",
                "3",
            ]
        )

    started = time.monotonic()
    traci.start(command)
    active: set[str] = set()
    known_routes: set[str] = set()
    known_types: set[str] = set()
    safe_positions: dict[str, tuple[float, float, float]] = {}
    lane_shapes: dict[str, tuple[tuple[float, float], ...]] = {}
    # Headless FCD validation and metric callbacks require SUMO to expose the
    # externally commanded speed/acceleration for the just-finished step.
    # Callbacks that need leader/follower ordering must reconstruct it from the
    # returned TraCI lane-position snapshot because moveToXY bypasses normal
    # car-following movement and may leave SUMO's internal lane order stale.
    preserve_output_speed = (fcd_output is not None or sample_callback is not None) and not gui
    added_count = 0
    removed_count = 0
    try:
        if gui:
            try:
                traci.gui.setBoundary("View #0", -2.0, -2.0, 29.5, 77.5)
                traci.gui.setSchema("View #0", "songshan13_ids")
            except traci.TraCIException:
                pass

        for step_index, timestep in enumerate(timesteps):
            states = {state.vehicle_id: state for state in timestep.vehicles}
            target_ids = set(states)
            for vehicle_id in sorted(active - target_ids):
                if vehicle_id in traci.vehicle.getIDList():
                    traci.vehicle.remove(vehicle_id)
                active.remove(vehicle_id)
                removed_count += 1

            for vehicle_id in sorted(target_ids - active):
                add_vehicle(
                    traci,
                    states[vehicle_id],
                    known_routes=known_routes,
                    known_types=known_types,
                    match_threshold=match_threshold,
                )
                active.add(vehicle_id)
                added_count += 1

            if preserve_output_speed:
                # Headless validation only: use an interior point during the
                # movement phase so SUMO records the requested speed without
                # removing a vehicle near an edge end. It is replaced before
                # output and is never used by the normal GUI replay.
                for state in timestep.vehicles:
                    safe = safe_positions.get(state.lane_id)
                    if safe is None:
                        safe = polyline_midpoint(traci.lane.getShape(state.lane_id))
                        safe_positions[state.lane_id] = safe
                    safe_x, safe_y, safe_angle = safe
                    traci.vehicle.moveToXY(
                        state.vehicle_id,
                        state.edge_id,
                        state.lane_index,
                        safe_x,
                        safe_y,
                        safe_angle,
                        keepRoute=2,
                        matchThreshold=match_threshold,
                    )
                    traci.vehicle.setSpeed(state.vehicle_id, state.speed)
            else:
                # Visible replay: retain the previous observed position during
                # SUMO's movement phase. Only guard positions within 0.5 m of
                # an edge end, where SUMO may remove a zero-speed vehicle as
                # arrived before the next moveToXY command.
                for state in timestep.vehicles:
                    shape = lane_shapes.get(state.lane_id)
                    if shape is None:
                        shape = tuple(traci.lane.getShape(state.lane_id))
                        lane_shapes[state.lane_id] = shape
                    length = polyline_length(shape)
                    guard_position = max(0.5, min(state.lane_position, length - 0.5))
                    if abs(guard_position - state.lane_position) > 1e-9:
                        guard_x, guard_y, guard_angle = polyline_position(
                            shape, guard_position
                        )
                        traci.vehicle.moveToXY(
                            state.vehicle_id,
                            state.edge_id,
                            state.lane_index,
                            guard_x,
                            guard_y,
                            guard_angle,
                            keepRoute=2,
                            matchThreshold=match_threshold,
                        )
                    traci.vehicle.setSpeed(state.vehicle_id, 0.0)

            traci.simulation.executeMove()
            present = set(traci.vehicle.getIDList())
            missing = target_ids - present
            if missing:
                raise RuntimeError(
                    "SUMO 在 replay step 前移除了車輛: "
                    + ", ".join(sorted(missing)[:10])
                )

            for state in timestep.vehicles:
                force_position(traci, state, match_threshold=match_threshold)
                traci.vehicle.setSpeed(state.vehicle_id, state.speed)

            traci.simulationStep()
            if sample_callback is not None:
                sample_callback(timestep, traci)

            if verbose and (step_index == 0 or (step_index + 1) % 500 == 0):
                print(
                    f"\rReplay {step_index + 1}/{len(timesteps)} "
                    f"t={timestep.time:.3f}s vehicles={len(target_ids)}",
                    end="",
                    flush=True,
                )
    finally:
        traci.close()
        if verbose:
            print()

    return {
        "steps": len(timesteps),
        "first_time": timesteps[0].time,
        "last_time": timesteps[-1].time,
        "step_length": step_length,
        "vehicles_added": added_count,
        "vehicles_removed": removed_count,
        "elapsed_seconds": time.monotonic() - started,
        "binary": binary,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="以 TraCI moveToXY 精確重播 SUMO FCD trajectory"
    )
    parser.add_argument("--network", type=Path, required=True, help="SUMO net.xml")
    parser.add_argument("--trajectory", type=Path, required=True, help="SUMO FCD XML")
    parser.add_argument("--gui", action="store_true", help="使用 sumo-gui 顯示重播")
    parser.add_argument("--gui-settings", type=Path, help="SUMO GUI view settings")
    parser.add_argument(
        "--no-maximize",
        action="store_false",
        dest="maximize_window",
        help="不要依目前螢幕解析度放大 SUMO GUI 視窗",
    )
    parser.add_argument("--delay", type=float, default=0.0, help="GUI 每步延遲毫秒")
    parser.add_argument("--step-length", type=float, help="覆蓋由 FCD 推導的步長")
    parser.add_argument("--begin", type=float, help="從指定模擬秒數開始")
    parser.add_argument("--end", type=float, help="在指定模擬秒數結束")
    parser.add_argument("--max-steps", type=int, help="最多重播 timestep 數")
    parser.add_argument("--match-threshold", type=float, default=100.0)
    parser.add_argument("--fcd-output", type=Path, help="另存 SUMO 重播結果供驗證")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        if not arguments.network.is_file():
            raise FileNotFoundError(f"找不到 SUMO network: {arguments.network}")
        if arguments.delay < 0:
            raise ValueError("--delay 不可小於 0")
        if arguments.max_steps is not None and arguments.max_steps < 1:
            raise ValueError("--max-steps 必須大於 0")
        if arguments.match_threshold <= 0:
            raise ValueError("--match-threshold 必須大於 0")
        all_timesteps = read_timesteps(arguments.trajectory)
        inferred_step = infer_step_length(all_timesteps)
        step_length = arguments.step_length or inferred_step
        if step_length <= 0:
            raise ValueError("--step-length 必須大於 0")
        selected = select_timesteps(
            all_timesteps,
            begin=arguments.begin,
            end=arguments.end,
            max_steps=arguments.max_steps,
        )
        result = replay(
            arguments.network,
            selected,
            step_length=step_length,
            gui=arguments.gui,
            gui_settings=arguments.gui_settings,
            maximize_window=arguments.maximize_window,
            delay=arguments.delay,
            match_threshold=arguments.match_threshold,
            fcd_output=arguments.fcd_output,
            verbose=not arguments.quiet,
        )
    except (FileNotFoundError, OSError, RuntimeError, ValueError, ET.ParseError) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(
        f"完成: {result['steps']} steps，{result['first_time']:.3f}.."
        f"{result['last_time']:.3f}s，step={result['step_length']:.6f}s"
    )
    print(
        f"加入車輛={result['vehicles_added']}，移除={result['vehicles_removed']}，"
        f"執行={result['elapsed_seconds']:.2f}s ({result['binary']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
