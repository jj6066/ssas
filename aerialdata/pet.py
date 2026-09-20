#!/usr/bin/env python3
"""Calculate auditable observed-trajectory Post-Encroachment Time (PET).

The input is a PostgreSQL-exported snapshot of one immutable conflict-analysis
version. Geometry-invalid candidates are retained with an explicit status but
are never assigned a PET. Geometry-valid rejected candidates may be calculated
for audit, while only non-rejected geometry-valid results are effective.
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

from conflict_point import observed_conflict_point


PET_ANALYSIS_METHOD = "observed-conflict-point-vehicle-clearance-pet-v1"
PET_METRIC_VERSION = "observed-conflict-point-vehicle-clearance-pet-v1"
PET_FORMULA = (
    "max(0, subsequent vehicle front-reference arrival time at the validated "
    "conflict point - first vehicle rear-clearance time); rear-clearance is "
    "the observed time when the first vehicle front-reference has travelled "
    "one class-based vehicle length beyond that point"
)
VEHICLE_LENGTHS_M = {
    2: 4.5,
    3: 2.1,
    5: 12.0,
    7: 8.0,
}


@dataclass(frozen=True)
class PETParameters:
    geometry_tolerance_m: float = 1.0
    trajectory_window_seconds: float = 3.0
    maximum_pet_seconds: float = 5.0

    def validate(self) -> None:
        if self.geometry_tolerance_m <= 0:
            raise ValueError("geometry_tolerance_m must be positive")
        if self.trajectory_window_seconds <= 0:
            raise ValueError("trajectory_window_seconds must be positive")
        if self.maximum_pet_seconds <= 0:
            raise ValueError("maximum_pet_seconds must be positive")


@dataclass(frozen=True)
class PETResult:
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
    encroaching_vehicle_id: int | None
    subsequent_vehicle_id: int | None
    encroaching_vehicle_length_m: float | None
    encroaching_arrival_time_seconds: float | None
    subsequent_arrival_time_seconds: float | None
    encroaching_departure_time_seconds: float | None
    reference_arrival_gap_seconds: float | None
    pet_seconds: float | None
    within_threshold: bool | None
    applicability: str
    quality_flags: tuple[str, ...]


def _finite(value: object) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def vehicle_length_m(class_id: int | None) -> float | None:
    if class_id is None:
        return None
    return VEHICLE_LENGTHS_M.get(int(class_id))


def _trajectory(samples: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    clean = [
        {
            "frame_number": int(sample["frame_number"]),
            "time_seconds": float(sample["time_seconds"]),
            "x": float(sample["x"]),
            "y": float(sample["y"]),
            "source_kind": sample.get("source_kind"),
            "quality_flags": tuple(str(flag) for flag in sample.get("quality_flags") or ()),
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
) -> tuple[float, float, set[str]] | None:
    if not samples:
        return None
    times = [float(sample["time_seconds"]) for sample in samples]
    epsilon = 1e-9
    if time_seconds < times[0] - epsilon or time_seconds > times[-1] + epsilon:
        return None
    index = bisect_left(times, time_seconds)
    if index < len(samples) and abs(times[index] - time_seconds) <= epsilon:
        sample = samples[index]
        flags = {str(flag) for flag in sample.get("quality_flags") or ()}
        if sample.get("source_kind") == "interpolated":
            flags.add("interpolated_pet_trajectory")
        return float(sample["x"]), float(sample["y"]), flags
    if index == 0 or index >= len(samples):
        return None
    start = samples[index - 1]
    end = samples[index]
    duration = float(end["time_seconds"]) - float(start["time_seconds"])
    if duration <= 0:
        return None
    fraction = (time_seconds - float(start["time_seconds"])) / duration
    flags = {
        str(flag)
        for sample in (start, end)
        for flag in sample.get("quality_flags") or ()
    }
    if start.get("source_kind") == "interpolated" or end.get("source_kind") == "interpolated":
        flags.add("interpolated_pet_trajectory")
    return (
        float(start["x"]) + fraction * (float(end["x"]) - float(start["x"])),
        float(start["y"]) + fraction * (float(end["y"]) - float(start["y"])),
        flags,
    )


def clearance_before_subsequent_arrival(
    samples: Sequence[dict[str, Any]],
    *,
    arrival_time_seconds: float,
    subsequent_arrival_time_seconds: float,
    vehicle_length_meters: float,
) -> tuple[float | None, bool, tuple[str, ...]]:
    """Find rear-clearance time from observed path length.

    Returns departure time, whether trajectory coverage reached the subsequent
    arrival, and quality flags. A covered interval with no departure means the
    first vehicle still occupied the point when the second arrived.
    """
    if vehicle_length_meters <= 0:
        raise ValueError("vehicle_length_meters must be positive")
    ordered = _trajectory(samples)
    start = _state_at_time(ordered, arrival_time_seconds)
    end = _state_at_time(ordered, subsequent_arrival_time_seconds)
    if start is None or end is None:
        return None, False, ()

    nodes: list[tuple[float, float, float, set[str]]] = [
        (arrival_time_seconds, start[0], start[1], set(start[2]))
    ]
    for sample in ordered:
        time_value = float(sample["time_seconds"])
        if arrival_time_seconds < time_value < subsequent_arrival_time_seconds:
            flags = {str(flag) for flag in sample.get("quality_flags") or ()}
            if sample.get("source_kind") == "interpolated":
                flags.add("interpolated_pet_trajectory")
            nodes.append((time_value, float(sample["x"]), float(sample["y"]), flags))
    nodes.append((subsequent_arrival_time_seconds, end[0], end[1], set(end[2])))

    travelled = 0.0
    flags: set[str] = set()
    for start_node, end_node in zip(nodes, nodes[1:]):
        flags.update(start_node[3])
        flags.update(end_node[3])
        distance = math.hypot(end_node[1] - start_node[1], end_node[2] - start_node[2])
        if distance <= 1e-12:
            continue
        if travelled + distance + 1e-12 >= vehicle_length_meters:
            fraction = (vehicle_length_meters - travelled) / distance
            departure = start_node[0] + fraction * (end_node[0] - start_node[0])
            return departure, True, tuple(sorted(flags))
        travelled += distance
    return None, True, tuple(sorted(flags))


def _base_result(event: dict[str, Any], *, applicability: str, flags: Iterable[str]) -> PETResult:
    participants = sorted(
        event.get("participants") or (),
        key=lambda row: (int(row.get("participant_order") or 0), int(row["vehicle_id"])),
    )
    participant_ids = [int(row["vehicle_id"]) for row in participants[:2]]
    geometry_valid = applicability not in {"geometry_invalid", "missing_participant"}
    return PETResult(
        source_event_id=str(event["id"]),
        run_id=str(event["run_id"]),
        encounter_type=event.get("encounter_type"),
        qa_status_snapshot=str(event["qa_status"]),
        participant_1_vehicle_id=participant_ids[0] if participant_ids else None,
        participant_2_vehicle_id=participant_ids[1] if len(participant_ids) > 1 else None,
        geometry_valid=geometry_valid,
        effective_conflict=geometry_valid and event.get("qa_status") != "rejected",
        conflict_x_m=None,
        conflict_y_m=None,
        path_separation_m=None,
        encroaching_vehicle_id=None,
        subsequent_vehicle_id=None,
        encroaching_vehicle_length_m=None,
        encroaching_arrival_time_seconds=None,
        subsequent_arrival_time_seconds=None,
        encroaching_departure_time_seconds=None,
        reference_arrival_gap_seconds=None,
        pet_seconds=None,
        within_threshold=None,
        applicability=applicability,
        quality_flags=tuple(sorted(set(flags))),
    )


def calculate_event_pet(event: dict[str, Any], parameters: PETParameters) -> PETResult:
    parameters.validate()
    participants = sorted(
        event.get("participants") or (),
        key=lambda row: (int(row.get("participant_order") or 0), int(row["vehicle_id"])),
    )
    if len(participants) != 2:
        return _base_result(
            event,
            applicability="missing_participant",
            flags=("expected_exactly_two_participants",),
        )
    first, second = participants
    trajectories = event.get("trajectories") or {}
    first_samples = trajectories.get(str(first["vehicle_id"])) or []
    second_samples = trajectories.get(str(second["vehicle_id"])) or []
    seed = event.get("seed") or {}
    if not _finite(seed.get("x")) or not _finite(seed.get("y")):
        return _base_result(
            event,
            applicability="geometry_invalid",
            flags=("missing_conflict_seed",),
        )
    geometry = observed_conflict_point(
        (float(seed["x"]), float(seed["y"])),
        first_samples,
        second_samples,
        tolerance_m=parameters.geometry_tolerance_m,
    )
    if not geometry.get("valid"):
        return _base_result(
            event,
            applicability="geometry_invalid",
            flags=(str(geometry.get("reason") or "invalid_conflict_geometry"),),
        )

    first_arrival = float(geometry["first_arrival_time_seconds"])
    second_arrival = float(geometry["second_arrival_time_seconds"])
    if (first_arrival, int(first["vehicle_id"])) <= (
        second_arrival,
        int(second["vehicle_id"]),
    ):
        encroaching, subsequent = first, second
        encroaching_samples = first_samples
        encroaching_arrival, subsequent_arrival = first_arrival, second_arrival
    else:
        encroaching, subsequent = second, first
        encroaching_samples = second_samples
        encroaching_arrival, subsequent_arrival = second_arrival, first_arrival

    length = vehicle_length_m(encroaching.get("class_id"))
    flags: set[str] = {"front_reference_vehicle_length_clearance_assumption"}
    if event.get("qa_status") == "rejected":
        flags.add("source_event_rejected")
    if float(geometry.get("path_separation_m") or 0.0) > 0.5:
        flags.add("conflict_path_separation_above_0_5_m")

    common = {
        "source_event_id": str(event["id"]),
        "run_id": str(event["run_id"]),
        "encounter_type": event.get("encounter_type"),
        "qa_status_snapshot": str(event["qa_status"]),
        "participant_1_vehicle_id": int(first["vehicle_id"]),
        "participant_2_vehicle_id": int(second["vehicle_id"]),
        "geometry_valid": True,
        "effective_conflict": event.get("qa_status") != "rejected",
        "conflict_x_m": float(geometry["x"]),
        "conflict_y_m": float(geometry["y"]),
        "path_separation_m": float(geometry["path_separation_m"]),
        "encroaching_vehicle_id": int(encroaching["vehicle_id"]),
        "subsequent_vehicle_id": int(subsequent["vehicle_id"]),
        "encroaching_vehicle_length_m": length,
        "encroaching_arrival_time_seconds": encroaching_arrival,
        "subsequent_arrival_time_seconds": subsequent_arrival,
        "encroaching_departure_time_seconds": None,
        "reference_arrival_gap_seconds": subsequent_arrival - encroaching_arrival,
        "pet_seconds": None,
        "within_threshold": None,
    }
    if length is None:
        flags.add("unknown_encroaching_vehicle_class")
        return PETResult(
            **common,
            applicability="missing_vehicle_length",
            quality_flags=tuple(sorted(flags)),
        )

    departure, covered, trajectory_flags = clearance_before_subsequent_arrival(
        encroaching_samples,
        arrival_time_seconds=encroaching_arrival,
        subsequent_arrival_time_seconds=subsequent_arrival,
        vehicle_length_meters=length,
    )
    flags.update(trajectory_flags)
    if not covered:
        flags.add("trajectory_does_not_cover_pet_interval")
        return PETResult(
            **common,
            applicability="insufficient_trajectory",
            quality_flags=tuple(sorted(flags)),
        )

    if departure is None:
        flags.add("vehicle_occupancy_overlap")
        pet_seconds = 0.0
        applicability = "overlapping_occupancy"
    else:
        pet_seconds = max(0.0, subsequent_arrival - departure)
        applicability = "computed"
    return PETResult(
        **(common | {
            "encroaching_departure_time_seconds": departure,
            "pet_seconds": pet_seconds,
            "within_threshold": pet_seconds <= parameters.maximum_pet_seconds,
        }),
        applicability=applicability,
        quality_flags=tuple(sorted(flags)),
    )


def percentile(values: Sequence[float], fraction: float) -> float | None:
    clean = sorted(float(value) for value in values if _finite(value))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    position = (len(clean) - 1) * fraction
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return clean[lower]
    weight = position - lower
    return clean[lower] * (1.0 - weight) + clean[upper] * weight


def describe(values: Iterable[float]) -> dict[str, float | int | None]:
    clean = [float(value) for value in values if _finite(value)]
    if not clean:
        return {"count": 0, "min": None, "median": None, "mean": None, "p85": None, "max": None}
    return {
        "count": len(clean),
        "min": min(clean),
        "median": statistics.median(clean),
        "mean": statistics.fmean(clean),
        "p85": percentile(clean, 0.85),
        "max": max(clean),
    }


def summarize(results: Sequence[PETResult], parameters: PETParameters) -> dict[str, Any]:
    geometry_valid = [result for result in results if result.geometry_valid]
    effective = [result for result in results if result.effective_conflict]
    calculated = [result for result in geometry_valid if result.pet_seconds is not None]
    effective_calculated = [result for result in effective if result.pet_seconds is not None]
    return {
        "candidate_total": len(results),
        "geometry_valid_total": len(geometry_valid),
        "rejected_valid_total": sum(
            result.geometry_valid and result.qa_status_snapshot == "rejected"
            for result in results
        ),
        "effective_conflict_total": len(effective),
        "calculated_pet_total": len(calculated),
        "effective_pet_total": len(effective_calculated),
        "effective_within_threshold_total": sum(
            result.within_threshold is True for result in effective_calculated
        ),
        "zero_pet_total": sum(result.pet_seconds == 0.0 for result in calculated),
        "applicability_counts": dict(sorted(Counter(result.applicability for result in results).items())),
        "effective_pet_seconds": describe(
            result.pet_seconds for result in effective_calculated if result.pet_seconds is not None
        ),
        "all_geometry_valid_pet_seconds": describe(
            result.pet_seconds for result in calculated if result.pet_seconds is not None
        ),
        "parameters": asdict(parameters),
    }


def source_signature(payload: dict[str, Any], parameters: PETParameters) -> str:
    digest = hashlib.sha256()
    digest.update(PET_ANALYSIS_METHOD.encode())
    digest.update(PET_FORMULA.encode())
    digest.update(json.dumps(asdict(parameters), sort_keys=True).encode())
    digest.update(str(payload["context"]["source_signature"]).encode())
    for event in payload.get("events") or ():
        digest.update(json.dumps(event, sort_keys=True, separators=(",", ":")).encode())
    return digest.hexdigest()


CSV_FIELDS = [
    "source_conflict_analysis_run_id",
    "source_conflict_version",
    "source_conflict_signature",
    "pet_source_signature",
    "geometry_tolerance_m",
    "trajectory_window_seconds",
    "maximum_pet_seconds",
    *[field for field in PETResult.__dataclass_fields__],
]


def write_results_csv(
    path: Path,
    *,
    context: dict[str, Any],
    parameters: PETParameters,
    signature: str,
    results: Sequence[PETResult],
) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for result in results:
            row = {
                "source_conflict_analysis_run_id": context["conflict_analysis_run_id"],
                "source_conflict_version": context["version"],
                "source_conflict_signature": context["source_signature"],
                "pet_source_signature": signature,
                "geometry_tolerance_m": parameters.geometry_tolerance_m,
                "trajectory_window_seconds": parameters.trajectory_window_seconds,
                "maximum_pet_seconds": parameters.maximum_pet_seconds,
                **asdict(result),
            }
            row["quality_flags"] = json.dumps(row["quality_flags"], separators=(",", ":"))
            writer.writerow(row)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="計算實測軌跡 conflict-point PET")
    parser.add_argument("--input-json", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    parser.add_argument("--maximum-pet", type=float, default=5.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        payload = json.loads(arguments.input_json.read_text(encoding="utf-8"))
        context = payload["context"]
        parameters = PETParameters(
            geometry_tolerance_m=float(context["geometry_tolerance_m"]),
            trajectory_window_seconds=float(context["trajectory_window_seconds"]),
            maximum_pet_seconds=arguments.maximum_pet,
        )
        parameters.validate()
        results = [
            calculate_event_pet(event, parameters)
            for event in payload.get("events") or ()
        ]
        signature = source_signature(payload, parameters)
        write_results_csv(
            arguments.output_csv,
            context=context,
            parameters=parameters,
            signature=signature,
            results=results,
        )
        output = {
            "analysis_method": PET_ANALYSIS_METHOD,
            "metric_version": PET_METRIC_VERSION,
            "formula": PET_FORMULA,
            "source_conflict_analysis_run_id": context["conflict_analysis_run_id"],
            "source_conflict_version": context["version"],
            "source_signature": signature,
            "summary": summarize(results, parameters),
        }
        print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"PET analysis failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
