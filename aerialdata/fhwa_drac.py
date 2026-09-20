#!/usr/bin/env python3
"""Calculate video-path OBB deceleration rate to avoid a crash (DRAC).

DRAC is a project surrogate, not an FHWA SSAM-native field.  Each source TTC
sample is replayed with one participant applying immediate constant
deceleration while the other keeps its observed-frame speed.  The smaller
successful participant deceleration is the sample DRAC; the event value is the
maximum sample DRAC.  Geometry is the same calibrated video-path OBB model as
the FHWA-style TTC calculation and uses no SUMO fields.
"""

from __future__ import annotations

import argparse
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
    obb_overlap,
    pose_along_future_path,
    read_normalized_csv,
)
from metric_descriptions import drac_description
from safety_lineage import require_matching_physical_lineage
from vehicle_pose import bounded_predicted_heading


METHOD = "physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3"
METRIC_VERSION = METHOD
FORMULA = (
    "for each collision-course observation, numerically find the minimum immediate "
    "constant deceleration of either participant that removes all future OBB overlap "
    "within the prediction horizon; sample DRAC=min(feasible participant values); "
    "event DRAC=max(sample DRAC)"
)
PREDICTION_MODEL = "current-speed-along-path-bounded-yaw-with-one-vehicle-braking-v2"
BODY_MODEL = "stable-vehicle-pose-oriented-bounding-rectangle-v2"
SGAP_METHOD = "physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5"


@dataclass(frozen=True)
class DRACSample:
    event_key: str
    frame_number: int
    time_seconds: float
    source_ttc_seconds: float
    source_solver_ttc_seconds: float
    source_ttc_resolution_seconds: float
    source_ttc_interval_censored: bool
    drac_mps2: float | None
    reacting_vehicle_id: int | None
    reacting_speed_mps: float | None
    other_vehicle_id: int | None
    vehicle_1_required_deceleration_mps2: float | None
    vehicle_2_required_deceleration_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class DRACResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    maximum_drac_mps2: float | None
    maximum_time_seconds: float
    source_ttc_seconds: float
    source_solver_ttc_seconds: float
    source_ttc_resolution_seconds: float
    source_ttc_interval_censored: bool
    reacting_vehicle_id: int | None
    reacting_speed_mps: float | None
    other_vehicle_id: int | None
    sample_count: int
    computed_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def event_key(event: dict) -> str:
    return ":".join(str(int(event[field])) for field in (
        "vehicle_1_id", "vehicle_2_id", "begin_frame", "critical_frame", "end_frame"
    ))


def travel_distance(speed_mps: float, deceleration_mps2: float, tau_seconds: float) -> float:
    if tau_seconds < 0 or speed_mps < 0 or deceleration_mps2 < 0:
        raise ValueError("speed, deceleration, and time must be nonnegative")
    if deceleration_mps2 <= 1e-15:
        return speed_mps * tau_seconds
    stopping_time = speed_mps / deceleration_mps2
    effective_time = min(tau_seconds, stopping_time)
    return max(0.0, speed_mps * effective_time - 0.5 * deceleration_mps2 * effective_time**2)


def pose_after_braking(
    track: VehicleTrack,
    start_index: int,
    speed_mps: float,
    deceleration_mps2: float,
    tau_seconds: float,
) -> Pose | None:
    """Advance one stable vehicle-center OBB without instantaneous future yaw."""
    distance_m = travel_distance(speed_mps, deceleration_mps2, tau_seconds)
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


def collision_exists(
    first_track: VehicleTrack,
    first_index: int,
    first_speed_mps: float,
    first_deceleration_mps2: float,
    second_track: VehicleTrack,
    second_index: int,
    second_speed_mps: float,
    second_deceleration_mps2: float,
    *,
    horizon_seconds: float,
    scan_step_seconds: float,
) -> bool:
    if horizon_seconds <= 0 or scan_step_seconds <= 0:
        raise ValueError("collision horizon and scan step must be positive")
    steps = int(math.ceil(horizon_seconds / scan_step_seconds))
    for step in range(steps + 1):
        tau = min(step * scan_step_seconds, horizon_seconds)
        first_pose = pose_after_braking(
            first_track,
            first_index,
            first_speed_mps,
            first_deceleration_mps2,
            tau,
        )
        second_pose = pose_after_braking(
            second_track,
            second_index,
            second_speed_mps,
            second_deceleration_mps2,
            tau,
        )
        if first_pose is None or second_pose is None:
            continue
        if obb_overlap(first_pose, first_track.dimensions, second_pose, second_track.dimensions):
            return True
    return False


