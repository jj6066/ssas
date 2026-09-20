#!/usr/bin/env python3
"""Predict physical stable-pose OBB occupancy gaps at the PET reference seed.

PPET is a project draft metric, not an FHWA SSAM output.  Geometry and body
semantics are kept consistent with the current TTC/PET pipeline: physical-time
vehicle-center coordinates, stable headings, class-sized oriented rectangles,
and current speed along the realized future path with bounded future yaw.  No
SUMO lane, leader, network, or device value is used.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Sequence

from fhwa_pet import METHOD as PET_METHOD, point_in_obb
from fhwa_ttc import Pose, VehicleTrack, pose_along_future_path, read_normalized_csv
from metric_descriptions import ppet_description
from safety_lineage import require_matching_physical_lineage
from vehicle_pose import bounded_predicted_heading


METHOD = "physical-stable-vehicle-pose-path-obb-ppet-v3"
METRIC_VERSION = METHOD
PREDICTION_MODEL = "current-speed-along-path-bounded-yaw-v2"
BODY_MODEL = "oriented-bounding-rectangle-v1"
FORMULA = (
    "at each pre-encroachment observation, project each OBB at current speed "
    "along its realized future path with bounded yaw to the PET-selected TTC reference seed; "
    "PPET=max(0, subsequent predicted OBB entry - first predicted OBB exit); "
    "event PPET=min(valid samples)"
)


@dataclass(frozen=True)
class PredictedOccupancy:
    entry_tau_seconds: float
    exit_tau_seconds: float


@dataclass(frozen=True)
class PPETSample:
    event_key: str
    frame_number: int
    time_seconds: float
    predicted_first_vehicle_id: int
    predicted_subsequent_vehicle_id: int
    first_remaining_distance_m: float
    subsequent_remaining_distance_m: float
    first_speed_mps: float
    subsequent_speed_mps: float
    first_predicted_arrival_time_seconds: float
    first_predicted_clearance_time_seconds: float
    subsequent_predicted_arrival_time_seconds: float
    predicted_reference_arrival_gap_seconds: float
    raw_ppet_seconds: float
    ppet_seconds: float
    ppet_resolution_seconds: float
    ppet_interval_censored: bool
    within_threshold: bool
    occupancy_overlap: bool
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class PPETResult:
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
    participant_1_observed_arrival_time_seconds: float | None
    participant_2_observed_arrival_time_seconds: float | None
    prediction_sample_count: int
    first_prediction_time_seconds: float | None
    last_prediction_time_seconds: float | None
    raw_minimum_ppet_seconds: float | None
    minimum_ppet_seconds: float | None
    ppet_resolution_seconds: float
    ppet_interval_censored: bool
    minimum_ppet_time_seconds: float | None
    within_threshold: bool | None
    overlap_at_minimum: bool | None
    minimum_predicted_first_vehicle_id: int | None
    minimum_predicted_subsequent_vehicle_id: int | None
    minimum_first_remaining_distance_m: float | None
    minimum_subsequent_remaining_distance_m: float | None
    minimum_first_speed_mps: float | None
    minimum_subsequent_speed_mps: float | None
    minimum_first_predicted_arrival_time_seconds: float | None
    minimum_first_predicted_clearance_time_seconds: float | None
    minimum_subsequent_predicted_arrival_time_seconds: float | None
    minimum_frame_number: int | None
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def projected_pose(
    track: VehicleTrack,
    start_index: int,
    speed_mps: float,
    tau_seconds: float,
) -> Pose | None:
    """Advance on the realized path without allowing instantaneous body yaw."""
    distance_m = max(0.0, speed_mps) * tau_seconds
    path_pose = pose_along_future_path(track, start_index, distance_m)
    if path_pose is None:
        return None
    return Pose(
        x_m=path_pose.x_m,
        y_m=path_pose.y_m,
        heading_rad=bounded_predicted_heading(
            initial_heading_rad=track.heading_rad[start_index],
            path_heading_rad=path_pose.heading_rad,
            tau_seconds=tau_seconds,
            distance_m=distance_m,
            class_id=track.class_id,
            length_m=track.dimensions.length_m,
        ),
    )


def projected_occupancy_interval(
    track: VehicleTrack,
    start_index: int,
    speed_mps: float,
    point: tuple[float, float],
    *,
    maximum_horizon_seconds: float = 10.0,
    scan_step_seconds: float = 0.01,
    time_tolerance_seconds: float = 0.001,
) -> PredictedOccupancy | None:
    """First future interval in which the projected OBB contains ``point``."""
    if speed_mps < 0 or maximum_horizon_seconds <= 0:
        return None
    if scan_step_seconds <= 0 or time_tolerance_seconds <= 0:
        raise ValueError("PPET scan step and tolerance must be positive")

    def occupied(tau: float) -> bool:
        pose = projected_pose(track, start_index, speed_mps, tau)
        return pose is not None and point_in_obb(point, pose, track)

    def boundary(low: float, high: float, low_state: bool) -> float:
        while high - low > time_tolerance_seconds:
            middle = (low + high) / 2.0
            if occupied(middle) == low_state:
                low = middle
            else:
                high = middle
        return high

    prior_tau = 0.0
    prior_state = occupied(0.0)
    entry = 0.0 if prior_state else None
    tau = scan_step_seconds
    while prior_tau < maximum_horizon_seconds - 1e-12:
        current_tau = min(tau, maximum_horizon_seconds)
        current_state = occupied(current_tau)
        if current_state != prior_state:
            transition = boundary(prior_tau, current_tau, prior_state)
            if current_state:
                entry = transition
            elif entry is not None:
                return PredictedOccupancy(entry, transition)
        prior_tau, prior_state = current_tau, current_state
        tau += scan_step_seconds
    if prior_state and entry is not None:
        return PredictedOccupancy(entry, maximum_horizon_seconds)
    return None


def calculate_sample(
    *,
    event_key: str,
    frame_number: int,
    time_seconds: float,
    first_track: VehicleTrack,
    first_index: int,
    second_track: VehicleTrack,
    second_index: int,
    point: tuple[float, float],
    minimum_speed_mps: float,
    maximum_horizon_seconds: float,
    maximum_ppet_seconds: float,
    scan_step_seconds: float,
    time_tolerance_seconds: float,
    ppet_resolution_seconds: float = 0.001,
) -> PPETSample | None:
    if ppet_resolution_seconds <= 0:
        raise ValueError("PPET reporting resolution must be positive")
    first_speed = first_track.points[first_index].speed_mps
    second_speed = second_track.points[second_index].speed_mps
    for track, index, speed in (
        (first_track, first_index, first_speed),
        (second_track, second_index, second_speed),
    ):
        current_pose = projected_pose(track, index, speed, 0.0)
        if speed < minimum_speed_mps and (
            current_pose is None or not point_in_obb(point, current_pose, track)
        ):
            return None
    first_interval = projected_occupancy_interval(
        first_track, first_index, first_speed, point,
        maximum_horizon_seconds=maximum_horizon_seconds,
        scan_step_seconds=scan_step_seconds,
        time_tolerance_seconds=time_tolerance_seconds,
    )
    second_interval = projected_occupancy_interval(
        second_track, second_index, second_speed, point,
        maximum_horizon_seconds=maximum_horizon_seconds,
        scan_step_seconds=scan_step_seconds,
        time_tolerance_seconds=time_tolerance_seconds,
    )
    if first_interval is None or second_interval is None:
        return None

    ordered = sorted(
        (
            (first_interval, first_track.vehicle_id, first_speed),
            (second_interval, second_track.vehicle_id, second_speed),
        ),
        key=lambda row: (row[0].entry_tau_seconds, row[1]),
    )
    leading, subsequent = ordered
    arrival = time_seconds + leading[0].entry_tau_seconds
    clearance = time_seconds + leading[0].exit_tau_seconds
    subsequent_arrival = time_seconds + subsequent[0].entry_tau_seconds
    gap = subsequent_arrival - arrival
    raw_ppet = max(0.0, subsequent_arrival - clearance)
    overlap = subsequent_arrival <= clearance + 1e-12
    if overlap:
        raw_ppet = 0.0
    interval_censored = 0 < raw_ppet < ppet_resolution_seconds
    flags = {
        "physical_time_vehicle_center_stable_heading_path_projection",
        "ppet_validity_independent_of_observed_conflict_point",
    }
    if overlap:
        flags.add("predicted_obb_occupancy_overlap_qa")
    if interval_censored:
        flags.add("ppet_interval_censored")
    return PPETSample(
        event_key=event_key,
        frame_number=frame_number,
        time_seconds=time_seconds,
        predicted_first_vehicle_id=leading[1],
        predicted_subsequent_vehicle_id=subsequent[1],
        first_remaining_distance_m=leading[2] * leading[0].entry_tau_seconds,
        subsequent_remaining_distance_m=subsequent[2] * subsequent[0].entry_tau_seconds,
        first_speed_mps=leading[2],
        subsequent_speed_mps=subsequent[2],
        first_predicted_arrival_time_seconds=arrival,
        first_predicted_clearance_time_seconds=clearance,
        subsequent_predicted_arrival_time_seconds=subsequent_arrival,
        predicted_reference_arrival_gap_seconds=gap,
        raw_ppet_seconds=raw_ppet,
        ppet_seconds=raw_ppet,
        ppet_resolution_seconds=ppet_resolution_seconds,
        ppet_interval_censored=interval_censored,
        within_threshold=raw_ppet <= maximum_ppet_seconds,
        occupancy_overlap=overlap,
        quality_flags=tuple(sorted(flags)),
    )


def calculate_event(
    pet: dict,
    tracks: dict[int, VehicleTrack],
    *,
    prediction_window_seconds: float = 3.0,
    maximum_horizon_seconds: float = 10.0,
    minimum_speed_mps: float = 0.5,
    maximum_ppet_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    time_tolerance_seconds: float = 0.001,
    ppet_resolution_seconds: float = 0.001,
    qa_status_snapshot: str | None = None,
) -> tuple[PPETResult, list[PPETSample]]:
    event_key = pet["event_key"]
    first_id, second_id = int(pet["vehicle_1_id"]), int(pet["vehicle_2_id"])
    common = {
        "event_key": event_key,
        "vehicle_1_id": first_id,
        "vehicle_2_id": second_id,
        "encounter_type": pet["encounter_type"],
        "qa_status_snapshot": qa_status_snapshot or pet["qa_status_snapshot"],
    }
    if not pet["geometry_valid"]:
        raw = {
            **common,
            "geometry_valid": False, "effective_conflict": False,
            "conflict_x_m": None, "conflict_y_m": None, "path_separation_m": None,
            "participant_1_observed_arrival_time_seconds": None,
            "participant_2_observed_arrival_time_seconds": None,
            "prediction_sample_count": 0, "first_prediction_time_seconds": None,
            "last_prediction_time_seconds": None, "raw_minimum_ppet_seconds": None,
            "minimum_ppet_seconds": None,
            "ppet_resolution_seconds": ppet_resolution_seconds,
            "ppet_interval_censored": False,
            "minimum_ppet_time_seconds": None, "within_threshold": None,
            "overlap_at_minimum": None, "minimum_predicted_first_vehicle_id": None,
            "minimum_predicted_subsequent_vehicle_id": None,
            "minimum_first_remaining_distance_m": None,
            "minimum_subsequent_remaining_distance_m": None,
            "minimum_first_speed_mps": None, "minimum_subsequent_speed_mps": None,
            "minimum_first_predicted_arrival_time_seconds": None,
            "minimum_first_predicted_clearance_time_seconds": None,
            "minimum_subsequent_predicted_arrival_time_seconds": None,
            "minimum_frame_number": None, "applicability": "geometry_invalid",
            "quality_flags": (
                "pet_reference_seed_unavailable",
                "ppet_validity_independent_of_observed_conflict_point",
            ),
            "calculation_inputs": {
                "method": METHOD,
                "source_pet_applicability": pet["applicability"],
                "pet_reference_position_semantics": "ttc_predicted_contact_seed",
                "observed_conflict_point_used": False,
                "conflict_point_tolerance_m_used": None,
                "ppet_resolution_seconds": ppet_resolution_seconds,
            },
        }
        raw["calculation_description"] = ppet_description(raw)
        return PPETResult(**raw), []

    first_track, second_track = tracks[first_id], tracks[second_id]
    observed_entries = {
        int(pet["encroaching_vehicle_id"]): float(pet["encroaching_arrival_time_seconds"]),
        int(pet["subsequent_vehicle_id"]): float(pet["subsequent_arrival_time_seconds"]),
    }
    first_observed = observed_entries[first_id]
    second_observed = observed_entries[second_id]
    first_encroachment = min(first_observed, second_observed)
    window_start = first_encroachment - prediction_window_seconds
    first_indices = {point.frame_number: index for index, point in enumerate(first_track.points)}
    second_indices = {point.frame_number: index for index, point in enumerate(second_track.points)}
    point = (float(pet["conflict_x_m"]), float(pet["conflict_y_m"]))
    samples: list[PPETSample] = []
    for frame in sorted(set(first_indices) & set(second_indices)):
        first_index, second_index = first_indices[frame], second_indices[frame]
        first_time = first_track.points[first_index].time_seconds
        second_time = second_track.points[second_index].time_seconds
        if abs(first_time - second_time) > 1e-6:
            continue
        if first_time < window_start - 1e-9 or first_time >= first_encroachment - 1e-9:
            continue
        sample = calculate_sample(
            event_key=event_key, frame_number=frame, time_seconds=first_time,
            first_track=first_track, first_index=first_index,
            second_track=second_track, second_index=second_index, point=point,
            minimum_speed_mps=minimum_speed_mps,
            maximum_horizon_seconds=maximum_horizon_seconds,
            maximum_ppet_seconds=maximum_ppet_seconds,
            scan_step_seconds=scan_step_seconds,
            time_tolerance_seconds=time_tolerance_seconds,
            ppet_resolution_seconds=ppet_resolution_seconds,
        )
        if sample is not None:
            samples.append(sample)

    if samples:
        minimum = min(
            samples,
            key=lambda row: (row.raw_ppet_seconds, row.time_seconds, row.frame_number),
        )
        applicability = "predicted_occupancy_overlap" if minimum.occupancy_overlap else "computed"
        reported_ppet = (
            ppet_resolution_seconds
            if minimum.ppet_interval_censored
            else minimum.raw_ppet_seconds
        )
        flags = {
            "pet_selected_ttc_reference_seed",
            "physical_time_vehicle_center_stable_heading_path_projection",
            "ppet_validity_independent_of_observed_conflict_point",
        }
        if minimum.occupancy_overlap:
            flags.add("predicted_obb_occupancy_overlap_qa")
        if minimum.ppet_interval_censored:
            flags.add("ppet_interval_censored")
        raw = {
            **common, "geometry_valid": True,
            "effective_conflict": common["qa_status_snapshot"] != "rejected",
            "conflict_x_m": point[0], "conflict_y_m": point[1], "path_separation_m": None,
            "participant_1_observed_arrival_time_seconds": first_observed,
            "participant_2_observed_arrival_time_seconds": second_observed,
            "prediction_sample_count": len(samples),
            "first_prediction_time_seconds": samples[0].time_seconds,
            "last_prediction_time_seconds": samples[-1].time_seconds,
            "raw_minimum_ppet_seconds": minimum.raw_ppet_seconds,
            "minimum_ppet_seconds": reported_ppet,
            "ppet_resolution_seconds": ppet_resolution_seconds,
            "ppet_interval_censored": minimum.ppet_interval_censored,
            "minimum_ppet_time_seconds": minimum.time_seconds,
            "within_threshold": minimum.within_threshold,
            "overlap_at_minimum": minimum.occupancy_overlap,
            "minimum_predicted_first_vehicle_id": minimum.predicted_first_vehicle_id,
            "minimum_predicted_subsequent_vehicle_id": minimum.predicted_subsequent_vehicle_id,
            "minimum_first_remaining_distance_m": minimum.first_remaining_distance_m,
            "minimum_subsequent_remaining_distance_m": minimum.subsequent_remaining_distance_m,
            "minimum_first_speed_mps": minimum.first_speed_mps,
            "minimum_subsequent_speed_mps": minimum.subsequent_speed_mps,
            "minimum_first_predicted_arrival_time_seconds": minimum.first_predicted_arrival_time_seconds,
            "minimum_first_predicted_clearance_time_seconds": minimum.first_predicted_clearance_time_seconds,
            "minimum_subsequent_predicted_arrival_time_seconds": minimum.subsequent_predicted_arrival_time_seconds,
            "minimum_frame_number": minimum.frame_number, "applicability": applicability,
            "quality_flags": tuple(sorted(flags)),
            "calculation_inputs": {
                "method": METHOD, "prediction_model": PREDICTION_MODEL, "body_model": BODY_MODEL,
                "source_pet_contact_position_m": [point[0], point[1]],
                "minimum_sample": asdict(minimum),
                "prediction_window_seconds": prediction_window_seconds,
                "maximum_prediction_horizon_seconds": maximum_horizon_seconds,
                "minimum_speed_mps": minimum_speed_mps,
                "maximum_ppet_seconds": maximum_ppet_seconds,
                "raw_minimum_ppet_seconds": minimum.raw_ppet_seconds,
                "reported_minimum_ppet_seconds": reported_ppet,
                "ppet_resolution_seconds": ppet_resolution_seconds,
                "ppet_interval_censored": minimum.ppet_interval_censored,
                "sub_resolution_policy": "event_interval_censored_to_observation_resolution",
                "future_heading_policy": "class-bounded yaw rate and travelled-distance turn radius",
                "pet_reference_position_semantics": "ttc_predicted_contact_seed",
                "observed_conflict_point_used": False,
                "conflict_point_tolerance_m_used": None,
            },
        }
    else:
        raw = {
            **common, "geometry_valid": True,
            "effective_conflict": common["qa_status_snapshot"] != "rejected",
            "conflict_x_m": point[0], "conflict_y_m": point[1], "path_separation_m": None,
            "participant_1_observed_arrival_time_seconds": first_observed,
            "participant_2_observed_arrival_time_seconds": second_observed,
            "prediction_sample_count": 0, "first_prediction_time_seconds": None,
            "last_prediction_time_seconds": None, "raw_minimum_ppet_seconds": None,
            "minimum_ppet_seconds": None,
            "ppet_resolution_seconds": ppet_resolution_seconds,
            "ppet_interval_censored": False,
            "minimum_ppet_time_seconds": None, "within_threshold": None,
            "overlap_at_minimum": None, "minimum_predicted_first_vehicle_id": None,
            "minimum_predicted_subsequent_vehicle_id": None,
            "minimum_first_remaining_distance_m": None,
            "minimum_subsequent_remaining_distance_m": None,
            "minimum_first_speed_mps": None, "minimum_subsequent_speed_mps": None,
            "minimum_first_predicted_arrival_time_seconds": None,
            "minimum_first_predicted_clearance_time_seconds": None,
            "minimum_subsequent_predicted_arrival_time_seconds": None,
            "minimum_frame_number": None, "applicability": "insufficient_prediction",
            "quality_flags": (
                "no_valid_pre_encroachment_obb_prediction",
                "ppet_validity_independent_of_observed_conflict_point",
            ),
            "calculation_inputs": {
                "method": METHOD, "source_pet_contact_position_m": [point[0], point[1]],
                "prediction_window_seconds": prediction_window_seconds,
                "maximum_prediction_horizon_seconds": maximum_horizon_seconds,
                "minimum_speed_mps": minimum_speed_mps,
                "ppet_resolution_seconds": ppet_resolution_seconds,
                "future_heading_policy": "class-bounded yaw rate and travelled-distance turn radius",
                "pet_reference_position_semantics": "ttc_predicted_contact_seed",
                "observed_conflict_point_used": False,
                "conflict_point_tolerance_m_used": None,
            },
        }
    raw["calculation_description"] = ppet_description(raw)
    return PPETResult(**raw), samples


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {"count": len(values), "min": min(values), "median": statistics.median(values),
            "mean": statistics.fmean(values), "max": max(values)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--pet-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--prediction-window", type=float, default=3.0)
    parser.add_argument("--prediction-horizon", type=float, default=10.0)
    parser.add_argument("--minimum-speed", type=float, default=0.5)
    parser.add_argument("--maximum-ppet", type=float, default=5.0)
    parser.add_argument(
        "--qa-status-by-event",
        type=Path,
        help="Optional JSON object keyed by event_key for mixed current QA states.",
    )
    arguments = parser.parse_args()

    tracks, track_metadata = read_normalized_csv(
        arguments.normalized_csv, fps=arguments.fps, grid_meters=arguments.grid_meters
    )
    tracks_by_id = {track.vehicle_id: track for track in tracks}
    pet_summary = json.loads((arguments.pet_result_dir / "summary.json").read_text())
    pet_results = json.loads((arguments.pet_result_dir / "results.json").read_text())
    if pet_summary.get("method") != PET_METHOD:
        raise ValueError("PPET requires current physical vehicle-center PET")
    physical_lineage = require_matching_physical_lineage(track_metadata, pet_summary)
    ppet_resolution_seconds = float(track_metadata["frame_interval_seconds"])
    qa_status_by_event: dict[str, str] = {}
    if arguments.qa_status_by_event:
        qa_status_by_event = json.loads(
            arguments.qa_status_by_event.read_text(encoding="utf-8")
        )
        expected_keys = {row["event_key"] for row in pet_results}
        if set(qa_status_by_event) != expected_keys:
            raise ValueError("PPET QA snapshot keys do not exactly match PET events")
        allowed = {"pending", "approved", "rejected", "needs_review"}
        if any(value not in allowed for value in qa_status_by_event.values()):
            raise ValueError("PPET QA snapshot contains an unsupported status")
    results: list[PPETResult] = []
    samples: list[PPETSample] = []
    for pet in pet_results:
        result, event_samples = calculate_event(
            pet, tracks_by_id,
            prediction_window_seconds=arguments.prediction_window,
            maximum_horizon_seconds=arguments.prediction_horizon,
            minimum_speed_mps=arguments.minimum_speed,
            maximum_ppet_seconds=arguments.maximum_ppet,
            ppet_resolution_seconds=ppet_resolution_seconds,
            qa_status_snapshot=qa_status_by_event.get(pet["event_key"]),
        )
        results.append(result)
        samples.extend(event_samples)

    result_payload = [asdict(row) for row in results]
    sample_payload = [asdict(row) for row in samples]
    values = [row.minimum_ppet_seconds for row in results if row.minimum_ppet_seconds is not None]
    raw_values = [
        row.raw_minimum_ppet_seconds
        for row in results
        if row.raw_minimum_ppet_seconds is not None
    ]
    summary = {
        "status": "computed_not_published", "method": METHOD,
        "metric_version": METRIC_VERSION, "formula": FORMULA,
        "prediction_model": PREDICTION_MODEL, "body_model": BODY_MODEL,
        "source_pet_method": pet_summary["method"],
        "source_pet_signature": pet_summary["source_signature"],
        "source_ttc_method": pet_summary["source_ttc_method"],
        "source_ttc_artifact_signature": pet_summary["source_ttc_artifact_signature"],
        "source_conflict_version": pet_summary["source_conflict_version"],
        "event_count": len(results), "sample_count": len(samples),
        "calculated_ppet_total": len(values),
        "ppet_interval_censored_total": sum(
            row.ppet_interval_censored for row in results
        ),
        "within_threshold_total": sum(row.within_threshold is True for row in results),
        "applicability_counts": dict(sorted(Counter(row.applicability for row in results).items())),
        "minimum_ppet_seconds": _describe(values),
        "raw_minimum_ppet_seconds": _describe(raw_values),
        "parameters": {
            "prediction_window_seconds": arguments.prediction_window,
            "maximum_prediction_horizon_seconds": arguments.prediction_horizon,
            "minimum_speed_mps": arguments.minimum_speed,
            "maximum_ppet_seconds": arguments.maximum_ppet,
            "ppet_resolution_seconds": ppet_resolution_seconds,
            "sub_resolution_policy": "event_interval_censored_to_observation_resolution",
            "scan_step_seconds": 0.01, "time_tolerance_seconds": 0.001,
            "position_source": "current PET-selected TTC predicted contact seed",
            "pet_reference_position_semantics": "ttc_predicted_contact_seed",
            "trajectory_source": "physical-time canonical vehicle-center trajectories",
            "trajectory_position_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "trajectory_speed_source": "tracking.physical_kinematics_sample.speed_mps",
            "trajectory_heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
            "body_reference_point": "vehicle_center",
            "future_heading_policy": "class-bounded yaw rate and travelled-distance turn radius",
            "observed_conflict_point_used": False,
            "ppet_validity_independent_of_observed_conflict_point": True,
            "conflict_point_tolerance_m_used": None,
            "standard_status": "project draft metric; not an FHWA SSAM output",
            "network_fields_used": [],
            "sumo_dependency": False,
            "physical_lineage": physical_lineage,
            "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(result_payload, sort_keys=True).encode())
    digest.update(json.dumps(sample_payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    (arguments.output_dir / "results.json").write_text(
        json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (arguments.output_dir / "samples.json").write_text(
        json.dumps(sample_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
