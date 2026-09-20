"""Shared validation for current physical-time safety publications."""

from __future__ import annotations

from typing import Any
from uuid import UUID


PHYSICAL_INPUT_ADAPTER = "postgres_physical_kinematics_csv_v1"
PHYSICAL_METRIC_VERSION_SUFFIX = "-physical-time-v1"
REQUIRED_PHYSICAL_LINEAGE = (
    "time_basis_id",
    "physical_track_run_id",
    "physical_kinematics_run_id",
    "time_source_kind",
    "actual_start_at",
    "actual_end_at",
    "seconds_per_frame",
    "time_uncertainty_seconds",
)


def track_adapter(summary_or_parameters: dict[str, Any]) -> dict[str, Any]:
    parameters = summary_or_parameters.get("parameters", summary_or_parameters)
    nested = parameters.get("track_adapter")
    return nested if isinstance(nested, dict) else parameters


def physical_lineage(summary_or_parameters: dict[str, Any]) -> dict[str, Any] | None:
    adapter = track_adapter(summary_or_parameters)
    if adapter.get("input_adapter") != PHYSICAL_INPUT_ADAPTER:
        return None
    missing = [key for key in REQUIRED_PHYSICAL_LINEAGE if adapter.get(key) in (None, "")]
    if missing:
        raise ValueError("physical-time safety result missing lineage: " + ", ".join(missing))
    for key in ("time_basis_id", "physical_track_run_id", "physical_kinematics_run_id"):
        UUID(str(adapter[key]))
    return {key: adapter[key] for key in REQUIRED_PHYSICAL_LINEAGE}


def require_matching_physical_lineage(
    *summaries_or_parameters: dict[str, Any],
) -> dict[str, Any]:
    """Require every safety input to identify one identical physical lineage."""
    if not summaries_or_parameters:
        raise ValueError("at least one physical-time safety input is required")
    lineages = [physical_lineage(value) for value in summaries_or_parameters]
    if any(lineage is None for lineage in lineages):
        raise ValueError("safety calculation requires persisted physical vehicle-pose lineage")
    expected = lineages[0]
    assert expected is not None
    for lineage in lineages[1:]:
        assert lineage is not None
        mismatched = [
            key
            for key in REQUIRED_PHYSICAL_LINEAGE
            if str(lineage[key]) != str(expected[key])
        ]
        if mismatched:
            raise ValueError(
                "safety inputs use different physical lineage: "
                + ", ".join(mismatched)
            )
    return expected


def metric_version_for_summary(summary: dict[str, Any], legacy_version: str) -> str:
    if physical_lineage(summary) is None:
        return legacy_version
    return f"{legacy_version}{PHYSICAL_METRIC_VERSION_SUFFIX}"
