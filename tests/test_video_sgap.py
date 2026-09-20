import math
import unittest

from fhwa_ttc import Pose, TrackPoint, VehicleDimensions, make_vehicle_track
from metric_descriptions import sgap_description
from video_sgap import (
    calculate_event,
    interval_censor_sgap,
    longitudinal_bumper_gap,
    obb_boundary_clearance,
)


class VideoOBBSGAPUnitTests(unittest.TestCase):
    def test_longitudinal_gap_requires_same_direction_and_lateral_overlap(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        gap, follower, lateral_overlap, heading_difference, applicability = longitudinal_bumper_gap(
            Pose(0.0, 0.0, 0.0), dimensions, Pose(6.0, 0.0, 0.0), dimensions
        )
        self.assertAlmostEqual(gap, 2.0)
        self.assertEqual(follower, 1)
        self.assertGreater(lateral_overlap, 0)
        self.assertAlmostEqual(heading_difference, 0.0)
        self.assertEqual(applicability, "computed")

        crossing = longitudinal_bumper_gap(
            Pose(0.0, 0.0, 0.0), dimensions,
            Pose(6.0, 0.0, math.pi / 2.0), dimensions,
        )
        self.assertIsNone(crossing[0])
        self.assertEqual(crossing[-1], "not_same_direction")

        adjacent = longitudinal_bumper_gap(
            Pose(0.0, 0.0, 0.0), dimensions,
            Pose(6.0, 4.0, 0.0), dimensions,
        )
        self.assertIsNone(adjacent[0])
        self.assertEqual(adjacent[-1], "no_shared_longitudinal_corridor")

    def test_observed_body_overlap_is_not_reported_as_zero_gap(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        gap = longitudinal_bumper_gap(
            Pose(0.0, 0.0, 0.0),
            dimensions,
            Pose(3.0, 0.0, 0.0),
            dimensions,
        )
        self.assertIsNone(gap[0])
        self.assertIsNone(gap[1])
        self.assertEqual(gap[-1], "observed_obb_overlap")

    def test_sub_pixel_gap_is_interval_censored(self):
        self.assertEqual(interval_censor_sgap(0.0005, 0.03), (0.03, True))
        self.assertEqual(interval_censor_sgap(0.3, 0.03), (0.3, False))
        self.assertEqual(interval_censor_sgap(None, 0.03), (None, False))

    def test_any_observed_obb_overlap_invalidates_the_event_sgap(self):
        first = make_vehicle_track(
            1,
            2,
            [
                TrackPoint(1, 0.0, 0.0, 0.0, 1.0, 0.0),
                TrackPoint(2, 1.0, 1.0, 0.0, 1.0, 0.0),
            ],
        )
        second = make_vehicle_track(
            2,
            2,
            [
                TrackPoint(1, 0.0, 5.0, 0.0, 0.0, 0.0),
                TrackPoint(2, 1.0, 4.0, 0.0, 0.0, 0.0),
            ],
        )
        result, samples = calculate_event(
            {
                "vehicle_1_id": 1,
                "vehicle_2_id": 2,
                "begin_frame": 1,
                "critical_frame": 2,
                "end_frame": 2,
                "encounter_type": "following_or_lane_change",
            },
            {1: first, 2: second},
            {1: {1: 0, 2: 1}, 2: {1: 0, 2: 1}},
            spatial_resolution_m=0.03,
        )
        self.assertIsNone(result.minimum_sgap_m)
        self.assertEqual(
            result.applicability,
            "not_applicable_observed_obb_overlap",
        )
        self.assertTrue(all(sample.sgap_m is None for sample in samples))

    def test_aligned_rectangles_return_bumper_clearance(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        distance, first, second = obb_boundary_clearance(
            Pose(0.0, 0.0, 0.0),
            dimensions,
            Pose(6.0, 0.0, 0.0),
            dimensions,
        )
        self.assertAlmostEqual(distance, 2.0)
        self.assertAlmostEqual(math.dist(first, second), distance)

    def test_crossing_rectangles_use_shortest_boundary_distance(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        distance, first, second = obb_boundary_clearance(
            Pose(0.0, 0.0, 0.0),
            dimensions,
            Pose(4.0, 4.0, math.pi / 2.0),
            dimensions,
        )
        self.assertAlmostEqual(distance, math.sqrt(2.0))
        self.assertAlmostEqual(math.dist(first, second), distance)

    def test_touching_or_overlapping_rectangles_return_zero(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        for second_x in (4.0, 3.0):
            distance, first, second = obb_boundary_clearance(
                Pose(0.0, 0.0, 0.0),
                dimensions,
                Pose(second_x, 0.0, 0.0),
                dimensions,
            )
            self.assertEqual(distance, 0.0)
            self.assertEqual(first, second)

    def test_descriptions_use_physical_time_and_fit_limit(self):
        rows = [
            {
                "minimum_sgap_m": 0.246,
                "minimum_time_seconds": 2519.2,
                "vehicle_1_id": 402,
                "vehicle_2_id": 420,
                "calculation_inputs": {"selected_sample": {"follower_vehicle_id": 402, "leader_vehicle_id": 420}},
            },
            {
                "minimum_sgap_m": 0.0,
                "minimum_time_seconds": 2519.2,
                "vehicle_1_id": 402,
                "vehicle_2_id": 420,
                "calculation_inputs": {"selected_sample": {"follower_vehicle_id": 402, "leader_vehicle_id": 420}},
            },
            {
                "minimum_sgap_m": None,
                "minimum_time_seconds": None,
                "vehicle_1_id": 402,
                "vehicle_2_id": 420,
                "calculation_inputs": {},
            },
            {
                "minimum_sgap_m": 0.03,
                "raw_minimum_sgap_m": 0.0005,
                "minimum_time_seconds": 2519.2,
                "sgap_resolution_m": 0.03,
                "sgap_interval_censored": True,
                "vehicle_1_id": 402,
                "vehicle_2_id": 420,
                "calculation_inputs": {"selected_sample": {"follower_vehicle_id": 402, "leader_vehicle_id": 420}},
            },
        ]
        for row in rows:
            description = sgap_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)
            if row["minimum_sgap_m"] is not None:
                self.assertIn("物理時間", description)


if __name__ == "__main__":
    unittest.main()
