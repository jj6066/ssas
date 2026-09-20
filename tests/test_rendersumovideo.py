import unittest

import cv2
import numpy as np

from rendersumovideo import (
    FUTURE_TRAJECTORY_COLOR,
    PAST_TRAJECTORY_COLOR,
    draw_trajectory_segment,
    trajectory_point,
)


class RenderSumoVideoTests(unittest.TestCase):
    def test_trajectory_point_converts_sumo_y_to_downward_image_y(self) -> None:
        self.assertEqual(
            trajectory_point(
                0.30,
                0.60,
                source_height=101,
                scale_x=2.0,
                scale_y=2.0,
            ),
            (20, 160),
        )

    def test_past_and_future_segments_use_distinct_colors(self) -> None:
        frame = np.zeros((30, 30, 3), dtype=np.uint8)
        past = np.asarray([(2, 10), (14, 10)], dtype=np.int32).reshape((-1, 1, 2))
        future = np.asarray([(14, 20), (27, 20)], dtype=np.int32).reshape((-1, 1, 2))

        draw_trajectory_segment(frame, past, PAST_TRAJECTORY_COLOR)
        draw_trajectory_segment(frame, future, FUTURE_TRAJECTORY_COLOR)

        self.assertTrue(np.array_equal(frame[10, 8], PAST_TRAJECTORY_COLOR))
        self.assertTrue(np.array_equal(frame[20, 21], FUTURE_TRAJECTORY_COLOR))


if __name__ == "__main__":
    unittest.main()
