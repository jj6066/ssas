import unittest

import numpy as np

from compare_speed_estimators import (
    TrackRow,
    frames_to_clock_seconds,
    ultralytics_formula,
)


class SpeedComparisonTest(unittest.TestCase):
    def test_clock_interpolation_uses_digit_transition_boundaries(self) -> None:
        frames = np.asarray([235.0, 237.0, 239.0, 241.0])
        times = frames_to_clock_seconds(frames, [235, 239, 244])
        np.testing.assert_allclose(times, [0.125, 0.625, 1.1, 1.5])

    def test_ultralytics_formula_matches_first_history_window(self) -> None:
        rows = [
            TrackRow(frame, frame * 3.0, frame * 4.0, 10, 20, 0, 0, 0, 0)
            for frame in range(5)
        ]
        result = ultralytics_formula(
            rows,
            fps=4.0,
            meter_per_pixel=0.05,
            max_hist=5,
            max_speed=120,
        )
        # 20 pixels * 0.05 m / 1 second * 3.6 = 3.6 km/h,
        # and Ultralytics locks the displayed value as int(3.6) == 3.
        self.assertAlmostEqual(result["raw_speed_kph"], 3.6)
        self.assertEqual(result["locked_integer_speed_kph"], 3)


if __name__ == "__main__":
    unittest.main()
