#!/usr/bin/env python3
"""Calculate observed Brake Rate from persisted physical speed trajectories."""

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

from fhwa_drac import event_key
from fhwa_ttc import VehicleTrack, read_normalized_csv
from metric_descriptions import br_description
from safety_lineage import require_matching_physical_lineage


METHOD = "physical-two-participant-central-speed-br-v3"
METRIC_VERSION = METHOD
HARD_BRAKING_QA_MPS2 = 3.0
FORMULA = (
    "for each participant with consecutive persisted physical speed samples, "
    "acceleration = (next_speed - previous_speed)/(next_physical_time - "
    "previous_physical_time), participant BR = "
    "max(0,-acceleration); frame BR is the maximum participant BR and event BR "
    "is the maximum frame BR"
)


@dataclass(frozen=True)
class ParticipantBR:
    vehicle_id: int
    previous_frame_number: int | None
    previous_time_seconds: float | None
    previous_speed_mps: float | None
    current_frame_number: int
    current_time_seconds: float
    current_speed_mps: float
    following_frame_number: int | None
    following_time_seconds: float | None
    following_speed_mps: float | None
    central_acceleration_mps2: float | None
    br_mps2: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class BRSample:
    event_key: str
    frame_number: int
    time_seconds: float
    br_mps2: float | None
    braking_vehicle_id: int | None
    previous_time_seconds: float | None
    previous_speed_mps: float | None
    following_time_seconds: float | None
    following_speed_mps: float | None
    central_acceleration_mps2: float | None
    participant_results: tuple[ParticipantBR, ...]
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class BREventResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    maximum_br_mps2: float | None
    maximum_time_seconds: float | None
    braking_vehicle_id: int | None
    previous_time_seconds: float | None
    previous_speed_mps: float | None
    following_time_seconds: float | None
    following_speed_mps: float | None
    central_acceleration_mps2: float | None
    sample_count: int
    computed_sample_count: int
    braking_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def participant_br(
    track: VehicleTrack,
    index: int,
    *,
    hard_braking_qa_mps2: float = HARD_BRAKING_QA_MPS2,
) -> ParticipantBR:
    current = track.points[index]
    common = {
        "vehicle_id": track.vehicle_id,
        "current_frame_number": current.frame_number,
        "current_time_seconds": current.time_seconds,
        "current_speed_mps": current.speed_mps,
    }
    if index == 0 or index + 1 >= len(track.points):
        return ParticipantBR(
            **common,
            previous_frame_number=None,
            previous_time_seconds=None,
            previous_speed_mps=None,
            following_frame_number=None,
            following_time_seconds=None,
            following_speed_mps=None,
            central_acceleration_mps2=None,
            br_mps2=None,
            applicability="missing_central_speed_triplet",
            quality_flags=("missing_br_speed_triplet",),
        )
    previous, following = track.points[index - 1], track.points[index + 1]
    source = {
        "previous_frame_number": previous.frame_number,
        "previous_time_seconds": previous.time_seconds,
        "previous_speed_mps": previous.speed_mps,
        "following_frame_number": following.frame_number,
        "following_time_seconds": following.time_seconds,
        "following_speed_mps": following.speed_mps,
    }
    if (
        previous.frame_number != current.frame_number - 1
        or following.frame_number != current.frame_number + 1
    ):
        return ParticipantBR(
            **common,
            **source,
            central_acceleration_mps2=None,
            br_mps2=None,
            applicability="nonconsecutive_speed_triplet",
            quality_flags=("nonconsecutive_br_speed_triplet",),
        )
    duration = following.time_seconds - previous.time_seconds
    if duration <= 0 or not all(
        math.isfinite(value)
        for value in (previous.speed_mps, current.speed_mps, following.speed_mps)
    ):
        return ParticipantBR(
            **common,
            **source,
            central_acceleration_mps2=None,
            br_mps2=None,
            applicability="invalid_speed_triplet",
            quality_flags=("invalid_br_speed_triplet",),
        )
    acceleration = (following.speed_mps - previous.speed_mps) / duration
    value = max(0.0, -acceleration)
    flags = set()
    if value >= hard_braking_qa_mps2:
        flags.add("br_at_or_above_3_mps2")
    return ParticipantBR(
        **common,
        **source,
        central_acceleration_mps2=acceleration,
        br_mps2=value,
        applicability="computed_braking" if value > 0 else "computed_not_braking",
        quality_flags=tuple(sorted(flags)),
    )


