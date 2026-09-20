import math
import unittest
from unittest.mock import Mock
from uuid import uuid4

import pytest

from fhwa_drac import METHOD, minimum_deceleration, pose_after_braking, travel_distance
from fhwa_ttc import TrackPoint, make_vehicle_track
from metric_descriptions import drac_description, format_video_time
from publish_fhwa_drac import publish


def straight_track(vehicle_id: int, start_x: float):
    return make_vehicle_track(
        vehicle_id, 2,
        (TrackPoint(0, 0.0, start_x, 0.0, 0.0),
         TrackPoint(40, 10.0, start_x + 30.0, 0.0, 0.0)),
    )


class VideoPathDRACUnitTests(unittest.TestCase):
    def test_constant_deceleration_distance_stops(self):
        self.assertAlmostEqual(travel_distance(10.0, 2.0, 2.0), 16.0)
        self.assertAlmostEqual(travel_distance(10.0, 2.0, 20.0), 25.0)

    def test_following_required_deceleration_matches_physical_gap_case(self):
        leader = straight_track(1, 0.0)
        follower = straight_track(2, -10.0)
        required = minimum_deceleration(
            follower, 0, 3.0, leader, 0, 1.0,
            braking_is_first=False, horizon_seconds=8.0,
            scan_step_seconds=0.005, acceleration_tolerance_mps2=0.001,
        )
        self.assertIsNotNone(required)
        self.assertAlmostEqual(required, (3.0 - 1.0) ** 2 / (2 * 5.5), delta=0.015)

    def test_separating_pair_requires_zero(self):
        leader = straight_track(1, 0.0)
        follower = straight_track(2, -10.0)
        required = minimum_deceleration(
            follower, 0, 1.0, leader, 0, 3.0,
            braking_is_first=False, horizon_seconds=5.0,
        )
        self.assertEqual(required, 0.0)

    def test_future_pose_heading_is_bounded_by_physical_yaw_rate(self):
        turning = make_vehicle_track(
            1,
            2,
            (
                TrackPoint(0, 0.0, 0.0, 0.0, 10.0, 0.0),
                TrackPoint(1, 1.0, 0.0, 10.0, 10.0, math.pi / 2.0),
            ),
        )
        pose = pose_after_braking(turning, 0, 10.0, 0.0, 0.01)
        self.assertIsNotNone(pose)
        self.assertLessEqual(abs(pose.heading_rad), math.radians(0.45) + 1e-12)

    def test_physical_time_and_fixed_templates(self):
        self.assertEqual(format_video_time(2469.867), "00:41:09.867")
        rows = [
            {
                "applicability": "computed", "maximum_time_seconds": 2469.867,
                "source_ttc_seconds": 0.674, "reacting_vehicle_id": 302,
                "reacting_speed_mps": 5.345, "maximum_drac_mps2": 571.381,
            },
            {
                "applicability": "computed", "maximum_time_seconds": 2469.867,
                "source_ttc_seconds": 0.265487,
                "source_ttc_resolution_seconds": 0.265487,
                "source_ttc_interval_censored": True,
                "reacting_vehicle_id": 302, "reacting_speed_mps": 5.345,
                "maximum_drac_mps2": 571.381,
            },
            {"applicability": "no_deceleration_required", "maximum_time_seconds": 2469.867},
            {"applicability": "insufficient_geometry", "maximum_time_seconds": 2469.867},
        ]
        for row in rows:
            description = drac_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)
            self.assertIn("物理時間", description)
        self.assertIn("小於0.265秒的觀測區間", drac_description(rows[1]))


def test_publisher_rejects_nonphysical_input(tmp_path):
    result_dir = tmp_path / "drac"
    result_dir.mkdir()
    (result_dir / "summary.json").write_text(
        '{"method":"' + METHOD + '","event_count":0,"sample_count":0,'
        '"parameters":{"track_adapter":'
        '{"input_adapter":"postgres_normalized_track_sample_csv_v1"}}}',
        encoding="utf-8",
    )
    (result_dir / "results.json").write_text("[]", encoding="utf-8")
    (result_dir / "samples.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="persisted physical vehicle-pose lineage"):
        publish(Mock(), uuid4(), result_dir)


if __name__ == "__main__":
    unittest.main()
