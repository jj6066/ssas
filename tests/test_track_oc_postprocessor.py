import unittest
from uuid import UUID

import numpy as np

from pathlib import Path

from geocord import CameraRegistration, GeoConfig
from track_oc import (
    StableIdPostprocessor,
    default_output_path,
    interpolate_carlist_gaps,
    postgres_raw_sample,
)


def coordinate_maps(size: int = 200) -> tuple[np.ndarray, np.ndarray]:
    x = np.tile(np.arange(size, dtype=np.int32), (size, 1))
    y = np.tile(np.arange(size, dtype=np.int32)[:, None], (1, size))
    return x, y


class StableIdPostprocessorTest(unittest.TestCase):
    def setUp(self) -> None:
        x, y = coordinate_maps()
        self.processor = StableIdPostprocessor(
            x,
            y,
            hold_frames=12,
            moving_hold_frames=6,
        )

    def test_default_tracking_video_is_case_local(self) -> None:
        config = GeoConfig(
            root_path=Path("/data"),
            casename="songshan13",
            image_points=((0, 0), (1, 0), (0, 1), (1, 1)),
            geographic_points=((0, 0), (0, 1), (1, 0), (1, 1)),
        )
        self.assertEqual(
            default_output_path(config),
            Path("/data/trans/songshan13/videos/songshan13-track.mp4"),
        )

    def test_deduplicate_same_physical_box(self) -> None:
        boxes = np.array(
            [[50, 50, 90, 100], [52, 66, 88, 100], [120, 50, 160, 100]],
            dtype=float,
        )
        kept, aliases = self.processor.deduplicate(
            boxes,
            [11, 12, 13],
            [0.9, 0.8, 0.7],
        )
        self.assertEqual(kept, [0, 2])
        self.assertEqual(aliases, [(12, 11)])

    def test_raw_ids_remain_sticky_when_detection_order_changes(self) -> None:
        first = np.array(
            [[20, 20, 50, 60], [80, 20, 110, 60]],
            dtype=float,
        )
        self.assertEqual(self.processor.update(first, [101, 202], 0), [1, 2])

        reversed_boxes = np.array(
            [[80, 21, 110, 61], [20, 21, 50, 61]],
            dtype=float,
        )
        self.assertEqual(
            self.processor.update(reversed_boxes, [202, 101], 1),
            [2, 1],
        )

    def test_duplicate_raw_ids_merge_to_one_stable_id(self) -> None:
        boxes = np.array(
            [[50, 50, 90, 100], [120, 50, 160, 100]],
            dtype=float,
        )
        self.assertEqual(self.processor.update(boxes, [11, 12], 0), [1, 2])
        self.processor.register_duplicate_aliases([(12, 11)])
        self.assertEqual(self.processor.resolve_id(1), 1)
        self.assertEqual(self.processor.resolve_id(2), 2)
        self.assertIn(2, self.processor.tracks)
        self.assertEqual(self.processor.raw_to_stable[12], 1)

    def test_deduplicate_does_not_merge_person_and_motorcycle(self) -> None:
        boxes = np.array(
            [[50, 50, 90, 100], [52, 52, 89, 100]], dtype=float
        )
        kept, aliases = self.processor.deduplicate(
            boxes,
            [11, 12],
            [0.9, 0.8],
            class_ids=[0, 3],
        )
        self.assertEqual(kept, [0, 1])
        self.assertEqual(aliases, [])

    def test_spatial_recovery_respects_class(self) -> None:
        first = np.array([[50, 50, 90, 100]], dtype=float)
        second = np.array([[51, 51, 91, 101]], dtype=float)
        person_id = self.processor.update(first, [11], 0, [0])[0]
        motorcycle_id = self.processor.update(second, [12], 1, [3])[0]
        self.assertNotEqual(person_id, motorcycle_id)

    def test_exiting_track_is_retired_after_disappearing(self) -> None:
        first = np.array([[50, 130, 80, 180]], dtype=float)
        second = np.array([[50, 145, 80, 195]], dtype=float)
        self.assertEqual(self.processor.update(first, [7], 0), [1])
        self.assertEqual(self.processor.update(second, [7], 1), [1])
        self.processor.update(np.empty((0, 4)), [], 2)
        self.assertNotIn(1, self.processor.tracks)

    def test_large_vehicle_component_box_keeps_identity(self) -> None:
        x, y = coordinate_maps(400)
        processor = StableIdPostprocessor(x, y)
        whole_vehicle = np.array([[100, 100, 210, 300]], dtype=float)
        cargo_component = np.array([[111, 100, 191, 180]], dtype=float)
        first_id = processor.update(whole_vehicle, [370], 1)[0]

        component_id = processor.update(cargo_component, [450], 2)[0]

        self.assertEqual(first_id, component_id)

    def test_camera_registration_keeps_id_across_view_shift(self) -> None:
        x, y = coordinate_maps(400)
        registration = CameraRegistration(
            reference_frame=0,
            stable_from_frame=1,
            stable_to_reference=[
                [1.0, 0.0, -100.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
            ],
            feature_matches=100,
            inliers=90,
            reprojection_rmse_pixels=0.5,
        )
        processor = StableIdPostprocessor(x, y, registration=registration)
        reference_box = np.array([[30, 20, 70, 80]], dtype=float)
        shifted_box = np.array([[130, 20, 170, 80]], dtype=float)

        first_id = processor.update(reference_box, [10], 0)[0]
        shifted_id = processor.update(shifted_box, [20], 1)[0]

        self.assertEqual(first_id, shifted_id)

    def test_interpolate_short_gap_marks_synthetic_rows(self) -> None:
        def row(frame: int, left: int, aer_y: int) -> tuple[object, ...]:
            return (
                frame, 2, left, 20, 20, 30, 0.8, left + 10, 50,
                100, aer_y, 25.0, 121.0, 600, 80.0, 90.0, 7, "d",
            )

        filled, inserted = interpolate_carlist_gaps(
            [row(10, 10, 100), row(13, 16, 130)],
            max_gap=3,
        )

        self.assertEqual(inserted, 2)
        synthetic = [item for item in filled if float(item[6]) == 0.0]
        self.assertEqual([int(item[0]) for item in synthetic], [11, 12])
        self.assertEqual([int(item[2]) for item in synthetic], [12, 14])
        self.assertEqual([int(item[10]) for item in synthetic], [110, 120])
        self.assertTrue(all(int(item[16]) == 7 for item in synthetic))

    def test_does_not_interpolate_across_registration_boundary(self) -> None:
        def row(frame: int, left: int) -> tuple[object, ...]:
            return (
                frame, 2, left, 20, 20, 30, 0.8, left + 10, 50,
                100, 100, 25.0, 121.0, 600, 80.0, 90.0, 7, "",
            )

        registration = CameraRegistration(
            reference_frame=0,
            stable_from_frame=1,
            stable_to_reference=[
                [1.0, 0.0, -100.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
            ],
            feature_matches=100,
            inliers=90,
            reprojection_rmse_pixels=0.5,
        )
        filled, inserted = interpolate_carlist_gaps(
            [row(0, 10), row(2, 110)],
            max_gap=3,
            registration=registration,
        )

        self.assertEqual(inserted, 0)
        self.assertEqual([int(item[0]) for item in filled], [0, 2])

    def test_carlist_row_maps_to_postgres_raw_track_sample(self) -> None:
        run_id = UUID("11111111-1111-1111-1111-111111111111")
        source = (
            15, 2, 10, 20, 30, 40, 0.8, 25, 60,
            100, 200, 25.048, 121.577, 1200, 80.0, 90.0, 7, "d",
        )

        mapped = postgres_raw_sample(run_id, source, fps=3.75, grid_meters=0.03)

        self.assertEqual(mapped[:6], (run_id, 7, 15, 4.0, 2, 0.8))
        self.assertEqual(mapped[6:12], (10.0, 20.0, 40.0, 60.0, 25.0, 60.0))
        self.assertAlmostEqual(mapped[12], 3.0)
        self.assertAlmostEqual(mapped[13], 6.0)
        self.assertEqual(mapped[14], "SRID=4326;POINT(121.577 25.048)")
        self.assertFalse(mapped[15]["synthetic"])
        self.assertEqual(mapped[15]["direction"], "d")

    def test_missing_geographic_position_becomes_postgres_null(self) -> None:
        run_id = UUID("22222222-2222-2222-2222-222222222222")
        source = (
            16, 3, 10, 20, 30, 40, 0.0, 25, 60,
            0, 0, 0.0, 0.0, 1200, 80.0, 90.0, 8, "",
        )

        mapped = postgres_raw_sample(run_id, source, fps=4.0, grid_meters=0.03)

        self.assertIsNone(mapped[12])
        self.assertIsNone(mapped[13])
        self.assertIsNone(mapped[14])
        self.assertTrue(mapped[15]["synthetic"])


if __name__ == "__main__":
    unittest.main()
