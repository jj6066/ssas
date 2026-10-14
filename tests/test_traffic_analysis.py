import unittest
from uuid import uuid4

from traffic_analysis import (
    DIRECTION_DOWN,
    DIRECTION_INCREASING,
    DIRECTION_UP,
    Line,
    Sample,
    acceleration_events,
    aggregate_trip_speeds,
    build_analysis,
    direction_for,
    interval_rows,
    line_crossings,
    running_time_seconds,
    stable_lane_changes,
    stop_episode_rows,
    stop_metrics,
)


def sample(frame, *, vehicle=1, class_id=2, x=0.0, y=0.0, speed=4.0, acceleration=0.0, direction=None):
    return Sample(
        vehicle_id=vehicle,
        class_id=class_id,
        frame=frame,
        time=frame * 0.25,
        x=x,
        y=y,
        speed=speed,
        acceleration=acceleration,
        speed_valid=True,
        acceleration_valid=True,
        direction=direction,
    )


class TrafficAnalysisTest(unittest.TestCase):
    def test_running_time_keeps_derivative_invalid_edge_exposure(self):
        self.assertAlmostEqual(running_time_seconds(3.75, 2.82, 0.0), 3.75)
        self.assertAlmostEqual(running_time_seconds(10.0, 6.0, 2.0), 8.0)

    def test_primary_speed_is_space_mean_not_vehicle_arithmetic_mean(self):
        rows = [
            {
                "eligible_for_speed": True,
                "reference_distance": 100.0,
                "travel_time": 10.0,
                "travel_speed": 10.0,
            },
            {
                "eligible_for_speed": True,
                "reference_distance": 100.0,
                "travel_time": 20.0,
                "travel_speed": 5.0,
            },
        ]
        result = aggregate_trip_speeds(rows)
        self.assertAlmostEqual(result["mean"], 200.0 / 30.0)
        self.assertAlmostEqual(result["arithmetic_mean"], 7.5)

    def test_long_continuous_dwell_is_classified_non_traffic(self):
        samples = [sample(frame, y=5.0, speed=0.0) for frame in range(13)]
        rows = stop_episode_rows(
            samples,
            start_time=0.0,
            end_time=3.0,
            stop_speed_mps=0.5,
            minimum_stop_seconds=0.5,
            maximum_gap_seconds=0.5,
            non_traffic_dwell_minimum_seconds=2.0,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["classification"], "long_dwell_non_traffic")
        self.assertFalse(rows[0]["included_in_travel_speed"])

    def test_signal_stop_below_long_dwell_threshold_is_retained(self):
        samples = [sample(frame, y=5.0, speed=0.0) for frame in range(13)]
        rows = stop_episode_rows(
            samples,
            start_time=0.0,
            end_time=3.0,
            stop_speed_mps=0.5,
            minimum_stop_seconds=0.5,
            maximum_gap_seconds=0.5,
            non_traffic_dwell_minimum_seconds=10.0,
        )
        self.assertEqual(rows[0]["classification"], "traffic_control_or_congestion")
        self.assertTrue(rows[0]["included_in_travel_speed"])

    def test_consecutive_hard_braking_samples_are_one_event(self):
        samples = [
            sample(frame, y=float(frame), acceleration=-3.5 if 2 <= frame <= 5 else 0.0)
            for frame in range(8)
        ]
        events = acceleration_events(
            samples,
            threshold=-3.0,
            braking=True,
            maximum_gap_seconds=0.5,
            minimum_duration_seconds=0.5,
        )
        self.assertEqual(len(events), 1)
        self.assertEqual([row.frame for row in events[0]], [2, 3, 4, 5])

    def test_lane_boundary_jitter_is_not_counted_as_lane_change(self):
        dominant, changes = stable_lane_changes(
            [(0.0, "lane_1"), (0.5, "lane_1"), (1.0, "lane_1"),
             (1.25, "lane_2"), (1.5, "lane_1"), (2.0, "lane_1"),
             (2.5, "lane_3"), (3.0, "lane_3"), (3.5, "lane_3")],
            minimum_duration_seconds=0.75,
        )
        self.assertEqual(dominant, "lane_1")
        self.assertEqual(changes, 1)

    def test_stop_go_requires_sustained_stop_and_resume(self):
        speeds = [4.0, 1.0, 0.2, 0.1, 0.1, 0.1, 0.1, 4.0, 4.0]
        samples = [sample(frame, y=float(frame), speed=speed) for frame, speed in enumerate(speeds)]
        moving, stopped, stops, stop_go = stop_metrics(
            samples,
            stop_speed_mps=0.5,
            resume_speed_mps=1.0,
            minimum_stop_seconds=0.75,
            maximum_gap_seconds=0.5,
            minimum_resume_seconds=0.25,
        )
        self.assertGreater(moving, 0)
        self.assertGreater(stopped, 0)
        self.assertEqual(stops, 1)
        self.assertEqual(stop_go, 1)

    def test_track_ending_stopped_is_not_stop_and_go(self):
        speeds = [4.0, 2.0, 0.2, 0.1, 0.1, 0.1]
        samples = [sample(frame, y=float(frame), speed=speed) for frame, speed in enumerate(speeds)]
        _, stopped, stops, stop_go = stop_metrics(
            samples,
            stop_speed_mps=0.5,
            resume_speed_mps=1.0,
            minimum_stop_seconds=0.5,
            maximum_gap_seconds=0.5,
            minimum_resume_seconds=0.5,
        )
        self.assertGreater(stopped, 0)
        self.assertEqual(stops, 1)
        self.assertEqual(stop_go, 0)

    def test_resume_must_be_sustained_to_count_stop_and_go(self):
        speeds = [0.1, 0.1, 0.1, 2.0, 0.1, 0.1]
        samples = [sample(frame, y=float(frame), speed=speed) for frame, speed in enumerate(speeds)]
        *_, stop_go = stop_metrics(
            samples,
            stop_speed_mps=0.5,
            resume_speed_mps=1.0,
            minimum_stop_seconds=0.5,
            maximum_gap_seconds=0.5,
            minimum_resume_seconds=0.5,
        )
        self.assertEqual(stop_go, 0)

    def test_direction_uses_calibration_bottom_to_top_axis(self):
        upward = [sample(0, y=10.0), sample(1, y=9.9)]
        downward = [sample(0, y=2.0), sample(1, y=2.1)]
        self.assertEqual(direction_for(upward), DIRECTION_UP)
        self.assertEqual(direction_for(downward), DIRECTION_DOWN)

    def test_counting_line_crossing_is_formal_volume(self):
        line = Line(uuid4(), "count", "counting", "both", ((-2.0, 5.0), (2.0, 5.0)))
        samples = [sample(frame, x=0.0, y=float(frame)) for frame in range(10)]
        crossings = line_crossings(samples, [line], DIRECTION_INCREASING)
        self.assertEqual(len(crossings), 1)
        self.assertEqual(crossings[0].line_type, "counting")

    def test_crossing_time_is_linearly_interpolated(self):
        line = Line(uuid4(), "count", "counting", "both", ((-2.0, 2.0), (2.0, 2.0)))
        samples = [sample(0, x=0.0, y=0.0), sample(4, x=0.0, y=10.0)]
        crossings = line_crossings(samples, [line], DIRECTION_INCREASING)
        self.assertEqual(len(crossings), 1)
        self.assertAlmostEqual(crossings[0].time, 0.2)

    def test_track_count_is_not_volume_without_counting_line(self):
        samples = {
            1: [sample(frame, vehicle=1, class_id=2, x=0, y=float(frame), direction=1) for frame in range(8)],
            2: [sample(frame, vehicle=2, class_id=7, x=5, y=float(8 - frame), direction=0) for frame in range(8)],
        }
        parameters = {
            "stop_speed_mps": 0.5,
            "resume_speed_mps": 1.0,
            "stop_maximum_gap_seconds": 0.75,
            "minimum_resume_seconds": 0.5,
            "event_maximum_gap_seconds": 0.75,
            "event_minimum_duration_seconds": 0.5,
            "minimum_stop_seconds": 2.0,
            "lane_change_minimum_duration_seconds": 1.0,
            "hard_braking_threshold_mps2": -3.0,
            "hard_acceleration_threshold_mps2": 3.0,
            "hard_braking_class_overrides_mps2": {},
            "hard_acceleration_class_overrides_mps2": {},
            "spatial_cell_size_m": 5.0,
            "free_flow_travel_time_seconds": None,
        }
        result = build_analysis(
            {
                "road_type": "road_section",
                "road_length_m": 20.0,
            }, None, [], samples, {}, [], [], parameters
        )
        self.assertEqual(result["summary"]["volume"]["track_count"], 2)
        self.assertIsNone(result["summary"]["volume"]["crossing_count"])
        self.assertFalse(result["availability"]["formal_volume"])
        self.assertEqual(result["summary"]["volume"]["effective_count"], 2)
        self.assertEqual(
            result["summary"]["running_space_mean_speed"]["method"],
            "pooled_running_path_distance_over_running_time",
        )
        self.assertGreater(result["summary"]["speed_mps"]["mean"], 0)
        self.assertEqual(result["summary"]["classes"][0]["count"], 1)
        self.assertGreater(result["summary"]["spatial"]["cell_count"], 0)
        intervals = interval_rows(result, samples)
        global_rows = [row for row in intervals if row[3:6] == (None, None, None)]
        class_rows = [row for row in intervals if row[4] is not None]
        self.assertTrue(global_rows)
        self.assertTrue(class_rows)
        self.assertTrue(all(row[7] is None for row in global_rows))


if __name__ == "__main__":
    unittest.main()
