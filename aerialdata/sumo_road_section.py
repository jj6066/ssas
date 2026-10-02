#!/usr/bin/env python3
"""Build a PostgreSQL-backed road-section SUMO replay and persist TraCI metrics."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time
from typing import Any, Iterable, Sequence
from uuid import UUID, uuid4
import xml.etree.ElementTree as ET

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

import replaytrajectory
from sumotrajectory import (
    Observation,
    group_tracks,
    read_network_lanes,
    retain_vehicle_tracks,
    smooth_tracks,
    stabilize_stop_tracks,
    track_edge,
    write_fcd,
    write_routes,
)


@dataclass(frozen=True)
class RunContext:
    run_id: UUID
    project_id: UUID
    site_id: UUID
    calibration_id: UUID
    site_context: str
    fps: float
    frame_count: int
    grid_meters: float
    calibration_grid_width: int
    calibration_grid_height: int
    casename: str
    data_root: Path


@dataclass(frozen=True)
class SourceSample:
    vehicle_id: int
    frame_number: int
    class_id: int
    aerial_x_m: float
    aerial_y_m: float
    source_kind: str
    quality_score: float | None


@dataclass(frozen=True)
class KinematicsSample:
    vehicle_id: int
    frame_number: int
    time_seconds: float
    x_m: float
    y_m: float
    vx_mps: float
    vy_mps: float
    speed_mps: float
    ax_mps2: float
    ay_mps2: float
    acceleration_mps2: float
    heading_rad: float
    source_kind: str
    speed_valid: bool
    acceleration_valid: bool
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class SafetySample:
    vehicle_id: int
    frame_number: int
    time_seconds: float
    lane_id: str
    lane_position_m: float
    leader_vehicle_id: int | None
    follower_vehicle_id: int | None
    leader_speed_mps: float | None
    follower_speed_mps: float | None
    relative_speed_mps: float | None
    follower_relative_speed_mps: float | None
    space_gap_m: float | None
    follower_space_gap_m: float | None
    time_gap_seconds: float | None
    ttc_seconds: float | None
    drac_mps2: float | None
    mdrac_mps2: float | None
    brake_rate_mps2: float
    quality_flags: tuple[str, ...]


METRIC_VERSION = "sumo-traci-road-following-v2"
METRIC_FORMULAS = {
    "TTC": "space_gap / (ego_speed - leader_speed), when closing_speed > 0",
    "DRAC": "0.5 * (ego_speed - leader_speed)^2 / space_gap",
    "MDRAC": "0.5 * (ego_speed - leader_speed) / (TTC - PRT)",
    "BR": "max(0, -longitudinal_acceleration)",
    "SGAP": "leader_lane_pos - leader_length - ego_lane_pos - ego_minGap, from one TraCI snapshot",
    "TGAP": "SGAP / ego_speed",
}


def connect_postgres(dsn: str, password: str | None = None):
    keyword_arguments = {"password": password} if password is not None else {}
    return psycopg.connect(dsn, **keyword_arguments)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_signature(samples: Sequence[SourceSample]) -> str:
    digest = hashlib.sha256()
    for row in samples:
        digest.update(
            (
                f"{row.vehicle_id}\t{row.frame_number}\t{row.class_id}\t"
                f"{row.aerial_x_m:.12g}\t{row.aerial_y_m:.12g}\t"
                f"{row.source_kind}\n"
            ).encode("utf-8")
        )
    return digest.hexdigest()


def sumo_version() -> str:
    result = subprocess.run(
        ["sumo", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    first_line = (result.stdout or result.stderr).splitlines()[0].strip()
    marker = "Version "
    return first_line.split(marker, 1)[1] if marker in first_line else first_line


def load_source(
    dsn: str, run_id: UUID, *, password: str | None
) -> tuple[RunContext, list[SourceSample]]:
    with connect_postgres(dsn, password) as connection:
        row = connection.execute(
            """
            SELECT run.project_id, project.site_id, run.calibration_id,
                   site.road_type, video.fps, video.frame_count,
                   calibration.grid_meters, calibration.aerial_grid_width,
                   calibration.aerial_grid_height,
                   run.status, site.casename,
                   (
                       SELECT stage.status
                       FROM core.run_stage AS stage
                       WHERE stage.run_id = run.id AND stage.name = 'verify'
                       ORDER BY stage.attempt DESC
                       LIMIT 1
                   ) AS verify_status
            FROM core.processing_run AS run
            JOIN core.project AS project ON project.id = run.project_id
            JOIN core.site AS site ON site.id = project.site_id
            JOIN core.video_asset AS video ON video.project_id = project.id
            JOIN core.calibration_version AS calibration
              ON calibration.id = run.calibration_id
            WHERE run.id = %s
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"找不到 processing_run 或相關設定: {run_id}")
        (
            project_id,
            site_id,
            calibration_id,
            site_context,
            fps,
            frame_count,
            grid_meters,
            grid_width,
            grid_height,
            run_status,
            casename,
            verify_status,
        ) = row
        if run_status != "processing":
            raise ValueError(f"processing_run 必須是 processing，目前為 {run_status}")
        if verify_status != "succeeded":
            raise ValueError("verify stage 尚未 succeeded")
        if site_context != "road_section":
            raise ValueError(
                f"目前程式只處理 road_section，site.road_type={site_context!r}"
            )
        if not casename or Path(casename).name != casename or casename in {".", ".."}:
            raise ValueError(f"site.casename 無效: {casename!r}")
        if not fps or float(fps) <= 0 or not frame_count or int(frame_count) <= 0:
            raise ValueError("影片 FPS 或 frame_count 無效")
        if not grid_meters or float(grid_meters) <= 0:
            raise ValueError("calibration.grid_meters 無效")
        root_row = connection.execute(
            """SELECT config_value #>> '{}' FROM public._systeminfo
               WHERE config_key='root_path'"""
        ).fetchone()
        if not root_row or not root_row[0] or not str(root_row[0]).strip():
            raise ValueError("_systeminfo 缺少 root_path 設定")
        data_root = Path(root_row[0]).expanduser().resolve()

        records = connection.execute(
            """
            SELECT sample.flag AS vehicle_id, sample.frameid AS frame_number,
                   sample.classid AS class_id,
                   sample.bottom_center_x_m AS aerial_x_m,
                   sample.bottom_center_y_m AS aerial_y_m, sample.source_kind,
                   track.quality_score
            FROM tracking.carlist AS sample
            JOIN tracking.normalized_track AS track
              ON track.run_id = sample.run_id
             AND track.vehicle_id = sample.flag
            WHERE sample.run_id = %s AND sample.flag >= 0
            ORDER BY sample.frameid, sample.flag
            """,
            (run_id,),
        ).fetchall()
    if not records:
        raise ValueError(f"processing_run {run_id} 沒有 carlist observations")
    samples = []
    for record in records:
        if record[2] is None or record[3] is None or record[4] is None:
            raise ValueError(f"normalized sample 缺少 class/座標: {record[:2]}")
        samples.append(
            SourceSample(
                vehicle_id=int(record[0]),
                frame_number=int(record[1]),
                class_id=int(record[2]),
                aerial_x_m=float(record[3]),
                aerial_y_m=float(record[4]),
                source_kind=str(record[5]),
                quality_score=(float(record[6]) if record[6] is not None else None),
            )
        )
    return (
        RunContext(
            run_id=run_id,
            project_id=project_id,
            site_id=site_id,
            calibration_id=calibration_id,
            site_context=str(site_context),
            fps=float(fps),
            frame_count=int(frame_count),
            grid_meters=float(grid_meters),
            calibration_grid_width=int(grid_width or 0),
            calibration_grid_height=int(grid_height or 0),
            casename=str(casename),
            data_root=data_root,
        ),
        samples,
    )


