#!/usr/bin/env python3
"""Calculate video-derived longitudinal TGAP from immutable SGAP samples."""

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

from fhwa_ttc import VehicleTrack, read_normalized_csv
from metric_descriptions import tgap_description
from safety_lineage import require_matching_physical_lineage
from video_sgap import METHOD as SGAP_METHOD


METHOD = "physical-vehicle-center-space-gap-over-follower-speed-tgap-v3"
METRIC_VERSION = METHOD
MINIMUM_SPEED_MPS = 1e-6
FORMULA = (
    "for each applicable physical vehicle-center longitudinal SGAP sample "
    "with moving follower, TGAP_seconds = interval-censored SGAP_m / "
    "physical follower_speed_mps; event TGAP is the minimum finite sample"
)


@dataclass(frozen=True)
class TGAPSample:
    event_key: str
    frame_number: int
    time_seconds: float
    source_sgap_m: float | None
    source_raw_sgap_m: float | None
    source_sgap_resolution_m: float | None
    source_sgap_interval_censored: bool
    follower_vehicle_id: int | None
    leader_vehicle_id: int | None
    follower_speed_mps: float | None
    tgap_seconds: float | None
    raw_tgap_seconds: float | None
    applicability: str
    quality_flags: tuple[str, ...]


@dataclass(frozen=True)
class TGAPResult:
    event_key: str
    vehicle_1_id: int
    vehicle_2_id: int
    encounter_type: str
    minimum_tgap_seconds: float | None
    minimum_time_seconds: float | None
    source_sgap_m: float | None
    follower_vehicle_id: int | None
    leader_vehicle_id: int | None
    follower_speed_mps: float | None
    sample_count: int
    computed_sample_count: int
    nonapplicable_sgap_sample_count: int
    stationary_follower_sample_count: int
    missing_follower_speed_sample_count: int
    applicability: str
    quality_flags: tuple[str, ...]
    calculation_description: str
    calculation_inputs: dict


def calculate_tgap(
    sgap_m: float | None,
    follower_speed_mps: float | None,
    *,
    minimum_speed_mps: float = MINIMUM_SPEED_MPS,
) -> tuple[float | None, str, tuple[str, ...]]:
    if minimum_speed_mps <= 0:
        raise ValueError("minimum speed must be positive")
    if sgap_m is None:
        return None, "source_sgap_not_applicable", ("source_sgap_not_applicable",)
    if not math.isfinite(float(sgap_m)) or float(sgap_m) < 0:
        return None, "invalid_source_sgap", ("invalid_source_sgap",)
    if follower_speed_mps is None or not math.isfinite(float(follower_speed_mps)):
        return None, "missing_follower_speed", ("missing_follower_speed",)
    if float(follower_speed_mps) <= minimum_speed_mps:
        return None, "follower_not_moving", ("follower_speed_at_or_below_tgap_epsilon",)
    return float(sgap_m) / float(follower_speed_mps), "computed", ()


