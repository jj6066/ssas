import math
import unittest

from fhwa_ppet import calculate_sample, projected_occupancy_interval, projected_pose
from fhwa_ttc import TrackPoint, make_vehicle_track
from metric_descriptions import ppet_description


def straight_track(vehicle_id: int, start_x: float):
    return make_vehicle_track(
        vehicle_id,
        2,
        (
            TrackPoint(0, 0.0, start_x, 0.0, 1.0),
            TrackPoint(60, 15.0, start_x + 15.0, 0.0, 1.0),
        ),
    )


class FHWAStylePPETTests(unittest.TestCase):
    def test_projected_pose_bounds_future_yaw(self):
        turning = make_vehicle_track(
            1,
            2,
            (
                TrackPoint(0, 0.0, 0.0, 0.0, 10.0, 0.0),
                TrackPoint(1, 1.0, 1.0, 0.0, 10.0, math.pi / 2),
            ),
        )
        pose = projected_pose(turning, 0, 10.0, 0.1)
        self.assertIsNotNone(pose)
        self.assertLessEqual(pose.heading_rad, math.radians(4.5) + 1e-12)

    def test_projected_occupancy_uses_full_obb(self):
        interval = projected_occupancy_interval(
            straight_track(1, -5.0), 0, 1.0, (0.0, 0.0),
            maximum_horizon_seconds=10.0,
        )
        self.assertIsNotNone(interval)
        self.assertAlmostEqual(interval.entry_tau_seconds, 2.75, delta=0.002)
        self.assertAlmostEqual(interval.exit_tau_seconds, 7.25, delta=0.002)

    def test_sample_positive_ppet(self):
        sample = calculate_sample(
            event_key="1:2:0:0:0", frame_number=0, time_seconds=0.0,
            first_track=straight_track(1, -5.0), first_index=0,
            second_track=straight_track(2, -10.0), second_index=0,
            point=(0.0, 0.0), minimum_speed_mps=0.5,
            maximum_horizon_seconds=15.0, maximum_ppet_seconds=5.0,
            scan_step_seconds=0.01, time_tolerance_seconds=0.001,
        )
        self.assertIsNotNone(sample)
        self.assertAlmostEqual(sample.ppet_seconds, 0.5, delta=0.003)
        self.assertFalse(sample.occupancy_overlap)

    def test_sample_overlap_is_zero(self):
        sample = calculate_sample(
            event_key="1:2:0:0:0", frame_number=0, time_seconds=0.0,
            first_track=straight_track(1, -5.0), first_index=0,
            second_track=straight_track(2, -8.0), second_index=0,
            point=(0.0, 0.0), minimum_speed_mps=0.5,
            maximum_horizon_seconds=15.0, maximum_ppet_seconds=5.0,
            scan_step_seconds=0.01, time_tolerance_seconds=0.001,
        )
        self.assertEqual(sample.ppet_seconds, 0.0)
        self.assertTrue(sample.occupancy_overlap)

    def test_sample_retains_raw_sub_observation_value_and_marks_censoring(self):
        sample = calculate_sample(
            event_key="1:2:0:0:0", frame_number=0, time_seconds=0.0,
            first_track=straight_track(1, -5.0), first_index=0,
            second_track=straight_track(2, -9.6), second_index=0,
            point=(0.0, 0.0), minimum_speed_mps=0.5,
            maximum_horizon_seconds=15.0, maximum_ppet_seconds=5.0,
            scan_step_seconds=0.01, time_tolerance_seconds=0.001,
            ppet_resolution_seconds=0.25,
        )
        self.assertIsNotNone(sample)
        self.assertAlmostEqual(sample.raw_ppet_seconds, 0.1, delta=0.003)
        self.assertEqual(sample.ppet_seconds, sample.raw_ppet_seconds)
        self.assertTrue(sample.ppet_interval_censored)
        self.assertIn("ppet_interval_censored", sample.quality_flags)

    def test_stationary_obb_already_on_contact_point_is_predictable(self):
        stopped = make_vehicle_track(
            1, 2,
            (TrackPoint(0, 0.0, 0.0, 0.0, 0.0), TrackPoint(60, 15.0, 0.0, 0.0, 0.0)),
        )
        sample = calculate_sample(
            event_key="1:2:0:0:0", frame_number=0, time_seconds=0.0,
            first_track=stopped, first_index=0,
            second_track=straight_track(2, -5.0), second_index=0,
            point=(0.0, 0.0), minimum_speed_mps=0.5,
            maximum_horizon_seconds=10.0, maximum_ppet_seconds=5.0,
            scan_step_seconds=0.01, time_tolerance_seconds=0.001,
        )
        self.assertIsNotNone(sample)
        self.assertEqual(sample.ppet_seconds, 0.0)
        self.assertTrue(sample.occupancy_overlap)

    def test_description_limit(self):
        rows = [
            {"applicability": "geometry_invalid", "minimum_frame_number": None},
            {"applicability": "insufficient_prediction", "minimum_frame_number": None},
            {
                "applicability": "predicted_occupancy_overlap",
                "minimum_frame_number": 12345,
                "minimum_ppet_time_seconds": 1234.0,
                "minimum_predicted_first_vehicle_id": 1,
                "minimum_predicted_subsequent_vehicle_id": 2,
            },
            {
                "applicability": "computed", "minimum_frame_number": 12345,
                "minimum_ppet_time_seconds": 1234.0,
                "minimum_predicted_first_vehicle_id": 1,
                "minimum_predicted_subsequent_vehicle_id": 2,
                "minimum_first_predicted_clearance_time_seconds": 1234.567,
                "minimum_subsequent_predicted_arrival_time_seconds": 1235.678,
                "minimum_ppet_seconds": 1.111,
            },
            {
                "applicability": "computed", "minimum_frame_number": 12345,
                "minimum_ppet_time_seconds": 1234.0,
                "minimum_predicted_first_vehicle_id": 1,
                "minimum_predicted_subsequent_vehicle_id": 2,
                "minimum_ppet_seconds": 0.25,
                "ppet_resolution_seconds": 0.25,
                "ppet_interval_censored": True,
            },
        ]
        for row in rows:
            description = ppet_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)


if __name__ == "__main__":
    unittest.main()
