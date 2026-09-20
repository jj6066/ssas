#!/usr/bin/env python3
"""Calculate auditable predicted Post-Encroachment Time (PPET).

This is a retrospective prediction series anchored to a previously validated
observed conflict point. At each pre-encroachment observation, both vehicles'
arrival times are predicted from their current speed and remaining distance
along the realized observed path. The first predicted vehicle's rear-clearance
time includes one class-based vehicle length. Results never alter the source
conflict, TTC, or PET analysis versions.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter
import csv
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any, Iterable, Sequence

from pet import VEHICLE_LENGTHS_M, describe, vehicle_length_m


PPET_ANALYSIS_METHOD = "validated-conflict-point-observed-path-cv-ppet-v1"
PPET_METRIC_VERSION = "validated-conflict-point-observed-path-cv-ppet-v1"
PPET_PREDICTION_MODEL = "constant-speed-along-realized-observed-path-v1"
PPET_FORMULA = (
    "at prediction time t, arrival_i=t+remaining_observed_path_distance_i/"
    "current_speed_i; PPET=max(0, predicted subsequent front-reference "
    "arrival - (predicted first front-reference arrival + first vehicle "
    "length/current speed))"
)


@dataclass(frozen=True)
class PPETParameters:
    prediction_window_seconds: float = 3.0
    maximum_prediction_horizon_seconds: float = 10.0
    minimum_speed_mps: float = 0.5
    maximum_ppet_seconds: float = 5.0

    def validate(self) -> None:
        if self.prediction_window_seconds <= 0:
            raise ValueError("prediction_window_seconds must be positive")
        if self.maximum_prediction_horizon_seconds <= 0:
            raise ValueError("maximum_prediction_horizon_seconds must be positive")
        if self.minimum_speed_mps <= 0:
            raise ValueError("minimum_speed_mps must be positive")
        if self.maximum_ppet_seconds <= 0:
            raise ValueError("maximum_ppet_seconds must be positive")


@dataclass(frozen=True)
class PPETSample:
    source_event_id: str
    run_id: str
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
    ppet_seconds: float
    within_threshold: bool
    occupancy_overlap: bool
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class PPETResult:
    source_event_id: str
    run_id: str
    encounter_type: str | None
    qa_status_snapshot: str
    participant_1_vehicle_id: int | None
    participant_2_vehicle_id: int | None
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
    minimum_ppet_seconds: float | None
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
    applicability: str
    quality_flags: tuple[str, ...]


def _finite(value: object) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _trajectory(samples: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    clean = [
        {
            "frame_number": int(sample["frame_number"]),
            "time_seconds": float(sample["time_seconds"]),
            "x": float(sample["x"]),
            "y": float(sample["y"]),
            "speed_mps": (
                float(sample["speed_mps"])
                if _finite(sample.get("speed_mps"))
                else None
            ),
            "source_kind": sample.get("source_kind"),
            "quality_flags": tuple(
                str(flag) for flag in sample.get("quality_flags") or ()
            ),
        }
        for sample in samples
        if _finite(sample.get("time_seconds"))
        and _finite(sample.get("x"))
        and _finite(sample.get("y"))
    ]
    clean.sort(key=lambda sample: (sample["time_seconds"], sample["frame_number"]))
    result: list[dict[str, Any]] = []
    for sample in clean:
        if result and sample["time_seconds"] == result[-1]["time_seconds"]:
            result[-1] = sample
        else:
            result.append(sample)
    return result


def _state_at_time(
    samples: Sequence[dict[str, Any]],
    time_seconds: float,
) -> dict[str, Any] | None:
    if not samples:
        return None
    times = [float(sample["time_seconds"]) for sample in samples]
    epsilon = 1e-9
    if time_seconds < times[0] - epsilon or time_seconds > times[-1] + epsilon:
        return None
    index = bisect_left(times, time_seconds)
    if index < len(samples) and abs(times[index] - time_seconds) <= epsilon:
        sample = samples[index]
        flags = set(sample.get("quality_flags") or ())
        if sample.get("source_kind") == "interpolated":
            flags.add("interpolated_ppet_state")
        return {
            "x": float(sample["x"]),
            "y": float(sample["y"]),
            "speed_mps": sample.get("speed_mps"),
            "flags": flags,
        }
    if index == 0 or index >= len(samples):
        return None
    start, end = samples[index - 1], samples[index]
    duration = float(end["time_seconds"]) - float(start["time_seconds"])
    if duration <= 0:
        return None
    fraction = (time_seconds - float(start["time_seconds"])) / duration
    start_speed, end_speed = start.get("speed_mps"), end.get("speed_mps")
    speed = None
    if _finite(start_speed) and _finite(end_speed):
        speed = float(start_speed) + fraction * (float(end_speed) - float(start_speed))
    flags = {
        str(flag)
        for sample in (start, end)
        for flag in sample.get("quality_flags") or ()
    }
    flags.add("interpolated_ppet_state")
    return {
        "x": float(start["x"]) + fraction * (float(end["x"]) - float(start["x"])),
        "y": float(start["y"]) + fraction * (float(end["y"]) - float(start["y"])),
        "speed_mps": speed,
        "flags": flags,
    }


def remaining_observed_path_distance(
    samples: Sequence[dict[str, Any]],
    *,
    time_seconds: float,
    arrival_time_seconds: float,
) -> tuple[float | None, tuple[str, ...]]:
    """Return realized-path distance from ``time_seconds`` to conflict arrival."""
    ordered = _trajectory(samples)
    if time_seconds > arrival_time_seconds + 1e-9:
        return None, ()
    start = _state_at_time(ordered, time_seconds)
    end = _state_at_time(ordered, arrival_time_seconds)
    if start is None or end is None:
        return None, ()
    nodes: list[tuple[float, float, float, set[str]]] = [
        (time_seconds, start["x"], start["y"], set(start["flags"]))
    ]
    for sample in ordered:
        sample_time = float(sample["time_seconds"])
        if time_seconds < sample_time < arrival_time_seconds:
            flags = {str(flag) for flag in sample.get("quality_flags") or ()}
            if sample.get("source_kind") == "interpolated":
                flags.add("interpolated_ppet_path")
            nodes.append((sample_time, float(sample["x"]), float(sample["y"]), flags))
    nodes.append((arrival_time_seconds, end["x"], end["y"], set(end["flags"])))
    distance = 0.0
    flags: set[str] = set()
    for first, second in zip(nodes, nodes[1:]):
        flags.update(first[3])
        flags.update(second[3])
        distance += math.hypot(second[1] - first[1], second[2] - first[2])
    return distance, tuple(sorted(flags))


def calculate_prediction_sample(
    *,
    source_event_id: str,
    run_id: str,
    frame_number: int,
    time_seconds: float,
    first_vehicle_id: int,
    second_vehicle_id: int,
    first_remaining_distance_m: float,
    second_remaining_distance_m: float,
    first_speed_mps: float,
    second_speed_mps: float,
    first_vehicle_length_m: float,
    second_vehicle_length_m: float,
    parameters: PPETParameters,
    quality_flags: Iterable[str] = (),
) -> PPETSample | None:
    parameters.validate()
    if first_speed_mps < parameters.minimum_speed_mps:
        return None
    if second_speed_mps < parameters.minimum_speed_mps:
        return None
    first_time_to_arrival = first_remaining_distance_m / first_speed_mps
    second_time_to_arrival = second_remaining_distance_m / second_speed_mps
    if (
        first_time_to_arrival > parameters.maximum_prediction_horizon_seconds
        or second_time_to_arrival > parameters.maximum_prediction_horizon_seconds
    ):
        return None
    if (first_time_to_arrival, first_vehicle_id) <= (
        second_time_to_arrival,
        second_vehicle_id,
    ):
        predicted_first_vehicle_id = first_vehicle_id
        predicted_subsequent_vehicle_id = second_vehicle_id
        first_distance = first_remaining_distance_m
        subsequent_distance = second_remaining_distance_m
        first_speed = first_speed_mps
        subsequent_speed = second_speed_mps
        first_length = first_vehicle_length_m
        first_time = first_time_to_arrival
        subsequent_time = second_time_to_arrival
    else:
        predicted_first_vehicle_id = second_vehicle_id
        predicted_subsequent_vehicle_id = first_vehicle_id
        first_distance = second_remaining_distance_m
        subsequent_distance = first_remaining_distance_m
        first_speed = second_speed_mps
        subsequent_speed = first_speed_mps
        first_length = second_vehicle_length_m
        first_time = second_time_to_arrival
        subsequent_time = first_time_to_arrival
    first_arrival = time_seconds + first_time
    first_clearance = first_arrival + first_length / first_speed
    subsequent_arrival = time_seconds + subsequent_time
    ppet_seconds = max(0.0, subsequent_arrival - first_clearance)
    overlap = subsequent_arrival <= first_clearance + 1e-12
    flags = set(str(flag) for flag in quality_flags)
    flags.add("constant_speed_prediction")
    flags.add("realized_observed_path_distance")
    flags.add("front_reference_vehicle_length_clearance_assumption")
    if overlap:
        flags.add("predicted_occupancy_overlap")
    return PPETSample(
        source_event_id=source_event_id,
        run_id=run_id,
        frame_number=frame_number,
        time_seconds=time_seconds,
        predicted_first_vehicle_id=predicted_first_vehicle_id,
        predicted_subsequent_vehicle_id=predicted_subsequent_vehicle_id,
        first_remaining_distance_m=first_distance,
        subsequent_remaining_distance_m=subsequent_distance,
        first_speed_mps=first_speed,
        subsequent_speed_mps=subsequent_speed,
        first_predicted_arrival_time_seconds=first_arrival,
        first_predicted_clearance_time_seconds=first_clearance,
        subsequent_predicted_arrival_time_seconds=subsequent_arrival,
        predicted_reference_arrival_gap_seconds=subsequent_time - first_time,
        ppet_seconds=ppet_seconds,
        within_threshold=ppet_seconds <= parameters.maximum_ppet_seconds,
        occupancy_overlap=overlap,
        quality_flags=tuple(sorted(flags)),
    )


def _base_result(
    event: dict[str, Any],
    *,
    geometry_valid: bool,
    applicability: str,
    flags: Iterable[str],
) -> PPETResult:
    participants = sorted(
        event.get("participants") or (),
        key=lambda row: (int(row.get("participant_order") or 0), int(row["vehicle_id"])),
    )
    ids = [int(row["vehicle_id"]) for row in participants[:2]]
    geometry = event.get("geometry") or {}
    arrivals = geometry.get("arrival_times_by_vehicle") or {}
    return PPETResult(
        source_event_id=str(event["id"]),
        run_id=str(event["run_id"]),
        encounter_type=event.get("encounter_type"),
        qa_status_snapshot=str(event["qa_status"]),
        participant_1_vehicle_id=ids[0] if ids else None,
        participant_2_vehicle_id=ids[1] if len(ids) > 1 else None,
        geometry_valid=geometry_valid,
        effective_conflict=geometry_valid and event.get("qa_status") != "rejected",
        conflict_x_m=float(geometry["x"]) if geometry_valid else None,
        conflict_y_m=float(geometry["y"]) if geometry_valid else None,
        path_separation_m=float(geometry["path_separation_m"]) if geometry_valid else None,
        participant_1_observed_arrival_time_seconds=(
            float(arrivals[str(ids[0])]) if ids and str(ids[0]) in arrivals else None
        ),
        participant_2_observed_arrival_time_seconds=(
            float(arrivals[str(ids[1])])
            if len(ids) > 1 and str(ids[1]) in arrivals
            else None
        ),
        prediction_sample_count=0,
        first_prediction_time_seconds=None,
        last_prediction_time_seconds=None,
        minimum_ppet_seconds=None,
        minimum_ppet_time_seconds=None,
        within_threshold=None,
        overlap_at_minimum=None,
        minimum_predicted_first_vehicle_id=None,
        minimum_predicted_subsequent_vehicle_id=None,
        minimum_first_remaining_distance_m=None,
        minimum_subsequent_remaining_distance_m=None,
        minimum_first_speed_mps=None,
        minimum_subsequent_speed_mps=None,
        minimum_first_predicted_arrival_time_seconds=None,
        minimum_first_predicted_clearance_time_seconds=None,
        minimum_subsequent_predicted_arrival_time_seconds=None,
        applicability=applicability,
        quality_flags=tuple(sorted(set(str(flag) for flag in flags))),
    )


def calculate_event_ppet(
    event: dict[str, Any],
    parameters: PPETParameters,
) -> tuple[PPETResult, list[PPETSample]]:
    parameters.validate()
    participants = sorted(
        event.get("participants") or (),
        key=lambda row: (int(row.get("participant_order") or 0), int(row["vehicle_id"])),
    )
    if len(participants) != 2:
        return _base_result(
            event,
            geometry_valid=False,
            applicability="missing_participant",
            flags=("expected_exactly_two_participants",),
        ), []
    geometry = event.get("geometry") or {}
    if not geometry.get("valid"):
        return _base_result(
            event,
            geometry_valid=False,
            applicability="geometry_invalid",
            flags=(str(geometry.get("reason") or "invalid_conflict_geometry"),),
        ), []

    first, second = participants
    first_id, second_id = int(first["vehicle_id"]), int(second["vehicle_id"])
    first_length = vehicle_length_m(first.get("class_id"))
    second_length = vehicle_length_m(second.get("class_id"))
    if first_length is None or second_length is None:
        return _base_result(
            event,
            geometry_valid=True,
            applicability="missing_vehicle_length",
            flags=("unknown_participant_vehicle_class",),
        ), []
    arrivals = geometry.get("arrival_times_by_vehicle") or {}
    if not _finite(arrivals.get(str(first_id))) or not _finite(arrivals.get(str(second_id))):
        return _base_result(
            event,
            geometry_valid=True,
            applicability="missing_observed_arrival",
            flags=("pet_geometry_missing_participant_arrival",),
        ), []
    first_arrival = float(arrivals[str(first_id)])
    second_arrival = float(arrivals[str(second_id)])
    cutoff = min(first_arrival, second_arrival)
    window_start = cutoff - parameters.prediction_window_seconds
    trajectories = event.get("trajectories") or {}
    first_samples = _trajectory(trajectories.get(str(first_id)) or ())
    second_samples = _trajectory(trajectories.get(str(second_id)) or ())
    second_frames = {sample["frame_number"] for sample in second_samples}
    samples: list[PPETSample] = []
    skipped_low_speed = 0
    skipped_horizon = 0
    skipped_path = 0
    for state in first_samples:
        time_seconds = float(state["time_seconds"])
        frame_number = int(state["frame_number"])
        if frame_number not in second_frames:
            continue
        if time_seconds < window_start - 1e-9 or time_seconds >= cutoff - 1e-9:
            continue
        second_state = _state_at_time(second_samples, time_seconds)
        if second_state is None:
            continue
        first_distance, first_path_flags = remaining_observed_path_distance(
            first_samples,
            time_seconds=time_seconds,
            arrival_time_seconds=first_arrival,
        )
        second_distance, second_path_flags = remaining_observed_path_distance(
            second_samples,
            time_seconds=time_seconds,
            arrival_time_seconds=second_arrival,
        )
        if first_distance is None or second_distance is None:
            skipped_path += 1
            continue
        first_speed = state.get("speed_mps")
        second_speed = second_state.get("speed_mps")
        if (
            not _finite(first_speed)
            or not _finite(second_speed)
            or float(first_speed) < parameters.minimum_speed_mps
            or float(second_speed) < parameters.minimum_speed_mps
        ):
            skipped_low_speed += 1
            continue
        flags = set(first_path_flags) | set(second_path_flags)
        flags.update(state.get("quality_flags") or ())
        flags.update(second_state.get("flags") or ())
        prediction = calculate_prediction_sample(
            source_event_id=str(event["id"]),
            run_id=str(event["run_id"]),
            frame_number=frame_number,
            time_seconds=time_seconds,
            first_vehicle_id=first_id,
            second_vehicle_id=second_id,
            first_remaining_distance_m=first_distance,
            second_remaining_distance_m=second_distance,
            first_speed_mps=float(first_speed),
            second_speed_mps=float(second_speed),
            first_vehicle_length_m=first_length,
            second_vehicle_length_m=second_length,
            parameters=parameters,
            quality_flags=flags,
        )
        if prediction is None:
            skipped_horizon += 1
            continue
        samples.append(prediction)

    base_flags: set[str] = set()
    if event.get("qa_status") == "rejected":
        base_flags.add("source_event_rejected")
    if float(geometry.get("path_separation_m") or 0.0) > 0.5:
        base_flags.add("conflict_path_separation_above_0_5_m")
    if skipped_low_speed:
        base_flags.add("low_or_missing_speed_samples_skipped")
    if skipped_horizon:
        base_flags.add("prediction_horizon_samples_skipped")
    if skipped_path:
        base_flags.add("path_coverage_samples_skipped")
    if not samples:
        base_flags.add("no_valid_pre_encroachment_prediction")
        return _base_result(
            event,
            geometry_valid=True,
            applicability="insufficient_prediction",
            flags=base_flags,
        ), []

    minimum = min(samples, key=lambda sample: (sample.ppet_seconds, sample.time_seconds))
    base_flags.update(flag for sample in samples for flag in sample.quality_flags)
    observed_first = (
        first_id
        if (first_arrival, first_id) <= (second_arrival, second_id)
        else second_id
    )
    if any(sample.predicted_first_vehicle_id != observed_first for sample in samples):
        base_flags.add("predicted_order_differs_from_observed")
    applicability = (
        "predicted_occupancy_overlap" if minimum.occupancy_overlap else "computed"
    )
    result = PPETResult(
        source_event_id=str(event["id"]),
        run_id=str(event["run_id"]),
        encounter_type=event.get("encounter_type"),
        qa_status_snapshot=str(event["qa_status"]),
        participant_1_vehicle_id=first_id,
        participant_2_vehicle_id=second_id,
        geometry_valid=True,
        effective_conflict=event.get("qa_status") != "rejected",
        conflict_x_m=float(geometry["x"]),
        conflict_y_m=float(geometry["y"]),
        path_separation_m=float(geometry["path_separation_m"]),
        participant_1_observed_arrival_time_seconds=first_arrival,
        participant_2_observed_arrival_time_seconds=second_arrival,
        prediction_sample_count=len(samples),
        first_prediction_time_seconds=samples[0].time_seconds,
        last_prediction_time_seconds=samples[-1].time_seconds,
        minimum_ppet_seconds=minimum.ppet_seconds,
        minimum_ppet_time_seconds=minimum.time_seconds,
        within_threshold=minimum.within_threshold,
        overlap_at_minimum=minimum.occupancy_overlap,
        minimum_predicted_first_vehicle_id=minimum.predicted_first_vehicle_id,
        minimum_predicted_subsequent_vehicle_id=minimum.predicted_subsequent_vehicle_id,
        minimum_first_remaining_distance_m=minimum.first_remaining_distance_m,
        minimum_subsequent_remaining_distance_m=minimum.subsequent_remaining_distance_m,
        minimum_first_speed_mps=minimum.first_speed_mps,
        minimum_subsequent_speed_mps=minimum.subsequent_speed_mps,
        minimum_first_predicted_arrival_time_seconds=(
            minimum.first_predicted_arrival_time_seconds
        ),
        minimum_first_predicted_clearance_time_seconds=(
            minimum.first_predicted_clearance_time_seconds
        ),
        minimum_subsequent_predicted_arrival_time_seconds=(
            minimum.subsequent_predicted_arrival_time_seconds
        ),
        applicability=applicability,
        quality_flags=tuple(sorted(base_flags)),
    )
    return result, samples


def summarize(
    results: Sequence[PPETResult],
    samples: Sequence[PPETSample],
    parameters: PPETParameters,
) -> dict[str, Any]:
    effective = [result for result in results if result.effective_conflict]
    calculated = [result for result in results if result.minimum_ppet_seconds is not None]
    effective_calculated = [
        result for result in effective if result.minimum_ppet_seconds is not None
    ]
    return {
        "candidate_total": len(results),
        "geometry_valid_total": sum(result.geometry_valid for result in results),
        "rejected_valid_total": sum(
            result.geometry_valid and result.qa_status_snapshot == "rejected"
            for result in results
        ),
        "effective_conflict_total": len(effective),
        "calculated_ppet_total": len(calculated),
        "effective_ppet_total": len(effective_calculated),
        "effective_within_threshold_total": sum(
            result.within_threshold is True for result in effective_calculated
        ),
        "overlap_event_total": sum(
            result.minimum_ppet_seconds == 0.0 for result in calculated
        ),
        "prediction_sample_total": len(samples),
        "overlap_sample_total": sum(sample.occupancy_overlap for sample in samples),
        "applicability_counts": dict(
            sorted(Counter(result.applicability for result in results).items())
        ),
        "effective_minimum_ppet_seconds": describe(
            result.minimum_ppet_seconds
            for result in effective_calculated
            if result.minimum_ppet_seconds is not None
        ),
        "parameters": asdict(parameters),
    }


def source_signature(payload: dict[str, Any], parameters: PPETParameters) -> str:
    digest = hashlib.sha256()
    digest.update(PPET_ANALYSIS_METHOD.encode())
    digest.update(PPET_PREDICTION_MODEL.encode())
    digest.update(PPET_FORMULA.encode())
    digest.update(json.dumps(asdict(parameters), sort_keys=True).encode())
    context = payload["context"]
    digest.update(str(context["conflict_source_signature"]).encode())
    digest.update(str(context["pet_source_signature"]).encode())
    for event in payload.get("events") or ():
        digest.update(json.dumps(event, sort_keys=True, separators=(",", ":")).encode())
    return digest.hexdigest()


RESULT_FIELDS = [
    "source_conflict_analysis_run_id",
    "source_conflict_version",
    "source_conflict_signature",
    "source_pet_analysis_run_id",
    "source_pet_version",
    "source_pet_signature",
    "ppet_source_signature",
    "prediction_window_seconds",
    "maximum_prediction_horizon_seconds",
    "minimum_speed_mps",
    "maximum_ppet_seconds",
    *[field for field in PPETResult.__dataclass_fields__],
]
SAMPLE_FIELDS = [
    "ppet_source_signature",
    *[field for field in PPETSample.__dataclass_fields__],
]


def write_csv(
    results_path: Path,
    samples_path: Path,
    *,
    context: dict[str, Any],
    parameters: PPETParameters,
    signature: str,
    results: Sequence[PPETResult],
    samples: Sequence[PPETSample],
) -> None:
    with results_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS)
        writer.writeheader()
        for result in results:
            row = {
                "source_conflict_analysis_run_id": context["conflict_analysis_run_id"],
                "source_conflict_version": context["conflict_version"],
                "source_conflict_signature": context["conflict_source_signature"],
                "source_pet_analysis_run_id": context["pet_analysis_run_id"],
                "source_pet_version": context["pet_version"],
                "source_pet_signature": context["pet_source_signature"],
                "ppet_source_signature": signature,
                **asdict(parameters),
                **asdict(result),
            }
            row["quality_flags"] = json.dumps(row["quality_flags"], separators=(",", ":"))
            writer.writerow(row)
    with samples_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SAMPLE_FIELDS)
        writer.writeheader()
        for sample in samples:
            row = {"ppet_source_signature": signature, **asdict(sample)}
            row["quality_flags"] = json.dumps(row["quality_flags"], separators=(",", ":"))
            writer.writerow(row)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="計算已驗證衝突點的逐時 PPET")
    parser.add_argument("--input-json", type=Path, required=True)
    parser.add_argument("--output-results-csv", type=Path, required=True)
    parser.add_argument("--output-samples-csv", type=Path, required=True)
    parser.add_argument("--prediction-window", type=float, default=3.0)
    parser.add_argument("--prediction-horizon", type=float, default=10.0)
    parser.add_argument("--minimum-speed", type=float, default=0.5)
    parser.add_argument("--maximum-ppet", type=float, default=5.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        payload = json.loads(arguments.input_json.read_text(encoding="utf-8"))
        parameters = PPETParameters(
            prediction_window_seconds=arguments.prediction_window,
            maximum_prediction_horizon_seconds=arguments.prediction_horizon,
            minimum_speed_mps=arguments.minimum_speed,
            maximum_ppet_seconds=arguments.maximum_ppet,
        )
        parameters.validate()
        results: list[PPETResult] = []
        samples: list[PPETSample] = []
        for event in payload.get("events") or ():
            result, event_samples = calculate_event_ppet(event, parameters)
            results.append(result)
            samples.extend(event_samples)
        signature = source_signature(payload, parameters)
        write_csv(
            arguments.output_results_csv,
            arguments.output_samples_csv,
            context=payload["context"],
            parameters=parameters,
            signature=signature,
            results=results,
            samples=samples,
        )
        print(json.dumps({
            "analysis_method": PPET_ANALYSIS_METHOD,
            "metric_version": PPET_METRIC_VERSION,
            "prediction_model": PPET_PREDICTION_MODEL,
            "formula": PPET_FORMULA,
            "source_conflict_analysis_run_id": payload["context"]["conflict_analysis_run_id"],
            "source_pet_analysis_run_id": payload["context"]["pet_analysis_run_id"],
            "source_signature": signature,
            "summary": summarize(results, samples, parameters),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"PPET analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
