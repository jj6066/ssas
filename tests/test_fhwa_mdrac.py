import math
import unittest
from unittest.mock import Mock
from uuid import uuid4

import pytest

from fhwa_mdrac import (
    METHOD,
    calculate_sample,
    delayed_pose,
    delayed_travel_distance,
    minimum_delayed_deceleration,
)
from fhwa_ttc import TrackPoint, make_vehicle_track
from metric_descriptions import mdrac_description
from publish_fhwa_mdrac import publish


def straight_track(vehicle_id: int, start_x: float):
    return make_vehicle_track(
        vehicle_id,
        2,
        (
            TrackPoint(0, 0.0, start_x, 0.0, 0.0),
            TrackPoint(40, 10.0, start_x + 30.0, 0.0, 0.0),
        ),
    )


class VideoPathMDRACUnitTests(unittest.TestCase):
    def test_reaction_distance_precedes_braking_distance(self):
        self.assertAlmostEqual(delayed_travel_distance(10.0, 2.0, 0.5, 1.0), 5.0)
        self.assertAlmostEqual(delayed_travel_distance(10.0, 2.0, 3.0, 1.0), 26.0)
        self.assertAlmostEqual(delayed_travel_distance(10.0, 2.0, 20.0, 1.0), 35.0)

    def test_delayed_following_deceleration_exceeds_immediate_case(self):
        leader = straight_track(1, 0.0)
        follower = straight_track(2, -10.0)
        required = minimum_delayed_deceleration(
            follower,
            0,
            3.0,
            leader,
            0,
            1.0,
            braking_is_first=False,
            reaction_time_seconds=1.0,
            horizon_seconds=8.0,
            scan_step_seconds=0.005,
            acceleration_tolerance_mps2=0.001,
        )
        self.assertIsNotNone(required)
        self.assertAlmostEqual(required, 4.0 / (2.0 * 3.5), delta=0.025)

    def test_delayed_future_pose_heading_is_bounded_by_physical_yaw_rate(self):
        turning = make_vehicle_track(
            1,
            2,
            (
                TrackPoint(0, 0.0, 0.0, 0.0, 10.0, 0.0),
                TrackPoint(1, 1.0, 0.0, 10.0, 10.0, math.pi / 2.0),
            ),
        )
        pose = delayed_pose(turning, 0, 10.0, 0.0, 0.01, 1.0)
        self.assertIsNotNone(pose)
        self.assertLessEqual(abs(pose.heading_rad), math.radians(0.45) + 1e-12)

    def test_ttc_at_reaction_time_is_null(self):
        source = {
            "vehicle_1_id": 1,
            "vehicle_2_id": 2,
            "frame_number": 0,
            "observation_time_seconds": 2.0,
            "ttc_seconds": 1.0,
            "solver_ttc_seconds": 0.8,
            "ttc_resolution_seconds": 1.0,
            "ttc_interval_censored": True,
            "vehicle_1_speed_mps": 1.0,
            "vehicle_2_speed_mps": 3.0,
        }
        sample = calculate_sample(
            source,
            {"drac_mps2": 0.4, "applicability": "computed"},
            "1:2:0:0:0",
            {},
        )
        self.assertIsNone(sample.mdrac_mps2)
        self.assertEqual(sample.applicability, "collision_before_reaction_complete")
        self.assertIn("source_ttc_interval_censored", sample.quality_flags)

    def test_unavailable_immediate_drac_prevents_delayed_finite_value(self):
        source = {
            "vehicle_1_id": 1,
            "vehicle_2_id": 2,
            "frame_number": 0,
            "observation_time_seconds": 2.0,
            "ttc_seconds": 1.2,
            "solver_ttc_seconds": 1.2,
            "ttc_resolution_seconds": 0.25,
            "ttc_interval_censored": False,
            "vehicle_1_speed_mps": 1.0,
            "vehicle_2_speed_mps": 3.0,
        }
        sample = calculate_sample(
            source,
            {"drac_mps2": None, "applicability": "no_feasible_single_vehicle_deceleration"},
            "1:2:0:0:0",
            {},
        )
        self.assertIsNone(sample.mdrac_mps2)
        self.assertEqual(sample.applicability, "source_immediate_drac_unavailable")

    def test_description_templates_use_video_time_and_fit_limit(self):
        rows = [
            {
                "applicability": "computed_finite_maximum",
                "maximum_time_seconds": 2469.867,
                "source_ttc_seconds": 1.25,
                "reacting_vehicle_id": 302,
                "reacting_speed_mps": 5.345,
                "maximum_mdrac_mps2": 20.5,
                "undefined_sample_count": 3,
            },
            {
                "applicability": "no_deceleration_required",
                "maximum_time_seconds": 2469.867,
            },
            {
                "applicability": "collision_before_reaction_complete",
                "maximum_time_seconds": 2469.867,
                "source_ttc_seconds": 0.265487,
                "source_ttc_resolution_seconds": 0.265487,
                "source_ttc_interval_censored": True,
            },
            {
                "applicability": "no_feasible_delayed_deceleration",
                "maximum_time_seconds": 2469.867,
            },
        ]
        for row in rows:
            description = mdrac_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)
            self.assertIn("物理時間", description)
        self.assertIn("小於0.265秒的觀測區間", mdrac_description(rows[2]))


def test_publisher_rejects_nonphysical_input(tmp_path):
    result_dir = tmp_path / "mdrac"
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