def calculate_event(
    event: dict,
    tracks: dict[int, VehicleTrack],
    frame_indices: dict[int, dict[int, int]],
) -> tuple[BREventResult, list[BRSample]]:
    first_id, second_id = int(event["vehicle_1_id"]), int(event["vehicle_2_id"])
    frames = sorted(
        set(frame_indices[first_id]) & set(frame_indices[second_id])
        & set(range(int(event["begin_frame"]), int(event["end_frame"]) + 1))
    )
    key = event_key(event)
    samples: list[BRSample] = []
    for frame in frames:
        participants = tuple(
            participant_br(tracks[vehicle_id], frame_indices[vehicle_id][frame])
            for vehicle_id in (first_id, second_id)
        )
        finite = [row for row in participants if row.br_mps2 is not None]
        flags = {flag for row in participants for flag in row.quality_flags}
        if finite:
            selected = max(finite, key=lambda row: (row.br_mps2, -row.vehicle_id))
            if len(finite) != len(participants):
                flags.add("contains_unavailable_participant_br")
            applicability = (
                "computed_braking" if selected.br_mps2 > 0 else "computed_not_braking"
            )
            values = {
                "br_mps2": selected.br_mps2,
                "braking_vehicle_id": selected.vehicle_id,
                "previous_time_seconds": selected.previous_time_seconds,
                "previous_speed_mps": selected.previous_speed_mps,
                "following_time_seconds": selected.following_time_seconds,
                "following_speed_mps": selected.following_speed_mps,
                "central_acceleration_mps2": selected.central_acceleration_mps2,
            }
        else:
            applicability = "no_computable_participant_br"
            flags.add("no_computable_br_sample")
            values = {
                "br_mps2": None,
                "braking_vehicle_id": None,
                "previous_time_seconds": None,
                "previous_speed_mps": None,
                "following_time_seconds": None,
                "following_speed_mps": None,
                "central_acceleration_mps2": None,
            }
        samples.append(
            BRSample(
                event_key=key,
                frame_number=frame,
                time_seconds=tracks[first_id].points[frame_indices[first_id][frame]].time_seconds,
                participant_results=participants,
                applicability=applicability,
                quality_flags=tuple(sorted(flags)),
                **values,
            )
        )

    finite_samples = [row for row in samples if row.br_mps2 is not None]
    if finite_samples:
        selected = max(finite_samples, key=lambda row: (row.br_mps2, -row.time_seconds))
        flags = set(selected.quality_flags)
        if len(finite_samples) != len(samples):
            flags.add("contains_unavailable_br_sample")
        applicability = "computed"
    else:
        selected = None
        flags = {flag for row in samples for flag in row.quality_flags}
        flags.add("no_computable_br_sample")
        applicability = "insufficient_speed_triplets"
    raw = {
        "event_key": key,
        "vehicle_1_id": first_id,
        "vehicle_2_id": second_id,
        "encounter_type": event["encounter_type"],
        "maximum_br_mps2": selected.br_mps2 if selected else None,
        "maximum_time_seconds": selected.time_seconds if selected else None,
        "braking_vehicle_id": selected.braking_vehicle_id if selected else None,
        "previous_time_seconds": selected.previous_time_seconds if selected else None,
        "previous_speed_mps": selected.previous_speed_mps if selected else None,
        "following_time_seconds": selected.following_time_seconds if selected else None,
        "following_speed_mps": selected.following_speed_mps if selected else None,
        "central_acceleration_mps2": selected.central_acceleration_mps2 if selected else None,
        "sample_count": len(samples),
        "computed_sample_count": len(finite_samples),
        "braking_sample_count": sum(row.br_mps2 is not None and row.br_mps2 > 0 for row in samples),
        "applicability": applicability,
        "quality_flags": tuple(sorted(flags)),
        "calculation_inputs": {
            "method": METHOD,
            "derivative": "central physical-speed difference over physical time",
            "participant_selection": "maximum physical BR across both participants",
            "selected_sample": asdict(selected) if selected else None,
        },
    }
    raw["calculation_description"] = br_description(raw)
    return BREventResult(**raw), samples


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values), "min": min(values), "median": statistics.median(values),
        "mean": statistics.fmean(values), "max": max(values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--ttc-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--source-conflict-version", type=int, required=True)
    arguments = parser.parse_args()
    track_rows, track_metadata = read_normalized_csv(
        arguments.normalized_csv, fps=arguments.fps, grid_meters=arguments.grid_meters
    )
    tracks = {row.vehicle_id: row for row in track_rows}
    frame_indices = {
        row.vehicle_id: {point.frame_number: index for index, point in enumerate(row.points)}
        for row in track_rows
    }
    ttc_summary = json.loads((arguments.ttc_result_dir / "summary.json").read_text(encoding="utf-8"))
    physical_lineage = require_matching_physical_lineage(
        {"parameters": {"track_adapter": track_metadata}},
        ttc_summary,
    )
    events = json.loads((arguments.ttc_result_dir / "events.json").read_text(encoding="utf-8"))
    results, samples = [], []
    for event in events:
        result, event_samples = calculate_event(event, tracks, frame_indices)
        results.append(result)
        samples.extend(event_samples)
    result_payload, sample_payload = [asdict(row) for row in results], [asdict(row) for row in samples]
    values = [row.maximum_br_mps2 for row in results if row.maximum_br_mps2 is not None]
    sample_values = [row.br_mps2 for row in samples if row.br_mps2 is not None]
    summary = {
        "status": "computed_not_published", "method": METHOD,
        "metric_version": METRIC_VERSION, "formula": FORMULA,
        "source_conflict_version": arguments.source_conflict_version,
        "source_ttc_method": ttc_summary["method"],
        "event_count": len(results), "sample_count": len(samples),
        "participant_evaluation_count": len(samples) * 2,
        "computed_event_total": len(values), "zero_event_total": sum(value == 0 for value in values),
        "computed_sample_total": len(sample_values), "zero_sample_total": sum(value == 0 for value in sample_values),
        "braking_sample_total": sum(value > 0 for value in sample_values),
        "hard_braking_event_total": sum(value >= HARD_BRAKING_QA_MPS2 for value in values),
        "hard_braking_sample_total": sum(value >= HARD_BRAKING_QA_MPS2 for value in sample_values),
        "event_applicability_counts": dict(sorted(Counter(row.applicability for row in results).items())),
        "sample_applicability_counts": dict(sorted(Counter(row.applicability for row in samples).items())),
        "maximum_event_br_mps2": _describe(values), "sample_br_mps2": _describe(sample_values),
        "parameters": {
            "derivative": "central physical-speed difference over physical time",
            "required_frames": ["frame-1", "frame", "frame+1"],
            "participant_selection": "maximum across both encounter participants",
            "event_aggregation": "maximum", "hard_braking_qa_mps2": HARD_BRAKING_QA_MPS2,
            "trajectory_source": "tracking.physical_kinematics_sample.speed_mps",
            "time_source": "tracking.physical_kinematics_sample.physical_time_seconds",
            "physical_lineage": physical_lineage,
            "central_difference_interval_policy": "use exact previous/following physical timestamps",
            "sub_resolution_policy": "not_applicable_observed_rate_over_explicit_interval",
            "standard_status": "project observed physical brake rate; not an FHWA SSAM-native output",
            "network_fields_used": [], "sumo_dependency": False, "ttc_values_used": False,
            "track_adapter": track_metadata,
        },
    }
    digest = hashlib.sha256()
    digest.update(json.dumps(summary, sort_keys=True).encode())
    digest.update(json.dumps(result_payload, sort_keys=True).encode())
    digest.update(json.dumps(sample_payload, sort_keys=True).encode())
    summary["source_signature"] = digest.hexdigest()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (("results.json", result_payload), ("samples.json", sample_payload)):
        (arguments.output_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (arguments.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