def minimum_deceleration(
    braking_track: VehicleTrack,
    braking_index: int,
    braking_speed_mps: float,
    other_track: VehicleTrack,
    other_index: int,
    other_speed_mps: float,
    *,
    braking_is_first: bool,
    horizon_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    acceleration_tolerance_mps2: float = 0.001,
    maximum_deceleration_mps2: float = 1000.0,
) -> float | None:
    def collides(deceleration: float) -> bool:
        if braking_is_first:
            return collision_exists(
                braking_track, braking_index, braking_speed_mps, deceleration,
                other_track, other_index, other_speed_mps, 0.0,
                horizon_seconds=horizon_seconds, scan_step_seconds=scan_step_seconds,
            )
        return collision_exists(
            other_track, other_index, other_speed_mps, 0.0,
            braking_track, braking_index, braking_speed_mps, deceleration,
            horizon_seconds=horizon_seconds, scan_step_seconds=scan_step_seconds,
        )

    if not collides(0.0):
        return 0.0
    if braking_speed_mps <= 1e-9:
        return None
    lower, upper = 0.0, 0.25
    while upper < maximum_deceleration_mps2 and collides(upper):
        lower, upper = upper, min(maximum_deceleration_mps2, upper * 2.0)
    if collides(upper):
        return None
    while upper - lower > acceleration_tolerance_mps2:
        middle = (lower + upper) / 2.0
        if collides(middle):
            lower = middle
        else:
            upper = middle
    return upper


def calculate_sample(
    source: dict,
    event_key_value: str,
    tracks: dict[int, VehicleTrack],
    *,
    horizon_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    acceleration_tolerance_mps2: float = 0.001,
    maximum_deceleration_mps2: float = 1000.0,
    extreme_drac_mps2: float = 15.0,
) -> DRACSample:
    first_id, second_id = int(source["vehicle_1_id"]), int(source["vehicle_2_id"])
    first_track, second_track = tracks[first_id], tracks[second_id]
    first_indices = {point.frame_number: index for index, point in enumerate(first_track.points)}
    second_indices = {point.frame_number: index for index, point in enumerate(second_track.points)}
    frame = int(source["frame_number"])
    first_index, second_index = first_indices.get(frame), second_indices.get(frame)
    common = {
        "event_key": event_key_value, "frame_number": frame,
        "time_seconds": float(source["observation_time_seconds"]),
        "source_ttc_seconds": float(source["ttc_seconds"]),
        "source_solver_ttc_seconds": float(source["solver_ttc_seconds"]),
        "source_ttc_resolution_seconds": float(source["ttc_resolution_seconds"]),
        "source_ttc_interval_censored": bool(source["ttc_interval_censored"]),
    }
    source_quality_flags = (
        {"source_ttc_interval_censored"}
        if common["source_ttc_interval_censored"]
        else set()
    )
    if first_index is None or second_index is None:
        return DRACSample(
            **common, drac_mps2=None, reacting_vehicle_id=None, reacting_speed_mps=None,
            other_vehicle_id=None, vehicle_1_required_deceleration_mps2=None,
            vehicle_2_required_deceleration_mps2=None, applicability="insufficient_geometry",
            quality_flags=tuple(sorted(source_quality_flags | {"missing_normalized_track_frame"})),
        )
    first_speed = float(source["vehicle_1_speed_mps"])
    second_speed = float(source["vehicle_2_speed_mps"])
    baseline_collision = collision_exists(
        first_track, first_index, first_speed, 0.0,
        second_track, second_index, second_speed, 0.0,
        horizon_seconds=horizon_seconds, scan_step_seconds=scan_step_seconds,
    )
    if not baseline_collision:
        return DRACSample(
            **common, drac_mps2=0.0, reacting_vehicle_id=None, reacting_speed_mps=None,
            other_vehicle_id=None, vehicle_1_required_deceleration_mps2=0.0,
            vehicle_2_required_deceleration_mps2=0.0,
            applicability="no_deceleration_required",
            quality_flags=tuple(sorted(
                source_quality_flags | {"source_ttc_not_reproduced_at_drac_scan_resolution"}
            )),
        )
    first_required = minimum_deceleration(
        first_track, first_index, first_speed, second_track, second_index, second_speed,
        braking_is_first=True, horizon_seconds=horizon_seconds,
        scan_step_seconds=scan_step_seconds,
        acceleration_tolerance_mps2=acceleration_tolerance_mps2,
        maximum_deceleration_mps2=maximum_deceleration_mps2,
    )
    second_required = minimum_deceleration(
        second_track, second_index, second_speed, first_track, first_index, first_speed,
        braking_is_first=False, horizon_seconds=horizon_seconds,
        scan_step_seconds=scan_step_seconds,
        acceleration_tolerance_mps2=acceleration_tolerance_mps2,
        maximum_deceleration_mps2=maximum_deceleration_mps2,
    )
    candidates = [
        (value, vehicle_id, speed, other_id)
        for value, vehicle_id, speed, other_id in (
            (first_required, first_id, first_speed, second_id),
            (second_required, second_id, second_speed, first_id),
        )
        if value is not None
    ]
    if not candidates:
        return DRACSample(
            **common, drac_mps2=None, reacting_vehicle_id=None, reacting_speed_mps=None,
            other_vehicle_id=None,
            vehicle_1_required_deceleration_mps2=first_required,
            vehicle_2_required_deceleration_mps2=second_required,
            applicability="no_feasible_single_vehicle_deceleration",
            quality_flags=tuple(sorted(
                source_quality_flags | {"no_feasible_single_vehicle_deceleration"}
            )),
        )
    selected = min(candidates, key=lambda row: (row[0], row[1]))
    flags = set(source_quality_flags)
    if selected[0] >= extreme_drac_mps2:
        flags.add("extreme_drac")
    return DRACSample(
        **common, drac_mps2=selected[0], reacting_vehicle_id=selected[1],
        reacting_speed_mps=selected[2], other_vehicle_id=selected[3],
        vehicle_1_required_deceleration_mps2=first_required,
        vehicle_2_required_deceleration_mps2=second_required,
        applicability="computed", quality_flags=tuple(sorted(flags)),
    )


