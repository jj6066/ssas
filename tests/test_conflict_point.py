import math

from conflict_point import (
    DEFAULT_CONFLICT_POINT_TOLERANCE_M,
    observed_conflict_point,
)


def track(*points):
    return [
        {"time_seconds": float(index), "x": float(x), "y": float(y)}
        for index, (x, y) in enumerate(points)
    ]


def test_default_conflict_point_tolerance_is_one_meter():
    assert math.isclose(DEFAULT_CONFLICT_POINT_TOLERANCE_M, 1.0)
    result = observed_conflict_point(
        (1.0, 0.5),
        track((0, 0), (2, 0)),
        track((0, 1), (2, 1)),
    )
    assert result["valid"] is True
    assert math.isclose(result["path_separation_m"], 1.0)
    assert math.isclose(result["tolerance_m"], 1.0)


def test_crossing_paths_return_the_actual_intersection():
    result = observed_conflict_point(
        (1.0, 1.0),
        track((0, 1), (2, 1)),
        track((1, 0), (1, 2)),
    )
    assert result["valid"] is True
    assert math.isclose(result["x"], 1.0)
    assert math.isclose(result["y"], 1.0)
    assert math.isclose(result["path_separation_m"], 0.0)
    assert result["spatial_valid"] is True
    assert result["unique_point"] is True
    assert result["geometry_kind"] == "transverse_path_intersection"
    assert math.isclose(result["arrival_time_gap_seconds"], 0.0)
    assert result["temporally_close"] is True


def test_arrival_gap_is_reported_without_erasing_spatial_conflict_point():
    first = [
        {"time_seconds": 0.0, "x": 0.0, "y": 1.0},
        {"time_seconds": 2.0, "x": 2.0, "y": 1.0},
    ]
    second = [
        {"time_seconds": 4.0, "x": 1.0, "y": 0.0},
        {"time_seconds": 6.0, "x": 1.0, "y": 2.0},
    ]
    result = observed_conflict_point(
        (1.0, 1.0), first, second, temporal_reference_seconds=1.5
    )
    assert result["spatial_valid"] is True
    assert result["valid"] is True
    assert result["arrival_time_gap_seconds"] == 4.0
    assert result["temporally_close"] is False


def test_parallel_shared_location_is_representative_not_unique_point():
    result = observed_conflict_point(
        (1.0, 0.1),
        track((0, 0), (2, 0)),
        track((0, 0.2), (2, 0.2)),
    )
    assert result["spatial_valid"] is True
    assert result["unique_point"] is False
    assert result["geometry_kind"] == "shared_or_parallel_corridor_representative"


def test_nearly_shared_observed_paths_use_declared_tolerance():
    result = observed_conflict_point(
        (1.0, 0.1),
        track((0, 0), (2, 0)),
        track((0, 0.2), (2, 0.2)),
        tolerance_m=0.25,
    )
    assert result["valid"] is True
    assert math.isclose(result["x"], 1.0)
    assert math.isclose(result["y"], 0.1)
    assert math.isclose(result["path_separation_m"], 0.2)
    assert math.isclose(result["maximum_path_offset_m"], 0.1)


def test_separated_paths_do_not_publish_a_conflict_point():
    result = observed_conflict_point(
        (1.0, 0.0),
        track((0, 0), (2, 0)),
        track((0, 2), (2, 2)),
        tolerance_m=0.5,
    )
    assert result["valid"] is False
    assert result["reason"] == "paths_do_not_share_location"
    assert math.isclose(result["minimum_path_separation_m"], 2.0)


def test_cf_15619e4c_style_paths_select_a_reached_location_near_seed():
    result = observed_conflict_point(
        (6.878, 22.855),
        track((6.97, 24.0), (6.90, 22.8), (6.86, 21.5)),
        track((6.95, 26.3), (6.90, 24.2), (6.878, 22.855), (6.83, 20.85)),
        tolerance_m=0.5,
    )
    assert result["valid"] is True
    assert math.hypot(result["x"] - 6.878, result["y"] - 22.855) < 0.1
    assert result["maximum_path_offset_m"] <= 0.25
