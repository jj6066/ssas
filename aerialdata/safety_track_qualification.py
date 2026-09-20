"""Automatic qualification of trajectories for surrogate-safety analysis.

Traffic counting and surrogate-safety analysis do not have the same input
requirements.  This module records why a two-dimensional physical trajectory
can or cannot support Conflict Point, TTC, PET, and dependent metric work.  It
does not use an event count or a desired conflict count to tune acceptance.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import statistics
from typing import Mapping, Sequence


MODEL_VERSION = "automatic-safety-track-qualification-v2"
SUPPORTED_DIMENSIONS_M = {
    2: (4.5, 1.8),
    3: (2.1, 0.8),
    5: (12.0, 2.5),
    7: (8.0, 2.5),
}

# These are declared engineering acceptance limits, not confidence intervals.
# Every assessment persists the complete class distribution so the limits can
# later be validated without reconstructing detector evidence.
PLAUSIBLE_CLASS_SUPPORT = 0.20
MINIMUM_DOMINANT_CLASS_SUPPORT = 0.70
MINIMUM_DOMINANT_CLASS_MARGIN = 0.20
MAXIMUM_UNRESOLVED_DIMENSION_SPREAD_M = 1.0
MAXIMUM_CONSECUTIVE_SYNTHETIC_SAMPLES = 1
MINIMUM_VALID_DERIVATIVE_SAMPLES = 3


@dataclass(frozen=True)
class ClassObservation:
    class_id: int
    votes: int
    confidence_sum: float


@dataclass(frozen=True)
class SafetyTrackAssessment:
    vehicle_id: int
    nominal_class_id: int | None
    safety_eligible: bool
    reasons: tuple[str, ...]
    quality_flags: tuple[str, ...]
    class_distribution: tuple[dict[str, float | int], ...]
    evidence: dict[str, object]


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _maximum_synthetic_run(samples: Sequence[object]) -> int:
    maximum = 0
    current = 0
    for sample in samples:
        if bool(getattr(sample, "synthetic")):
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0
    return maximum


def _class_distribution(
    observations: Sequence[ClassObservation],
) -> tuple[tuple[dict[str, float | int], ...], int | None, float, float, float, float]:
    supported = [
        observation
        for observation in observations
        if observation.class_id in SUPPORTED_DIMENSIONS_M
        and observation.votes > 0
        and math.isfinite(observation.confidence_sum)
        and observation.confidence_sum > 0
    ]
    total = sum(observation.confidence_sum for observation in supported)
    if total <= 0:
        return (), None, 0.0, 0.0, 0.0, 0.0
    ranked = sorted(
        supported,
        key=lambda observation: (-observation.confidence_sum, observation.class_id),
    )
    distribution = tuple(
        {
            "class_id": observation.class_id,
            "votes": observation.votes,
            "confidence_sum": observation.confidence_sum,
            "support": observation.confidence_sum / total,
        }
        for observation in ranked
    )
    dominant_support = float(distribution[0]["support"])
    second_support = float(distribution[1]["support"]) if len(distribution) > 1 else 0.0
    plausible = [
        SUPPORTED_DIMENSIONS_M[int(row["class_id"])]
        for row in distribution
        if float(row["support"]) >= PLAUSIBLE_CLASS_SUPPORT
    ]
    length_spread = max(value[0] for value in plausible) - min(
        value[0] for value in plausible
    )
    width_spread = max(value[1] for value in plausible) - min(
        value[1] for value in plausible
    )
    return (
        distribution,
        int(distribution[0]["class_id"]),
        dominant_support,
        dominant_support - second_support,
        length_spread,
        width_spread,
    )


def assess_safety_track(
    *,
    vehicle_id: int,
    normalized_class_id: int | None,
    source_samples: Sequence[object],
    kinematics_samples: Sequence[object],
    pose_quality_flags: Sequence[Sequence[str]],
    class_observations: Sequence[ClassObservation],
    observation_interval_seconds: float,
) -> SafetyTrackAssessment:
    if observation_interval_seconds <= 0:
        raise ValueError("observation_interval_seconds must be positive")
    if len(source_samples) != len(kinematics_samples):
        raise ValueError("source and kinematics sample counts differ")
    if len(pose_quality_flags) != len(kinematics_samples):
        raise ValueError("pose flag and kinematics sample counts differ")
    distribution, nominal_class_id, dominant, margin, length_spread, width_spread = (
        _class_distribution(class_observations)
    )
    reasons: set[str] = set()
    flags: set[str] = set()
    if nominal_class_id is None:
        reasons.add("missing_supported_class_evidence")
        if normalized_class_id in SUPPORTED_DIMENSIONS_M:
            nominal_class_id = normalized_class_id
            flags.add("nominal_class_fallback_to_normalized_track")
    elif normalized_class_id != nominal_class_id:
        flags.add("confidence_weighted_class_differs_from_normalized_majority")
    dimension_ambiguous = (
        length_spread > MAXIMUM_UNRESOLVED_DIMENSION_SPREAD_M
        or width_spread > MAXIMUM_UNRESOLVED_DIMENSION_SPREAD_M
    ) and (
        dominant < MINIMUM_DOMINANT_CLASS_SUPPORT
        or margin < MINIMUM_DOMINANT_CLASS_MARGIN
    )
    if dimension_ambiguous:
        reasons.add("ambiguous_vehicle_dimensions")

    valid_derivatives = sum(
        bool(getattr(sample, "derivative_valid")) for sample in kinematics_samples
    )
    if valid_derivatives < MINIMUM_VALID_DERIVATIVE_SAMPLES:
        reasons.add("insufficient_valid_motion_samples")
    maximum_synthetic_run = _maximum_synthetic_run(source_samples)
    if maximum_synthetic_run > MAXIMUM_CONSECUTIVE_SYNTHETIC_SAMPLES:
        reasons.add("observation_gap_exceeds_supported_interpolation")
    elif maximum_synthetic_run:
        flags.add("contains_single_sample_interpolation")

    pose_flag_set = {
        str(flag) for row in pose_quality_flags for flag in row
    }
    if "bottom_center_front_rear_role_ambiguous" in pose_flag_set:
        reasons.add("bottom_center_ground_role_unresolved")
    if "bottom_center_front_rear_role_inconsistent" in pose_flag_set:
        reasons.add("bottom_center_ground_role_changes_within_track")
    if "heading_change_physically_limited" in pose_flag_set:
        flags.add("heading_change_physically_limited")
    if "heading_inherited_without_reliable_motion" in pose_flag_set:
        flags.add("contains_inherited_heading")

    kinematic_flag_set = {
        str(flag)
        for sample in kinematics_samples
        for flag in getattr(sample, "quality_flags")
    }
    flags.update(kinematic_flag_set)
    detected_residuals = [
        math.hypot(
            float(getattr(source, "aerial_x_m")) - float(getattr(kinematic, "x_smooth_m")),
            float(getattr(source, "aerial_y_m")) - float(getattr(kinematic, "y_smooth_m")),
        )
        for source, kinematic in zip(source_samples, kinematics_samples)
        if not bool(getattr(source, "synthetic"))
    ]
    inherited_count = sum(
        "heading_inherited_without_reliable_motion" in set(row)
        for row in pose_quality_flags
    )
    inconsistent_anchor_count = sum(
        "bottom_center_front_rear_role_inconsistent" in set(row)
        for row in pose_quality_flags
    )
    evidence = {
        "model_version": MODEL_VERSION,
        "sample_count": len(source_samples),
        "detected_sample_count": sum(
            not bool(getattr(sample, "synthetic")) for sample in source_samples
        ),
        "synthetic_sample_count": sum(
            bool(getattr(sample, "synthetic")) for sample in source_samples
        ),
        "maximum_consecutive_synthetic_samples": maximum_synthetic_run,
        "maximum_unobserved_span_seconds": (
            (maximum_synthetic_run + 1) * observation_interval_seconds
            if maximum_synthetic_run
            else 0.0
        ),
        "valid_derivative_sample_count": valid_derivatives,
        "dominant_class_support": dominant,
        "dominant_class_margin": margin,
        "plausible_class_support_threshold": PLAUSIBLE_CLASS_SUPPORT,
        "possible_length_spread_m": length_spread,
        "possible_width_spread_m": width_spread,
        "dimension_spread_limit_m": MAXIMUM_UNRESOLVED_DIMENSION_SPREAD_M,
        "class_acceptance_semantics": "provisional_engineering_rule_not_confidence_interval",
        "detected_smoothing_residual_m": {
            "median": statistics.median(detected_residuals)
            if detected_residuals else None,
            "p95": _percentile(detected_residuals, 0.95),
            "maximum": max(detected_residuals) if detected_residuals else None,
        },
        "inherited_heading_fraction": (
            inherited_count / len(pose_quality_flags) if pose_quality_flags else None
        ),
        "bottom_center_role_inconsistent_fraction": (
            inconsistent_anchor_count / len(pose_quality_flags)
            if pose_quality_flags else None
        ),
        "observation_interval_seconds": observation_interval_seconds,
    }
    ordered_reasons = tuple(sorted(reasons))
    return SafetyTrackAssessment(
        vehicle_id=vehicle_id,
        nominal_class_id=nominal_class_id,
        safety_eligible=not ordered_reasons,
        reasons=ordered_reasons,
        quality_flags=tuple(sorted(flags)),
        class_distribution=distribution,
        evidence=evidence,
    )