def start_analysis(
    dsn: str,
    context: RunContext,
    *,
    password: str | None,
    source_hash: str,
    network_hash: str,
    version: str,
    parameters: dict[str, Any],
) -> tuple[UUID, int, int]:
    with connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
                (context.run_id,),
            )
            row = cursor.fetchone()
            if row is None or row[0] != "processing":
                raise ValueError("processing_run 已不可寫入")
            cursor.execute(
                """
                SELECT count(*) FROM analysis.kinematics_run WHERE run_id=%s
                """,
                (context.run_id,),
            )
            if int(cursor.fetchone()[0]):
                raise ValueError("此 processing_run 已有 kinematics_run，拒絕覆寫")
            cursor.execute(
                """
                SELECT count(*) FROM analysis.sumo_run
                WHERE run_id=%s AND status='succeeded'
                """,
                (context.run_id,),
            )
            if int(cursor.fetchone()[0]):
                raise ValueError("此 processing_run 已有成功的 SUMO 分析，拒絕覆寫")
            cursor.execute(
                "SELECT COALESCE(max(version),0)+1 FROM analysis.sumo_run WHERE run_id=%s",
                (context.run_id,),
            )
            analysis_version = int(cursor.fetchone()[0])
            cursor.execute(
                """
                SELECT COALESCE(max(attempt),0)+1
                FROM core.run_stage WHERE run_id=%s AND name='sumo_road_section'
                """,
                (context.run_id,),
            )
            stage_attempt = int(cursor.fetchone()[0])
            cursor.execute(
                """
                INSERT INTO core.run_stage
                    (run_id,name,sequence,attempt,status,started_at)
                VALUES (%s,'sumo_road_section',2,%s,'running',now())
                """,
                (context.run_id, stage_attempt),
            )
            cursor.execute(
                """
                INSERT INTO analysis.sumo_run
                    (run_id,version,site_context,sumo_version,source_signature,
                     network_checksum_sha256,parameters,status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,'running')
                RETURNING id
                """,
                (
                    context.run_id,
                    analysis_version,
                    context.site_context,
                    version,
                    source_hash,
                    network_hash,
                    Jsonb(parameters),
                ),
            )
            sumo_run_id = cursor.fetchone()[0]
    return sumo_run_id, analysis_version, stage_attempt


def mark_failed(
    dsn: str,
    context: RunContext,
    *,
    password: str | None,
    sumo_run_id: UUID,
    stage_attempt: int,
    error: BaseException,
) -> None:
    message = str(error).strip()[:2000] or type(error).__name__
    payload = Jsonb({"type": type(error).__name__, "message": message})
    with connect_postgres(dsn, password) as connection:
        connection.execute(
            """
            UPDATE analysis.sumo_run
            SET status='failed',finished_at=now(),error=%s
            WHERE id=%s AND status='running'
            """,
            (payload, sumo_run_id),
        )
        connection.execute(
            """
            UPDATE core.run_stage
            SET status='failed',finished_at=now(),error=%s
            WHERE run_id=%s AND name='sumo_road_section' AND attempt=%s
              AND status='running'
            """,
            (payload, context.run_id, stage_attempt),
        )


def network_bounds(network: Path) -> tuple[float, float, float, float]:
    root = ET.parse(network).getroot()
    location = root.find("location")
    if location is None or not location.get("convBoundary"):
        raise ValueError("SUMO network 缺少 location.convBoundary")
    values = tuple(float(value) for value in location.get("convBoundary", "").split(","))
    if len(values) != 4:
        raise ValueError("SUMO network convBoundary 格式錯誤")
    return values  # type: ignore[return-value]


