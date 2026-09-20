#!/usr/bin/env python3
"""Calculate video-path OBB MDRAC with a fixed perception/reaction delay."""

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

from fhwa_drac import (
    BODY_MODEL,
    METHOD as DRAC_METHOD,
    SGAP_METHOD,
    event_key,
    travel_distance,
)
from fhwa_ttc import (
    METHOD as TTC_METHOD,
    Pose,
    VehicleTrack,
    obb_overlap,
    pose_along_future_path,
    read_normalized_csv,
)
from metric_descriptions import mdrac_description
from safety_lineage import require_matching_physical_lineage
from vehicle_pose import bounded_predicted_heading


METHOD = "physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3"
METRIC_VERSION = METHOD
PREDICTION_MODEL = (
    "constant-speed-reaction-then-physical-path-bounded-yaw-constant-deceleration-v2"
)
FORMULA = (
    "after a fixed perception-reaction delay, numerically find the minimum constant "
    "deceleration of either participant that removes future OBB overlap; sample MDRAC "
    "is max(source immediate DRAC, smaller feasible delayed participant value), and "
    "event MDRAC is the maximum finite sample"
)


@dataclass(frozen=True)
class MDRACSample:
    event_key: str
    frame_number: int
    time_seconds: float
    source_ttc_seconds: float
    source_solver_ttc_seconds: float
    source_ttc_resolution_seconds: float
    source_ttc_interval_censored: bool
    source_drac_mps2: float | None
    source_drac_applicability: str
    mdrac_mps2: float | None
    reacting_vehicle_id: int | None
    reacting_speed_mps: float | None
    other_vehicle_id: int | None
    vehicle_1_required_deceleration_mps2: float | None
    vehicle_2_required_deceleration_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class MDRACResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    maximum_mdrac_mps2: float | None
    maximum_time_seconds: float
    source_ttc_seconds: float
    source_solver_ttc_seconds: float
    source_ttc_resolution_seconds: float
    source_ttc_interval_censored: bool
    source_drac_mps2: float | None
    source_drac_applicability: str
    reacting_vehicle_id: int | None
    reacting_speed_mps: float | None
    other_vehicle_id: int | None
    sample_count: int
    finite_sample_count: int
    undefined_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def delayed_travel_distance(
    speed_mps: float,
    deceleration_mps2: float,
    tau_seconds: float,
    reaction_time_seconds: float,
) -> float:
    if reaction_time_seconds < 0:
        raise ValueError("reaction time must be nonnegative")
    reaction_elapsed = min(tau_seconds, reaction_time_seconds)
    return speed_mps * reaction_elapsed + travel_distance(
        speed_mps,
        deceleration_mps2,
        max(0.0, tau_seconds - reaction_time_seconds),
    )


def delayed_pose(
    track: VehicleTrack,
    start_index: int,
    speed_mps: float,
    deceleration_mps2: float,
    tau_seconds: float,
    reaction_time_seconds: float,
) -> Pose | None:
    """Advance one stable vehicle-center OBB without instantaneous future yaw."""
    distance_m = delayed_travel_distance(
        speed_mps,
        deceleration_mps2,
        tau_seconds,
        reaction_time_seconds,
    )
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


def delayed_collision_exists(
    first_track: VehicleTrack,
    first_index: int,
    first_speed_mps: float,
    first_deceleration_mps2: float,
    second_track: VehicleTrack,
    second_index: int,
    second_speed_mps: float,
    second_deceleration_mps2: float,
    *,
    reaction_time_seconds: float,
    horizon_seconds: float,
    scan_step_seconds: float,
) -> bool:
    if horizon_seconds <= 0 or scan_step_seconds <= 0:
        raise ValueError("collision horizon and scan step must be positive")
    steps = int(math.ceil(horizon_seconds / scan_step_seconds))
    for step in range(steps + 1):
        tau = min(step * scan_step_seconds, horizon_seconds)
        first_pose = delayed_pose(
            first_track,
            first_index,
            first_speed_mps,
            first_deceleration_mps2,
            tau,
            reaction_time_seconds,
        )
        second_pose = delayed_pose(
            second_track,
            second_index,
            second_speed_mps,
            second_deceleration_mps2,
            tau,
            reaction_time_seconds,
        )
        if first_pose is None or second_pose is None:
            continue
        if obb_overlap(
            first_pose,
            first_track.dimensions,
            second_pose,
            second_track.dimensions,
        ):
            return True
    return False


