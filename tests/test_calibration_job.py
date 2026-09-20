from pathlib import Path
import sys
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "workers"))

from calibration_job import _transformation_from_values, run_one  # noqa: E402


class CalibrationJobImportTest(unittest.TestCase):
    def test_worker_entrypoint_is_importable(self) -> None:
        self.assertTrue(callable(run_one))


class CalibrationJobTransformationTest(unittest.TestCase):
    def test_builds_clockwise_transform_from_database_columns(self) -> None:
        values = {
            "lt_image_x": 10,
            "lt_image_y": 20,
            "rt_image_x": 110,
            "rt_image_y": 20,
            "lb_image_x": 10,
            "lb_image_y": 120,
            "rb_image_x": 110,
            "rb_image_y": 120,
            "lte_latitude": 25.001,
            "lte_longitude": 121.001,
            "rte_latitude": 25.001,
            "rte_longitude": 121.002,
            "lbe_latitude": 25.000,
            "lbe_longitude": 121.001,
            "rbe_latitude": 25.000,
            "rbe_longitude": 121.002,
        }

        transformation = _transformation_from_values(values)

        self.assertEqual(
            transformation.image_control_points,
            ((10.0, 20.0), (110.0, 20.0), (110.0, 120.0), (10.0, 120.0)),
        )
        self.assertEqual(
            transformation.geographic_control_points,
            (
                (25.001, 121.001),
                (25.001, 121.002),
                (25.000, 121.002),
                (25.000, 121.001),
            ),
        )


if __name__ == "__main__":
    unittest.main()