def calculate(
    sgap_results: Sequence[dict],
    sgap_samples: Sequence[dict],
    tracks: dict[int, VehicleTrack],
    frame_indices: dict[int, dict[int, int]],
    *,
    minimum_speed_mps: float = MINIMUM_SPEED_MPS,
) -> tuple[list[TGAPResult], list[TGAPSample]]:
    source_results = {row["event_key"]: row for row in sgap_results}
    source_by_event: dict[str, list[dict]] = defaultdict(list)
    for row in sgap_samples:
        source_by_event[row["event_key"]].append(row)
    results: list[TGAPResult] = []
    samples: list[TGAPSample] = []

    for key, source_event in source_results.items():
        event_samples: list[TGAPSample] = []
        for source in sorted(
            source_by_event.get(key, []),
            key=lambda row: (row["time_seconds"], row["frame_number"]),
        ):
            follower_id = source.get("follower_vehicle_id")
            leader_id = source.get("leader_vehicle_id")
            frame = int(source["frame_number"])
            speed = None
            if follower_id is not None:
                follower_id = int(follower_id)
                index = frame_indices.get(follower_id, {}).get(frame)
                if index is not None:
                    speed = float(tracks[follower_id].points[index].speed_mps)
            value, applicability, calculated_flags = calculate_tgap(
                source.get("sgap_m"), speed, minimum_speed_mps=minimum_speed_mps
            )
            flags = set(source.get("quality_flags") or ()) | set(calculated_flags)
            interval_censored = bool(source.get("sgap_interval_censored"))
            raw_sgap = source.get("raw_sgap_m")
            raw_tgap = None
            if value is not None and raw_sgap is not None:
                raw_tgap = float(raw_sgap) / float(speed)
            if value is not None and interval_censored:
                flags.add("tgap_derived_from_interval_censored_sgap")
            event_samples.append(
                TGAPSample(
                    event_key=key,
                    frame_number=frame,
                    time_seconds=float(source["time_seconds"]),
                    source_sgap_m=source.get("sgap_m"),
                    source_raw_sgap_m=raw_sgap,
                    source_sgap_resolution_m=source.get("sgap_resolution_m"),
                    source_sgap_interval_censored=interval_censored,
                    follower_vehicle_id=follower_id,
                    leader_vehicle_id=int(leader_id) if leader_id is not None else None,
                    follower_speed_mps=speed,
                    tgap_seconds=value,
                    raw_tgap_seconds=raw_tgap,
                    applicability=applicability,
                    quality_flags=tuple(sorted(flags)),
                )
            )
        samples.extend(event_samples)
        finite = [row for row in event_samples if row.tgap_seconds is not None]
        nonapplicable = [
            row for row in event_samples if row.applicability == "source_sgap_not_applicable"
        ]
        stationary = [
            row for row in event_samples if row.applicability == "follower_not_moving"
        ]
        missing_speed = [
            row for row in event_samples if row.applicability == "missing_follower_speed"
        ]
        if finite:
            selected = min(finite, key=lambda row: (row.tgap_seconds, row.time_seconds))
            applicability = "computed"
            flags = set(selected.quality_flags)
            if stationary:
                flags.add("contains_stationary_follower_sample")
        else:
            selected = None
            source_applicability = source_event.get("applicability")
            if source_applicability == "not_applicable_observed_obb_overlap":
                applicability = "source_sgap_not_applicable_observed_obb_overlap"
            elif source_applicability != "computed":
                applicability = "source_sgap_not_applicable_no_follower_leader_relation"
            elif stationary and len(stationary) + len(nonapplicable) == len(event_samples):
                applicability = "follower_not_moving"
            elif missing_speed:
                applicability = "missing_follower_speed"
            else:
                applicability = "source_sgap_not_applicable"
            flags = {flag for row in event_samples for flag in row.quality_flags}
            flags.update(source_event.get("quality_flags") or ())
            flags.add("no_computable_tgap_sample")

        raw = {
            "event_key": key,
            "vehicle_1_id": int(source_event["vehicle_1_id"]),
            "vehicle_2_id": int(source_event["vehicle_2_id"]),
            "encounter_type": source_event["encounter_type"],
            "minimum_tgap_seconds": selected.tgap_seconds if selected else None,
            "minimum_time_seconds": selected.time_seconds if selected else None,
            "source_sgap_m": selected.source_sgap_m if selected else None,
            "follower_vehicle_id": selected.follower_vehicle_id if selected else None,
            "leader_vehicle_id": selected.leader_vehicle_id if selected else None,
            "follower_speed_mps": selected.follower_speed_mps if selected else None,
            "sample_count": len(event_samples),
            "computed_sample_count": len(finite),
            "nonapplicable_sgap_sample_count": len(nonapplicable),
            "stationary_follower_sample_count": len(stationary),
            "missing_follower_speed_sample_count": len(missing_speed),
            "applicability": applicability,
            "quality_flags": tuple(sorted(flags)),
            "calculation_inputs": {
                "method": METHOD,
                "source_sgap_method": source_event["calculation_inputs"]["method"],
                "source_sgap_applicability": source_event.get("applicability"),
                "selected_sample": asdict(selected) if selected else None,
                "minimum_speed_mps": minimum_speed_mps,
            },
        }
        raw["calculation_description"] = tgap_description(raw)
        results.append(TGAPResult(**raw))
    return results, samples


