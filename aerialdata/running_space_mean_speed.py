"""Generic, parameter-explicit running space-mean speed calculations.

All distances are metres, times are physical seconds, and input speeds are m/s.
No site, video, calibration, or stop-and-go defaults belong in this module.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence


REQUIRED_PARAMETERS = (
    "stop_speed_mps",
    "minimum_stop_seconds",
    "resume_speed_mps",
    "minimum_resume_seconds",
    "smoothing_window_seconds",
    "maximum_observation_gap_seconds",
)


def validate_parameters(parameters: Mapping[str, object]) -> dict[str, float]:
    """Require all per-analysis parameters; deliberately provide no defaults."""
    missing = [key for key in REQUIRED_PARAMETERS if parameters.get(key) is None]
    if missing:
        raise ValueError("運行空間平均速度缺少參數: " + ", ".join(missing))
    values = {key: float(parameters[key]) for key in REQUIRED_PARAMETERS}
    if not all(math.isfinite(value) for value in values.values()):
        raise ValueError("運行空間平均速度參數必須是有限數值")
    if values["stop_speed_mps"] < 0 or values["resume_speed_mps"] <= values["stop_speed_mps"]:
        raise ValueError("resume_speed_mps 必須大於或等於零的 stop_speed_mps")
    for key in REQUIRED_PARAMETERS[1:2] + REQUIRED_PARAMETERS[3:]:
        if values[key] <= 0:
            raise ValueError(f"{key} 必須大於 0")
    if values["minimum_resume_seconds"] <= 0:
        raise ValueError("minimum_resume_seconds 必須大於 0")
    return values


def _finite_position(sample: Mapping[str, object]) -> bool:
    if not bool(sample.get("quality_valid", True)):
        return False
    try:
        return math.isfinite(float(sample["x"])) and math.isfinite(float(sample["y"]))
    except (KeyError, TypeError, ValueError):
        return False


def _local_fit(samples: Sequence[Mapping[str, object]], index: int, window: float) -> tuple[float, float, float] | None:
    center = float(samples[index]["time"])
    half = window / 2.0
    selected = [
        sample for sample in samples
        if abs(float(sample["time"]) - center) <= half
    ]
    if len(selected) < 2:
        return None
    times = [float(sample["time"]) for sample in selected]
    mean_time = sum(times) / len(times)
    denominator = sum((time - mean_time) ** 2 for time in times)
    if denominator <= 0:
        return None
    slopes = []
    fitted_positions = []
    for coordinate in ("x", "y"):
        values = [float(sample[coordinate]) for sample in selected]
        mean_value = sum(values) / len(values)
        slope = sum((time - mean_time) * (value - mean_value) for time, value in zip(times, values)) / denominator
        slopes.append(slope)
        fitted_positions.append(mean_value + slope * (center - mean_time))
    speed = math.hypot(*slopes)
    if not all(math.isfinite(value) for value in (*slopes, *fitted_positions, speed)):
        return None
    return speed, fitted_positions[0], fitted_positions[1]


def _classify_segment(
    samples: Sequence[Mapping[str, object]],
    *,
    stop_speed: float,
    resume_speed: float,
    minimum_stop: float,
    minimum_resume: float,
    smoothing_window: float,
) -> list[str]:
    fits = [_local_fit(samples, index, smoothing_window) for index in range(len(samples))]
    states = ["unknown"] * len(samples)
    state = "unknown"
    candidate: str | None = None
    candidate_start: int | None = None
    for index, fit in enumerate(fits):
        speed = fit[0] if fit is not None else None
        time_value = float(samples[index]["time"])
        condition = "stop" if speed is not None and speed <= stop_speed else (
            "resume" if speed is not None and speed >= resume_speed else None
        )
        needed = minimum_stop if condition == "stop" else minimum_resume
        if state == "unknown":
            if condition is None:
                candidate = None
                candidate_start = None
            elif candidate != condition:
                candidate, candidate_start = condition, index
            elif candidate_start is not None and time_value - float(samples[candidate_start]["time"]) >= needed:
                state = "stopped" if condition == "stop" else "running"
                for fill in range(candidate_start, index + 1):
                    states[fill] = state
                candidate = None
                candidate_start = None
        else:
            if (state == "running" and condition == "stop") or (state == "stopped" and condition == "resume"):
                if candidate != condition:
                    candidate, candidate_start = condition, index
                elif candidate_start is not None and time_value - float(samples[candidate_start]["time"]) >= needed:
                    state = "stopped" if condition == "stop" else "running"
                    for fill in range(candidate_start, index + 1):
                        states[fill] = state
                    candidate = None
                    candidate_start = None
            else:
                candidate = None
                candidate_start = None
        if states[index] == "unknown":
            states[index] = state
    return states


def _segments(samples: Sequence[Mapping[str, object]], maximum_gap: float) -> list[list[Mapping[str, object]]]:
    ordered = sorted(samples, key=lambda sample: (float(sample["time"]), int(sample.get("frame", 0))))
    result: list[list[Mapping[str, object]]] = []
    current: list[Mapping[str, object]] = []
    previous_time: float | None = None
    for sample in ordered:
        time_value = float(sample["time"])
        if not math.isfinite(time_value) or not _finite_position(sample):
            if current:
                result.append(current)
                current = []
            previous_time = None
            continue
        if previous_time is not None and (time_value <= previous_time or time_value - previous_time > maximum_gap):
            if current:
                result.append(current)
            current = []
        current.append(sample)
        previous_time = time_value
    if current:
        result.append(current)
    return result


def calculate_running_space_mean_speed(
    samples_by_vehicle: Mapping[int, Sequence[Mapping[str, object]]],
    *,
    road_length_m: float,
    direction_by_vehicle: Mapping[int, int],
    parameters: Mapping[str, object],
) -> dict:
    """Calculate pooled RUN path distance / RUN time for eligible merged tracks.

    Sample mappings require ``time``, ``x``, ``y``, and optionally ``frame``.
    ``direction_by_vehicle`` uses 0 for decreasing Y and 1 for increasing Y.
    Only tracks with directed Y progress >= one quarter of road length qualify.
    """
    config = validate_parameters(parameters)
    road_length = float(road_length_m)
    if not math.isfinite(road_length) or road_length <= 0:
        raise ValueError("road_length_m 必須是有限正數")

    track_rows: list[dict] = []
    totals: dict[str, float] = defaultdict(float)
    for vehicle_id, raw_samples in samples_by_vehicle.items():
        samples = sorted(raw_samples, key=lambda sample: (float(sample["time"]), int(sample.get("frame", 0))))
        positioned = [sample for sample in samples if _finite_position(sample) and math.isfinite(float(sample["time"]))]
        direction = direction_by_vehicle.get(vehicle_id)
        if direction not in (0, 1) or len(positioned) < 2:
            track_rows.append({"vehicle_id": vehicle_id, "eligible": False, "reason": "insufficient_direction_or_positions"})
            continue
        y_progress = float(positioned[-1]["y"]) - float(positioned[0]["y"])
        if direction == 0:
            y_progress = -y_progress
        if y_progress + 1e-12 < road_length / 4.0:
            track_rows.append({"vehicle_id": vehicle_id, "eligible": False, "reason": "insufficient_y_progress", "y_progress_m": y_progress})
            continue

        distance = defaultdict(float)
        duration = defaultdict(float)
        span = 0.0
        segments = _segments(samples, config["maximum_observation_gap_seconds"])
        for segment in segments:
            if len(segment) < 2:
                continue
            states = _classify_segment(
                segment,
                stop_speed=config["stop_speed_mps"],
                resume_speed=config["resume_speed_mps"],
                minimum_stop=config["minimum_stop_seconds"],
                minimum_resume=config["minimum_resume_seconds"],
                smoothing_window=config["smoothing_window_seconds"],
            )
            fits = [_local_fit(segment, index, config["smoothing_window_seconds"]) for index in range(len(segment))]
            for index, (before, after) in enumerate(zip(segment, segment[1:])):
                dt = float(after["time"]) - float(before["time"])
                if dt <= 0:
                    continue
                span += dt
                state = states[index]
                if state in ("running", "stopped"):
                    duration[state] += dt
                    if state == "running":
                        before_fit, after_fit = fits[index], fits[index + 1]
                        if before_fit is not None and after_fit is not None:
                            distance[state] += math.hypot(after_fit[1] - before_fit[1], after_fit[2] - before_fit[2])
                        else:
                            duration[state] -= dt
                            duration["unknown"] += dt
                else:
                    duration["unknown"] += dt
        for before_segment, after_segment in zip(segments, segments[1:]):
            gap = float(after_segment[0]["time"]) - float(before_segment[-1]["time"])
            if gap > 0:
                span += gap
                duration["unknown"] += gap
        if not math.isclose(span, sum(duration.values()), rel_tol=1e-9, abs_tol=1e-8):
            raise ValueError(f"vehicle {vehicle_id}: 時間分解加總不一致")
        row = {
            "vehicle_id": vehicle_id,
            "eligible": True,
            "reason": None,
            "direction": direction,
            "y_progress_m": y_progress,
            "distance_run_m": distance["running"],
            "distance_stop_m": distance["stopped"],
            "time_run_seconds": duration["running"],
            "time_stop_seconds": duration["stopped"],
            "time_unknown_seconds": duration["unknown"],
            "time_span_seconds": span,
        }
        track_rows.append(row)
        for key in ("distance_run_m", "distance_stop_m", "time_run_seconds", "time_stop_seconds", "time_unknown_seconds", "time_span_seconds"):
            totals[key] += float(row[key])

    run_time = totals["time_run_seconds"]
    run_distance = totals["distance_run_m"]
    return {
        "method": "pooled_running_path_distance_over_running_time_v1",
        "speed_kmh": 3.6 * run_distance / run_time if run_time > 0 else None,
        "unavailable_reason": None if run_time > 0 else "no_classified_running_time",
        "eligible_track_count": sum(row["eligible"] for row in track_rows),
        "excluded_track_count": sum(not row["eligible"] for row in track_rows),
        "distance_run_m": run_distance,
        "distance_stop_m": totals["distance_stop_m"],
        "time_run_seconds": run_time,
        "time_stop_seconds": totals["time_stop_seconds"],
        "time_unknown_seconds": totals["time_unknown_seconds"],
        "time_span_seconds": totals["time_span_seconds"],
        "tracks": track_rows,
        "parameters": config,
    }