def build_tracks(
    samples: Sequence[SourceSample],
    *,
    grid_meters: float,
    smooth_window: int,
    smooth_outlier_radius: float,
    stop_window: int,
    stop_radius: float,
    stop_min_frames: int,
    stop_merge_gap: int,
    fps: float,
) -> tuple[
    list[Observation],
    dict[int, list[Observation]],
    dict[str, Any],
]:
    observations = [
        Observation(
            frame=row.frame_number,
            stable_id=row.vehicle_id,
            class_id=row.class_id,
            aerial_x=row.aerial_x_m / grid_meters,
            aerial_y=row.aerial_y_m / grid_meters,
        )
        for row in samples
    ]
    tracks = group_tracks(observations)
    tracks, excluded = retain_vehicle_tracks(tracks)
    tracks, smoothing = smooth_tracks(
        tracks,
        grid_meters=grid_meters,
        window_frames=smooth_window,
        outlier_radius_meters=smooth_outlier_radius,
    )
    tracks, stabilization = stabilize_stop_tracks(
        tracks,
        grid_meters=grid_meters,
        window_frames=stop_window,
        radius_meters=stop_radius,
        minimum_frames=stop_min_frames,
        merge_gap_frames=stop_merge_gap,
        fps=fps,
    )
    observations = sorted(
        (row for track in tracks.values() for row in track),
        key=lambda row: (row.frame, row.stable_id),
    )
    return observations, tracks, {
        "excluded_non_vehicle_tracks": excluded,
        **smoothing,
        **stabilization,
    }


def write_vtypes(path: Path) -> None:
    path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<additional xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
            xsi:noNamespaceSchemaLocation="http://sumo.dlr.de/xsd/additional_file.xsd">
    <vType id="passenger" vClass="passenger" length="4.5" width="1.8" maxSpeed="70"/>
    <vType id="motorcycle" vClass="motorcycle" length="2.1" width="0.8" maxSpeed="70"/>
    <vType id="bus" vClass="bus" length="12.0" width="2.5" maxSpeed="70"/>
    <vType id="truck" vClass="truck" length="8.0" width="2.5" maxSpeed="70"/>
</additional>
""",
        encoding="utf-8",
    )


def write_sumocfg(
    path: Path,
    *,
    case_name: str,
    last_time: float,
    step_length: float,
) -> None:
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<sumoConfiguration xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                   xsi:noNamespaceSchemaLocation="http://sumo.dlr.de/xsd/sumoConfiguration.xsd">
    <input>
        <net-file value="{case_name}.net.xml"/>
        <additional-files value="{case_name}.vtypes.add.xml"/>
    </input>
    <time>
        <begin value="0"/>
        <end value="{last_time:.6f}"/>
        <step-length value="{step_length:.9f}"/>
    </time>
    <processing>
        <collision.action value="none"/>
        <time-to-teleport value="-1"/>
    </processing>
    <fcd_replay_device>
        <device.fcd-replay.file value="{case_name}.fcd.xml"/>
    </fcd_replay_device>
    <gui_only>
        <gui-settings-file value="{case_name}.gui.xml"/>
        <quit-on-end value="false"/>
    </gui_only>
</sumoConfiguration>
""",
        encoding="utf-8",
    )


def write_replay_script(path: Path, *, case_name: str) -> None:
    path.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
run_dir=$(cd -- "$(dirname -- "${{BASH_SOURCE[0]}}")" && pwd)
exec sumo-gui -c "${{run_dir}}/{case_name}.replay.sumocfg" "$@"
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


def numeric_vehicle_id(vehicle_id: str) -> int:
    if not vehicle_id.startswith("veh_"):
        raise ValueError(f"非預期的 SUMO vehicle ID: {vehicle_id}")
    return int(vehicle_id[4:])


def road_following_metrics(
    *,
    ego_speed: float,
    leader_speed: float | None,
    space_gap: float | None,
    perception_reaction_time: float,
    minimum_speed: float = 1e-6,
) -> tuple[
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    tuple[str, ...],
]:
    if leader_speed is None or space_gap is None:
        return None, None, None, None, None, ()
    flags: list[str] = []
    relative_speed = ego_speed - leader_speed
    time_gap = space_gap / ego_speed if ego_speed > minimum_speed else None
    if space_gap <= 0:
        flags.append("overlap_or_nonpositive_gap")
        return relative_speed, time_gap, None, None, None, tuple(flags)
    if relative_speed <= minimum_speed:
        return relative_speed, time_gap, None, None, None, tuple(flags)
    ttc = space_gap / relative_speed
    drac = 0.5 * relative_speed * relative_speed / space_gap
    if ttc <= perception_reaction_time:
        flags.append("mdrac_undefined_at_or_below_prt")
        mdrac = None
    else:
        mdrac = 0.5 * relative_speed / (ttc - perception_reaction_time)
    return relative_speed, time_gap, ttc, drac, mdrac, tuple(flags)


