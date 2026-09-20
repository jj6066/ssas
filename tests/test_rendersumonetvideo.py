import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from rendersumonetvideo import (
    NetworkGeometry,
    NetworkLane,
    VehicleIconAtlas,
    default_network_background_output,
    draw_sumo_vehicle_icon,
    make_transform,
    save_network_background,
)


class RenderSumoNetVideoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.geometry = NetworkGeometry(
            lanes=(
                NetworkLane("road_0", "road", 3.0, ((0.0, 0.0), (0.0, 20.0))),
            ),
            junctions=(),
            minimum_x=-2.0,
            minimum_y=-2.0,
            maximum_x=2.0,
            maximum_y=22.0,
        )

    def test_transform_preserves_metric_aspect_ratio_and_inverts_y(self) -> None:
        transform = make_transform(self.geometry, width=200, height=400, margin=20)
        horizontal_meter = transform.point(1.0, 10.0)[0] - transform.point(0.0, 10.0)[0]
        vertical_meter = transform.point(0.0, 10.0)[1] - transform.point(0.0, 11.0)[1]
        self.assertEqual(horizontal_meter, vertical_meter)
        self.assertGreater(transform.point(0.0, 0.0)[1], transform.point(0.0, 20.0)[1])

    def test_net_replay_video_gets_stable_background_filename(self) -> None:
        output = Path("/case/videos/songshan13-net-replay.mp4")
        self.assertEqual(
            default_network_background_output(output),
            Path("/case/videos/songshan13-net-background.png"),
        )

    def test_network_background_png_is_written_atomically(self) -> None:
        image = np.full((12, 18, 3), 42, dtype=np.uint8)
        with TemporaryDirectory() as directory:
            output = Path(directory) / "case-net-background.png"
            saved = save_network_background(image, output, force=False)
            decoded = cv2.imread(str(saved), cv2.IMREAD_COLOR)
            self.assertEqual(decoded.shape, image.shape)
            self.assertTrue(np.array_equal(decoded, image))
            with self.assertRaises(FileExistsError):
                save_network_background(image, output, force=False)
            save_network_background(image + 1, output, force=True)
            self.assertTrue(
                np.array_equal(cv2.imread(str(output), cv2.IMREAD_COLOR), image + 1)
            )

    def test_vehicle_icon_uses_sumo_dimensions_and_draws_direction_details(self) -> None:
        frame = np.zeros((160, 160, 3), dtype=np.uint8)
        center = draw_sumo_vehicle_icon(
            frame,
            front=(80, 30),
            angle=0.0,
            vehicle_type="passenger",
            vehicle_id="veh_12",
            pixels_per_meter=20.0,
        )
        self.assertGreater(center[1], 30)
        self.assertGreater(np.count_nonzero(frame), 100)

    def test_png_icon_width_follows_vehicle_to_lane_width_ratio(self) -> None:
        atlas = VehicleIconAtlas.load(
            Path("/home/eric/data/trans/car.png"),
            Path("/home/eric/data/trans/motorcycle.png"),
        )
        car = atlas.icon(
            "passenger", lane_width_m=3.2, lane_width_pixels=96, angle=0
        )
        motorcycle = atlas.icon(
            "motorcycle", lane_width_m=3.2, lane_width_pixels=96, angle=90
        )
        self.assertEqual(car.shape[1], round(96 * 1.8 / 3.2))
        self.assertEqual(motorcycle.shape[1], round(96 * 0.8 / 3.2))
        self.assertGreater(car.shape[1], motorcycle.shape[1])


if __name__ == "__main__":
    unittest.main()
