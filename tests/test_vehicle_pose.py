import math

import pytest

from vehicle_pose import (
    PoseSourcePoint,
    bounded_predicted_heading,
    canonical_vehicle_pose,
)


def source(y, time, speed):
    return PoseSourcePoint(float(time), 5.0, float(y), speed)


def test_stopped_jitter_cannot_rotate_vehicle_pose() -> None:
    points = [source(index * 0.01, index, 0.0) for index in range(5)] + [
        source(0.04 + index, 5 + index, 2.0) for index in range(1, 8)
    ]
    poses = canonical_vehicle_pose(points, class_id=2, length_m=4.5)
    assert poses[0].heading_rad == pytest.approx(poses[4].heading_rad)
    assert "heading_inherited_without_reliable_motion" in poses[0].quality_flags


def test_low_speed_samples_do_not_continue_a_pending_heading_change() -> None:
    points = [
        PoseSourcePoint(0.0, 0.0, 0.0, 2.0),
        PoseSourcePoint(1.0, 0.0, 1.0, 2.0),
        PoseSourcePoint(2.0, 0.0, 2.0, 2.0),
        PoseSourcePoint(3.0, 1.0, 2.0, 2.0),
        PoseSourcePoint(4.0, 2.0, 2.0, 0.1),
        PoseSourcePoint(5.0, 2.04, 2.01, 0.1),
        PoseSourcePoint(6.0, 2.02, 1.98, 0.1),
        PoseSourcePoint(7.0, 2.03, 2.00, 0.1),
    ]
    poses = canonical_vehicle_pose(points, class_id=2, length_m=4.5)
    assert poses[4].heading_rad == pytest.approx(poses[3].heading_rad)
    assert poses[7].heading_rad == pytest.approx(poses[3].heading_rad)
    assert "heading_inherited_without_reliable_motion" in poses[4].quality_flags


def test_vehicle_center_is_half_length_from_retained_anchor() -> None:
    points = [source(index, index, 2.0) for index in range(8)]
    poses = canonical_vehicle_pose(points, class_id=2, length_m=4.5)
    for point, pose in zip(points, poses):
        assert math.hypot(
            pose.center_x_m - point.bottom_center_x_m,
            pose.center_y_m - point.bottom_center_y_m,
        ) == pytest.approx(2.25)


def test_predicted_heading_is_bounded_by_time_and_distance() -> None:
    heading = bounded_predicted_heading(
        initial_heading_rad=0.0,
        path_heading_rad=math.pi,
        tau_seconds=0.001,
        distance_m=0.0001,
        class_id=2,
        length_m=4.5,
    )
    assert abs(math.degrees(heading)) < 0.05
