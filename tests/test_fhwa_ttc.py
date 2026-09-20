import math
import unittest
from dataclasses import replace

from fhwa_ttc import (
    TrackPoint,
    compute_ttc_samples,
    first_collision_time,
    group_ttc_events,
    make_vehicle_track,
    obb_overlap,
    Pose,
    samples_for_events,
    VehicleDimensions,
)
from metric_descriptions import ttc_description
from publish_fhwa_ttc import quality_flags_for_event, quality_flags_for_sample


def track(vehicle_id, class_id, coordinates, speed):
    return make_vehicle_track(
        vehicle_id,
        class_id,
        [
            TrackPoint(index, float(index), float(x), float(y), float(speed))
            for index, (x, y) in enumerate(coordinates)
        ],
    )


class FHWATTCTest(unittest.TestCase):
    def test_subframe_ttc_uses_each_videos_frame_interval(self):
        sample = {"ttc_seconds": 0.1}
        self.assertEqual(
            quality_flags_for_sample(sample, 1 / 3.75),
            ["ttc_below_video_frame_interval"],
        )
        self.assertEqual(quality_flags_for_sample(sample, 1 / 30), [])

    def test_subframe_description_does_not_claim_millisecond_certainty(self):
        description = ttc_description({
            "observation_time_seconds": 2537.333,
            "vehicle_1_id": 407,
            "vehicle_2_id": 420,
            "ttc_seconds": 0.001,
            "predicted_collision_x_m": 11.19,
            "predicted_collision_y_m": 57.62,
            "frame_interval_seconds": 1 / 3.75,
        })
        self.assertIn("低於本片每幀0.267秒", description)
        self.assertIn("實際碰撞須由影片複核", description)

    def test_event_boundary_uses_frame_interval_instead_of_fixed_threshold(self):
        event = {
            "minimum_ttc_seconds": 0.267,
            "sample_count": 2,
            "begin_time_seconds": 1.0,
            "end_time_seconds": 2.0,
            "encounter_type": "crossing_or_merging",
        }
        self.assertNotIn(
            "ttc_below_video_frame_interval",
            quality_flags_for_event(event, 1 / 3.75),
        )
        self.assertIn(
            "ttc_below_video_frame_interval",
            quality_flags_for_event(event | {"minimum_ttc_seconds": 0.266}, 1 / 3.75),
        )

    def test_sat_distinguishes_touching_and_separated_obbs(self):
        dimensions = VehicleDimensions(4.0, 2.0)
        self.assertTrue(obb_overlap(Pose(0, 0, 0), dimensions, Pose(4, 0, 0), dimensions))
        self.assertFalse(obb_overlap(Pose(0, 0, 0), dimensions, Pose(4.01, 0, 0), dimensions))

    def test_following_collision_time_and_position_are_derived_together(self):
        follower = track(1, 2, [(0, 0), (10, 0), (20, 0)], 10)
        leader = track(2, 2, [(10, 0), (15, 0), (20, 0)], 5)
        result = first_collision_time(follower, 0, leader, 0)
        self.assertIsNotNone(result)
        ttc, _, _, position = result
        self.assertAlmostEqual(ttc, 1.1, delta=0.002)
        self.assertAlmostEqual(position[0], 13.25, delta=0.02)
        self.assertAlmostEqual(position[1], 0.0, delta=0.02)

    def test_crossing_paths_without_simultaneous_body_occupancy_have_no_ttc(self):
        first = track(1, 2, [(-10, 0), (0, 0), (10, 0)], 5)
        second = track(2, 2, [(0, -30), (0, -20), (0, -10), (0, 0)], 5)
        self.assertIsNone(first_collision_time(first, 0, second, 0))

    def test_observed_overlap_is_qa_condition_not_zero_ttc(self):
        first = track(1, 2, [(0, 0), (5, 0), (10, 0)], 5)
        second = track(2, 2, [(1, 0), (6, 0), (11, 0)], 5)
        self.assertIsNone(first_collision_time(first, 0, second, 0))
        samples, counters = compute_ttc_samples([first, second])
        self.assertFalse(samples)
        self.assertEqual(counters["initial_body_overlap_qa_samples"], 3)
        self.assertEqual(counters["initial_body_overlap_qa_pairs"], 1)

    def test_crossing_collision_uses_oriented_bodies_not_path_intersection_alone(self):
        first = track(1, 2, [(-10, 0), (0, 0), (10, 0)], 10)
        second = track(2, 2, [(0, -10), (0, 0), (0, 10)], 10)
        result = first_collision_time(first, 0, second, 0)
        self.assertIsNotNone(result)
        ttc, _, _, position = result
        # Entry occurs when the two half-length/half-width extents first touch:
        # (10 - 2.25 - 0.9) / 10 = 0.685 seconds.
        self.assertAlmostEqual(ttc, 0.685, delta=0.002)
        self.assertLess(math.hypot(*position), 3.0)

    def test_stopped_path_jitter_cannot_create_instant_rotation_collision(self):
        first = make_vehicle_track(
            1,
            2,
            [
                TrackPoint(0, 0.0, 0.0, 0.0, 0.05, 0.0),
                TrackPoint(1, 1.0, 0.01, 0.0, 0.05, math.pi / 2.0),
            ],
        )
        second = make_vehicle_track(
            2,
            2,
            [
                TrackPoint(0, 0.0, 0.0, 2.1, 0.0, 0.0),
                TrackPoint(1, 1.0, 0.0, 2.1, 0.0, 0.0),
            ],
        )
        self.assertIsNone(first_collision_time(first, 0, second, 0))

    def test_sub_observation_ttc_is_interval_censored_before_publication(self):
        follower = track(1, 2, [(0, 0), (10, 0), (20, 0)], 10)
        leader = track(2, 2, [(5, 0), (10, 0), (15, 0)], 5)
        samples, _ = compute_ttc_samples(
            [follower, leader], reporting_resolution_seconds=0.267
        )
        first = samples[0]
        self.assertAlmostEqual(first.solver_ttc_seconds, 0.1, delta=0.002)
        self.assertEqual(first.ttc_seconds, 0.267)
        self.assertTrue(first.ttc_interval_censored)
        event = group_ttc_events(samples)[0]
        self.assertEqual(event.minimum_ttc_seconds, 0.267)
        self.assertTrue(event.ttc_interval_censored)

    def test_events_below_operational_resolution_can_be_removed_with_samples(self):
        follower = track(1, 2, [(0, 0), (10, 0), (20, 0)], 10)
        leader = track(2, 2, [(5, 0), (10, 0), (15, 0)], 5)
        samples, _ = compute_ttc_samples(
            [follower, leader], reporting_resolution_seconds=0.267
        )
        detected = group_ttc_events(samples)
        operational = [
            event for event in detected if event.solver_minimum_ttc_seconds >= 0.3
        ]
        self.assertEqual(operational, [])
        self.assertEqual(samples_for_events(samples, operational), [])

    def test_samples_are_aggregated_only_after_collision_prediction(self):
        first = track(1, 2, [(0, 0), (5, 0), (10, 0), (15, 0)], 5)
        second = track(2, 2, [(8, 0), (11, 0), (14, 0), (17, 0)], 3)
        samples, counters = compute_ttc_samples([first, second])
        events = group_ttc_events(samples, maximum_time_gap_seconds=1.1)
        self.assertEqual(counters["simultaneous_pairs"], 4)
        self.assertTrue(samples)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].sample_count, len(samples))
        self.assertEqual(events[0].minimum_ttc_seconds, min(row.ttc_seconds for row in samples))

    def test_one_pair_interaction_survives_temporary_missing_ttc_samples(self):
        first = track(1, 2, [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0)], 1)
        second = track(2, 2, [(6, 0), (6.5, 0), (7, 0), (7.5, 0), (8, 0), (8.5, 0)], 0.5)
        samples, _ = compute_ttc_samples([first, second])
        separated_samples = [
            replace(samples[0], frame_number=0, observation_time_seconds=0.0),
            replace(samples[0], frame_number=5, observation_time_seconds=5.0),
        ]
        self.assertEqual(
            len(
                group_ttc_events(
                    separated_samples, maximum_time_gap_seconds=1.1
                )
            ),
            2,
        )
        self.assertEqual(
            len(
                group_ttc_events(
                    separated_samples,
                    tracks=[first, second],
                    maximum_time_gap_seconds=1.1,
                )
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main()