def collect_traci_metrics(
    network: Path,
    trajectory: Path,
    *,
    fps: float,
    source_kinds: dict[tuple[int, int], str],
    perception_reaction_time: float,
    leader_range: float,
    verbose: bool,
    max_steps: int | None = None,
) -> tuple[list[KinematicsSample], list[SafetySample], dict[str, Any]]:
    timesteps = replaytrajectory.read_timesteps(trajectory)
    if max_steps is not None:
        if max_steps < 1:
            raise ValueError("max_steps 必須大於 0")
        timesteps = timesteps[:max_steps]
    kinematics: list[KinematicsSample] = []
    safety: list[SafetySample] = []
    prior_frame: dict[int, int] = {}

    def callback(timestep: replaytrajectory.Timestep, traci: Any) -> None:
        frame = int(round(timestep.time * fps))
        present = set(traci.vehicle.getIDList())
        api_states: dict[str, dict[str, Any]] = {}
        for state in timestep.vehicles:
            if state.vehicle_id not in present:
                raise RuntimeError(f"TraCI 找不到 replay vehicle {state.vehicle_id}")
            vehicle_id = numeric_vehicle_id(state.vehicle_id)
            key = (vehicle_id, frame)
            source_kind = source_kinds.get(key)
            if source_kind is None:
                raise RuntimeError(f"TraCI sample 找不到 PostgreSQL source: {key}")

            speed = max(0.0, float(traci.vehicle.getSpeed(state.vehicle_id)))
            acceleration = float(traci.vehicle.getAcceleration(state.vehicle_id))
            x_m, y_m = (float(value) for value in traci.vehicle.getPosition(state.vehicle_id))
            angle = float(traci.vehicle.getAngle(state.vehicle_id))
            lane_id = str(traci.vehicle.getLaneID(state.vehicle_id))
            lane_position = float(traci.vehicle.getLanePosition(state.vehicle_id))
            vehicle_length = float(traci.vehicle.getLength(state.vehicle_id))
            minimum_gap = float(traci.vehicle.getMinGap(state.vehicle_id))
            api_states[state.vehicle_id] = {
                "vehicle_id": vehicle_id,
                "speed": speed,
                "acceleration": acceleration,
                "lane_id": lane_id,
                "lane_position": lane_position,
                "length": vehicle_length,
                "minimum_gap": minimum_gap,
            }
            angle_rad = math.radians(angle)
            vx = speed * math.sin(angle_rad)
            vy = speed * math.cos(angle_rad)
            ax = acceleration * math.sin(angle_rad)
            ay = acceleration * math.cos(angle_rad)
            heading_rad = math.atan2(vy, vx) if speed > 1e-9 else math.radians(90.0 - angle)
            contiguous = prior_frame.get(vehicle_id) == frame - 1
            kinematic_flags = () if contiguous else ("track_start_or_gap",)
            kinematics.append(
                KinematicsSample(
                    vehicle_id=vehicle_id,
                    frame_number=frame,
                    time_seconds=timestep.time,
                    x_m=x_m,
                    y_m=y_m,
                    vx_mps=vx,
                    vy_mps=vy,
                    speed_mps=speed,
                    ax_mps2=ax,
                    ay_mps2=ay,
                    acceleration_mps2=acceleration,
                    heading_rad=heading_rad,
                    source_kind=source_kind,
                    speed_valid=True,
                    acceleration_valid=contiguous,
                    quality_flags=kinematic_flags,
                )
            )
            prior_frame[vehicle_id] = frame

        # moveToXY preserves exact observed trajectories but does not run the
        # normal car-following update.  Build leader/follower pairs from the
        # complete, single-step TraCI snapshot instead of SUMO's potentially
        # stale internal getLeader ordering.
        by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for api_state in api_states.values():
            by_lane[api_state["lane_id"]].append(api_state)
        for lane_states in by_lane.values():
            lane_states.sort(
                key=lambda row: (row["lane_position"], row["vehicle_id"])
            )
            for index, ego in enumerate(lane_states):
                leader = lane_states[index + 1] if index + 1 < len(lane_states) else None
                follower = lane_states[index - 1] if index > 0 else None
                if (
                    leader is not None
                    and leader["lane_position"] - ego["lane_position"] > leader_range
                ):
                    leader = None
                if (
                    follower is not None
                    and ego["lane_position"] - follower["lane_position"] > leader_range
                ):
                    follower = None
                leader_id = leader["vehicle_id"] if leader is not None else None
                follower_id = follower["vehicle_id"] if follower is not None else None
                leader_speed = leader["speed"] if leader is not None else None
                follower_speed = follower["speed"] if follower is not None else None
                space_gap = (
                    leader["lane_position"]
                    - leader["length"]
                    - ego["lane_position"]
                    - ego["minimum_gap"]
                    if leader is not None
                    else None
                )
                follower_gap = (
                    ego["lane_position"]
                    - ego["length"]
                    - follower["lane_position"]
                    - follower["minimum_gap"]
                    if follower is not None
                    else None
                )
                speed = ego["speed"]
                acceleration = ego["acceleration"]
                (
                    relative_speed,
                    time_gap,
                    ttc,
                    drac,
                    mdrac,
                    metric_flags,
                ) = road_following_metrics(
                    ego_speed=speed,
                    leader_speed=leader_speed,
                    space_gap=space_gap,
                    perception_reaction_time=perception_reaction_time,
                )
                follower_relative = (
                    follower_speed - speed if follower_speed is not None else None
                )
                safety.append(
                    SafetySample(
                        vehicle_id=ego["vehicle_id"],
                        frame_number=frame,
                        time_seconds=timestep.time,
                        lane_id=ego["lane_id"],
                        lane_position_m=ego["lane_position"],
                        leader_vehicle_id=leader_id,
                        follower_vehicle_id=follower_id,
                        leader_speed_mps=leader_speed,
                        follower_speed_mps=follower_speed,
                        relative_speed_mps=relative_speed,
                        follower_relative_speed_mps=follower_relative,
                        space_gap_m=space_gap,
                        follower_space_gap_m=follower_gap,
                        time_gap_seconds=time_gap,
                        ttc_seconds=ttc,
                        drac_mps2=drac,
                        mdrac_mps2=mdrac,
                        brake_rate_mps2=max(0.0, -acceleration),
                        quality_flags=metric_flags,
                    )
                )

    started = time.monotonic()
    replay_result = replaytrajectory.replay(
        network,
        timesteps,
        step_length=1.0 / fps,
        gui=False,
        gui_settings=None,
        maximize_window=False,
        delay=0.0,
        match_threshold=100.0,
        fcd_output=None,
        verbose=verbose,
        sample_callback=callback,
    )
    replay_result["metric_collection_seconds"] = time.monotonic() - started
    replay_result["kinematics_samples"] = len(kinematics)
    replay_result["safety_samples"] = len(safety)
    return kinematics, safety, replay_result


