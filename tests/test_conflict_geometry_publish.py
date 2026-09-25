from __future__ import annotations

import inspect
from unittest.mock import Mock
from uuid import UUID

import pytest

from conflict_geometry import (
    evaluate_candidates,
    evaluate_pre_ttc_zone_candidates,
    geometry_summary,
    load_candidates,
    published_coordinates,
)


EVENT_ID = UUID("10000000-0000-0000-0000-000000000001")


def test_invalid_geometry_never_publishes_a_marker() -> None:
    assert published_coordinates({"valid": False, "x": 123.0, "y": 456.0}) is None


def test_valid_geometry_publishes_observed_coordinates() -> None:
    assert published_coordinates({"valid": True, "x": 12.5, "y": 7.25}) == (
        12.5,
        7.25,
    )


def test_geometry_summary_counts_only_shared_observed_location() -> None:
    events = [
        {
            "id": EVENT_ID,
            "seed_x": 1.0,
            "seed_y": 0.0,
            "severity": "high",
            "participants": [
                {"vehicle_id": 1, "role": "ego", "participant_order": 1},
                {"vehicle_id": 2, "role": "foe", "participant_order": 2},
            ],
            "trajectories": {
                1: [
                    {"time_seconds": 0.0, "x": 0.0, "y": 0.0},
                    {"time_seconds": 1.0, "x": 2.0, "y": 0.0},
                ],
                2: [
                    {"time_seconds": 0.0, "x": 1.0, "y": -1.0},
                    {"time_seconds": 1.0, "x": 1.0, "y": 1.0},
                ],
            },
        }
    ]
    results = evaluate_candidates(events, tolerance_m=1.0)
    assert results[EVENT_ID]["valid"] is True
    assert results[EVENT_ID]["path_separation_m"] == 0.0
    summary = geometry_summary(
        events, results, tolerance_m=1.0, window_seconds=3.0
    )
    assert summary["candidate_total"] == 1
    assert summary["geometry_valid_total"] == 1
    assert summary["severity_counts"] == {"high": 1}
    assert summary["encounter_counts"] == {"unknown": 1}
    assert summary["geometry_valid_by_encounter"] == {"unknown": 1}
    assert summary["path_distance_distribution_by_encounter"] == {
        "unknown": {"0.0-0.5": 1}
    }
    assert summary["ttc_recalculated"] is False


def test_conflict_geometry_rejects_candidate_without_physical_lineage() -> None:
    run_id = UUID("20000000-0000-0000-0000-000000000001")
    prior_query = Mock()
    prior_query.fetchone.return_value = {
        "id": EVENT_ID,
        "run_id": run_id,
        "sumo_run_id": None,
        "kinematics_run_id": None,
        "version": 1,
        "source_signature": "signature",
        "parameters": {},
        "summary": {},
    }
    event_query = Mock()
    event_query.fetchall.return_value = []
    connection = Mock()
    connection.execute.side_effect = [prior_query, event_query]

    with pytest.raises(ValueError, match="physical vehicle-pose lineage"):
        load_candidates(connection, run_id, window_seconds=3.0)

    assert "analysis.kinematics_sample" not in inspect.getsource(load_candidates)


def test_conflict_geometry_loads_ttc_candidate_without_conflict_zone_lineage() -> None:
    run_id = UUID("20000000-0000-0000-0000-000000000001")
    lineage = {
        "input_adapter": "postgres_physical_kinematics_csv_v1",
        "time_basis_id": "30000000-0000-0000-0000-000000000001",
        "physical_track_run_id": "40000000-0000-0000-0000-000000000001",
        "physical_kinematics_run_id": "50000000-0000-0000-0000-000000000001",
        "time_source_kind": "container_capture_interval",
        "actual_start_at": "2026-09-22T00:00:00+00:00",
        "actual_end_at": "2026-09-22T00:01:00+00:00",
        "seconds_per_frame": 0.1,
        "time_uncertainty_seconds": 0.1,
    }
    event_row = {
        "id": EVENT_ID,
        "event_type": "ttc",
        "encounter_type": "crossing",
        "begin_time_seconds": 0.0,
        "critical_time_seconds": 1.0,
        "end_time_seconds": 2.0,
        "severity": "high",
        "qa_status": "pending",
        "source_system": "ttc",
        "metadata": {},
        "evidence_artifact_id": None,
        "calculation_description": None,
        "seed_x": 1.0,
        "seed_y": 0.0,
    }
    prior_query = Mock()
    prior_query.fetchone.return_value = {
        "id": EVENT_ID,
        "run_id": run_id,
        "sumo_run_id": None,
        "kinematics_run_id": None,
        "version": 1,
        "source_signature": "signature",
        "parameters": lineage,
        "summary": {},
    }
    event_query = Mock()
    event_query.fetchall.return_value = [
        event_row | {"vehicle_id": 11, "role": "ego", "participant_order": 1},
        event_row | {"vehicle_id": 12, "role": "foe", "participant_order": 2},
    ]
    physical_query = Mock()
    physical_query.fetchone.return_value = {"id": lineage["physical_kinematics_run_id"]}
    ego_samples = Mock()
    ego_samples.fetchall.return_value = [
        {"time_seconds": 0.0, "x": 0.0, "y": 0.0},
        {"time_seconds": 1.0, "x": 2.0, "y": 0.0},
    ]
    foe_samples = Mock()
    foe_samples.fetchall.return_value = [
        {"time_seconds": 0.0, "x": 1.0, "y": -1.0},
        {"time_seconds": 1.0, "x": 1.0, "y": 1.0},
    ]
    connection = Mock()
    connection.execute.side_effect = [
        prior_query, event_query, physical_query, ego_samples, foe_samples
    ]

    prior, events = load_candidates(connection, run_id, window_seconds=3.0)

    assert prior["parameters"] == lineage
    assert len(events) == 1
    assert evaluate_candidates(events, tolerance_m=1.0)[EVENT_ID]["valid"] is True
    queries = [str(call.args[0]) for call in connection.execute.call_args_list]
    assert all("conflict_zone" not in query for query in queries)


def test_event_marker_links_to_geometry_calculated_before_ttc() -> None:
    events = [
        {
            "id": EVENT_ID,
            "seed_x": 10.2,
            "seed_y": 20.0,
            "pre_ttc_zone_observations": [
                {
                    "vehicle_1_id": 1,
                    "vehicle_2_id": 2,
                    "conflict_zone_id": UUID(
                        "30000000-0000-0000-0000-000000000001"
                    ),
                    "zone_number": 3,
                    "geometry_kind": "transverse_conflict_zone",
                    "x": 10.0,
                    "y": 20.0,
                    "path_separation_m": 0.2,
                    "vehicle_1_arrival_time_seconds": 7.0,
                    "vehicle_2_arrival_time_seconds": 7.6,
                    "arrival_time_gap_seconds": 0.6,
                    "segment_angle_degrees": 90.0,
                    "exact_path_intersection": True,
                    "measurement_status": "stable",
                    "precision_radius_m": 0.3,
                }
            ],
        }
    ]
    result = evaluate_pre_ttc_zone_candidates(events, tolerance_m=1.0)[EVENT_ID]
    assert result["spatial_valid"] is True
    assert result["calculated_before_ttc"] is True
    assert result["conflict_zone_number"] == 3
    assert result["arrival_times_by_vehicle"] == {"1": 7.0, "2": 7.6}
