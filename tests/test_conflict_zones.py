from dataclasses import replace

import pytest

from conflict_zones import (
    ConflictZoneObservation,
    PathPoint,
    cluster_conflict_zones,
    discover_conflict_observations,
    make_qualified_path,
)


def path(vehicle_id, coordinates, times=(0.0, 2.0, 4.0), precision=0.1):
    return make_qualified_path(
        vehicle_id,
        [
            PathPoint(index, time, x, y)
            for index, (time, (x, y)) in enumerate(zip(times, coordinates))
        ],
        precision_p95_m=precision,
    )


def test_geometry_is_discovered_before_any_ttc_value_exists():
    horizontal = path(1, [(-5, 0), (0, 0), (5, 0)])
    vertical = path(2, [(0, -5), (0, 0), (0, 5)])
    observations, counters = discover_conflict_observations(
        [horizontal, vertical]
    )
    assert len(observations) == 1
    result = observations[0]
    assert result.geometry_kind == "transverse_conflict_zone"
    assert result.exact_path_intersection
    assert result.path_separation_m == 0
    assert result.arrival_time_gap_seconds == 0
    assert result.measurement_status == "stable"
    assert counters["accepted_pair_observations"] == 1


def test_conflict_location_requires_enough_observed_approach_and_departure():
    short_approach = path(
        1,
        [(-1, 0), (0, 0), (5, 0)],
        times=(0.0, 0.5, 3.0),
    )
    vertical = path(2, [(0, -5), (0, 0), (0, 5)])
    observations, counters = discover_conflict_observations(
        [short_approach, vertical]
    )
    assert observations == []
    assert counters["insufficient_timing_or_observation_window"] == 1


def test_same_direction_paths_do_not_create_a_fixed_conflict_zone_candidate():
    first = path(1, [(-5, 0), (0, 0), (5, 0)])
    second = path(2, [(-5, 0.5), (0, 0.5), (5, 0.5)])
    observations, _ = discover_conflict_observations([first, second])
    assert observations == []


def test_parallel_track_precision_does_not_create_a_fixed_zone():
    first = path(1, [(-5, 0), (0, 0), (5, 0)], precision=0.2)
    second = path(2, [(-5, 0.8), (0, 0.8), (5, 0.8)], precision=0.2)
    observations, _ = discover_conflict_observations([first, second])
    assert observations == []


def test_repeated_nearby_points_cluster_but_different_geometry_does_not():
    base = ConflictZoneObservation(
        vehicle_1_id=1,
        vehicle_2_id=2,
        x_m=10.0,
        y_m=20.0,
        path_separation_m=0.1,
        vehicle_1_arrival_time_seconds=2.0,
        vehicle_2_arrival_time_seconds=2.5,
        arrival_time_gap_seconds=0.5,
        segment_angle_degrees=90.0,
        exact_path_intersection=True,
        geometry_kind="transverse_conflict_zone",
        precision_radius_m=0.2,
        measurement_status="stable",
        evidence={},
    )
    nearby = replace(base, vehicle_1_id=3, vehicle_2_id=4, x_m=10.5)
    zones = cluster_conflict_zones([base, nearby])
    assert len(zones) == 1
    transverse = zones[0]
    assert len(transverse.observations) == 2
    assert transverse.x_m == pytest.approx(10.25)


def test_reused_vehicle_is_not_independent_corridor_support():
    base = ConflictZoneObservation(
        vehicle_1_id=1, vehicle_2_id=2, x_m=10.0, y_m=20.0,
        path_separation_m=0.0, vehicle_1_arrival_time_seconds=2.0,
        vehicle_2_arrival_time_seconds=2.5, arrival_time_gap_seconds=0.5,
        segment_angle_degrees=90.0, exact_path_intersection=True,
        geometry_kind="transverse_conflict_zone", precision_radius_m=0.2,
        measurement_status="stable", evidence={},
    )
    reused = replace(base, vehicle_1_id=2, vehicle_2_id=3, x_m=10.1)
    assert cluster_conflict_zones([base, reused]) == []