def minimum_delayed_deceleration(
    braking_track: VehicleTrack,
    braking_index: int,
    braking_speed_mps: float,
    other_track: VehicleTrack,
    other_index: int,
    other_speed_mps: float,
    *,
    braking_is_first: bool,
    reaction_time_seconds: float = 1.0,
    horizon_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    acceleration_tolerance_mps2: float = 0.001,
    maximum_deceleration_mps2: float = 1000.0,
) -> float | None:
    def collides(deceleration: float) -> bool:
        if braking_is_first:
            return delayed_collision_exists(
                braking_track,
                braking_index,
                braking_speed_mps,
                deceleration,
                other_track,
                other_index,
                other_speed_mps,
                0.0,
                reaction_time_seconds=reaction_time_seconds,
                horizon_seconds=horizon_seconds,
                scan_step_seconds=scan_step_seconds,
            )
        return delayed_collision_exists(
            other_track,
            other_index,
            other_speed_mps,
            0.0,
            braking_track,
            braking_index,
            braking_speed_mps,
            deceleration,
            reaction_time_seconds=reaction_time_seconds,
            horizon_seconds=horizon_seconds,
            scan_step_seconds=scan_step_seconds,
        )

    if not collides(0.0):
        return 0.0
    if braking_speed_mps <= 1e-9:
        return None
    lower, upper = 0.0, 0.25
    while upper < maximum_deceleration_mps2 and collides(upper):
        lower = upper
        upper = min(maximum_deceleration_mps2, upper * 2.0)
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
    source_drac: dict,
    event_key_value: str,
    tracks: dict[int, VehicleTrack],
    *,
    reaction_time_seconds: float = 1.0,
    horizon_seconds: float = 5.0,
    scan_step_seconds: float = 0.01,
    acceleration_tolerance_mps2: float = 0.001,
    maximum_deceleration_mps2: float = 1000.0,
    reaction_boundary_qa_seconds: float = 0.1,
) -> MDRACSample:
    first_id = int(source["vehicle_1_id"])
    second_id = int(source["vehicle_2_id"])
    frame = int(source["frame_number"])
    time_seconds = float(source["observation_time_seconds"])
    ttc = float(source["ttc_seconds"])
    drac_value = source_drac.get("drac_mps2")
    if drac_value is not None:
        drac_value = float(drac_value)
    common = {
        "event_key": event_key_value,
        "frame_number": frame,
        "time_seconds": time_seconds,
        "source_ttc_seconds": ttc,
        "source_solver_ttc_seconds": float(source["solver_ttc_seconds"]),
        "source_ttc_resolution_seconds": float(source["ttc_resolution_seconds"]),
        "source_ttc_interval_censored": bool(source["ttc_interval_censored"]),
        "source_drac_mps2": drac_value,
        "source_drac_applicability": str(source_drac["applicability"]),
    }
    source_quality_flags = (
        {"source_ttc_interval_censored"}
        if common["source_ttc_interval_censored"]
        else set()
    )
    if ttc <= reaction_time_seconds + 1e-12:
        return MDRACSample(
            **common,
            mdrac_mps2=None,
            reacting_vehicle_id=None,
            reacting_speed_mps=None,
            other_vehicle_id=None,
            vehicle_1_required_deceleration_mps2=None,
            vehicle_2_required_deceleration_mps2=None,
            applicability="collision_before_reaction_complete",
            quality_flags=tuple(sorted(
                source_quality_flags | {"mdrac_collision_before_reaction_complete"}
            )),
        )

    if drac_value is None:
        return MDRACSample(
            **common,
            mdrac_mps2=None,
            reacting_vehicle_id=None,
            reacting_speed_mps=None,
            other_vehicle_id=None,
            vehicle_1_required_deceleration_mps2=None,
            vehicle_2_required_deceleration_mps2=None,
            applicability="source_immediate_drac_unavailable",
            quality_flags=tuple(sorted(
                source_quality_flags | {"source_immediate_drac_unavailable"}
            )),
        )

    first_track = tracks[first_id]
    second_track = tracks[second_id]
    first_indices = {
        point.frame_number: index for index, point in enumerate(first_track.points)
    }
    second_indices = {
        point.frame_number: index for index, point in enumerate(second_track.points)
    }
    first_index = first_indices.get(frame)
    second_index = second_indices.get(frame)
    if first_index is None or second_index is None:
        return MDRACSample(
            **common,
            mdrac_mps2=None,
            reacting_vehicle_id=None,
            reacting_speed_mps=None,
            other_vehicle_id=None,
            vehicle_1_required_deceleration_mps2=None,
            vehicle_2_required_deceleration_mps2=None,
            applicability="insufficient_geometry",
            quality_flags=tuple(sorted(
                source_quality_flags | {"missing_physical_track_frame"}
            )),
        )

    first_speed = float(source["vehicle_1_speed_mps"])
    second_speed = float(source["vehicle_2_speed_mps"])
    first_required = minimum_delayed_deceleration(
        first_track,
        first_index,
        first_speed,
        second_track,
        second_index,
        second_speed,
        braking_is_first=True,
        reaction_time_seconds=reaction_time_seconds,
        horizon_seconds=horizon_seconds,
        scan_step_seconds=scan_step_seconds,
        acceleration_tolerance_mps2=acceleration_tolerance_mps2,
        maximum_deceleration_mps2=maximum_deceleration_mps2,
    )
    second_required = minimum_delayed_deceleration(
        second_track,
        second_index,
        second_speed,
        first_track,
        first_index,
        first_speed,
        braking_is_first=False,
        reaction_time_seconds=reaction_time_seconds,
        horizon_seconds=horizon_seconds,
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
        return MDRACSample(
            **common,
            mdrac_mps2=None,
            reacting_vehicle_id=None,
            reacting_speed_mps=None,
            other_vehicle_id=None,
            vehicle_1_required_deceleration_mps2=first_required,
            vehicle_2_required_deceleration_mps2=second_required,
            applicability="no_feasible_delayed_deceleration",
            quality_flags=tuple(sorted(
                source_quality_flags | {"no_feasible_delayed_deceleration"}
            )),
        )

    selected = min(candidates, key=lambda row: (row[0], row[1]))
    selected_value = selected[0]
    flags = set(source_quality_flags)
    if selected_value < drac_value:
        selected_value = drac_value
        flags.add("immediate_drac_lower_bound_applied")
    applicability = "no_deceleration_required" if selected_value == 0 else "computed"
    if ttc - reaction_time_seconds <= reaction_boundary_qa_seconds:
        flags.add("mdrac_near_reaction_boundary")
    return MDRACSample(
        **common,
        mdrac_mps2=selected_value,
        reacting_vehicle_id=selected[1],
        reacting_speed_mps=selected[2],
        other_vehicle_id=selected[3],
        vehicle_1_required_deceleration_mps2=first_required,
        vehicle_2_required_deceleration_mps2=second_required,
        applicability=applicability,
        quality_flags=tuple(sorted(flags)),
    )


def calculate_event(
    event: dict,
    sources: Sequence[dict],
    source_drac_by_frame: dict[int, dict],
    tracks: dict[int, VehicleTrack],
    **parameters,
) -> tuple[MDRACResult, list[MDRACSample]]:
    key = event_key(event)
    samples = [
        calculate_sample(
            source,
            source_drac_by_frame[int(source["frame_number"])],
            key,
            tracks,
            **parameters,
        )
        for source in sources
    ]
    finite = [sample for sample in samples if sample.mdrac_mps2 is not None]
    undefined = [
        sample
        for sample in samples
        if sample.applicability == "collision_before_reaction_complete"
    ]
    interval_censored = [sample for sample in samples if sample.source_ttc_interval_censored]
    if finite:
        selected = max(finite, key=lambda row: (row.mdrac_mps2, -row.time_seconds))
        applicability = (
            "no_deceleration_required"
            if selected.mdrac_mps2 == 0
            else "computed_finite_maximum"
        )
        flags = set(selected.quality_flags)
        if undefined:
            flags.add("contains_collision_before_reaction_complete")
    else:
        selected = (
            min(undefined, key=lambda row: (row.source_ttc_seconds, row.time_seconds))
            if undefined
            else min(samples, key=lambda row: row.time_seconds)
        )
        applicability = selected.applicability
        flags = set(selected.quality_flags) | {"no_finite_mdrac_sample"}
    if interval_censored:
        flags.add("contains_source_ttc_interval_censored")

    raw = {
        "event_key": key,
        "vehicle_1_id": int(event["vehicle_1_id"]),
        "vehicle_2_id": int(event["vehicle_2_id"]),
        "encounter_type": event["encounter_type"],
        "maximum_mdrac_mps2": selected.mdrac_mps2,
        "maximum_time_seconds": selected.time_seconds,
        "source_ttc_seconds": selected.source_ttc_seconds,
        "source_solver_ttc_seconds": selected.source_solver_ttc_seconds,
        "source_ttc_resolution_seconds": selected.source_ttc_resolution_seconds,
        "source_ttc_interval_censored": selected.source_ttc_interval_censored,
        "source_drac_mps2": selected.source_drac_mps2,
        "source_drac_applicability": selected.source_drac_applicability,
        "reacting_vehicle_id": selected.reacting_vehicle_id,
        "reacting_speed_mps": selected.reacting_speed_mps,
        "other_vehicle_id": selected.other_vehicle_id,
        "sample_count": len(samples),
        "finite_sample_count": len(finite),
        "undefined_sample_count": len(undefined),
        "applicability": applicability,
        "quality_flags": tuple(sorted(flags)),
        "calculation_inputs": {
            "method": METHOD,
            "prediction_model": PREDICTION_MODEL,
            "body_model": BODY_MODEL,
            "selected_sample": asdict(selected),
            "reaction_time_seconds": parameters.get("reaction_time_seconds", 1.0),
            "prediction_horizon_seconds": parameters.get("horizon_seconds", 5.0),
            "scan_step_seconds": parameters.get("scan_step_seconds", 0.01),
            "acceleration_tolerance_mps2": parameters.get(
                "acceleration_tolerance_mps2", 0.001
            ),
            "maximum_deceleration_mps2": parameters.get(
                "maximum_deceleration_mps2", 1000.0
            ),
        },
    }
    raw["calculation_description"] = mdrac_description(raw)
    return MDRACResult(**raw), samples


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
    parser.add_argument("--sgap-result-dir", type=Path, required=True)
    parser.add_argument("--drac-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--source-conflict-version", type=int, required=True)
    parser.add_argument("--reaction-time", type=float, default=1.0)
    parser.add_argument("--prediction-horizon", type=float, default=5.0)
    parser.add_argument("--scan-step", type=float, default=0.01)
    parser.add_argument("--acceleration-tolerance", type=float, default=0.001)
    parser.add_argument("--maximum-deceleration", type=float, default=1000.0)
    arguments = parser.parse_args()

    tracks, track_metadata = read_normalized_csv(
        arguments.normalized_csv,
        fps=arguments.fps,
        grid_meters=arguments.grid_meters,
    )
    tracks_by_id = {track.vehicle_id: track for track in tracks}
    ttc_summary = json.loads((arguments.ttc_result_dir / "summary.json").read_text())
    sgap_summary = json.loads((arguments.sgap_result_dir / "summary.json").read_text())
    events = json.loads((arguments.ttc_result_dir / "events.json").read_text())
    source_samples = json.loads((arguments.ttc_result_dir / "samples.json").read_text())
    drac_summary = json.loads((arguments.drac_result_dir / "summary.json").read_text())
    drac_samples_payload = json.loads(
        (arguments.drac_result_dir / "samples.json").read_text()
    )
    if ttc_summary.get("method") != TTC_METHOD:
        raise ValueError("MDRAC requires current stable vehicle-pose TTC")
    if sgap_summary.get("method") != SGAP_METHOD:
        raise ValueError("MDRAC requires current physical vehicle-center SGAP lineage")
    if drac_summary.get("method") != DRAC_METHOD:
        raise ValueError("MDRAC requires current physical stable-pose DRAC")
    require_matching_physical_lineage(
        track_metadata,
        ttc_summary,
        sgap_summary,
        drac_summary,
    )
    if (
        drac_summary.get("source_sgap_method") != sgap_summary["method"]
        or drac_summary.get("source_sgap_signature") != sgap_summary["source_signature"]
        or drac_summary.get("source_ttc_method") != ttc_summary["method"]
    ):
        raise ValueError("DRAC source lineage does not match MDRAC TTC/SGAP inputs")
    ttc_digest = hashlib.sha256()
    for artifact_name in ("summary.json", "events.json", "samples.json"):
        ttc_digest.update((arguments.ttc_result_dir / artifact_name).read_bytes())
    source_ttc_artifact_signature = ttc_digest.hexdigest()
    if drac_summary.get("source_ttc_artifact_signature") != source_ttc_artifact_signature:
        raise ValueError("DRAC and MDRAC must use the same TTC artifact")

    drac_by_event_frame = {
        (row["event_key"], int(row["frame_number"])): row
        for row in drac_samples_payload
    }
    if len(drac_by_event_frame) != len(drac_samples_payload):
        raise ValueError("duplicate DRAC event/frame sample key")
    if len(drac_samples_payload) != len(source_samples):
        raise ValueError("DRAC and TTC sample counts do not match")
    by_pair: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for sample in source_samples:
        pair = (int(sample["vehicle_1_id"]), int(sample["vehicle_2_id"]))
        by_pair[pair].append(sample)

    results: list[MDRACResult] = []
    samples: list[MDRACSample] = []
    parameters = {
        "reaction_time_seconds": arguments.reaction_time,
        "horizon_seconds": arguments.prediction_horizon,
        "scan_step_seconds": arguments.scan_step,
        "acceleration_tolerance_mps2": arguments.acceleration_tolerance,
        "maximum_deceleration_mps2": arguments.maximum_deceleration,
    }
    for event in events:
        key = event_key(event)
        pair = (event["vehicle_1_id"], event["vehicle_2_id"])
        matching = [
            sample
            for sample in by_pair[pair]
            if event["begin_frame"] <= sample["frame_number"] <= event["end_frame"]
        ]
        if len(matching) != int(event["sample_count"]):
            raise ValueError(f"TTC sample count mismatch for {key}")
        source_drac = {
            int(sample["frame_number"]): drac_by_event_frame[
                (key, int(sample["frame_number"]))
            ]
            for sample in matching
        }
        for source in matching:
            drac_sample = source_drac[int(source["frame_number"])]
            numeric_pairs = (
                (drac_sample["time_seconds"], source["observation_time_seconds"]),
                (drac_sample["source_ttc_seconds"], source["ttc_seconds"]),
                (drac_sample["source_solver_ttc_seconds"], source["solver_ttc_seconds"]),
                (drac_sample["source_ttc_resolution_seconds"], source["ttc_resolution_seconds"]),
            )
            if any(
                not math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-12)
                for left, right in numeric_pairs
            ) or bool(drac_sample["source_ttc_interval_censored"]) != bool(
                source["ttc_interval_censored"]
            ):
                raise ValueError(f"DRAC/TTC sample mismatch for {key}")
        result, event_samples = calculate_event(
            event,
            matching,
            source_drac,
            tracks_by_id,
            **parameters,
        )
        results.append(result)
        samples.extend(event_samples)

    result_payload = [asdict(row) for row in results]
    sample_payload = [asdict(row) for row in samples]
    values = [
        row.maximum_mdrac_mps2
        for row in results
        if row.maximum_mdrac_mps2 is not None
    ]
    summary = {
        "status": "computed_not_published",
        "method": METHOD,
        "metric_version": METRIC_VERSION,
        "formula": FORMULA,
        "prediction_model": PREDICTION_MODEL,
        "body_model": BODY_MODEL,
        "source_ttc_method": ttc_summary["method"],
        "source_ttc_artifact_signature": source_ttc_artifact_signature,
        "source_sgap_method": sgap_summary["method"],
        "source_sgap_signature": sgap_summary["source_signature"],
        "source_drac_method": drac_summary["method"],
        "source_drac_signature": drac_summary["source_signature"],
        "source_conflict_version": arguments.source_conflict_version,
        "event_count": len(results),
        "sample_count": len(samples),
        "finite_event_total": len(values),
        "zero_event_total": sum(value == 0 for value in values),
        "event_with_collision_before_reaction_complete_total": sum(
            row.undefined_sample_count > 0 for row in results
        ),
        "event_with_source_ttc_interval_censored_total": sum(
            "contains_source_ttc_interval_censored" in row.quality_flags
            for row in results
        ),
        "selected_source_ttc_interval_censored_event_total": sum(
            row.source_ttc_interval_censored for row in results
        ),
        "source_ttc_interval_censored_sample_total": sum(
            row.source_ttc_interval_censored for row in samples
        ),
        "source_immediate_drac_unavailable_sample_total": sum(
            row.applicability == "source_immediate_drac_unavailable" for row in samples
        ),
        "immediate_drac_lower_bound_sample_total": sum(
            "immediate_drac_lower_bound_applied" in row.quality_flags for row in samples
        ),
        "applicability_counts": dict(
            sorted(Counter(row.applicability for row in results).items())
        ),
        "sample_applicability_counts": dict(
            sorted(Counter(row.applicability for row in samples).items())
        ),
        "maximum_finite_mdrac_mps2": _describe(values),
        "parameters": {
            "perception_reaction_time_seconds": arguments.reaction_time,
            "prediction_horizon_seconds": arguments.prediction_horizon,
            "scan_step_seconds": arguments.scan_step,
            "acceleration_tolerance_mps2": arguments.acceleration_tolerance,
            "maximum_deceleration_mps2": arguments.maximum_deceleration,
            "event_aggregation": "maximum finite value with explicit undefined-sample flag",
            "participant_selection": "minimum feasible participant delayed deceleration",
            "trajectory_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "heading_source": "tracking.physical_kinematics_sample.safety_heading_rad",
            "speed_source": "tracking.physical_kinematics_sample.speed_mps",
            "time_source": "physical_time_seconds",
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "future_heading_policy": "class-bounded yaw rate and travelled-distance turn radius",
            "source_ttc_resolution_seconds": ttc_summary["parameters"]["ttc_resolution_seconds"],
            "source_ttc_sub_resolution_policy": ttc_summary["parameters"]["sub_resolution_policy"],
            "source_drac_role": "same-sample immediate-reaction lower bound and lineage",
            "sgap_values_used": False,
            "standard_status": (
                "project MDRAC using FHWA-style TTC geometry; "
                "not an FHWA SSAM-native output"
            ),
            "network_fields_used": [],
            "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(result_payload, sort_keys=True).encode())
    digest.update(json.dumps(sample_payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (
        ("results.json", result_payload),
        ("samples.json", sample_payload),
    ):
        (arguments.output_dir / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
