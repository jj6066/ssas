#!/usr/bin/env python3
"""Physical-time PET at TTC-predicted reference positions.

PET occupancy validity is deliberately independent of the separately
published observed Conflict Point geometry.  The legacy database column names
``geometry_valid`` and ``conflict_x_m/conflict_y_m`` are retained for schema
compatibility, but in this calculator they mean only that both reconstructed
vehicle OBBs occupied the selected TTC reference position.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Sequence

from fhwa_ttc import (
    METHOD as TTC_METHOD,
    Pose,
    VehicleTrack,
    _interpolate_heading,
    read_normalized_csv,
)
from metric_descriptions import pet_description, ttc_calculation_inputs, ttc_description
from safety_lineage import require_matching_physical_lineage


METHOD = "fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3"
METRIC_VERSION = METHOD
FORMULA = (
    "minimum over TTC-predicted contact positions of max(0, subsequent observed OBB "
    "entry time - first observed OBB exit time)"
)


def ttc_artifact_signature(result_dir: Path) -> str:
    """Match the byte-level signature used by the current TTC publisher."""
    digest = hashlib.sha256()
    for name in ("summary.json", "events.json", "samples.json"):
        digest.update((result_dir / name).read_bytes())
    return digest.hexdigest()


@dataclass(frozen=True)
class OccupancyInterval:
    entry_time_seconds: float
    exit_time_seconds: float


@dataclass(frozen=True)
class PETResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    qa_status_snapshot: str
    geometry_valid: bool
    effective_conflict: bool
    conflict_x_m: float | None
    conflict_y_m: float | None
    path_separation_m: float | None
    encroaching_vehicle_id: int | None
    subsequent_vehicle_id: int | None
    encroaching_vehicle_length_m: float | None
    encroaching_arrival_time_seconds: float | None
    subsequent_arrival_time_seconds: float | None
    encroaching_departure_time_seconds: float | None
    reference_arrival_gap_seconds: float | None
    raw_pet_seconds: float | None
    pet_seconds: float | None
    pet_resolution_seconds: float
    pet_interval_censored: bool
    within_threshold: bool | None
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict
    ttc_calculation_description: str
    ttc_calculation_inputs: dict


def event_key(event: dict) -> str:
    return ":".join(
        str(int(event[field]))
        for field in (
            "vehicle_1_id",
            "vehicle_2_id",
            "begin_frame",
            "critical_frame",
            "end_frame",
        )
    )


def pose_at_time(
    track: VehicleTrack,
    time_seconds: float,
    *,
    maximum_gap_seconds: float = 0.6,
) -> Pose | None:
    times = [point.time_seconds for point in track.points]
    if not times or time_seconds < times[0] - 1e-9 or time_seconds > times[-1] + 1e-9:
        return None
    index = bisect_left(times, time_seconds)
    if index < len(times) and abs(times[index] - time_seconds) <= 1e-9:
        point = track.points[index]
        return Pose(point.x_m, point.y_m, track.heading_rad[index])
    if index == 0 or index == len(times):
        return None
    first, second = track.points[index - 1], track.points[index]
    duration = second.time_seconds - first.time_seconds
    if duration <= 0 or duration > maximum_gap_seconds:
        return None
    fraction = (time_seconds - first.time_seconds) / duration
    return Pose(
        first.x_m + fraction * (second.x_m - first.x_m),
        first.y_m + fraction * (second.y_m - first.y_m),
        _interpolate_heading(track.heading_rad[index - 1], track.heading_rad[index], fraction),
    )


def point_in_obb(point: tuple[float, float], pose: Pose, track: VehicleTrack) -> bool:
    dx, dy = point[0] - pose.x_m, point[1] - pose.y_m
    cosine, sine = math.cos(pose.heading_rad), math.sin(pose.heading_rad)
    longitudinal = dx * cosine + dy * sine
    lateral = -dx * sine + dy * cosine
    return (
        abs(longitudinal) <= track.dimensions.length_m / 2.0 + 1e-9
        and abs(lateral) <= track.dimensions.width_m / 2.0 + 1e-9
    )


def occupancy_intervals(
    track: VehicleTrack,
    point: tuple[float, float],
    *,
    start_time_seconds: float,
    end_time_seconds: float | None = None,
    scan_step_seconds: float = 0.01,
    time_tolerance_seconds: float = 0.001,
) -> list[OccupancyInterval]:
    if scan_step_seconds <= 0 or time_tolerance_seconds <= 0:
        raise ValueError("PET scan step and tolerance must be positive")
    start = max(start_time_seconds, track.points[0].time_seconds)
    end = min(
        track.points[-1].time_seconds,
        end_time_seconds if end_time_seconds is not None else track.points[-1].time_seconds,
    )
    if start > end:
        return []

    def occupied(time_value: float) -> bool:
        pose = pose_at_time(track, time_value)
        return pose is not None and point_in_obb(point, pose, track)

    def boundary(low: float, high: float, low_state: bool) -> float:
        while high - low > time_tolerance_seconds:
            middle = (low + high) / 2.0
            if occupied(middle) == low_state:
                low = middle
            else:
                high = middle
        return high

    intervals: list[OccupancyInterval] = []
    prior_time = start
    prior_state = occupied(start)
    interval_start = start if prior_state else None
    time_value = start + scan_step_seconds
    while prior_time < end - 1e-12:
        current_time = min(time_value, end)
        current_state = occupied(current_time)
        if current_state != prior_state:
            transition = boundary(prior_time, current_time, prior_state)
            if current_state:
                interval_start = transition
            elif interval_start is not None:
                intervals.append(OccupancyInterval(interval_start, transition))
                interval_start = None
        prior_time, prior_state = current_time, current_state
        time_value += scan_step_seconds
    if prior_state and interval_start is not None:
        intervals.append(OccupancyInterval(interval_start, end))
    return intervals


def interval_pet(
    first: Sequence[OccupancyInterval],
    second: Sequence[OccupancyInterval],
) -> tuple[float, int, OccupancyInterval, int, OccupancyInterval] | None:
    candidates = []
    for first_interval in first:
        for second_interval in second:
            if max(first_interval.entry_time_seconds, second_interval.entry_time_seconds) <= min(
                first_interval.exit_time_seconds, second_interval.exit_time_seconds
            ) + 1e-9:
                order = 1 if first_interval.entry_time_seconds <= second_interval.entry_time_seconds else 2
                intervals = {1: first_interval, 2: second_interval}
                candidates.append(
                    (0.0, order, intervals[order], 3 - order, intervals[3 - order])
                )
            elif first_interval.exit_time_seconds < second_interval.entry_time_seconds:
                candidates.append(
                    (
                        second_interval.entry_time_seconds - first_interval.exit_time_seconds,
                        1,
                        first_interval,
                        2,
                        second_interval,
                    )
                )
            else:
                candidates.append(
                    (
                        first_interval.entry_time_seconds - second_interval.exit_time_seconds,
                        2,
                        second_interval,
                        1,
                        first_interval,
                    )
                )
    return min(candidates, key=lambda row: row[0]) if candidates else None


def calculate_event_pet(
    event: dict,
    samples: Sequence[dict],
    tracks: dict[int, VehicleTrack],
    *,
    maximum_pet_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    time_tolerance_seconds: float = 0.001,
    pet_resolution_seconds: float = 0.001,
    qa_status_snapshot: str = "needs_review",
) -> PETResult:
    if pet_resolution_seconds <= 0:
        raise ValueError("PET reporting resolution must be positive")
    first_id, second_id = int(event["vehicle_1_id"]), int(event["vehicle_2_id"])
    first_track, second_track = tracks[first_id], tracks[second_id]
    critical = min(samples, key=lambda row: (row["ttc_seconds"], row["observation_time_seconds"]))
    candidates = []
    for sample in samples:
        point = (float(sample["predicted_collision_x_m"]), float(sample["predicted_collision_y_m"]))
        search_end = (
            float(sample["predicted_collision_time_seconds"]) + maximum_pet_seconds
        )
        first_intervals = occupancy_intervals(
            first_track,
            point,
            start_time_seconds=float(sample["observation_time_seconds"]),
            end_time_seconds=search_end,
            scan_step_seconds=scan_step_seconds,
            time_tolerance_seconds=time_tolerance_seconds,
        )
        second_intervals = occupancy_intervals(
            second_track,
            point,
            start_time_seconds=float(sample["observation_time_seconds"]),
            end_time_seconds=search_end,
            scan_step_seconds=scan_step_seconds,
            time_tolerance_seconds=time_tolerance_seconds,
        )
        value = interval_pet(first_intervals, second_intervals)
        if value is not None:
            candidates.append((value[0], sample, value))

    common = {
        "event_key": event_key(event),
        "vehicle_1_id": first_id,
        "vehicle_2_id": second_id,
        "encounter_type": event["encounter_type"],
        "qa_status_snapshot": qa_status_snapshot,
        "ttc_calculation_description": ttc_description(critical),
        "ttc_calculation_inputs": ttc_calculation_inputs(critical),
    }
    if not candidates:
        raw = {
            **common,
            "geometry_valid": False,
            "effective_conflict": False,
            "conflict_x_m": None,
            "conflict_y_m": None,
            "path_separation_m": None,
            "encroaching_vehicle_id": None,
            "subsequent_vehicle_id": None,
            "encroaching_vehicle_length_m": None,
            "encroaching_arrival_time_seconds": None,
            "subsequent_arrival_time_seconds": None,
            "encroaching_departure_time_seconds": None,
            "reference_arrival_gap_seconds": None,
            "raw_pet_seconds": None,
            "pet_seconds": None,
            "pet_resolution_seconds": pet_resolution_seconds,
            "pet_interval_censored": False,
            "within_threshold": None,
            "applicability": "geometry_invalid",
            "quality_flags": (
                "no_shared_physical_time_obb_occupancy",
                "pet_validity_independent_of_observed_conflict_point",
            ),
            "calculation_inputs": {
                "method": METHOD,
                "evaluated_ttc_contact_positions": len(samples),
                "scan_step_seconds": scan_step_seconds,
                "time_tolerance_seconds": time_tolerance_seconds,
                "pet_resolution_seconds": pet_resolution_seconds,
                "pet_reference_position_semantics": "ttc_predicted_contact_seed",
                "observed_conflict_point_used": False,
                "conflict_point_tolerance_m_used": None,
            },
        }
        raw["calculation_description"] = pet_description(raw)
        return PETResult(**raw)

    raw_pet_seconds, source_sample, interval_value = min(
        candidates,
        key=lambda row: (row[0], row[1]["observation_time_seconds"]),
    )
    _, encroaching_order, encroaching_interval, subsequent_order, subsequent_interval = interval_value
    ids = {1: first_id, 2: second_id}
    dimensions = {1: first_track.dimensions, 2: second_track.dimensions}
    applicability = (
        "overlapping_occupancy"
        if raw_pet_seconds <= time_tolerance_seconds
        else "computed"
    )
    if applicability == "overlapping_occupancy":
        pet_seconds = 0.0
        raw_pet_seconds = 0.0
        pet_interval_censored = False
    else:
        pet_interval_censored = raw_pet_seconds < pet_resolution_seconds
        pet_seconds = (
            pet_resolution_seconds if pet_interval_censored else raw_pet_seconds
        )
    raw = {
        **common,
        "geometry_valid": True,
        "effective_conflict": qa_status_snapshot != "rejected",
        "conflict_x_m": float(source_sample["predicted_collision_x_m"]),
        "conflict_y_m": float(source_sample["predicted_collision_y_m"]),
        "path_separation_m": None,
        "encroaching_vehicle_id": ids[encroaching_order],
        "subsequent_vehicle_id": ids[subsequent_order],
        "encroaching_vehicle_length_m": dimensions[encroaching_order].length_m,
        "encroaching_arrival_time_seconds": encroaching_interval.entry_time_seconds,
        "subsequent_arrival_time_seconds": subsequent_interval.entry_time_seconds,
        "encroaching_departure_time_seconds": encroaching_interval.exit_time_seconds,
        "reference_arrival_gap_seconds": (
            subsequent_interval.entry_time_seconds - encroaching_interval.entry_time_seconds
        ),
        "raw_pet_seconds": raw_pet_seconds,
        "pet_seconds": pet_seconds,
        "pet_resolution_seconds": pet_resolution_seconds,
        "pet_interval_censored": pet_interval_censored,
        "within_threshold": raw_pet_seconds <= maximum_pet_seconds,
        "applicability": applicability,
        "quality_flags": tuple(
            sorted(
                {
                    "physical_time_vehicle_center_stable_heading_obb_occupancy",
                    "pet_validity_independent_of_observed_conflict_point",
                    *(
                        {"reconstructed_obb_occupancy_overlap_qa"}
                        if applicability == "overlapping_occupancy"
                        else set()
                    ),
                    *({"pet_interval_censored"} if pet_interval_censored else set()),
                }
            )
        ),
        "calculation_inputs": {
            "method": METHOD,
            "source_ttc_frame": source_sample["frame_number"],
            "evaluated_ttc_contact_positions": len(samples),
            "contact_position_m": [
                source_sample["predicted_collision_x_m"], source_sample["predicted_collision_y_m"]
            ],
            "encroaching_occupancy_interval_seconds": asdict(encroaching_interval),
            "subsequent_occupancy_interval_seconds": asdict(subsequent_interval),
            "scan_step_seconds": scan_step_seconds,
            "time_tolerance_seconds": time_tolerance_seconds,
            "maximum_pet_seconds": maximum_pet_seconds,
            "raw_pet_seconds": raw_pet_seconds,
            "reported_pet_seconds": pet_seconds,
            "pet_resolution_seconds": pet_resolution_seconds,
            "pet_interval_censored": pet_interval_censored,
            "sub_resolution_policy": "interval_censored_to_observation_resolution",
            "pet_reference_position_semantics": "ttc_predicted_contact_seed",
            "observed_conflict_point_used": False,
            "conflict_point_tolerance_m_used": None,
        },
    }
    raw["calculation_description"] = pet_description(raw)
    return PETResult(**raw)


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values),
        "min": min(values),
        "median": statistics.median(values),
        "mean": statistics.fmean(values),
        "max": max(values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--source-conflict-version", type=int, required=True)
    parser.add_argument(
        "--qa-status-snapshot",
        choices=("pending", "approved", "rejected", "needs_review"),
        default="pending",
    )
    parser.add_argument(
        "--qa-status-by-event",
        type=Path,
        help="Optional JSON object keyed by TTC event_key for mixed current QA states.",
    )
    parser.add_argument("--maximum-pet-seconds", type=float, default=5.0)
    arguments = parser.parse_args()

    tracks, track_metadata = read_normalized_csv(
        arguments.normalized_csv, fps=arguments.fps, grid_meters=arguments.grid_meters
    )
    ttc_summary = json.loads(
        (arguments.ttc_result_dir / "summary.json").read_text(encoding="utf-8")
    )
    if ttc_summary.get("method") != TTC_METHOD:
        raise ValueError("PET requires current stable vehicle-pose TTC")
    physical_lineage = require_matching_physical_lineage(track_metadata, ttc_summary)
    pet_resolution_seconds = float(track_metadata["frame_interval_seconds"])
    tracks_by_id = {track.vehicle_id: track for track in tracks}
    events = json.loads((arguments.ttc_result_dir / "events.json").read_text())
    samples = json.loads((arguments.ttc_result_dir / "samples.json").read_text())
    qa_status_by_event: dict[str, str] = {}
    if arguments.qa_status_by_event:
        qa_status_by_event = json.loads(
            arguments.qa_status_by_event.read_text(encoding="utf-8")
        )
        expected_keys = {event_key(event) for event in events}
        if set(qa_status_by_event) != expected_keys:
            raise ValueError("PET QA snapshot keys do not exactly match TTC events")
        allowed = {"pending", "approved", "rejected", "needs_review"}
        if any(value not in allowed for value in qa_status_by_event.values()):
            raise ValueError("PET QA snapshot contains an unsupported status")
    by_pair: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for sample in samples:
        by_pair[(sample["vehicle_1_id"], sample["vehicle_2_id"])].append(sample)

    results = []
    for event in events:
        matching = [
            sample
            for sample in by_pair[(event["vehicle_1_id"], event["vehicle_2_id"])]
            if event["begin_frame"] <= sample["frame_number"] <= event["end_frame"]
        ]
        if len(matching) != int(event["sample_count"]):
            raise ValueError(f"TTC sample count mismatch for {event_key(event)}")
        results.append(
            calculate_event_pet(
                event,
                matching,
                tracks_by_id,
                maximum_pet_seconds=arguments.maximum_pet_seconds,
                pet_resolution_seconds=pet_resolution_seconds,
                qa_status_snapshot=qa_status_by_event.get(
                    event_key(event),
                    arguments.qa_status_snapshot,
                ),
            )
        )

    payload = [asdict(result) for result in results]
    values = [result.pet_seconds for result in results if result.pet_seconds is not None]
    raw_values = [
        result.raw_pet_seconds
        for result in results
        if result.raw_pet_seconds is not None
    ]
    summary = {
        "status": "computed_not_published",
        "method": METHOD,
        "metric_version": METRIC_VERSION,
        "formula": FORMULA,
        "source_conflict_version": arguments.source_conflict_version,
        "source_ttc_method": TTC_METHOD,
        "source_ttc_artifact_signature": ttc_artifact_signature(
            arguments.ttc_result_dir
        ),
        "event_count": len(results),
        "calculated_pet_total": len(values),
        "within_threshold_total": sum(result.within_threshold is True for result in results),
        "pet_interval_censored_total": sum(result.pet_interval_censored for result in results),
        "applicability_counts": dict(sorted(Counter(result.applicability for result in results).items())),
        "pet_seconds": _describe(values),
        "raw_pet_seconds": _describe(raw_values),
        "parameters": {
            "maximum_pet_seconds": arguments.maximum_pet_seconds,
            "scan_step_seconds": 0.01,
            "time_tolerance_seconds": 0.001,
            "pet_resolution_seconds": pet_resolution_seconds,
            "sub_resolution_policy": "interval_censored_to_observation_resolution",
            "position_source": "current TTC predicted first OBB contact seed",
            "pet_reference_position_semantics": "ttc_predicted_contact_seed",
            "occupancy_source": "physical-time canonical vehicle-center trajectory OBB reconstruction",
            "trajectory_position_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "trajectory_heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
            "body_reference_point": "vehicle_center",
            "observed_conflict_point_used": False,
            "pet_validity_independent_of_observed_conflict_point": True,
            "conflict_point_tolerance_m_used": None,
            "network_fields_used": [],
            "sumo_dependency": False,
            "source_ttc_sub_resolution_policy": (
                (ttc_summary.get("parameters") or {}).get("sub_resolution_policy")
            ),
            "physical_lineage": physical_lineage,
            "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    (arguments.output_dir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