def _describe(values: Sequence[float]) -> dict:
    if not values:
        return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
    return {
        "count": len(values), "min": min(values),
        "median": statistics.median(values), "mean": statistics.fmean(values),
        "max": max(values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-csv", type=Path, required=True)
    parser.add_argument("--sgap-result-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fps", type=float, required=True)
    parser.add_argument("--grid-meters", type=float, required=True)
    parser.add_argument("--minimum-speed", type=float, default=MINIMUM_SPEED_MPS)
    arguments = parser.parse_args()

    track_rows, track_metadata = read_normalized_csv(
        arguments.normalized_csv, fps=arguments.fps, grid_meters=arguments.grid_meters
    )
    tracks = {row.vehicle_id: row for row in track_rows}
    frame_indices = {
        row.vehicle_id: {point.frame_number: index for index, point in enumerate(row.points)}
        for row in track_rows
    }
    sgap_summary = json.loads(
        (arguments.sgap_result_dir / "summary.json").read_text(encoding="utf-8")
    )
    sgap_results = json.loads(
        (arguments.sgap_result_dir / "results.json").read_text(encoding="utf-8")
    )
    sgap_samples = json.loads(
        (arguments.sgap_result_dir / "samples.json").read_text(encoding="utf-8")
    )
    if sgap_summary["method"] != SGAP_METHOD:
        raise ValueError("TGAP requires current physical vehicle-center SGAP")
    require_matching_physical_lineage(sgap_summary, track_metadata)
    results, samples = calculate(
        sgap_results,
        sgap_samples,
        tracks,
        frame_indices,
        minimum_speed_mps=arguments.minimum_speed,
    )
    result_payload = [asdict(row) for row in results]
    sample_payload = [asdict(row) for row in samples]
    values = [row.minimum_tgap_seconds for row in results if row.minimum_tgap_seconds is not None]
    sample_values = [row.tgap_seconds for row in samples if row.tgap_seconds is not None]
    summary = {
        "status": "computed_not_published",
        "method": METHOD,
        "metric_version": METRIC_VERSION,
        "formula": FORMULA,
        "source_sgap_method": sgap_summary["method"],
        "source_sgap_signature": sgap_summary["source_signature"],
        "source_conflict_version": sgap_summary["source_conflict_version"],
        "source_ttc_method": sgap_summary["source_ttc_method"],
        "event_count": len(results),
        "sample_count": len(samples),
        "computed_event_total": len(values),
        "zero_event_total": sum(value == 0 for value in values),
        "computed_sample_total": len(sample_values),
        "zero_sample_total": sum(value == 0 for value in sample_values),
        "event_applicability_counts": dict(sorted(Counter(row.applicability for row in results).items())),
        "sample_applicability_counts": dict(sorted(Counter(row.applicability for row in samples).items())),
        "minimum_event_tgap_seconds": _describe(values),
        "sample_tgap_seconds": _describe(sample_values),
        "parameters": {
            "formula": "interval-censored source_sgap_m / physical follower_speed_mps",
            "minimum_speed_mps": arguments.minimum_speed,
            "event_aggregation": "minimum finite value",
            "trajectory_source": "tracking.physical_kinematics_sample.center_x_m/center_y_m",
            "speed_source": "tracking.physical_kinematics_sample.speed_mps",
            "time_source": "physical_time_seconds",
            "coordinate_reference": "canonical_vehicle_pose_v3",
            "source_sgap_resolution_m": sgap_summary["parameters"]["sgap_resolution_m"],
            "source_sgap_sub_resolution_policy": sgap_summary["parameters"]["sub_resolution_policy"],
            "standard_status": "video-derived longitudinal time gap; not an FHWA SSAM-native output",
            "network_fields_used": [],
            "sumo_dependency": False,
            "ttc_values_used": False,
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