def calculate_event(event: dict, sources: Sequence[dict], tracks: dict[int, VehicleTrack], **parameters):
    key = event_key(event)
    samples = [calculate_sample(source, key, tracks, **parameters) for source in sources]
    numeric = [sample for sample in samples if sample.drac_mps2 is not None]
    if numeric:
        maximum = max(numeric, key=lambda row: (row.drac_mps2, -row.time_seconds))
        applicability = maximum.applicability
    else:
        maximum = min(samples, key=lambda row: (row.time_seconds, row.frame_number))
        applicability = maximum.applicability
    raw = {
        "event_key": key, "vehicle_1_id": int(event["vehicle_1_id"]),
        "vehicle_2_id": int(event["vehicle_2_id"]),
        "encounter_type": event["encounter_type"],
        "maximum_drac_mps2": maximum.drac_mps2,
        "maximum_time_seconds": maximum.time_seconds,
        "source_ttc_seconds": maximum.source_ttc_seconds,
        "source_solver_ttc_seconds": maximum.source_solver_ttc_seconds,
        "source_ttc_resolution_seconds": maximum.source_ttc_resolution_seconds,
        "source_ttc_interval_censored": maximum.source_ttc_interval_censored,
        "reacting_vehicle_id": maximum.reacting_vehicle_id,
        "reacting_speed_mps": maximum.reacting_speed_mps,
        "other_vehicle_id": maximum.other_vehicle_id,
        "sample_count": len(samples), "computed_sample_count": len(numeric),
        "applicability": applicability,
        "quality_flags": tuple(sorted(set(maximum.quality_flags) | (
            {"no_computable_drac_sample"} if not numeric else set()
        ))),
        "calculation_inputs": {
            "method": METHOD, "prediction_model": PREDICTION_MODEL, "body_model": BODY_MODEL,
            "selected_sample": asdict(maximum), "prediction_horizon_seconds": parameters.get("horizon_seconds", 5.0),
            "scan_step_seconds": parameters.get("scan_step_seconds", 0.01),
            "acceleration_tolerance_mps2": parameters.get("acceleration_tolerance_mps2", 0.001),
            "maximum_deceleration_mps2": parameters.get("maximum_deceleration_mps2", 1000.0),
        },
    }
    raw["calculation_description"] = drac_description(raw)
    return DRACResult(**raw), samples


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {"count": len(values), "min": min(values), "median": statistics.median(values),
            "mean": statistics.fmean(values), "max": max(values)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--sgap-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--source-conflict-version", type=int, required=True)
    parser.add_argument("--prediction-horizon", type=float, default=5.0)
    parser.add_argument("--scan-step", type=float, default=0.01)
    parser.add_argument("--acceleration-tolerance", type=float, default=0.001)
    parser.add_argument("--maximum-deceleration", type=float, default=1000.0)
    parser.add_argument("--extreme-drac", type=float, default=15.0)
    arguments = parser.parse_args()

    tracks, track_metadata = read_normalized_csv(
        arguments.normalized_csv, fps=arguments.fps, grid_meters=arguments.grid_meters
    )
    tracks_by_id = {track.vehicle_id: track for track in tracks}
    ttc_summary = json.loads((arguments.ttc_result_dir / "summary.json").read_text())
    sgap_summary = json.loads((arguments.sgap_result_dir / "summary.json").read_text())
    if ttc_summary.get("method") != TTC_METHOD:
        raise ValueError("DRAC requires current stable vehicle-pose TTC")
    if sgap_summary.get("method") != SGAP_METHOD:
        raise ValueError("DRAC requires current physical vehicle-center SGAP lineage")
    require_matching_physical_lineage(track_metadata, ttc_summary, sgap_summary)
    ttc_digest = hashlib.sha256()
    for artifact_name in ("summary.json", "events.json", "samples.json"):
        ttc_digest.update((arguments.ttc_result_dir / artifact_name).read_bytes())
    source_ttc_artifact_signature = ttc_digest.hexdigest()
    events = json.loads((arguments.ttc_result_dir / "events.json").read_text())
    source_samples = json.loads((arguments.ttc_result_dir / "samples.json").read_text())
    by_pair: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for sample in source_samples:
        by_pair[(int(sample["vehicle_1_id"]), int(sample["vehicle_2_id"]))].append(sample)

    results: list[DRACResult] = []
    samples: list[DRACSample] = []
    parameters = {
        "horizon_seconds": arguments.prediction_horizon,
        "scan_step_seconds": arguments.scan_step,
        "acceleration_tolerance_mps2": arguments.acceleration_tolerance,
        "maximum_deceleration_mps2": arguments.maximum_deceleration,
        "extreme_drac_mps2": arguments.extreme_drac,
    }
    for event in events:
        matching = [
            sample for sample in by_pair[(event["vehicle_1_id"], event["vehicle_2_id"])]
            if event["begin_frame"] <= sample["frame_number"] <= event["end_frame"]
        ]
        if len(matching) != int(event["sample_count"]):
            raise ValueError(f"TTC sample count mismatch for {event_key(event)}")
        result, event_samples = calculate_event(event, matching, tracks_by_id, **parameters)
        results.append(result)
        samples.extend(event_samples)

    result_payload = [asdict(row) for row in results]
    sample_payload = [asdict(row) for row in samples]
    values = [row.maximum_drac_mps2 for row in results if row.maximum_drac_mps2 is not None]
    summary = {
        "status": "computed_not_published", "method": METHOD,
        "metric_version": METRIC_VERSION, "formula": FORMULA,
        "prediction_model": PREDICTION_MODEL, "body_model": BODY_MODEL,
        "source_ttc_method": ttc_summary["method"],
        "source_ttc_artifact_signature": source_ttc_artifact_signature,
        "source_sgap_method": sgap_summary["method"],
        "source_sgap_signature": sgap_summary["source_signature"],
        "source_conflict_version": arguments.source_conflict_version,
        "event_count": len(results),
        "sample_count": len(samples), "calculated_event_total": len(values),
        "zero_event_total": sum(value == 0 for value in values),
        "applicability_counts": dict(sorted(Counter(row.applicability for row in results).items())),
        "sample_applicability_counts": dict(sorted(Counter(row.applicability for row in samples).items())),
        "extreme_event_total": sum(
            row.maximum_drac_mps2 is not None and row.maximum_drac_mps2 >= arguments.extreme_drac
            for row in results
        ),
        "extreme_sample_total": sum(
            row.drac_mps2 is not None and row.drac_mps2 >= arguments.extreme_drac
            for row in samples
        ),
        "source_ttc_interval_censored_event_total": sum(
            row.source_ttc_interval_censored for row in results
        ),
        "source_ttc_interval_censored_sample_total": sum(
            row.source_ttc_interval_censored for row in samples
        ),
        "maximum_drac_mps2": _describe(values),
        "parameters": {
            "prediction_horizon_seconds": arguments.prediction_horizon,
            "scan_step_seconds": arguments.scan_step,
            "acceleration_tolerance_mps2": arguments.acceleration_tolerance,
            "maximum_deceleration_mps2": arguments.maximum_deceleration,
            "extreme_drac_qa_mps2": arguments.extreme_drac,
            "reaction_time_seconds": 0.0,
            "event_aggregation": "maximum", "participant_selection": "minimum feasible participant deceleration",
            "trajectory_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
            "speed_source": "tracking.physical_kinematics_sample.speed_mps",
            "time_source": "physical_time_seconds",
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "future_heading_policy": "class-bounded yaw rate and travelled-distance turn radius",
            "sgap_values_used": False,
            "ttc_numeric_role": "candidate sample provenance; interval-censoring metadata retained",
            "source_ttc_resolution_seconds": ttc_summary["parameters"]["ttc_resolution_seconds"],
            "source_ttc_sub_resolution_policy": ttc_summary["parameters"]["sub_resolution_policy"],
            "standard_status": "project DRAC using FHWA-style TTC geometry; not an FHWA SSAM-native output",
            "network_fields_used": [], "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(result_payload, sort_keys=True).encode())
    digest.update(json.dumps(sample_payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (("results.json", result_payload), ("samples.json", sample_payload)):
        (arguments.output_dir / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
