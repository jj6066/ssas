import math
import unittest

from fhwa_pet import (
    calculate_event_pet,
    occupancy_intervals,
    point_in_obb,
    pose_at_time,
)
from fhwa_ttc import TrackPoint, make_vehicle_track


def track(vehicle_id, start_time, end_time, y=0.0):
    duration = end_time - start_time
    return make_vehicle_track(
        vehicle_id,
        2,
        [
            TrackPoint(index, start_time + duration * index / 4.0, 2.5 * index, y, 5.0)
            for index in range(5)
        ],
    )


def source_event():
    return {
        "vehicle_1_id": 1,
        "vehicle_2_id": 2,
        "begin_frame": 0,
        "critical_frame": 0,
        "end_frame": 0,
        "encounter_type": "following_or_lane_change",
        "sample_count": 1,
    }


def source_sample(y=0.0):
    row = {
        "vehicle_1_id": 1,
        "vehicle_2_id": 2,
        "frame_number": 0,
        "observation_time_seconds": 0.0,
        "ttc_seconds": 1.0,
        "predicted_collision_time_seconds": 1.0,
        "predicted_collision_x_m": 5.0,
        "predicted_collision_y_m": y,
    }
    for index in (1, 2):
        row.update(
            {
                f"vehicle_{index}_id": index,
                f"vehicle_{index}_class_id": 2,
                f"vehicle_{index}_length_m": 4.5,
                f"vehicle_{index}_width_m": 1.8,
                f"vehicle_{index}_speed_mps": 5.0,
                f"vehicle_{index}_heading_rad": 0.0,
            }
        )
    return row


class FHWAPETTests(unittest.TestCase):
    def test_pose_and_point_occupancy_use_oriented_body(self):
        value = track(1, 0.0, 2.0)
        pose = pose_at_time(value, 1.0)
        self.assertIsNotNone(pose)
        self.assertTrue(point_in_obb((5.0, 0.8), pose, value))
        self.assertFalse(point_in_obb((5.0, 1.0), pose, value))

    def test_occupancy_interval_has_interpolated_entry_and_exit(self):
        intervals = occupancy_intervals(
            track(1, 0.0, 2.0), (5.0, 0.0), start_time_seconds=0.0
        )
        self.assertEqual(len(intervals), 1)
        self.assertTrue(math.isclose(intervals[0].entry_time_seconds, 0.55, abs_tol=0.002))
        self.assertTrue(math.isclose(intervals[0].exit_time_seconds, 1.45, abs_tol=0.002))

    def test_occupancy_search_respects_pet_horizon(self):
        intervals = occupancy_intervals(
            track(1, 10.0, 12.0),
            (5.0, 0.0),
            start_time_seconds=0.0,
            end_time_seconds=5.0,
        )
        self.assertEqual(intervals, [])

    def test_pet_is_gap_between_first_exit_and_second_entry(self):
        result = calculate_event_pet(
            source_event(),
            [source_sample()],
            {1: track(1, 0.0, 2.0), 2: track(2, 2.0, 4.0)},
        )
        self.assertEqual(result.applicability, "computed")
        self.assertTrue(math.isclose(result.pet_seconds, 1.1, abs_tol=0.003))
        self.assertEqual(result.encroaching_vehicle_id, 1)
        self.assertEqual(result.subsequent_vehicle_id, 2)
        self.assertLessEqual(len(result.calculation_description), 150)
        self.assertLessEqual(len(result.ttc_calculation_description), 150)
        self.assertNotIn("影格", result.calculation_description)
        self.assertNotIn("影格", result.ttc_calculation_description)
        self.assertIsNone(result.path_separation_m)
        self.assertIn(
            "pet_validity_independent_of_observed_conflict_point",
            result.quality_flags,
        )

    def test_overlapping_observed_occupancy_is_zero_pet(self):
        result = calculate_event_pet(
            source_event(),
            [source_sample()],
            {1: track(1, 0.0, 2.0), 2: track(2, 0.5, 2.5)},
        )
        self.assertEqual(result.applicability, "overlapping_occupancy")
        self.assertEqual(result.pet_seconds, 0.0)
        self.assertEqual(result.raw_pet_seconds, 0.0)
        self.assertFalse(result.pet_interval_censored)

    def test_no_shared_observed_occupancy_is_null_pet(self):
        result = calculate_event_pet(
            source_event(),
            [source_sample(y=4.0)],
            {1: track(1, 0.0, 2.0), 2: track(2, 2.0, 4.0)},
        )
        self.assertEqual(result.applicability, "geometry_invalid")
        self.assertIsNone(result.pet_seconds)
        self.assertLessEqual(len(result.calculation_description), 150)

    def test_sub_observation_pet_is_interval_censored(self):
        result = calculate_event_pet(
            source_event(),
            [source_sample()],
            {1: track(1, 0.0, 2.0), 2: track(2, 1.6, 3.6)},
            pet_resolution_seconds=0.8,
        )
        self.assertEqual(result.applicability, "computed")
        self.assertTrue(math.isclose(result.raw_pet_seconds, 0.7, abs_tol=0.003))
        self.assertEqual(result.pet_seconds, 0.8)
        self.assertTrue(result.pet_interval_censored)
        self.assertIn("不宣稱毫秒精度", result.calculation_description)


if __name__ == "__main__":
    unittest.main()
