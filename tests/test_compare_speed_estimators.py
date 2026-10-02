import unittest
from pathlib import Path
import tempfile

import cv2
import numpy as np

from compare_speed_estimators import (
    TrackRow,
    frames_to_clock_seconds,
    ultralytics_formula,
    clock_mask,
    detect_clock_transitions,
    parse_arguments,
)


class SpeedComparisonTest(unittest.TestCase):
    def test_clock_region_and_color_can_match_another_video_layout(self) -> None:
        image = np.zeros((80,100,3), dtype=np.uint8)
        image[50:60,70:80] = (0,0,255)
        mask = clock_mask(image,(70,50,10,10),(0,0,250),(5,5,255))
        self.assertTrue(np.all(mask))
        self.assertFalse(np.any(clock_mask(image,(0,0,10,10),(0,0,250),(5,5,255))))
        with self.assertRaisesRegex(ValueError,"clock-roi"):
            clock_mask(image,(90,50,20,10),(0,0,250),(5,5,255))

    def test_clock_contrast_is_explicit_and_color_bounds_are_validated(self) -> None:
        image = np.full((8,8,3), (200,200,130), dtype=np.uint8)
        self.assertTrue(np.all(clock_mask(image,(0,0,8,8),(121,121,0),
                                         (255,255,139),cyan_contrast=80)))
        self.assertFalse(np.any(clock_mask(image,(0,0,8,8),(121,121,0),
                                          (255,255,139),cyan_contrast=200)))
        with self.assertRaisesRegex(ValueError,"clock-bgr"):
            clock_mask(image,(0,0,8,8),(255,0,0),(121,255,255))

    def test_clock_detection_does_not_assume_case_specific_frame_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory)/"other.mp4"
            writer = cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*"mp4v"),
                                     8.0,(100,80))
            for index in range(12):
                image = np.zeros((80,100,3),dtype=np.uint8)
                if (index//2)%2:
                    image[50:60,70:80] = (0,0,255)
                writer.write(image)
            writer.release()
            settings = dict(roi=(70,50,10,10),bgr_min=(0,0,200),
                            bgr_max=(30,30,255),difference_threshold=0)
            self.assertEqual(detect_clock_transitions(video,4,7,**settings),[2,4,6,8,10])
            with self.assertRaisesRegex(ValueError,"不穩定"):
                detect_clock_transitions(video,4,7,gap_range=(3,6),**settings)

    def test_cli_requires_explicit_clock_region_and_color(self) -> None:
        arguments = parse_arguments(["--json","other.json","--raw-id","7",
                                     "--output-prefix","other",
                                     "--clock-roi","70","50","10","10",
                                     "--clock-bgr-min","0","0","200",
                                     "--clock-bgr-max","30","30","255"])
        self.assertEqual(arguments.clock_roi,[70,50,10,10])
        self.assertIsNone(arguments.clock_gap_range)
        self.assertIsNone(arguments.clock_padding)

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
