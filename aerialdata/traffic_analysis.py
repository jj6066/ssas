#!/usr/bin/env python3
"""Aggregate whole-video traffic operations from PostgreSQL v4 tracks.

This program intentionally does not read SQLite and does not calculate or expose
TTC, PET, DRAC, or other conflict metrics. Formal traffic volume is populated
only when an active counting line is configured for the run calibration.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from running_space_mean_speed import calculate_running_space_mean_speed


CLASS_NAMES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
INTERVAL_SECONDS = (60, 300, 900)
DEFAULT_STOP_AND_GO_PARAMETERS = {"stop_speed_mps": 0.8, "minimum_stop_seconds": 3.0, "stop_maximum_gap_seconds": 1.0, "resume_speed_mps": 1.5, "minimum_resume_seconds": 2.0}
DIRECTION_UP = "up"
DIRECTION_DOWN = "down"
DIRECTION_INCREASING = DIRECTION_DOWN
DIRECTION_DECREASING = DIRECTION_UP
DIRECTION_UNKNOWN = "unknown"


@dataclass(frozen=True)
class Sample:
    vehicle_id: int
    class_id: int | None
    frame: int
    time: float
    x: float | None
    y: float | None
    speed: float | None
    acceleration: float | None
    speed_valid: bool
    acceleration_valid: bool
    direction: int | None = None


@dataclass(frozen=True)
class Line:
    id: UUID
    key: str
    line_type: str
    direction_mode: str
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Crossing:
    vehicle_id: int
    line_id: UUID
    line_type: str
    frame: int
    time: float
    direction: str
    speed_mps: float | None


@dataclass
class CellAccumulator:
    samples: int = 0
    seconds: float = 0.0
    distance: float = 0.0
    speed_seconds: float = 0.0
    speed_distance: float = 0.0
    acceleration_seconds: float = 0.0
    acceleration_weight_seconds: float = 0.0
    stopped_seconds: float = 0.0


def percentile(values: Sequence[float], fraction: float) -> float | None:
    clean = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    position = (len(clean) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return clean[lower]
    weight = position - lower
    return clean[lower] * (1.0 - weight) + clean[upper] * weight


def describe(values: Iterable[float]) -> dict[str, float | int | None]:
    clean = [float(value) for value in values if math.isfinite(float(value))]
    if not clean:
        return {
            "count": 0,
            "mean": None,
            "median": None,
            "p15": None,
            "p85": None,
            "min": None,
            "max": None,
        }
    return {
        "count": len(clean),
        "mean": statistics.fmean(clean),
        "median": statistics.median(clean),
        "p15": percentile(clean, 0.15),
        "p85": percentile(clean, 0.85),
        "min": min(clean),
        "max": max(clean),
    }


def histogram(values: Iterable[float], *, bins: int = 12) -> list[dict[str, float | int]]:
    clean = [float(value) for value in values if math.isfinite(float(value))]
    if not clean:
        return []
    low, high = min(clean), max(clean)
    if math.isclose(low, high):
        return [{"min": low, "max": high, "count": len(clean)}]
    width = (high - low) / bins
    counts = [0] * bins
    for value in clean:
        index = min(bins - 1, int((value - low) / width))
        counts[index] += 1
    return [
        {"min": low + index * width, "max": low + (index + 1) * width, "count": count}
        for index, count in enumerate(counts)
    ]


def direction_for(samples: Sequence[Sample], minimum_displacement_m: float | None = None) -> str:
    """Return the SSAS road direction defined by the Calibration quadrilateral.

    The aerial transform maps lt-rt to the top edge and lb-rb to the bottom
    edge.  Travel from lb-rb toward lt-rt is therefore ``up``; the reverse is
    ``down``.  Geographic north/south and a tunable displacement threshold are
    intentionally not part of this definition.
    """
    positions = [(sample.x, sample.y) for sample in samples if sample.x is not None and sample.y is not None]
    if len(positions) < 2:
        return DIRECTION_UNKNOWN
    delta_y = float(positions[-1][1]) - float(positions[0][1])
    if math.isclose(delta_y, 0.0, abs_tol=1e-9):
        return DIRECTION_UNKNOWN
    return DIRECTION_DOWN if delta_y > 0 else DIRECTION_UP


def running_space_sampling_parameters(samples_by_vehicle: dict[int, list[Sample]]) -> dict[str, float]:
    """Derive only the approved per-Run smoothing and observation-gap values."""
    intervals = []
    for samples in samples_by_vehicle.values():
        ordered = sorted(samples, key=lambda item: (item.time, item.frame))
        for before, after in zip(ordered, ordered[1:]):
            dt = after.time - before.time
            if (
                dt > 0 and before.speed_valid and after.speed_valid
                and before.x is not None and before.y is not None
                and after.x is not None and after.y is not None
            ):
                intervals.append(dt)
    if not intervals:
        raise ValueError("Run 沒有有效的相鄰物理取樣時間，無法設定運行速度平滑窗")
    median_interval = statistics.median(intervals)
    return {
        "smoothing_window_seconds": 3.0 * median_interval,
        "maximum_observation_gap_seconds": 1.5 * median_interval,
    }


def _orientation(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    if (
        max(a[0], b[0]) < min(c[0], d[0])
        or max(c[0], d[0]) < min(a[0], b[0])
        or max(a[1], b[1]) < min(c[1], d[1])
        or max(c[1], d[1]) < min(a[1], b[1])
    ):
        return False
    ab_c, ab_d = _orientation(a, b, c), _orientation(a, b, d)
    cd_a, cd_b = _orientation(c, d, a), _orientation(c, d, b)
    epsilon = 1e-9
    return (ab_c * ab_d <= epsilon) and (cd_a * cd_b <= epsilon)


def _segment_intersection_fraction(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> float | None:
    """Return the fraction along AB where it intersects CD."""
    if not _segments_cross(a, b, c, d):
        return None
    ab = (b[0] - a[0], b[1] - a[1])
    cd = (d[0] - c[0], d[1] - c[1])
    denominator = ab[0] * cd[1] - ab[1] * cd[0]
    if math.isclose(denominator, 0.0, abs_tol=1e-12):
        # Collinear/touching segments have no unique fraction. The midpoint is
        # deterministic and avoids fabricating sub-frame precision.
        return 0.5
    offset = (c[0] - a[0], c[1] - a[1])
    fraction = (offset[0] * cd[1] - offset[1] * cd[0]) / denominator
    return min(1.0, max(0.0, fraction))


def line_crossings(samples: Sequence[Sample], lines: Sequence[Line], direction: str) -> list[Crossing]:
    found: list[Crossing] = []
    seen: set[UUID] = set()
    positioned = [sample for sample in samples if sample.x is not None and sample.y is not None]
    for before, after in zip(positioned, positioned[1:]):
        vehicle_segment = ((float(before.x), float(before.y)), (float(after.x), float(after.y)))
        for line in lines:
            if line.id in seen or line.direction_mode not in {"both", direction}:
                continue
            fractions = [
                fraction
                for start, end in zip(line.points, line.points[1:])
                if (fraction := _segment_intersection_fraction(vehicle_segment[0], vehicle_segment[1], start, end))
                is not None
            ]
            if fractions:
                fraction = min(fractions)
                crossing_speed = None
                if (
                    before.speed_valid
                    and after.speed_valid
                    and before.speed is not None
                    and after.speed is not None
                ):
                    crossing_speed = float(before.speed) + fraction * (
                        float(after.speed) - float(before.speed)
                    )
                found.append(
                    Crossing(
                        vehicle_id=before.vehicle_id,
                        line_id=line.id,
                        line_type=line.line_type,
                        frame=after.frame,
                        time=before.time + fraction * (after.time - before.time),
                        direction=direction,
                        speed_mps=crossing_speed,
                    )
                )
                seen.add(line.id)
    return found


def _episodes(
    samples: Sequence[Sample],
    predicate,
    *,
    maximum_gap_seconds: float,
    minimum_duration_seconds: float,
) -> list[list[Sample]]:
    result: list[list[Sample]] = []
    current: list[Sample] = []
    for sample in samples:
        if predicate(sample):
            if current and sample.time - current[-1].time > maximum_gap_seconds:
                if current[-1].time - current[0].time >= minimum_duration_seconds:
                    result.append(current)
                current = []
            current.append(sample)
        elif current:
            if current[-1].time - current[0].time >= minimum_duration_seconds:
                result.append(current)
            current = []
    if current and current[-1].time - current[0].time >= minimum_duration_seconds:
        result.append(current)
    return result


def acceleration_events(
    samples: Sequence[Sample],
    *,
    threshold: float,
    braking: bool,
    maximum_gap_seconds: float,
    minimum_duration_seconds: float,
) -> list[list[Sample]]:
    def qualifies(sample: Sample) -> bool:
        if not sample.acceleration_valid or sample.acceleration is None:
            return False
        return sample.acceleration <= threshold if braking else sample.acceleration >= threshold

    return _episodes(
        samples,
        qualifies,
        maximum_gap_seconds=maximum_gap_seconds,
        minimum_duration_seconds=minimum_duration_seconds,
    )


def stable_lane_changes(
    lane_samples: Sequence[tuple[float, str]],
    *,
    minimum_duration_seconds: float,
) -> tuple[str | None, int]:
    if not lane_samples:
        return None, 0
    dominant = Counter(lane for _, lane in lane_samples).most_common(1)[0][0]
    runs: list[tuple[str, float, float]] = []
    start_time, current_lane = lane_samples[0]
    last_time = start_time
    for time_value, lane in lane_samples[1:]:
        if lane != current_lane:
            runs.append((current_lane, start_time, last_time))
            start_time, current_lane = time_value, lane
        last_time = time_value
    runs.append((current_lane, start_time, last_time))
    stable = [lane for lane, begin, end in runs if end - begin >= minimum_duration_seconds]
    collapsed = [lane for index, lane in enumerate(stable) if index == 0 or lane != stable[index - 1]]
    return dominant, max(0, len(collapsed) - 1)


def stop_metrics(
    samples: Sequence[Sample],
    *,
    stop_speed_mps: float,
    resume_speed_mps: float,
    minimum_stop_seconds: float,
    maximum_gap_seconds: float,
    minimum_resume_seconds: float = 0.0,
) -> tuple[float, float, int, int]:
    valid = [sample for sample in samples if sample.speed_valid and sample.speed is not None]
    stopped_seconds = 0.0
    moving_seconds = 0.0
    for before, after in zip(valid, valid[1:]):
        delta = max(0.0, after.time - before.time)
        if before.speed <= stop_speed_mps and after.speed <= stop_speed_mps:
            stopped_seconds += delta
        else:
            moving_seconds += delta
    episodes = _episodes(
        valid,
        lambda sample: sample.speed is not None and sample.speed <= stop_speed_mps,
        maximum_gap_seconds=maximum_gap_seconds,
        minimum_duration_seconds=minimum_stop_seconds,
    )
    resume_episodes = _episodes(
        valid,
        lambda sample: sample.speed is not None and sample.speed >= resume_speed_mps,
        maximum_gap_seconds=maximum_gap_seconds,
        minimum_duration_seconds=minimum_resume_seconds,
    )
    stop_go = 0
    for episode in episodes:
        if any(resume[0].time > episode[-1].time for resume in resume_episodes):
            stop_go += 1
    return moving_seconds, stopped_seconds, len(episodes), stop_go


def interval_exposure(
    samples: Sequence[Sample],
    *,
    start_time: float,
    end_time: float,
    stop_speed_mps: float,
) -> tuple[float, float]:
    """Return moving/stopped exposure inside a reference-line traversal.

    Boundary intervals are clipped to the interpolated line-crossing times.
    Classification uses the linearly interpolated midpoint speed.
    """
    moving_seconds = 0.0
    stopped_seconds = 0.0
    valid = [sample for sample in samples if sample.speed_valid and sample.speed is not None]
    for before, after in zip(valid, valid[1:]):
        interval_seconds = after.time - before.time
        if interval_seconds <= 0:
            continue
        overlap_start = max(start_time, before.time)
        overlap_end = min(end_time, after.time)
        if overlap_end <= overlap_start:
            continue
        midpoint = (overlap_start + overlap_end) / 2.0
        fraction = (midpoint - before.time) / interval_seconds
        midpoint_speed = float(before.speed) + fraction * (float(after.speed) - float(before.speed))
        if midpoint_speed <= stop_speed_mps:
            stopped_seconds += overlap_end - overlap_start
        else:
            moving_seconds += overlap_end - overlap_start
    return moving_seconds, stopped_seconds


def running_time_seconds(
    travel_time_seconds: float | None,
    measured_moving_seconds: float,
    measured_stopped_seconds: float,
) -> float:
    """Return traversal running time without dropping derivative edge gaps.

    Physical derivatives are intentionally invalid near track boundaries.  A
    sum of only derivative-valid moving intervals therefore shortens the
    denominator and can make a trip speed exceed every instantaneous speed.
    Treat unclassified edge exposure as moving: running time is complete
    line-to-line travel time minus positively classified stopped exposure.
    """
    if travel_time_seconds is None or travel_time_seconds <= 0:
        return max(0.0, measured_moving_seconds)
    stopped = min(max(0.0, measured_stopped_seconds), travel_time_seconds)
    return max(0.0, travel_time_seconds - stopped)


def stop_episode_rows(
    samples: Sequence[Sample],
    *,
    start_time: float,
    end_time: float,
    stop_speed_mps: float,
    minimum_stop_seconds: float,
    maximum_gap_seconds: float,
    non_traffic_dwell_minimum_seconds: float,
) -> list[dict]:
    """Classify stops without deleting normal signal/queue delay.

    A very long continuous dwell is treated as a parked/non-traffic activity.
    Shorter stops remain traffic-relevant because duration alone cannot reliably
    distinguish a red signal from roadside activity.
    """
    within = [
        sample
        for sample in samples
        if start_time <= sample.time <= end_time and sample.speed_valid and sample.speed is not None
    ]
    episodes = _episodes(
        within,
        lambda sample: sample.speed is not None and sample.speed <= stop_speed_mps,
        maximum_gap_seconds=maximum_gap_seconds,
        minimum_duration_seconds=minimum_stop_seconds,
    )
    result: list[dict] = []
    for sequence_number, episode in enumerate(episodes, start=1):
        duration = max(0.0, episode[-1].time - episode[0].time)
        positioned = [sample for sample in episode if sample.x is not None and sample.y is not None]
        classification = (
            "long_dwell_non_traffic"
            if duration >= non_traffic_dwell_minimum_seconds
            else "traffic_control_or_congestion"
        )
        result.append(
            {
                "vehicle_id": episode[0].vehicle_id,
                "sequence_number": sequence_number,
                "begin_time": episode[0].time,
                "end_time": episode[-1].time,
                "duration": duration,
                "centroid_x": statistics.fmean(float(sample.x) for sample in positioned) if positioned else None,
                "centroid_y": statistics.fmean(float(sample.y) for sample in positioned) if positioned else None,
                "classification": classification,
                "included_in_travel_speed": classification != "long_dwell_non_traffic",
                "evidence": {
                    "rule": "continuous_stop_duration",
                    "threshold_seconds": non_traffic_dwell_minimum_seconds,
                    "stop_speed_mps": stop_speed_mps,
                },
            }
        )
    return result


def reference_line_distance(entry: Crossing | None, exit_crossing: Crossing | None, lines_by_id: dict[UUID, Line]) -> float | None:
    if entry is None or exit_crossing is None:
        return None
    entry_line = lines_by_id[entry.line_id]
    exit_line = lines_by_id[exit_crossing.line_id]
    entry_midpoint = (
        (entry_line.points[0][0] + entry_line.points[-1][0]) / 2.0,
        (entry_line.points[0][1] + entry_line.points[-1][1]) / 2.0,
    )
    exit_midpoint = (
        (exit_line.points[0][0] + exit_line.points[-1][0]) / 2.0,
        (exit_line.points[0][1] + exit_line.points[-1][1]) / 2.0,
    )
    return math.hypot(exit_midpoint[0] - entry_midpoint[0], exit_midpoint[1] - entry_midpoint[1])


def mark_log_travel_time_outliers(vehicle_rows: Sequence[dict], threshold: float) -> None:
    """Add a robust QA flag; this statistical flag alone never excludes a trip."""
    by_direction: dict[str, list[dict]] = defaultdict(list)
    for row in vehicle_rows:
        if row["travel_time"] is not None and row["travel_time"] > 0:
            by_direction[row["direction"]].append(row)
    for rows in by_direction.values():
        logs = [math.log(float(row["travel_time"])) for row in rows]
        median_log = statistics.median(logs)
        deviations = [abs(value - median_log) for value in logs]
        mad = statistics.median(deviations)
        if math.isclose(mad, 0.0):
            continue
        for row, log_value in zip(rows, logs):
            modified_z = 0.6745 * (log_value - median_log) / mad
            row["travel_time_modified_z"] = modified_z
            if abs(modified_z) > threshold:
                row["quality_flags"].append("travel_time_log_mad_outlier")


def spatial_cells(
    samples_by_vehicle: dict[int, list[Sample]],
    *,
    cell_size_m: float,
    stop_speed_mps: float,
) -> dict[tuple[int, int], CellAccumulator]:
    cells: dict[tuple[int, int], CellAccumulator] = defaultdict(CellAccumulator)
    for samples in samples_by_vehicle.values():
        positioned = [sample for sample in samples if sample.x is not None and sample.y is not None]
        for before, after in zip(positioned, positioned[1:]):
            delta_time = after.time - before.time
            if delta_time <= 0:
                continue
            delta_distance = math.hypot(float(after.x) - float(before.x), float(after.y) - float(before.y))
            cell = cells[(math.floor(float(before.x) / cell_size_m), math.floor(float(before.y) / cell_size_m))]
            cell.samples += 1
            cell.seconds += delta_time
            cell.distance += delta_distance
            if before.speed_valid and before.speed is not None:
                cell.speed_seconds += before.speed * delta_time
                cell.speed_distance += before.speed * delta_distance
                if before.speed <= stop_speed_mps:
                    cell.stopped_seconds += delta_time
            if before.acceleration_valid and before.acceleration is not None:
                cell.acceleration_seconds += before.acceleration * delta_time
                cell.acceleration_weight_seconds += delta_time
    return cells


def connect(dsn: str, password: str | None):
    kwargs = {"password": password} if password else {}
    return psycopg.connect(dsn, row_factory=dict_row, **kwargs)


def load_context(connection, run_id: UUID) -> dict:
    context = connection.execute(
        """
        SELECT run.id AS run_id,run.project_id,run.parameters AS run_parameters,
               project.site_id,run.calibration_id,
               run.status AS processing_status,project.name AS project_name,
               site.name AS site_name,site.road_type,
               calibration.aerial_grid_width,calibration.aerial_grid_height,
               calibration.grid_meters,
               video.duration_seconds,video.fps,
               physical.id AS physical_kinematics_run_id,
               physical.source_checksum_sha256 AS physical_kinematics_signature
        FROM core.processing_run AS run
        JOIN core.project AS project ON project.id=run.project_id
        JOIN core.site AS site ON site.id=project.site_id
        JOIN core.calibration_version AS calibration ON calibration.id=run.calibration_id
        LEFT JOIN core.video_asset AS video ON video.project_id=project.id
        LEFT JOIN LATERAL (
            SELECT candidate.id,candidate.source_checksum_sha256
            FROM tracking.physical_kinematics_run AS candidate
            JOIN tracking.physical_track_run AS physical_track
              ON physical_track.id=candidate.physical_track_run_id
            WHERE physical_track.run_id=run.id AND candidate.status='succeeded'
            ORDER BY physical_track.version DESC,candidate.version DESC LIMIT 1
        ) AS physical ON true
        WHERE run.id=%s
        """,
        (run_id,),
    ).fetchone()
    if context is None:
        raise ValueError(f"找不到 processing run: {run_id}")
    if context["physical_kinematics_run_id"] is None:
        raise ValueError(f"processing run 沒有可分析的 physical kinematics: {run_id}")
    verify_parameters = (context.get("run_parameters") or {}).get("verify") or {}
    persisted_road_length = verify_parameters.get("aerial_height_meters")
    context["road_length_m"] = (
        float(persisted_road_length)
        if persisted_road_length is not None
        else float(context["aerial_grid_height"]) * float(context["grid_meters"])
    )
    # Compatibility database columns remain nullable, but traffic calculations
    # are sourced exclusively from the canonical physical-time publication.
    context["kinematics_run_id"] = None
    context["kinematics_signature"] = None
    context["sumo_run_id"] = None
    context["sumo_signature"] = None
    context["kinematics_time_basis"] = "physical_clock_anchors"
    context["traffic_y_transform"] = "native_aerial_y"
    return context


def load_geometry(connection, context: dict) -> tuple[dict | None, list[Line]]:
    geometry = connection.execute(
        """
        SELECT geometry.id,geometry.version,geometry.name,geometry.direction_labels,
               geometry.parameters,
               (SELECT count(*) FROM core.road_lane_geometry AS lane
                WHERE lane.calibration_id=geometry.calibration_id)::integer AS lane_count,
               (SELECT count(*) FROM analysis.traffic_analysis_area AS area
                WHERE area.geometry_version_id=geometry.id)::integer AS area_count
        FROM analysis.traffic_geometry_version AS geometry
        WHERE site_id=%s AND calibration_id=%s AND status='active'
        ORDER BY version DESC LIMIT 1
        """,
        (context["site_id"], context["calibration_id"]),
    ).fetchone()
    if geometry is None:
        return None, []
    rows = connection.execute(
        """
        SELECT id,line_key,line_type,direction_mode,ST_AsGeoJSON(line)::jsonb AS geometry
        FROM analysis.traffic_detection_line
        WHERE geometry_version_id=%s ORDER BY line_key
        """,
        (geometry["id"],),
    ).fetchall()
    lines = [
        Line(
            id=row["id"],
            key=row["line_key"],
            line_type=row["line_type"],
            direction_mode=row["direction_mode"],
            points=tuple((float(point[0]), float(point[1])) for point in row["geometry"]["coordinates"]),
        )
        for row in rows
    ]
    return geometry, lines


def load_samples(connection, context: dict) -> dict[int, list[Sample]]:
    rows = connection.execute(
        """
        SELECT sample.flag AS vehicle_id,sample.classid AS class_id,sample.frameid AS frame_number,
               sample.direction,
               sample.physical_time_seconds AS time_seconds,
               sample.bottom_center_x_m AS x_smooth_m,sample.bottom_center_y_m AS y_smooth_m,sample.speed_mps,
               sample.acceleration_mps2 AS longitudinal_acceleration_mps2,
               sample.derivative_valid AS speed_valid,
               sample.derivative_valid AS acceleration_valid
        FROM tracking.carlist AS sample
        JOIN tracking.physical_kinematics_run AS kinematics
          ON kinematics.id=%s
        JOIN tracking.physical_track_run AS physical_track
          ON physical_track.id=kinematics.physical_track_run_id
         AND physical_track.run_id=sample.run_id
        WHERE sample.flag>0 AND sample.physical_time_seconds IS NOT NULL
        ORDER BY sample.flag,sample.physical_time_seconds,sample.frameid
        """,
        (context["physical_kinematics_run_id"],),
    ).fetchall()
    by_vehicle: dict[int, list[Sample]] = defaultdict(list)
    for row in rows:
        by_vehicle[int(row["vehicle_id"])].append(
            Sample(
                vehicle_id=int(row["vehicle_id"]),
                class_id=int(row["class_id"]) if row["class_id"] is not None else None,
                frame=int(row["frame_number"]),
                time=float(row["time_seconds"]),
                x=float(row["x_smooth_m"]) if row["x_smooth_m"] is not None else None,
                y=float(row["y_smooth_m"]) if row["y_smooth_m"] is not None else None,
                speed=float(row["speed_mps"]) if row["speed_mps"] is not None else None,
                acceleration=float(row["longitudinal_acceleration_mps2"]) if row["longitudinal_acceleration_mps2"] is not None else None,
                speed_valid=bool(row["speed_valid"]),
                acceleration_valid=bool(row["acceleration_valid"]),
                direction=int(row["direction"]) if row["direction"] in (0, 1) else None,
            )
        )
    if not by_vehicle:
        raise ValueError("kinematics run 沒有 sample")
    return dict(by_vehicle)


def load_lane_samples(connection, context: dict) -> dict[int, list[tuple[float, str]]]:
    return {}


def load_gap_values(connection, context: dict) -> tuple[list[float], list[float]]:
    return [], []


def class_threshold(class_id: int | None, base: float, overrides: dict[str, float]) -> float:
    name = CLASS_NAMES.get(class_id, "unknown")
    return float(overrides.get(name, overrides.get(str(class_id), base)))


def _event_row(
    event: Sequence[Sample],
    *,
    threshold: float,
    braking: bool,
    direction: str,
    lane_id: str | None,
) -> tuple:
    values = [float(sample.acceleration) for sample in event if sample.acceleration is not None]
    critical = min(event, key=lambda sample: float(sample.acceleration)) if braking else max(event, key=lambda sample: float(sample.acceleration))
    return (
        event[0].vehicle_id,
        event[0].class_id,
        event[0].frame,
        critical.frame,
        event[-1].frame,
        event[0].time,
        critical.time,
        event[-1].time,
        threshold,
        min(values) if braking else max(values),
        statistics.fmean(values),
        event[-1].time - event[0].time,
        critical.x,
        critical.y,
        direction,
        lane_id,
    )


def aggregate_trip_speeds(rows: Sequence[dict], *, running: bool = False) -> dict:
    speed_key = "running_speed" if running else "travel_speed"
    time_key = "trip_moving" if running else "travel_time"
    eligible = [
        row
        for row in rows
        if row.get("eligible_for_speed")
        and row.get(speed_key) is not None
        and row.get("reference_distance") is not None
        and row.get(time_key) is not None
        and float(row[time_key]) > 0
    ]
    values = [float(row[speed_key]) for row in eligible]
    result = describe(values)
    total_distance = sum(float(row["reference_distance"]) for row in eligible)
    total_time = sum(float(row[time_key]) for row in eligible)
    arithmetic_mean = result["mean"]
    space_mean = total_distance / total_time if total_time > 0 else None
    result.update(
        {
            "mean": space_mean,
            "space_mean": space_mean,
            "arithmetic_mean": arithmetic_mean,
            "total_reference_distance_m": total_distance,
            "total_time_seconds": total_time,
            "method": (
                "sum_reference_distance_over_sum_running_time"
                if running
                else "sum_reference_distance_over_sum_travel_time"
            ),
        }
    )
    return result


def _build_analysis_legacy(
    context: dict,
    geometry: dict | None,
    lines: Sequence[Line],
    samples_by_vehicle: dict[int, list[Sample]],
    lane_samples: dict[int, list[tuple[float, str]]],
    sgap_values: list[float],
    tgap_values: list[float],
    parameters: dict,
) -> dict:
    stop_speed = float(parameters["stop_speed_mps"])
    resume_speed = float(parameters["resume_speed_mps"])
    event_gap = float(parameters["event_maximum_gap_seconds"])
    stop_gap = float(parameters["stop_maximum_gap_seconds"])
    event_duration = float(parameters["event_minimum_duration_seconds"])
    stop_duration = float(parameters["minimum_stop_seconds"])
    resume_duration = float(parameters["minimum_resume_seconds"])
    lane_duration = float(parameters["lane_change_minimum_duration_seconds"])
    braking_overrides = dict(parameters.get("hard_braking_class_overrides_mps2") or {})
    acceleration_overrides = dict(parameters.get("hard_acceleration_class_overrides_mps2") or {})
    counting_lines = [line for line in lines if line.line_type == "counting"]
    entry_lines = [line for line in lines if line.line_type == "entry"]
    exit_lines = [line for line in lines if line.line_type == "exit"]
    stop_lines = [line for line in lines if line.line_type == "stop"]
    lines_by_id = {line.id: line for line in lines}

    vehicle_rows: list[dict] = []
    braking_rows: list[tuple] = []
    acceleration_rows: list[tuple] = []
    crossings: list[Crossing] = []
    all_speeds: list[float] = []
    all_accelerations: list[float] = []

    for vehicle_id, samples in samples_by_vehicle.items():
        class_id = samples[0].class_id
        direction = direction_for(samples)
        speeds = [float(sample.speed) for sample in samples if sample.speed_valid and sample.speed is not None]
        accelerations = [float(sample.acceleration) for sample in samples if sample.acceleration_valid and sample.acceleration is not None]
        all_speeds.extend(speeds)
        all_accelerations.extend(accelerations)
        moving, stopped, stop_episodes, stop_go = stop_metrics(
            samples,
            stop_speed_mps=stop_speed,
            resume_speed_mps=resume_speed,
            minimum_stop_seconds=stop_duration,
            maximum_gap_seconds=stop_gap,
            minimum_resume_seconds=resume_duration,
        )
        dominant_lane, lane_changes = stable_lane_changes(
            lane_samples.get(vehicle_id, []), minimum_duration_seconds=lane_duration
        )
        vehicle_crossings = line_crossings(samples, lines, direction)
        crossings.extend(vehicle_crossings)
        counted_crossing = next((item for item in vehicle_crossings if item.line_type == "counting"), None)
        entry = next((item for item in vehicle_crossings if item.line_type == "entry"), None)
        exit_items = [item for item in vehicle_crossings if item.line_type == "exit" and (entry is None or item.time > entry.time)]
        exit_crossing = exit_items[-1] if exit_items else None
        travel_time = exit_crossing.time - entry.time if entry is not None and exit_crossing is not None else None
        delay = None
        free_flow_time = None
        if travel_time is not None and parameters.get("free_flow_speed_kmh") and entry and exit_crossing:
            entry_line = lines_by_id[entry.line_id]
            exit_line = lines_by_id[exit_crossing.line_id]
            entry_midpoint = (
                (entry_line.points[0][0] + entry_line.points[-1][0]) / 2.0,
                (entry_line.points[0][1] + entry_line.points[-1][1]) / 2.0,
            )
            exit_midpoint = (
                (exit_line.points[0][0] + exit_line.points[-1][0]) / 2.0,
                (exit_line.points[0][1] + exit_line.points[-1][1]) / 2.0,
            )
            reference_distance = math.hypot(exit_midpoint[0] - entry_midpoint[0], exit_midpoint[1] - entry_midpoint[1])
            free_flow_time = reference_distance / (float(parameters["free_flow_speed_kmh"]) / 3.6)
        if travel_time is not None and free_flow_time is not None:
            delay = max(0.0, travel_time - float(free_flow_time))

        braking_threshold = class_threshold(
            class_id, float(parameters["hard_braking_threshold_mps2"]), braking_overrides
        )
        vehicle_braking = acceleration_events(
            samples,
            threshold=braking_threshold,
            braking=True,
            maximum_gap_seconds=event_gap,
            minimum_duration_seconds=event_duration,
        )
        acceleration_threshold = class_threshold(
            class_id, float(parameters["hard_acceleration_threshold_mps2"]), acceleration_overrides
        )
        vehicle_acceleration = acceleration_events(
            samples,
            threshold=acceleration_threshold,
            braking=False,
            maximum_gap_seconds=event_gap,
            minimum_duration_seconds=event_duration,
        )
        braking_rows.extend(
            _event_row(event, threshold=braking_threshold, braking=True, direction=direction, lane_id=dominant_lane)
            for event in vehicle_braking
        )
        acceleration_rows.extend(
            _event_row(event, threshold=acceleration_threshold, braking=False, direction=direction, lane_id=dominant_lane)
            for event in vehicle_acceleration
        )
        speed_stats = describe(speeds)
        acceleration_stats = describe(accelerations)
        path_length = sum(
            math.hypot(float(after.x) - float(before.x), float(after.y) - float(before.y))
            for before, after in zip(samples, samples[1:])
            if before.x is not None and before.y is not None and after.x is not None and after.y is not None
        )
        vehicle_rows.append(
            {
                "vehicle_id": vehicle_id,
                "class_id": class_id,
                "direction": direction,
                "first_time": samples[0].time,
                "last_time": samples[-1].time,
                "duration": max(0.0, samples[-1].time - samples[0].time),
                "path_length": path_length,
                "speed": speed_stats,
                "acceleration": acceleration_stats,
                "moving": moving,
                "stopped": stopped,
                "stop_episodes": stop_episodes,
                "stop_go": stop_go,
                "hard_braking": len(vehicle_braking),
                "hard_acceleration": len(vehicle_acceleration),
                "counted": counted_crossing is not None,
                "counting_line_id": counted_crossing.line_id if counted_crossing else None,
                "entry_line_id": entry.line_id if entry else None,
                "exit_line_id": exit_crossing.line_id if exit_crossing else None,
                "travel_time": travel_time,
                "delay": delay,
                "dominant_lane": dominant_lane,
                "lane_changes": lane_changes if lane_samples.get(vehicle_id) else None,
            }
        )

    observation_start = min(samples[0].time for samples in samples_by_vehicle.values())
    observation_end = max(samples[-1].time for samples in samples_by_vehicle.values())
    class_counts = Counter(row["class_id"] for row in vehicle_rows)
    direction_labels = (geometry or {}).get("direction_labels") or {
        DIRECTION_UP: "上行",
        DIRECTION_DOWN: "下行",
        DIRECTION_UNKNOWN: "方向未定",
    }
    directions = []
    for key, count in sorted(Counter(row["direction"] for row in vehicle_rows).items()):
        rows = [row for row in vehicle_rows if row["direction"] == key]
        direction_speeds = [row["speed"]["mean"] for row in rows if row["speed"]["mean"] is not None]
        directions.append(
            {
                "key": key,
                "label": direction_labels.get(key, "方向未定"),
                "track_count": count,
                "crossing_count": sum(bool(row["counted"]) for row in rows) if counting_lines else None,
                "mean_speed_mps": statistics.fmean(direction_speeds) if direction_speeds else None,
            }
        )
    lane_summary = []
    for lane_id, count in sorted(Counter(row["dominant_lane"] for row in vehicle_rows if row["dominant_lane"]).items()):
        rows = [row for row in vehicle_rows if row["dominant_lane"] == lane_id]
        values = [row["speed"]["mean"] for row in rows if row["speed"]["mean"] is not None]
        lane_summary.append(
            {"lane_id": lane_id, "track_count": count, "mean_speed_mps": statistics.fmean(values) if values else None}
        )

    cells = spatial_cells(samples_by_vehicle, cell_size_m=float(parameters["spatial_cell_size_m"]), stop_speed_mps=stop_speed)
    first_formal_crossing: dict[int, Crossing] = {}
    for crossing in sorted(
        (item for item in crossings if item.line_type == "counting"),
        key=lambda item: item.time,
    ):
        first_formal_crossing.setdefault(crossing.vehicle_id, crossing)
    formal_crossings = list(first_formal_crossing.values())
    headways: list[float] = []
    by_line_direction: dict[tuple[UUID, str], list[float]] = defaultdict(list)
    for crossing in formal_crossings:
        by_line_direction[(crossing.line_id, crossing.direction)].append(crossing.time)
    for times in by_line_direction.values():
        ordered = sorted(times)
        headways.extend(after - before for before, after in zip(ordered, ordered[1:]) if after > before)
    availability = {
        "formal_volume": bool(counting_lines),
        "lane_geometry": bool(geometry and geometry.get("lane_count")),
        "sumo_lane_statistics": bool(lane_samples),
        "travel_time": bool(entry_lines and exit_lines),
        "delay": bool(entry_lines and exit_lines and parameters.get("free_flow_speed_kmh") is not None),
        "spatial_heatmap": True,
        "queue": False,
        "queue_reason": "road_section 不適用" if context.get("road_type") == "road_section" else ("尚未設定停止線／排隊區域" if not stop_lines else "尚未執行排隊分析"),
        "time_headway": bool(counting_lines),
        "sgap_tgap": bool(sgap_values or tgap_values),
    }
    class_composition = []
    for class_id, count in sorted(class_counts.items(), key=lambda item: (-item[1], item[0] if item[0] is not None else 999)):
        class_composition.append(
            {
                "class_id": class_id,
                "name": CLASS_NAMES.get(class_id, f"class_{class_id}"),
                "count": count,
                "share": count / len(vehicle_rows) if vehicle_rows else 0,
            }
        )
    travel_values = [row["travel_time"] for row in vehicle_rows if row["travel_time"] is not None]
    delay_values = [row["delay"] for row in vehicle_rows if row["delay"] is not None]
    summary = {
        "scope": {
            "title": "整段影片交通運行分析",
            "excluded_metrics": ["TTC", "PET", "DRAC", "MDRAC"],
            "single_vehicle_selection": False,
        },
        "observation": {
            "start_seconds": observation_start,
            "end_seconds": observation_end,
            "duration_seconds": observation_end - observation_start,
        },
        "volume": {
            "track_count": len(vehicle_rows),
            "crossing_count": len(formal_crossings) if counting_lines else None,
            "counting_method": "detection_line_crossing" if counting_lines else "not_configured",
            "warning": None if counting_lines else "軌跡數不是正式交通量；請先設定偵測線。",
        },
        "classes": class_composition,
        "classification_quality": {
            "status": "qa_required",
            "warning": "大型車比例異常偏高，正式發布車種組成前需抽樣檢查。",
        },
        "speed_mps": {**describe(all_speeds), "histogram": histogram(all_speeds)},
        "acceleration_mps2": {**describe(all_accelerations), "histogram": histogram(all_accelerations)},
        "events": {
            "hard_braking": len(braking_rows),
            "hard_acceleration": len(acceleration_rows),
            "hard_braking_threshold_mps2": parameters["hard_braking_threshold_mps2"],
            "hard_acceleration_threshold_mps2": parameters["hard_acceleration_threshold_mps2"],
            "merge_rule": {
                "maximum_gap_seconds": event_gap,
                "minimum_duration_seconds": event_duration,
            },
        },
        "operation": {
            "moving_time_seconds": sum(float(row["moving"]) for row in vehicle_rows),
            "stopped_time_seconds": sum(float(row["stopped"]) for row in vehicle_rows),
            "stop_episode_count": sum(int(row["stop_episodes"]) for row in vehicle_rows),
            "stop_go_count": sum(int(row["stop_go"]) for row in vehicle_rows),
            "stop_speed_mps": stop_speed,
        },
        "directions": directions,
        "lanes": lane_summary,
        "lane_change": {
            "event_count": sum(int(row["lane_changes"] or 0) for row in vehicle_rows),
            "minimum_persistence_seconds": lane_duration,
            "status": "preliminary" if lane_samples else "unavailable",
        },
        "travel_time_seconds": describe(travel_values),
        "delay_seconds": describe(delay_values),
        "gaps": {
            "sgap_m": {**describe(sgap_values), "histogram": histogram(sgap_values)},
            "tgap_seconds": {**describe(tgap_values), "histogram": histogram(tgap_values)},
            "time_headway_seconds": {**describe(headways), "histogram": histogram(headways)},
            "time_headway_status": "available_from_counting_line" if counting_lines else "not_configured",
            "note": "TGAP 是獨立的正式安全指標，不等同偵測線 Time Headway。",
        },
        "spatial": {
            "cell_size_m": parameters["spatial_cell_size_m"],
            "cell_count": len(cells),
            "speed_normalization": "distance_weighted",
        },
        "geometry": {
            "configured": geometry is not None,
            "version": geometry["version"] if geometry else None,
            "geometry_version_id": str(geometry["id"]) if geometry else None,
            "counting_lines": len(counting_lines),
            "entry_lines": len(entry_lines),
            "exit_lines": len(exit_lines),
            "stop_lines": len(stop_lines),
        },
    }
    return {
        "vehicle_rows": vehicle_rows,
        "braking_rows": braking_rows,
        "acceleration_rows": acceleration_rows,
        "crossings": formal_crossings,
        "line_crossings": crossings,
        "cells": cells,
        "summary": summary,
        "availability": availability,
        "observation_start": observation_start,
        "observation_end": observation_end,
    }


def build_analysis(
    context: dict,
    geometry: dict | None,
    lines: Sequence[Line],
    samples_by_vehicle: dict[int, list[Sample]],
    lane_samples: dict[int, list[tuple[float, str]]],
    sgap_values: list[float],
    tgap_values: list[float],
    parameters: dict,
) -> dict:
    """Build traffic statistics, including generic pooled running space-mean speed."""
    stop_speed = float(parameters["stop_speed_mps"])
    resume_speed = float(parameters["resume_speed_mps"])
    event_gap = float(parameters["event_maximum_gap_seconds"])
    stop_gap = float(parameters["stop_maximum_gap_seconds"])
    event_duration = float(parameters["event_minimum_duration_seconds"])
    stop_duration = float(parameters["minimum_stop_seconds"])
    resume_duration = float(parameters["minimum_resume_seconds"])
    lane_duration = float(parameters["lane_change_minimum_duration_seconds"])
    non_traffic_dwell = float(parameters.get("non_traffic_dwell_minimum_seconds", 300.0))
    outlier_threshold = float(parameters.get("travel_time_modified_z_threshold", 4.45))
    braking_overrides = dict(parameters.get("hard_braking_class_overrides_mps2") or {})
    acceleration_overrides = dict(parameters.get("hard_acceleration_class_overrides_mps2") or {})
    counting_lines = [line for line in lines if line.line_type == "counting"]
    entry_lines = [line for line in lines if line.line_type == "entry"]
    exit_lines = [line for line in lines if line.line_type == "exit"]
    stop_lines = [line for line in lines if line.line_type == "stop"]
    lines_by_id = {line.id: line for line in lines}

    vehicle_rows: list[dict] = []
    stop_rows: list[dict] = []
    braking_rows: list[tuple] = []
    acceleration_rows: list[tuple] = []
    crossings: list[Crossing] = []
    all_speeds: list[float] = []
    all_accelerations: list[float] = []

    for vehicle_id, samples in samples_by_vehicle.items():
        class_id = samples[0].class_id
        direction = direction_for(samples)
        speeds = [float(sample.speed) for sample in samples if sample.speed_valid and sample.speed is not None]
        accelerations = [
            float(sample.acceleration)
            for sample in samples
            if sample.acceleration_valid and sample.acceleration is not None
        ]
        all_speeds.extend(speeds)
        all_accelerations.extend(accelerations)
        moving, stopped, stop_count, stop_go = stop_metrics(
            samples,
            stop_speed_mps=stop_speed,
            resume_speed_mps=resume_speed,
            minimum_stop_seconds=stop_duration,
            maximum_gap_seconds=stop_gap,
            minimum_resume_seconds=resume_duration,
        )
        dominant_lane, lane_changes = stable_lane_changes(
            lane_samples.get(vehicle_id, []), minimum_duration_seconds=lane_duration
        )
        vehicle_crossings = line_crossings(samples, lines, direction)
        crossings.extend(vehicle_crossings)
        counted_crossing = next((item for item in vehicle_crossings if item.line_type == "counting"), None)
        entry = next((item for item in vehicle_crossings if item.line_type == "entry"), None)
        exit_items = [
            item
            for item in vehicle_crossings
            if item.line_type == "exit" and (entry is None or item.time > entry.time)
        ]
        exit_crossing = exit_items[-1] if exit_items else None
        travel_time = exit_crossing.time - entry.time if entry is not None and exit_crossing is not None else None
        reference_distance = reference_line_distance(entry, exit_crossing, lines_by_id)
        travel_speed = (
            reference_distance / travel_time
            if reference_distance is not None and travel_time is not None and travel_time > 0
            else None
        )
        trip_start = entry.time if entry else samples[0].time
        trip_end = exit_crossing.time if exit_crossing else samples[-1].time
        measured_trip_moving, trip_stopped = interval_exposure(
            samples,
            start_time=trip_start,
            end_time=trip_end,
            stop_speed_mps=stop_speed,
        )
        trip_moving = running_time_seconds(
            travel_time,
            measured_trip_moving,
            trip_stopped,
        )
        running_speed = (
            reference_distance / trip_moving
            if reference_distance is not None and trip_moving > 0
            else None
        )
        vehicle_stop_rows = stop_episode_rows(
            samples,
            start_time=trip_start,
            end_time=trip_end,
            stop_speed_mps=stop_speed,
            minimum_stop_seconds=stop_duration,
            maximum_gap_seconds=stop_gap,
            non_traffic_dwell_minimum_seconds=non_traffic_dwell,
        )
        stop_rows.extend(vehicle_stop_rows)

        quality_flags: list[str] = []
        exclusion_reason = None
        if travel_time is None or reference_distance is None or travel_time <= 0:
            exclusion_reason = "incomplete_reference_traversal"
            quality_flags.append(exclusion_reason)
        elif any(row["classification"] == "long_dwell_non_traffic" for row in vehicle_stop_rows):
            exclusion_reason = "long_dwell_non_traffic"
            quality_flags.append(exclusion_reason)
        eligible_for_speed = exclusion_reason is None

        delay = None
        free_flow_time = None
        if (
            travel_time is not None
            and reference_distance is not None
            and parameters.get("free_flow_speed_kmh")
        ):
            free_flow_time = reference_distance / (float(parameters["free_flow_speed_kmh"]) / 3.6)
        if travel_time is not None and free_flow_time is not None:
            delay = max(0.0, travel_time - float(free_flow_time))

        braking_threshold = class_threshold(
            class_id, float(parameters["hard_braking_threshold_mps2"]), braking_overrides
        )
        vehicle_braking = acceleration_events(
            samples,
            threshold=braking_threshold,
            braking=True,
            maximum_gap_seconds=event_gap,
            minimum_duration_seconds=event_duration,
        )
        acceleration_threshold = class_threshold(
            class_id, float(parameters["hard_acceleration_threshold_mps2"]), acceleration_overrides
        )
        vehicle_acceleration = acceleration_events(
            samples,
            threshold=acceleration_threshold,
            braking=False,
            maximum_gap_seconds=event_gap,
            minimum_duration_seconds=event_duration,
        )
        braking_rows.extend(
            _event_row(event, threshold=braking_threshold, braking=True, direction=direction, lane_id=dominant_lane)
            for event in vehicle_braking
        )
        acceleration_rows.extend(
            _event_row(event, threshold=acceleration_threshold, braking=False, direction=direction, lane_id=dominant_lane)
            for event in vehicle_acceleration
        )
        speed_stats = describe(speeds)
        acceleration_stats = describe(accelerations)
        path_length = sum(
            math.hypot(float(after.x) - float(before.x), float(after.y) - float(before.y))
            for before, after in zip(samples, samples[1:])
            if before.x is not None and before.y is not None and after.x is not None and after.y is not None
        )
        vehicle_rows.append(
            {
                "vehicle_id": vehicle_id,
                "class_id": class_id,
                "direction": direction,
                "first_time": samples[0].time,
                "last_time": samples[-1].time,
                "duration": max(0.0, samples[-1].time - samples[0].time),
                "path_length": path_length,
                "speed": speed_stats,
                "acceleration": acceleration_stats,
                "moving": moving,
                "stopped": stopped,
                "stop_episodes": stop_count,
                "stop_go": stop_go,
                "hard_braking": len(vehicle_braking),
                "hard_acceleration": len(vehicle_acceleration),
                "counted": counted_crossing is not None,
                "counting_line_id": counted_crossing.line_id if counted_crossing else None,
                "entry_line_id": entry.line_id if entry else None,
                "exit_line_id": exit_crossing.line_id if exit_crossing else None,
                "entry_time": entry.time if entry else None,
                "exit_time": exit_crossing.time if exit_crossing else None,
                "reference_distance": reference_distance,
                "travel_time": travel_time,
                "travel_speed": travel_speed,
                "trip_moving": trip_moving if travel_time is not None else None,
                "trip_stopped": trip_stopped if travel_time is not None else None,
                "running_speed": running_speed,
                "eligible_for_speed": eligible_for_speed,
                "speed_exclusion_reason": exclusion_reason,
                "quality_flags": quality_flags,
                "travel_time_modified_z": None,
                "delay": delay,
                "dominant_lane": dominant_lane,
                "lane_changes": lane_changes if lane_samples.get(vehicle_id) else None,
            }
        )

    mark_log_travel_time_outliers(vehicle_rows, outlier_threshold)
    observation_start = min(samples[0].time for samples in samples_by_vehicle.values())
    observation_end = max(samples[-1].time for samples in samples_by_vehicle.values())
    class_counts = Counter(row["class_id"] for row in vehicle_rows)
    direction_labels = (geometry or {}).get("direction_labels") or {
        DIRECTION_UP: "上行",
        DIRECTION_DOWN: "下行",
        DIRECTION_UNKNOWN: "方向未定",
    }
    directions = []
    for key, count in sorted(Counter(row["direction"] for row in vehicle_rows).items()):
        rows = [row for row in vehicle_rows if row["direction"] == key]
        travel_summary = aggregate_trip_speeds(rows)
        running_summary = aggregate_trip_speeds(rows, running=True)
        directions.append(
            {
                "key": key,
                "label": direction_labels.get(key, "方向未定"),
                "track_count": count,
                "eligible_trip_count": travel_summary["count"],
                "crossing_count": sum(bool(row["counted"]) for row in rows) if counting_lines else None,
                "mean_speed_mps": running_summary["mean"],
                "travel_speed_mps": travel_summary["mean"],
                "running_speed_mps": running_summary["mean"],
            }
        )
    lane_summary = []
    for lane_id, count in sorted(
        Counter(row["dominant_lane"] for row in vehicle_rows if row["dominant_lane"]).items()
    ):
        rows = [row for row in vehicle_rows if row["dominant_lane"] == lane_id]
        travel_summary = aggregate_trip_speeds(rows)
        lane_summary.append(
            {
                "lane_id": lane_id,
                "track_count": count,
                "eligible_trip_count": travel_summary["count"],
                "mean_speed_mps": aggregate_trip_speeds(rows, running=True)["mean"],
                "travel_speed_mps": travel_summary["mean"],
                "running_speed_mps": aggregate_trip_speeds(rows, running=True)["mean"],
            }
        )

    cells = spatial_cells(
        samples_by_vehicle,
        cell_size_m=float(parameters["spatial_cell_size_m"]),
        stop_speed_mps=stop_speed,
    )
    first_formal_crossing: dict[int, Crossing] = {}
    for crossing in sorted(
        (item for item in crossings if item.line_type == "counting"),
        key=lambda item: item.time,
    ):
        first_formal_crossing.setdefault(crossing.vehicle_id, crossing)
    formal_crossings = list(first_formal_crossing.values())
    headways: list[float] = []
    by_line_direction: dict[tuple[UUID, str], list[float]] = defaultdict(list)
    for crossing in formal_crossings:
        by_line_direction[(crossing.line_id, crossing.direction)].append(crossing.time)
    for times in by_line_direction.values():
        ordered = sorted(times)
        headways.extend(after - before for before, after in zip(ordered, ordered[1:]) if after > before)

    travel_speed_summary = aggregate_trip_speeds(vehicle_rows)
    road_length = context.get("road_length_m")
    if road_length is None or not math.isfinite(float(road_length)) or float(road_length) <= 0:
        raise ValueError("Run 缺少正數道路長度，無法依四分之一道路長度規則計算運行空間平均速度")
    sample_intervals = []
    running_samples: dict[int, list[dict]] = {}
    running_directions: dict[int, int | None] = {}
    for vehicle_id, samples in samples_by_vehicle.items():
        ordered = sorted(samples, key=lambda item: (item.time, item.frame))
        running_samples[vehicle_id] = [
            {
                "frame": item.frame,
                "time": item.time,
                "x": item.x,
                "y": item.y,
                "quality_valid": item.speed_valid,
            }
            for item in ordered
        ]
        saved_directions = {item.direction for item in ordered}
        running_directions[vehicle_id] = (
            next(iter(saved_directions))
            if len(saved_directions) == 1 and next(iter(saved_directions)) in (0, 1)
            else None
        )
        for before, after in zip(ordered, ordered[1:]):
            dt = after.time - before.time
            if (
                dt > 0 and before.speed_valid and after.speed_valid
                and before.x is not None and before.y is not None
                and after.x is not None and after.y is not None
            ):
                sample_intervals.append(dt)
    if not sample_intervals:
        raise ValueError("Run 沒有有效的相鄰物理取樣時間，無法設定運行速度平滑窗")
    median_interval = statistics.median(sample_intervals)
    running_parameters = {
        "stop_speed_mps": stop_speed,
        "minimum_stop_seconds": stop_duration,
        "resume_speed_mps": resume_speed,
        "minimum_resume_seconds": resume_duration,
        "smoothing_window_seconds": 3.0 * median_interval,
        "maximum_observation_gap_seconds": 1.5 * median_interval,
    }
    running_result = calculate_running_space_mean_speed(
        running_samples,
        road_length_m=float(road_length),
        direction_by_vehicle=running_directions,
        parameters=running_parameters,
    )
    running_vehicle_speeds = [
        row["distance_run_m"] / row["time_run_seconds"]
        for row in running_result["tracks"]
        if row.get("eligible") and row.get("time_run_seconds", 0) > 0
    ]
    running_space_mean_mps = running_result["speed_kmh"] / 3.6 if running_result["speed_kmh"] is not None else None
    running_speed_summary = describe(running_vehicle_speeds)
    running_speed_summary.update({
        "mean": running_space_mean_mps,
        "space_mean": running_space_mean_mps,
        "arithmetic_mean": statistics.fmean(running_vehicle_speeds) if running_vehicle_speeds else None,
        "total_running_distance_m": running_result["distance_run_m"],
        "total_time_seconds": running_result["time_run_seconds"],
        "method": running_result["method"],
        "histogram": histogram(running_vehicle_speeds),
    })
    running_result["speed_mps"] = running_space_mean_mps
    running_result["road_length_m"] = float(road_length)
    running_result["running_track_count"] = len(running_vehicle_speeds)
    complete_travel_times = [
        float(row["travel_time"])
        for row in vehicle_rows
        if row["entry_time"] is not None and row["exit_time"] is not None and row["travel_time"] is not None
    ]
    tracks_by_vehicle = {int(row["vehicle_id"]): row for row in running_result["tracks"]}
    for row in vehicle_rows:
        result = tracks_by_vehicle.get(int(row["vehicle_id"]), {})
        is_effective = bool(result.get("eligible"))
        span = float(result.get("time_span_seconds") or 0.0)
        y_progress = float(result.get("y_progress_m") or 0.0)
        run_time = float(result.get("time_run_seconds") or 0.0)
        run_distance = float(result.get("distance_run_m") or 0.0)
        has_effective_time = is_effective and span > 0 and y_progress > 0
        has_running_time = is_effective and run_time > 0
        row["travel_time"] = span if has_effective_time else None
        row["travel_speed"] = y_progress / span if has_effective_time else None
        row["trip_moving"] = run_time if has_running_time else None
        row["trip_stopped"] = float(result.get("time_stop_seconds") or 0.0) if is_effective else None
        row["running_speed"] = run_distance / run_time if has_running_time else None
        row["delay"] = (
            max(0.0, span - y_progress / (float(parameters["free_flow_speed_kmh"]) / 3.6))
            if has_effective_time and parameters.get("free_flow_speed_kmh") is not None else None
        )
        row["eligible_for_speed"] = has_running_time
        row["speed_exclusion_reason"] = (
            result.get("reason") if not is_effective else (None if has_running_time else "no_classified_running_time")
        )
        row["quality_flags"] = [
            flag for flag in row["quality_flags"]
            if flag not in {"incomplete_reference_traversal", "long_dwell_non_traffic"}
        ]
        if row["speed_exclusion_reason"]:
            row["quality_flags"].append(row["speed_exclusion_reason"])
    eligible_rows = [row for row in vehicle_rows if row["eligible_for_speed"]]
    for direction_row in directions:
        direction_key = 0 if direction_row["key"] == DIRECTION_UP else 1 if direction_row["key"] == DIRECTION_DOWN else None
        if direction_key is None:
            direction_row["mean_speed_mps"] = None
            direction_row["running_speed_mps"] = None
            direction_row["effective_track_count"] = 0
            direction_row["eligible_trip_count"] = 0
            continue
        directional_result = calculate_running_space_mean_speed(
            {vehicle_id: vehicle_samples for vehicle_id, vehicle_samples in running_samples.items()
             if running_directions.get(vehicle_id) == direction_key},
            road_length_m=float(road_length),
            direction_by_vehicle=running_directions,
            parameters=running_parameters,
        )
        directional_speed = directional_result["speed_kmh"] / 3.6 if directional_result["speed_kmh"] is not None else None
        direction_row["mean_speed_mps"] = directional_speed
        direction_row["running_speed_mps"] = directional_speed
        direction_row["effective_track_count"] = directional_result["eligible_track_count"]
        direction_row["eligible_trip_count"] = directional_result["eligible_track_count"]
    eligible_travel_speeds = [
        float(row["travel_speed"]) for row in eligible_rows if row["travel_speed"] is not None
    ]
    travel_speed_summary["histogram"] = histogram(eligible_travel_speeds)
    crossing_speed_values = [
        float(crossing.speed_mps)
        for crossing in formal_crossings
        if crossing.speed_mps is not None
    ]
    sample_speed_summary = {**describe(all_speeds), "histogram": histogram(all_speeds)}
    effective_tracks = [row for row in running_result["tracks"] if row.get("eligible")]
    observed_tracks = [
        row for row in effective_tracks
        if float(row.get("time_span_seconds") or 0) > 0 and float(row.get("y_progress_m") or 0) > 0
    ]
    effective_times = [float(row["time_span_seconds"]) for row in observed_tracks]
    effective_distances = [float(row["y_progress_m"]) for row in observed_tracks]
    effective_speeds = [distance / duration for distance, duration in zip(effective_distances, effective_times)]
    effective_travel_speed = describe(effective_speeds)
    pooled_effective_speed = sum(effective_distances) / sum(effective_times) if sum(effective_times) > 0 else None
    effective_travel_speed.update({
        "mean": pooled_effective_speed,
        "space_mean": pooled_effective_speed,
        "arithmetic_mean": statistics.fmean(effective_speeds) if effective_speeds else None,
        "total_reference_distance_m": sum(effective_distances),
        "total_time_seconds": sum(effective_times),
        "method": "sum_directed_y_progress_over_effective_observation_span",
        "histogram": histogram(effective_speeds),
    })
    free_flow_speed_kmh = parameters.get("free_flow_speed_kmh")
    effective_delay_values = []
    if free_flow_speed_kmh is not None:
        free_flow_mps = float(free_flow_speed_kmh) / 3.6
        if not math.isfinite(free_flow_mps) or free_flow_mps <= 0:
            raise ValueError("free_flow_speed_kmh 必須是有限正數")
        effective_delay_values = [
            max(0.0, duration - distance / free_flow_mps)
            for distance, duration in zip(effective_distances, effective_times)
        ]
    exclusion_reasons = Counter(
        row["speed_exclusion_reason"] for row in vehicle_rows if row["speed_exclusion_reason"]
    )
    outlier_count = sum("travel_time_log_mad_outlier" in row["quality_flags"] for row in vehicle_rows)
    availability = {
        "formal_volume": bool(counting_lines),
        "lane_geometry": bool(geometry and geometry.get("lane_count")),
        "sumo_lane_statistics": bool(lane_samples),
        "effective_volume": bool(effective_tracks),
        "travel_time": bool(effective_times),
        "travel_speed": pooled_effective_speed is not None,
        "running_speed": running_space_mean_mps is not None,
        "crossing_speed": bool(crossing_speed_values),
        "delay": bool(effective_delay_values),
        "spatial_heatmap": True,
        "queue": False,
        "queue_reason": "road_section 不適用" if context.get("road_type") == "road_section" else ("尚未設定停止線／排隊區域" if not stop_lines else "尚未執行排隊分析"),
        "time_headway": bool(counting_lines),
        "sgap_tgap": bool(sgap_values or tgap_values),
    }
    class_composition = []
    for class_id, count in sorted(
        class_counts.items(), key=lambda item: (-item[1], item[0] if item[0] is not None else 999)
    ):
        class_composition.append(
            {
                "class_id": class_id,
                "name": CLASS_NAMES.get(class_id, f"class_{class_id}"),
                "count": count,
                "share": count / len(vehicle_rows) if vehicle_rows else 0,
            }
        )
    travel_values = complete_travel_times
    eligible_travel_values = [row["travel_time"] for row in eligible_rows if row["travel_time"] is not None]
    summary = {
        "scope": {
            "title": "整段影片交通運行分析",
            "excluded_metrics": ["TTC", "PET", "DRAC", "MDRAC"],
            "single_vehicle_selection": False,
        },
        "methodology": {
            "time_basis": context.get("kinematics_time_basis", "physical_clock_anchors"),
            "coordinate_y_transform": context.get("traffic_y_transform", "native_aerial_y"),
            "primary_speed": running_result["method"],
            "primary_formula": "3.6 * sum(D_run_m) / sum(T_run_seconds)",
            "travel_speed_formula": "sum(directed_y_progress_m) / sum(effective_observation_span_seconds)",
            "travel_time_population": "quarter_length_eligible_merged_flag_tracks",
            "travel_time_definition": "first_to_last_physical_observation_span",
            "running_time_definition": "confirmed_run_intervals_with_physical_xy_path_distance",
            "signal_and_congestion_delay_included": True,
            "long_dwell_non_traffic_excluded": True,
            "non_traffic_dwell_minimum_seconds": non_traffic_dwell,
            "statistical_outlier_rule": "log_travel_time_modified_z",
            "statistical_outlier_threshold": outlier_threshold,
            "statistical_outlier_alone_excluded": False,
            "sample_mean_role": "diagnostic_vehicle_time_exposure_only",
        },
        "observation": {
            "start_seconds": observation_start,
            "end_seconds": observation_end,
            "duration_seconds": observation_end - observation_start,
        },
        "volume": {
            "track_count": len(vehicle_rows),
            "crossing_count": len(formal_crossings) if counting_lines else None,
            "counting_method": "detection_line_crossing" if counting_lines else "not_configured",
            "effective_count": len(effective_tracks),
            "effective_count_method": "merged_flag_directional_y_progress_at_least_quarter_road_length",
        },
        "classes": class_composition,
        "speed_population": {
            "complete_trip_count": sum(
                row["entry_time"] is not None and row["exit_time"] is not None
                for row in vehicle_rows
            ),
            "eligible_trip_count": len(eligible_rows),
            "effective_observation_track_count": len(effective_tracks),
            "excluded_track_count": len(vehicle_rows) - len(eligible_rows),
            "exclusion_reasons": dict(sorted(exclusion_reasons.items())),
            "statistical_outlier_count": outlier_count,
        },
        "speed_mps": running_speed_summary,
        "travel_speed_mps": effective_travel_speed,
        "running_speed_mps": running_speed_summary,
        "running_space_mean_speed": running_result,
        "travel_time_seconds": describe(effective_times),
        "effective_travel_time_seconds": describe(effective_times),
        "delay_seconds": describe(effective_delay_values),
        "effective_trajectory_metrics": {
            "effective_trajectory_count": len(effective_tracks),
            "effective_trajectory_count_by_direction": {
                "up": sum(row.get("direction") == 0 for row in effective_tracks),
                "down": sum(row.get("direction") == 1 for row in effective_tracks),
            },
            "travel_time_count": len(effective_times),
            "travel_speed_mps": effective_travel_speed,
            "delay_count": len(effective_delay_values),
            "free_flow_speed_kmh": free_flow_speed_kmh,
            "delay_unavailable_reason": None if free_flow_speed_kmh is not None else "free_flow_speed_not_configured",
            "travel_time_definition": "first_to_last_physical_observation_span",
            "distance_definition": "directed_y_progress_between_first_and_last_valid_positions",
            "delay_formula": "max(0, effective_observation_span - directed_y_progress / free_flow_speed_mps)" if free_flow_speed_kmh is not None else None,
        },
        "counting_line_speed_mps": {
            **describe(crossing_speed_values),
            "histogram": histogram(crossing_speed_values),
        },
        "sample_exposure_speed_mps": sample_speed_summary,
        "acceleration_mps2": {**describe(all_accelerations), "histogram": histogram(all_accelerations)},
        "hard_braking": {
            "event_count": len(braking_rows),
            "base_threshold_mps2": parameters["hard_braking_threshold_mps2"],
            "class_overrides_mps2": braking_overrides,
        },
        "hard_acceleration": {
            "event_count": len(acceleration_rows),
            "base_threshold_mps2": parameters["hard_acceleration_threshold_mps2"],
            "class_overrides_mps2": acceleration_overrides,
        },
        "stops": {
            "moving_time_seconds": sum(float(row["moving"]) for row in vehicle_rows),
            "stopped_time_seconds": sum(float(row["stopped"]) for row in vehicle_rows),
            "stop_episode_count": sum(int(row["stop_episodes"]) for row in vehicle_rows),
            "stop_go_count": sum(int(row["stop_go"]) for row in vehicle_rows),
            "classified_trip_stop_count": len(stop_rows),
            "long_dwell_non_traffic_count": sum(
                row["classification"] == "long_dwell_non_traffic" for row in stop_rows
            ),
            "stop_speed_mps": stop_speed,
        },
        "directions": directions,
        "lanes": lane_summary,
        "lane_change": {
            "event_count": sum(int(row["lane_changes"] or 0) for row in vehicle_rows),
            "minimum_persistence_seconds": lane_duration,
            "status": "preliminary" if lane_samples else "unavailable",
        },
        "complete_travel_time_seconds": describe(travel_values),
        "eligible_travel_time_seconds": describe(effective_times),
        "gaps": {
            "sgap_m": {**describe(sgap_values), "histogram": histogram(sgap_values)},
            "tgap_seconds": {**describe(tgap_values), "histogram": histogram(tgap_values)},
            "time_headway_seconds": {**describe(headways), "histogram": histogram(headways)},
            "time_headway_status": "available_from_counting_line" if counting_lines else "not_configured",
            "note": "TGAP 是獨立的正式安全指標，不等同偵測線 Time Headway。",
        },
        "spatial": {
            "cell_size_m": parameters["spatial_cell_size_m"],
            "cell_count": len(cells),
            "speed_normalization": "distance_weighted",
        },
        "geometry": {
            "configured": geometry is not None,
            "version": geometry["version"] if geometry else None,
            "geometry_version_id": str(geometry["id"]) if geometry else None,
            "counting_lines": len(counting_lines),
            "entry_lines": len(entry_lines),
            "exit_lines": len(exit_lines),
            "stop_lines": len(stop_lines),
        },
    }
    return {
        "vehicle_rows": vehicle_rows,
        "stop_rows": stop_rows,
        "braking_rows": braking_rows,
        "acceleration_rows": acceleration_rows,
        "crossings": formal_crossings,
        "line_crossings": crossings,
        "cells": cells,
        "summary": summary,
        "availability": availability,
        "observation_start": observation_start,
        "observation_end": observation_end,
    }


def interval_rows(
    analysis: dict,
    samples_by_vehicle: dict[int, list[Sample]],
) -> list[tuple]:
    crossings: list[Crossing] = analysis["crossings"]
    braking_times = [(row[0], row[6]) for row in analysis["braking_rows"]]
    acceleration_times = [(row[0], row[6]) for row in analysis["acceleration_rows"]]
    vehicle_meta = {row["vehicle_id"]: row for row in analysis["vehicle_rows"]}
    dimensions: list[tuple[str | None, int | None, str | None]] = [(None, None, None)]
    dimensions.extend((None, class_id, None) for class_id in sorted({row["class_id"] for row in analysis["vehicle_rows"] if row["class_id"] is not None}))
    dimensions.extend((direction, None, None) for direction in sorted({row["direction"] for row in analysis["vehicle_rows"]}))
    dimensions.extend((None, None, lane) for lane in sorted({row["dominant_lane"] for row in analysis["vehicle_rows"] if row["dominant_lane"]}))
    formal_volume = analysis["summary"]["volume"]["crossing_count"] is not None

    def matches(vehicle_id: int, dimension: tuple[str | None, int | None, str | None]) -> bool:
        direction, class_id, lane_id = dimension
        meta = vehicle_meta[vehicle_id]
        return (
            (direction is None or meta["direction"] == direction)
            and (class_id is None or meta["class_id"] == class_id)
            and (lane_id is None or meta["dominant_lane"] == lane_id)
        )

    start = float(analysis["observation_start"])
    end = float(analysis["observation_end"])
    result: list[tuple] = []
    for bucket_seconds in INTERVAL_SECONDS:
        cumulative: dict[tuple[str | None, int | None, str | None], int] = defaultdict(int)
        bucket_start = math.floor(start / bucket_seconds) * bucket_seconds
        while bucket_start <= end:
            bucket_end = bucket_start + bucket_seconds
            samples = [
                sample
                for vehicle_samples in samples_by_vehicle.values()
                for sample in vehicle_samples
                if bucket_start <= sample.time < bucket_end
            ]
            for dimension in dimensions:
                direction, class_id, lane_id = dimension
                dimension_samples = [sample for sample in samples if matches(sample.vehicle_id, dimension)]
                vehicles = {sample.vehicle_id for sample in dimension_samples}
                sample_speeds = [
                    float(sample.speed)
                    for sample in dimension_samples
                    if sample.speed_valid and sample.speed is not None
                ]
                accelerations = [float(sample.acceleration) for sample in dimension_samples if sample.acceleration_valid and sample.acceleration is not None]
                trip_rows = [
                    row
                    for row in analysis["vehicle_rows"]
                    if row["eligible_for_speed"]
                    and row["entry_time"] is not None
                    and bucket_start <= row["entry_time"] < bucket_end
                    and matches(row["vehicle_id"], dimension)
                ]
                crossing_count = sum(bucket_start <= crossing.time < bucket_end and matches(crossing.vehicle_id, dimension) for crossing in crossings)
                if formal_volume:
                    cumulative[dimension] += crossing_count
                    crossing_value = crossing_count
                    cumulative_value = cumulative[dimension]
                else:
                    crossing_value = None
                    cumulative_value = None
                travel_speed = aggregate_trip_speeds(trip_rows)
                speed = aggregate_trip_speeds(trip_rows, running=True)
                result.append(
                    (
                        bucket_seconds,
                        bucket_start,
                        bucket_end,
                        direction,
                        class_id,
                        lane_id,
                        len(vehicles),
                        crossing_value,
                        cumulative_value,
                        speed["mean"],
                        speed["median"],
                        speed["p85"],
                        speed["min"],
                        speed["max"],
                        statistics.fmean(accelerations) if accelerations else None,
                        sum(bucket_start <= event_time < bucket_end and matches(vehicle_id, dimension) for vehicle_id, event_time in braking_times),
                        sum(bucket_start <= event_time < bucket_end and matches(vehicle_id, dimension) for vehicle_id, event_time in acceleration_times),
                        len(trip_rows),
                        speed["mean"],
                        statistics.fmean(sample_speeds) if sample_speeds else None,
                        "complete_reference_traversal_running_space_mean",
                        travel_speed["mean"],
                    )
                )
            bucket_start = bucket_end
    return result


def save_analysis(
    connection,
    context: dict,
    geometry: dict | None,
    source_signature: str,
    parameters: dict,
    analysis: dict,
    samples_by_vehicle: dict[int, list[Sample]],
) -> UUID:
    with connection.transaction(), connection.cursor() as cursor:
        # Traffic summaries are reproducible derivatives.  Keep one current
        # result per processing run instead of accumulating failed/replaced
        # recalculations as user-visible versions.  The transaction preserves
        # the previous result if the replacement insert fails.
        cursor.execute(
            "DELETE FROM analysis.traffic_analysis_run WHERE run_id=%s",
            (context["run_id"],),
        )
        version = 1
        traffic_run_id = cursor.execute(
            """
            INSERT INTO analysis.traffic_analysis_run
                (run_id,kinematics_run_id,physical_kinematics_run_id,sumo_run_id,geometry_version_id,version,status,
                 source_signature,parameters,availability,summary,finished_at)
            VALUES (%s,%s,%s,%s,%s,%s,'succeeded',%s,%s,%s,%s,now()) RETURNING id
            """,
            (
                context["run_id"],
                None if context["physical_kinematics_run_id"] is not None else context["kinematics_run_id"],
                context["physical_kinematics_run_id"],
                context["sumo_run_id"],
                geometry["id"] if geometry else None,
                version,
                source_signature,
                Jsonb(parameters),
                Jsonb(analysis["availability"]),
                Jsonb(analysis["summary"]),
            ),
        ).fetchone()["id"]

        cursor.executemany(
            """
            INSERT INTO analysis.vehicle_operation_summary (
                traffic_analysis_run_id,run_id,vehicle_id,class_id,direction_key,
                first_time_seconds,last_time_seconds,observation_seconds,path_length_m,
                mean_speed_mps,median_speed_mps,p85_speed_mps,min_speed_mps,max_speed_mps,
                mean_acceleration_mps2,min_acceleration_mps2,max_acceleration_mps2,
                moving_time_seconds,stopped_time_seconds,stop_episode_count,stop_go_count,
                hard_braking_count,hard_acceleration_count,counted,counting_line_id,
                entry_line_id,exit_line_id,travel_time_seconds,delay_seconds,dominant_lane_id,
                lane_change_count,reference_distance_m,travel_speed_mps,
                trip_moving_time_seconds,trip_stopped_time_seconds,running_speed_mps,
                eligible_for_speed,speed_exclusion_reason,travel_time_modified_z,quality_flags
            ) VALUES (
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
            )
            """,
            [
                (
                    traffic_run_id,
                    context["run_id"],
                    row["vehicle_id"],
                    row["class_id"],
                    row["direction"],
                    row["first_time"],
                    row["last_time"],
                    row["duration"],
                    row["path_length"],
                    row["speed"]["mean"],
                    row["speed"]["median"],
                    row["speed"]["p85"],
                    row["speed"]["min"],
                    row["speed"]["max"],
                    row["acceleration"]["mean"],
                    row["acceleration"]["min"],
                    row["acceleration"]["max"],
                    row["moving"],
                    row["stopped"],
                    row["stop_episodes"],
                    row["stop_go"],
                    row["hard_braking"],
                    row["hard_acceleration"],
                    row["counted"],
                    row["counting_line_id"],
                    row["entry_line_id"],
                    row["exit_line_id"],
                    row["travel_time"],
                    row["delay"],
                    row["dominant_lane"],
                    row["lane_changes"],
                    row["reference_distance"],
                    row["travel_speed"],
                    row["trip_moving"],
                    row["trip_stopped"],
                    row["running_speed"],
                    row["eligible_for_speed"],
                    row["speed_exclusion_reason"],
                    row["travel_time_modified_z"],
                    Jsonb(row["quality_flags"]),
                )
                for row in analysis["vehicle_rows"]
            ],
        )
        if analysis["stop_rows"]:
            cursor.executemany(
                """
                INSERT INTO analysis.vehicle_stop_episode (
                    traffic_analysis_run_id,run_id,vehicle_id,sequence_number,
                    begin_time_seconds,end_time_seconds,duration_seconds,
                    centroid_x_m,centroid_y_m,classification,
                    included_in_travel_speed,evidence
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [
                    (
                        traffic_run_id,
                        context["run_id"],
                        row["vehicle_id"],
                        row["sequence_number"],
                        row["begin_time"],
                        row["end_time"],
                        row["duration"],
                        row["centroid_x"],
                        row["centroid_y"],
                        row["classification"],
                        row["included_in_travel_speed"],
                        Jsonb(row["evidence"]),
                    )
                    for row in analysis["stop_rows"]
                ],
            )
        if analysis["braking_rows"]:
            cursor.executemany(
                """
                INSERT INTO analysis.hard_braking_event (
                    traffic_analysis_run_id,run_id,vehicle_id,class_id,begin_frame,critical_frame,end_frame,
                    begin_time_seconds,critical_time_seconds,end_time_seconds,threshold_mps2,
                    minimum_acceleration_mps2,mean_acceleration_mps2,duration_seconds,aerial_x_m,aerial_y_m,
                    direction_key,lane_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [(traffic_run_id, context["run_id"], *row) for row in analysis["braking_rows"]],
            )
        if analysis["acceleration_rows"]:
            cursor.executemany(
                """
                INSERT INTO analysis.hard_acceleration_event (
                    traffic_analysis_run_id,run_id,vehicle_id,class_id,begin_frame,critical_frame,end_frame,
                    begin_time_seconds,critical_time_seconds,end_time_seconds,threshold_mps2,
                    maximum_acceleration_mps2,mean_acceleration_mps2,duration_seconds,aerial_x_m,aerial_y_m,
                    direction_key,lane_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [(traffic_run_id, context["run_id"], *row) for row in analysis["acceleration_rows"]],
            )
        cursor.executemany(
            """
            INSERT INTO analysis.traffic_interval_summary (
                traffic_analysis_run_id,bucket_seconds,interval_start_seconds,interval_end_seconds,
                direction_key,class_id,lane_id,
                observed_vehicle_count,crossing_count,cumulative_crossing_count,
                mean_speed_mps,median_speed_mps,p85_speed_mps,min_speed_mps,max_speed_mps,
                mean_acceleration_mps2,hard_braking_event_count,hard_acceleration_event_count,
                eligible_trip_count,running_speed_mps,sample_exposure_mean_speed_mps,
                speed_method,travel_speed_mps
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            [(traffic_run_id, *row) for row in interval_rows(analysis, samples_by_vehicle)],
        )
        if analysis["line_crossings"]:
            cursor.executemany(
                """
                INSERT INTO analysis.traffic_line_crossing (
                    traffic_analysis_run_id,run_id,vehicle_id,detection_line_id,
                    line_type,frame_number,crossing_time_seconds,direction_key,crossing_speed_mps
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [
                    (
                        traffic_run_id,
                        context["run_id"],
                        crossing.vehicle_id,
                        crossing.line_id,
                        crossing.line_type,
                        crossing.frame,
                        crossing.time,
                        crossing.direction,
                        crossing.speed_mps,
                    )
                    for crossing in analysis["line_crossings"]
                ],
            )
        cell_size = float(parameters["spatial_cell_size_m"])
        cursor.executemany(
            """
            INSERT INTO analysis.traffic_spatial_cell (
                traffic_analysis_run_id,cell_size_m,cell_x,cell_y,sample_count,
                exposure_seconds,distance_traveled_m,mean_speed_time_weighted_mps,
                mean_speed_distance_weighted_mps,mean_acceleration_time_weighted_mps2,
                stopped_exposure_seconds
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            [
                (
                    traffic_run_id,
                    cell_size,
                    cell_x,
                    cell_y,
                    cell.samples,
                    cell.seconds,
                    cell.distance,
                    cell.speed_seconds / cell.seconds if cell.seconds else None,
                    cell.speed_distance / cell.distance if cell.distance else None,
                    cell.acceleration_seconds / cell.acceleration_weight_seconds if cell.acceleration_weight_seconds else None,
                    cell.stopped_seconds,
                )
                for (cell_x, cell_y), cell in analysis["cells"].items()
            ],
        )
        summary = analysis["summary"]
        cursor.execute(
            """
            INSERT INTO analysis.video_traffic_summary (
                run_id,observation_seconds,vehicle_count,crossing_count,class_composition,
                speed_distribution,exposure,counting_method
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (run_id) DO UPDATE SET
                observation_seconds=EXCLUDED.observation_seconds,
                vehicle_count=EXCLUDED.vehicle_count,
                crossing_count=EXCLUDED.crossing_count,
                class_composition=EXCLUDED.class_composition,
                speed_distribution=EXCLUDED.speed_distribution,
                exposure=EXCLUDED.exposure,
                counting_method=EXCLUDED.counting_method,
                created_at=now()
            """,
            (
                context["run_id"],
                summary["observation"]["duration_seconds"],
                summary["volume"]["track_count"],
                summary["volume"]["crossing_count"],
                Jsonb({row["name"]: row["count"] for row in summary["classes"]}),
                Jsonb(summary["speed_mps"]),
                Jsonb({
                    "normalization": "complete_reference_traversal_running_space_mean",
                    "spatial_cells": summary["spatial"]["cell_count"],
                    "sample_exposure_speed_mps": summary["sample_exposure_speed_mps"],
                    "running_speed_mps": summary["running_speed_mps"],
                    "travel_speed_mps": summary["travel_speed_mps"],
                    "speed_population": summary["speed_population"],
                }),
                summary["volume"]["counting_method"],
            ),
        )
    return traffic_run_id


def default_parameters(arguments: argparse.Namespace) -> dict:
    return {
        "hard_braking_threshold_mps2": arguments.hard_braking_threshold,
        "hard_acceleration_threshold_mps2": arguments.hard_acceleration_threshold,
        "hard_braking_class_overrides_mps2": {},
        "hard_acceleration_class_overrides_mps2": {},
        "event_maximum_gap_seconds": arguments.event_maximum_gap,
        "event_minimum_duration_seconds": arguments.event_minimum_duration,
        "stop_speed_mps": arguments.stop_speed,
        "resume_speed_mps": arguments.resume_speed,
        "stop_maximum_gap_seconds": arguments.stop_maximum_gap,
        "minimum_stop_seconds": arguments.minimum_stop_duration,
        "minimum_resume_seconds": arguments.minimum_resume_duration,
        "lane_change_minimum_duration_seconds": arguments.lane_change_minimum_duration,
        "spatial_cell_size_m": arguments.spatial_cell_size,
        "free_flow_speed_kmh": arguments.free_flow_speed,
        "non_traffic_dwell_minimum_seconds": arguments.non_traffic_dwell_minimum,
        "travel_time_modified_z_threshold": arguments.travel_time_outlier_threshold,
        "interval_seconds": list(INTERVAL_SECONDS),
        "database": "PostgreSQL",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="彙總 PostgreSQL 整段影片交通運行分析")
    parser.add_argument("--run-id", required=True, type=UUID)
    parser.add_argument(
        "--postgres-dsn",
        default=os.environ.get(
            "AERIALDATA_POSTGRES_DSN",
            os.environ.get("SSAS_DATABASE_DSN", "dbname=ssas user=postgres host=127.0.0.1"),
        ),
    )
    parser.add_argument("--password", help="PostgreSQL password；省略時不會寫入命令或筆記")
    parser.add_argument("--prompt-password", action="store_true")
    parser.add_argument("--hard-braking-threshold", type=float, default=-3.0)
    parser.add_argument("--hard-acceleration-threshold", type=float, default=3.0)
    parser.add_argument("--event-maximum-gap", type=float, default=0.75)
    parser.add_argument("--event-minimum-duration", type=float, default=0.5)
    parser.add_argument("--stop-speed", type=float, default=0.8)
    parser.add_argument("--resume-speed", type=float, default=1.5)
    parser.add_argument("--stop-maximum-gap", type=float, default=1.0)
    parser.add_argument("--minimum-stop-duration", type=float, default=3.0)
    parser.add_argument("--minimum-resume-duration", type=float, default=2.0)
    parser.add_argument("--lane-change-minimum-duration", type=float, default=1.0)
    parser.add_argument("--spatial-cell-size", type=float, default=5.0)
    parser.add_argument("--free-flow-speed", type=float, help="自由流基準速度 km/h")
    parser.add_argument(
        "--non-traffic-dwell-minimum",
        type=float,
        default=300.0,
        help="連續停止超過此秒數視為非交通長停留；一般紅燈/壅塞仍保留",
    )
    parser.add_argument(
        "--travel-time-outlier-threshold",
        type=float,
        default=4.45,
        help="log travel time modified-z 的 QA 標記門檻；不單獨排除",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if arguments.hard_braking_threshold >= 0:
        print("錯誤: 急減速門檻必須小於 0", file=sys.stderr)
        return 2
    if arguments.hard_acceleration_threshold <= 0:
        print("錯誤: 急加速門檻必須大於 0", file=sys.stderr)
        return 2
    password = getpass.getpass("PostgreSQL password: ") if arguments.prompt_password else arguments.password
    parameters = default_parameters(arguments)
    try:
        with connect(arguments.postgres_dsn, password) as connection:
            context = load_context(connection, arguments.run_id)
            geometry, lines = load_geometry(connection, context)
            if geometry:
                allowed_geometry_parameters = {
                    "hard_braking_threshold_mps2",
                    "hard_acceleration_threshold_mps2",
                    "hard_braking_class_overrides_mps2",
                    "hard_acceleration_class_overrides_mps2",
                    "event_maximum_gap_seconds",
                    "event_minimum_duration_seconds",
                    "stop_speed_mps",
                    "resume_speed_mps",
                    "stop_maximum_gap_seconds",
                    "minimum_resume_seconds",
                    "minimum_stop_seconds",
                    "lane_change_minimum_duration_seconds",
                    "spatial_cell_size_m",
                    "free_flow_speed_kmh",
                    "non_traffic_dwell_minimum_seconds",
                    "travel_time_modified_z_threshold",
                }
                parameters.update({
                    key: value
                    for key, value in (geometry.get("parameters") or {}).items()
                    if key in allowed_geometry_parameters and value is not None
                })
            required_stop_parameters = (
                "stop_speed_mps",
                "minimum_stop_seconds",
                "stop_maximum_gap_seconds",
                "resume_speed_mps",
                "minimum_resume_seconds",
            )
            missing_stop_parameters = [
                key for key in required_stop_parameters if parameters.get(key) is None
            ]
            if missing_stop_parameters:
                raise ValueError(
                    "觀測窗口尚未設定完整停走參數: " + ", ".join(missing_stop_parameters)
                )
            samples_by_vehicle = load_samples(connection, context)
            parameters.update(running_space_sampling_parameters(samples_by_vehicle))
            lane_samples = load_lane_samples(connection, context)
            sgap_values, tgap_values = load_gap_values(connection, context)
            signature_payload = {
                "run_id": str(arguments.run_id),
                "kinematics_signature": context["kinematics_signature"],
                "physical_kinematics_signature": context["physical_kinematics_signature"],
                "coordinate_y_transform": context["traffic_y_transform"],
                "sumo_signature": context["sumo_signature"],
                "geometry_version_id": str(geometry["id"]) if geometry else None,
                "parameters": parameters,
            }
            source_signature = hashlib.sha256(
                json.dumps(signature_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            analysis = build_analysis(
                context,
                geometry,
                lines,
                samples_by_vehicle,
                lane_samples,
                sgap_values,
                tgap_values,
                parameters,
            )
            traffic_run_id = save_analysis(
                connection,
                context,
                geometry,
                source_signature,
                parameters,
                analysis,
                samples_by_vehicle,
            )
    except (ValueError, OSError, psycopg.Error) as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"traffic_analysis_run_id": str(traffic_run_id), **analysis["summary"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
