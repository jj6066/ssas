import unittest

from running_space_mean_speed import (
    calculate_running_space_mean_speed,
    validate_parameters,
)


PARAMETERS = {
    "stop_speed_mps": 0.2,
    "minimum_stop_seconds": 1.0,
    "resume_speed_mps": 0.5,
    "minimum_resume_seconds": 1.0,
    "smoothing_window_seconds": 2.0,
    "maximum_observation_gap_seconds": 1.5,
}


def track(distance_m, duration_seconds, *, start=0.0, vehicle=1):
    count = int(duration_seconds)
    return [
        {
            "frame": index,
            "time": start + index,
            "x": 0.0,
            "y": distance_m * index / count,
        }
        for index in range(count + 1)
    ]


class RunningSpaceMeanSpeedTest(unittest.TestCase):
    def test_parameters_are_explicit_and_have_no_fallback_values(self):
        with self.assertRaisesRegex(ValueError, "缺少參數"):
            validate_parameters({})

    def test_pooled_speed_weights_run_distance_and_time(self):
        result = calculate_running_space_mean_speed(
            {1: track(100.0, 10), 2: track(100.0, 20, vehicle=2)},
            road_length_m=100.0,
            direction_by_vehicle={1: 1, 2: 1},
            parameters=PARAMETERS,
        )
        self.assertAlmostEqual(result["speed_kmh"], 24.0)
        self.assertAlmostEqual(result["distance_run_m"], 200.0)
        self.assertAlmostEqual(result["time_run_seconds"], 30.0)

    def test_path_distance_retains_lane_change(self):
        result = calculate_running_space_mean_speed(
            {1: [
                {"time": 0.0, "x": 5.0, "y": 5.0},
                {"time": 1.0, "x": 8.0, "y": 9.0},
                {"time": 2.0, "x": 11.0, "y": 13.0},
            ]},
            road_length_m=32.0,
            direction_by_vehicle={1: 1},
            parameters={**PARAMETERS, "minimum_resume_seconds": 0.5},
        )
        self.assertAlmostEqual(result["distance_run_m"], 10.0)
        self.assertAlmostEqual(result["tracks"][0]["y_progress_m"], 8.0)

    def test_quarter_road_progress_boundary_is_inclusive(self):
        exact = calculate_running_space_mean_speed(
            {1: track(25.0, 5)},
            road_length_m=100.0,
            direction_by_vehicle={1: 1},
            parameters=PARAMETERS,
        )
        below = calculate_running_space_mean_speed(
            {1: track(24.999, 5)},
            road_length_m=100.0,
            direction_by_vehicle={1: 1},
            parameters=PARAMETERS,
        )
        self.assertEqual(exact["eligible_track_count"], 1)
        self.assertEqual(below["eligible_track_count"], 0)
        self.assertIsNone(below["speed_kmh"])

    def test_long_observation_gap_is_unknown_and_not_integrated(self):
        samples = track(10.0, 10)[:4] + [
            {"time": 8.0, "x": 0.0, "y": 8.0},
            {"time": 9.0, "x": 0.0, "y": 9.0},
            {"time": 10.0, "x": 0.0, "y": 10.0},
        ]
        result = calculate_running_space_mean_speed(
            {1: samples},
            road_length_m=40.0,
            direction_by_vehicle={1: 1},
            parameters=PARAMETERS,
        )
        self.assertAlmostEqual(result["time_span_seconds"], 10.0)
        self.assertGreaterEqual(result["time_unknown_seconds"], 4.0)


if __name__ == "__main__":
    unittest.main()