def percentile(values: Sequence[float], percentile_value: float) -> float | None:
    if not values:
        return None
    return float(np.percentile(np.asarray(values, dtype=float), percentile_value))


def kinematics_summaries(
    samples: Sequence[KinematicsSample],
    quality_scores: dict[int, float | None],
) -> list[tuple[Any, ...]]:
    grouped: dict[int, list[KinematicsSample]] = defaultdict(list)
    for row in samples:
        grouped[row.vehicle_id].append(row)
    rows = []
    for vehicle_id, track in sorted(grouped.items()):
        speeds = [row.speed_mps for row in track if row.speed_valid]
        accelerations = [
            row.acceleration_mps2 for row in track if row.acceleration_valid
        ]
        distance = sum(
            math.hypot(current.x_m - previous.x_m, current.y_m - previous.y_m)
            for previous, current in zip(track, track[1:])
        )
        detected = sum(row.source_kind != "interpolated" for row in track)
        interpolated = len(track) - detected
        rows.append(
            (
                vehicle_id,
                len(track),
                detected,
                interpolated,
                interpolated / len(track),
                statistics.fmean(speeds) if speeds else None,
                statistics.median(speeds) if speeds else None,
                percentile(speeds, 85),
                max(speeds) if speeds else None,
                statistics.fmean(accelerations) if accelerations else None,
                max(accelerations) if accelerations else None,
                min(accelerations) if accelerations else None,
                distance,
                True,
                quality_scores.get(vehicle_id),
                Jsonb([]),
            )
        )
    return rows


def metric_versions(cursor: Any, version: str, prt: float) -> dict[str, str]:
    ids: dict[str, str] = {}
    for code, formula in METRIC_FORMULAS.items():
        cursor.execute(
            """
            INSERT INTO analysis.metric_version
                (metric_definition_id,version,formula,parameters,sumo_version,effective_from)
            SELECT id,%s,%s,%s,%s,now()
            FROM analysis.metric_definition WHERE code=%s
            ON CONFLICT (metric_definition_id,version) DO NOTHING
            """,
            (
                METRIC_VERSION,
                formula,
                Jsonb({"perception_reaction_time_seconds": prt} if code == "MDRAC" else {}),
                version,
                code,
            ),
        )
        cursor.execute(
            """
            SELECT metric_version.id
            FROM analysis.metric_version AS metric_version
            JOIN analysis.metric_definition AS definition
              ON definition.id=metric_version.metric_definition_id
            WHERE definition.code=%s AND metric_version.version=%s
            """,
            (code, METRIC_VERSION),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"metric_definition 不存在: {code}")
        ids[code] = str(row[0])
    return ids


def artifact_rows(directory: Path, root_path: Path) -> list[dict[str, Any]]:
    mime_types = {
        ".xml": "application/xml",
        ".sumocfg": "application/xml",
        ".json": "application/json",
        ".sh": "text/x-shellscript",
    }
    rows = []
    for path in sorted(item for item in directory.iterdir() if item.is_file()):
        try:
            relative = path.resolve().relative_to(root_path.resolve())
        except ValueError:
            relative = path.resolve()
        suffix = ".sumocfg" if path.name.endswith(".sumocfg") else path.suffix
        rows.append(
            {
                "path": path,
                "relative_path": str(relative),
                "checksum": sha256_file(path),
                "size": path.stat().st_size,
                "mime_type": mime_types.get(suffix, "application/octet-stream"),
                "artifact_type": (
                    "sumo_replay_config"
                    if suffix == ".sumocfg"
                    else "sumo_" + path.name.replace(".", "_")
                ),
            }
        )
    return rows


def finish_analysis(
    dsn: str,
    context: RunContext,
    *,
    password: str | None,
    sumo_run_id: UUID,
    stage_attempt: int,
    version: str,
    source_hash: str,
    kinematics: Sequence[KinematicsSample],
    safety: Sequence[SafetySample],
    quality_scores: dict[int, float | None],
    summary: dict[str, Any],
    artifacts: Sequence[dict[str, Any]],
    prt: float,
) -> None:
    with connect_postgres(dsn, password) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM core.processing_run WHERE id=%s FOR UPDATE",
                (context.run_id,),
            )
            row = cursor.fetchone()
            if row is None or row[0] != "processing":
                raise ValueError("processing_run 已不可寫入")
            cursor.execute(
                """
                INSERT INTO analysis.kinematics_run
                    (run_id,version,source_signature,smoothing_method,parameters,code_version)
                VALUES (%s,1,%s,%s,%s,%s)
                RETURNING id
                """,
                (
                    context.run_id,
                    source_hash,
                    "median_outlier_then_local_quadratic_and_stop_stabilization",
                    Jsonb(summary["parameters"]),
                    f"sumo-road-section-v1/sumo-{version}",
                ),
            )
            kinematics_run_id = cursor.fetchone()[0]

            with cursor.copy(
                """
                COPY analysis.kinematics_sample (
                    kinematics_run_id,run_id,vehicle_id,frame_number,time_seconds,
                    x_smooth_m,y_smooth_m,vx_mps,vy_mps,speed_mps,ax_mps2,ay_mps2,
                    longitudinal_acceleration_mps2,heading_rad,source_kind,
                    position_weight,speed_valid,acceleration_valid,quality_flags
                ) FROM STDIN
                """
            ) as copy:
                for row in kinematics:
                    copy.write_row(
                        (
                            kinematics_run_id,
                            context.run_id,
                            row.vehicle_id,
                            row.frame_number,
                            row.time_seconds,
                            row.x_m,
                            row.y_m,
                            row.vx_mps,
                            row.vy_mps,
                            row.speed_mps,
                            row.ax_mps2,
                            row.ay_mps2,
                            row.acceleration_mps2,
                            row.heading_rad,
                            row.source_kind,
                            1.0 if row.source_kind != "interpolated" else 0.5,
                            row.speed_valid,
                            row.acceleration_valid,
                            Jsonb(list(row.quality_flags)),
                        )
                    )

            with cursor.copy(
                """
                COPY analysis.vehicle_kinematics_summary (
                    kinematics_run_id,run_id,vehicle_id,total_points,detected_points,
                    interpolated_points,interpolation_ratio,mean_speed_mps,
                    median_speed_mps,p85_speed_mps,max_speed_mps,
                    mean_acceleration_mps2,max_acceleration_mps2,
                    min_longitudinal_acceleration_mps2,smoothed_distance_m,
                    usable,quality_score,quality_flags
                ) FROM STDIN
                """
            ) as copy:
                for row in kinematics_summaries(kinematics, quality_scores):
                    copy.write_row((kinematics_run_id, context.run_id, *row))

            with cursor.copy(
                """
                COPY analysis.road_section_safety_sample (
                    sumo_run_id,run_id,vehicle_id,frame_number,time_seconds,lane_id,
                    lane_position_m,leader_vehicle_id,follower_vehicle_id,
                    leader_speed_mps,follower_speed_mps,relative_speed_mps,
                    follower_relative_speed_mps,space_gap_m,follower_space_gap_m,
                    time_gap_seconds,ttc_seconds,drac_mps2,mdrac_mps2,
                    brake_rate_mps2,quality_flags
                ) FROM STDIN
                """
            ) as copy:
                for row in safety:
                    copy.write_row(
                        (
                            sumo_run_id,
                            context.run_id,
                            row.vehicle_id,
                            row.frame_number,
                            row.time_seconds,
                            row.lane_id,
                            row.lane_position_m,
                            row.leader_vehicle_id,
                            row.follower_vehicle_id,
                            row.leader_speed_mps,
                            row.follower_speed_mps,
                            row.relative_speed_mps,
                            row.follower_relative_speed_mps,
                            row.space_gap_m,
                            row.follower_space_gap_m,
                            row.time_gap_seconds,
                            row.ttc_seconds,
                            row.drac_mps2,
                            row.mdrac_mps2,
                            row.brake_rate_mps2,
                            Jsonb(list(row.quality_flags)),
                        )
                    )

            metric_ids = metric_versions(cursor, version, prt)
            for artifact in artifacts:
                cursor.execute(
                    """
                    INSERT INTO storage.artifact (
                        site_id,project_id,run_id,calibration_id,artifact_type,stage,
                        storage_backend,storage_key,relative_path,checksum_sha256,
                        size_bytes,mime_type,version,access_level,metadata
                    ) VALUES (%s,%s,%s,%s,%s,'sumo_road_section','local',%s,%s,%s,%s,%s,1,
                              'workspace',%s)
                    """,
                    (
                        context.site_id,
                        context.project_id,
                        context.run_id,
                        context.calibration_id,
                        artifact["artifact_type"],
                        artifact["relative_path"],
                        artifact["relative_path"],
                        artifact["checksum"],
                        artifact["size"],
                        artifact["mime_type"],
                        Jsonb({"sumo_run_id": str(sumo_run_id)}),
                    ),
                )

            final_summary = dict(summary)
            final_summary["metric_version_ids"] = metric_ids
            cursor.execute(
                """
                UPDATE analysis.sumo_run
                SET status='succeeded',finished_at=now(),summary=%s,
                    kinematics_run_id=%s
                WHERE id=%s AND status='running'
                """,
                (Jsonb(final_summary), kinematics_run_id, sumo_run_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("找不到 running analysis.sumo_run")
            cursor.execute(
                """
                UPDATE core.run_stage
                SET status='succeeded',finished_at=now(),quality_summary=%s
                WHERE run_id=%s AND name='sumo_road_section' AND attempt=%s
                  AND status='running'
                """,
                (Jsonb(final_summary), context.run_id, stage_attempt),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("找不到 running sumo_road_section stage")
            cursor.execute(
                """
                UPDATE core.processing_run
                SET parameters=parameters || %s,
                    status='qa_required',finished_at=now(),error_summary=NULL
                WHERE id=%s AND status='processing'
                """,
                (
                    Jsonb(
                        {
                            "sumo_road_section": {
                                "sumo_run_id": str(sumo_run_id),
                                "status": "succeeded",
                                "output_directory": summary["output_directory"],
                                "sample_count": len(kinematics),
                            }
                        }
                    ),
                    context.run_id,
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("無法將 processing_run 更新為 qa_required")


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="由 PostgreSQL verified tracks 建立 SUMO 路段回放及 TraCI 指標"
    )
    parser.add_argument("--run-id", type=UUID, required=True)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get("AERIALDATA_POSTGRES_DSN", "dbname=ssas user=postgres host=127.0.0.1"),
    )
    parser.add_argument("--prompt-postgres-password", action="store_true")
    parser.add_argument("--network", type=Path, required=True)
    parser.add_argument("--gui-settings", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--case-name", help="輸出檔名前綴；預設讀取 Run 所屬 Site 的 casename")
    parser.add_argument("--down-edge", default="down")
    parser.add_argument("--up-edge", default="up")
    parser.add_argument("--direction-threshold", type=float, default=1.0)
    parser.add_argument("--smooth-window", type=int, default=11)
    parser.add_argument("--smooth-outlier-radius", type=float, default=0.45)
    parser.add_argument("--stop-window", type=int, default=7)
    parser.add_argument("--stop-radius", type=float, default=0.45)
    parser.add_argument("--stop-min-frames", type=int, default=3)
    parser.add_argument("--stop-merge-gap", type=int, default=15)
    parser.add_argument("--leader-range", type=float, default=1000.0)
    parser.add_argument("--perception-reaction-time", type=float, default=1.0)
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    password = (
        getpass.getpass("PostgreSQL password: ")
        if arguments.prompt_postgres_password
        else None
    )
    sumo_run_id: UUID | None = None
    stage_attempt: int | None = None
    context: RunContext | None = None
    staging: Path | None = None
    try:
        if not arguments.network.is_file():
            raise FileNotFoundError(f"找不到 SUMO network: {arguments.network}")
        if not arguments.gui_settings.is_file():
            raise FileNotFoundError(f"找不到 SUMO GUI settings: {arguments.gui_settings}")
        if arguments.output_dir.exists():
            raise FileExistsError(f"輸出目錄已存在，拒絕覆寫: {arguments.output_dir}")
        if arguments.leader_range <= 0 or arguments.perception_reaction_time < 0:
            raise ValueError("leader range 必須大於 0，PRT 不可小於 0")

        context, source_samples = load_source(
            arguments.postgres_dsn, arguments.run_id, password=password
        )
        case_name = arguments.case_name if arguments.case_name is not None else context.casename
        if not case_name or Path(case_name).name != case_name or case_name in {".", ".."}:
            raise ValueError(f"case-name 無效: {case_name!r}")
        bounds = network_bounds(arguments.network)
        network_height_m = bounds[3] - bounds[1]
        if abs(bounds[1]) > 1e-6:
            raise ValueError("目前路段轉換要求 SUMO network 最低 Y=0")
        coordinate_height = int(round(network_height_m / context.grid_meters)) + 1
        source_max_y = max(row.aerial_y_m for row in source_samples)
        if abs(source_max_y - network_height_m) > context.grid_meters * 2:
            raise ValueError(
                f"PostgreSQL y 範圍與 SUMO network 不一致: {source_max_y} vs {network_height_m}"
            )
        coordinate_warning = None
        maximum_grid_x = max(row.aerial_x_m for row in source_samples) / context.grid_meters
        maximum_grid_y = source_max_y / context.grid_meters
        grid_dimension_mismatch = (
            context.calibration_grid_width <= maximum_grid_x
            or context.calibration_grid_height <= maximum_grid_y
            or context.calibration_grid_height != coordinate_height
        )
        if grid_dimension_mismatch:
            coordinate_warning = {
                "code": "calibration_grid_dimensions_do_not_contain_track_coordinates",
                "calibration_aerial_grid_width": context.calibration_grid_width,
                "calibration_aerial_grid_height": context.calibration_grid_height,
                "maximum_track_grid_x": maximum_grid_x,
                "maximum_track_grid_y": maximum_grid_y,
                "effective_aerial_grid_height": coordinate_height,
                "reason": "coordinates are already metric; Y inversion uses verified normalized coordinates and SUMO network bounds",
            }

        version = sumo_version()
        source_hash = source_signature(source_samples)
        network_hash = sha256_file(arguments.network)
        parameters = {
            "coordinate_system": "x=aerial_x_m; y=network_max_y-aerial_y_m",
            "effective_aerial_grid_height": coordinate_height,
            "fps": context.fps,
            "frame_count": context.frame_count,
            "grid_meters": context.grid_meters,
            "leader_range_m": arguments.leader_range,
            "perception_reaction_time_seconds": arguments.perception_reaction_time,
            "smooth_window_frames": arguments.smooth_window,
            "smooth_outlier_radius_m": arguments.smooth_outlier_radius,
            "stop_window_frames": arguments.stop_window,
            "stop_radius_m": arguments.stop_radius,
            "stop_min_frames": arguments.stop_min_frames,
            "stop_merge_gap_frames": arguments.stop_merge_gap,
            "metric_formulas": METRIC_FORMULAS,
        }
        sumo_run_id, analysis_version, stage_attempt = start_analysis(
            arguments.postgres_dsn,
            context,
            password=password,
            source_hash=source_hash,
            network_hash=network_hash,
            version=version,
            parameters=parameters,
        )

        arguments.output_dir.parent.mkdir(parents=True, exist_ok=True)
        staging = arguments.output_dir.with_name(
            f".{arguments.output_dir.name}.partial-{uuid4().hex}"
        )
        staging.mkdir()
        network_output = staging / f"{case_name}.net.xml"
        gui_output = staging / f"{case_name}.gui.xml"
        trajectory_output = staging / f"{case_name}.fcd.xml"
        routes_output = staging / f"{case_name}.rou.xml"
        vtypes_output = staging / f"{case_name}.vtypes.add.xml"
        config_output = staging / f"{case_name}.replay.sumocfg"
        replay_output = staging / "replay.sh"
        summary_output = staging / f"{case_name}.trajectory.json"
        manifest_output = staging / "manifest.json"
        shutil.copy2(arguments.network, network_output)
        shutil.copy2(arguments.gui_settings, gui_output)
        write_vtypes(vtypes_output)

        observations, tracks, processing_summary = build_tracks(
            source_samples,
            grid_meters=context.grid_meters,
            smooth_window=arguments.smooth_window,
            smooth_outlier_radius=arguments.smooth_outlier_radius,
            stop_window=arguments.stop_window,
            stop_radius=arguments.stop_radius,
            stop_min_frames=arguments.stop_min_frames,
            stop_merge_gap=arguments.stop_merge_gap,
            fps=context.fps,
        )
        lanes_by_edge = read_network_lanes(network_output)
        track_edges: dict[int, str] = {}
        ambiguous = 0
        for vehicle_id, track in tracks.items():
            edge_id, is_ambiguous = track_edge(
                track,
                lanes_by_edge,
                down_edge=arguments.down_edge,
                up_edge=arguments.up_edge,
                grid_meters=context.grid_meters,
                aerial_height=coordinate_height,
                direction_threshold_meters=arguments.direction_threshold,
            )
            track_edges[vehicle_id] = edge_id
            ambiguous += int(is_ambiguous)

        fcd_summary = write_fcd(
            trajectory_output,
            observations,
            tracks,
            track_edges,
            lanes_by_edge,
            fps=context.fps,
            grid_meters=context.grid_meters,
            aerial_height=coordinate_height,
            up_edge=arguments.up_edge,
            type_overrides={},
            total_frames=context.frame_count,
        )
        fcd_summary["output"] = str(
            arguments.output_dir / trajectory_output.name
        )
        write_routes(
            routes_output,
            tracks,
            track_edges,
            lanes_by_edge,
            fps=context.fps,
            grid_meters=context.grid_meters,
            aerial_height=coordinate_height,
            up_edge=arguments.up_edge,
            type_overrides={},
        )
        write_sumocfg(
            config_output,
            case_name=case_name,
            last_time=(context.frame_count - 1) / context.fps,
            step_length=1.0 / context.fps,
        )
        write_replay_script(replay_output, case_name=case_name)

        source_kinds = {
            (row.vehicle_id, row.frame_number): row.source_kind for row in source_samples
        }
        quality_scores = {
            row.vehicle_id: row.quality_score for row in source_samples
        }
        kinematics, safety, replay_summary = collect_traci_metrics(
            network_output,
            trajectory_output,
            fps=context.fps,
            source_kinds=source_kinds,
            perception_reaction_time=arguments.perception_reaction_time,
            leader_range=arguments.leader_range,
            verbose=not arguments.quiet,
        )
        if len(kinematics) != len(observations) or len(safety) != len(observations):
            raise RuntimeError(
                "TraCI sample 筆數不符: "
                f"observations={len(observations)}, kinematics={len(kinematics)}, safety={len(safety)}"
            )

        leader_rows = sum(row.leader_vehicle_id is not None for row in safety)
        ttc_rows = sum(row.ttc_seconds is not None for row in safety)
        edge_counts = Counter(track_edges.values())
        summary = {
            "run_id": str(context.run_id),
            "sumo_run_id": str(sumo_run_id),
            "analysis_version": analysis_version,
            "site_context": context.site_context,
            "sumo_version": version,
            "source_signature": source_hash,
            "network_checksum_sha256": network_hash,
            "output_directory": str(arguments.output_dir),
            "tracks": len(tracks),
            "observations": len(observations),
            "kinematics_samples": len(kinematics),
            "safety_samples": len(safety),
            "samples_with_leader": leader_rows,
            "samples_with_ttc": ttc_rows,
            "edge_tracks": dict(sorted(edge_counts.items())),
            "ambiguous_direction_tracks": ambiguous,
            "parameters": parameters,
            "coordinate_warning": coordinate_warning,
            "trajectory": fcd_summary,
            "processing": processing_summary,
            "traci_replay": replay_summary,
            "scope": {
                "included": ["speed", "acceleration", "leader", "follower", "SGAP", "TGAP", "TTC", "DRAC", "MDRAC", "BR"],
                "excluded": ["PET", "PPET", "intersection", "roundabout", "crossing", "merging"],
            },
        }
        write_json(summary_output, summary)
        pre_manifest = artifact_rows(staging, context.data_root)
        manifest = {
            "schema_version": "sumo-road-section-run/v1",
            "run_id": str(context.run_id),
            "sumo_run_id": str(sumo_run_id),
            "files": [
                {
                    "name": row["path"].name,
                    "sha256": row["checksum"],
                    "size_bytes": row["size"],
                    "mime_type": row["mime_type"],
                }
                for row in pre_manifest
            ],
        }
        write_json(manifest_output, manifest)
        os.replace(staging, arguments.output_dir)
        staging = None

        artifacts = artifact_rows(arguments.output_dir, context.data_root)
        finish_analysis(
            arguments.postgres_dsn,
            context,
            password=password,
            sumo_run_id=sumo_run_id,
            stage_attempt=stage_attempt,
            version=version,
            source_hash=source_hash,
            kinematics=kinematics,
            safety=safety,
            quality_scores=quality_scores,
            summary=summary,
            artifacts=artifacts,
            prt=arguments.perception_reaction_time,
        )
    except (OSError, RuntimeError, ValueError, psycopg.Error, ET.ParseError) as exc:
        if staging is not None and staging.is_dir():
            shutil.rmtree(staging)
        if (
            context is not None
            and sumo_run_id is not None
            and stage_attempt is not None
        ):
            try:
                mark_failed(
                    arguments.postgres_dsn,
                    context,
                    password=password,
                    sumo_run_id=sumo_run_id,
                    stage_attempt=stage_attempt,
                    error=exc,
                )
            except psycopg.Error as marker_error:
                print(f"警告: 無法標記 SUMO failure: {marker_error}", file=sys.stderr)
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2

    print(f"完成 SUMO run: {sumo_run_id}")
    print(f"輸出目錄: {arguments.output_dir}")
    print(f"SUMO 設定: {arguments.output_dir / (case_name + '.replay.sumocfg')}")
    print(f"kinematics={len(kinematics)}，safety={len(safety)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
