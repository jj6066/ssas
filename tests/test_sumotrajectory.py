import unittest

from geocord import CameraRegistration
from sumotrajectory import (
    Observation,
    front_bumper_point,
    register_image_point,
    retain_vehicle_tracks,
    smooth_tracks,
    stabilize_stop_tracks,
)


class SumoTrajectoryStabilizationTest(unittest.TestCase):
    def test_non_vehicle_tracks_are_excluded(self) -> None:
        tracks = {
            1: [Observation(0, 1, 0, 10, 20)],
            2: [Observation(0, 2, 2, 10, 20)],
            3: [Observation(0, 3, 3, 10, 20)],
            4: [Observation(0, 4, 24, 10, 20)],
        }
        retained, excluded = retain_vehicle_tracks(tracks)
        self.assertEqual(set(retained), {2, 3})
        self.assertEqual(excluded, 2)

    def test_moving_track_is_smoothed_and_short_spike_is_suppressed(self) -> None:
        track = [
            Observation(
                frame=frame,
                stable_id=9,
                class_id=2,
                aerial_x=(160 if frame == 10 else 100 + (frame % 3 - 1) * 2),
                aerial_y=200 + frame * 10,
            )
            for frame in range(21)
        ]
        corrected, result = smooth_tracks(
            {9: track},
            grid_meters=0.03,
            window_frames=7,
            outlier_radius_meters=0.45,
        )

        self.assertLess(abs(corrected[9][10].aerial_x - 100), 2)
        self.assertGreater(result["suppressed_outliers"], 0)
        self.assertEqual(result["smoothed_tracks"], 1)

    def test_front_bumper_uses_bottom_anchor_and_upstream_vehicle_length(self) -> None:
        observation = Observation(0, 1, 2, 100, 200)
        down = front_bumper_point(
            observation,
            aerial_height=1000,
            grid_meters=0.03,
            edge_id="down",
            up_edge="up",
            vehicle_type="passenger",
        )
        up = front_bumper_point(
            observation,
            aerial_height=1000,
            grid_meters=0.03,
            edge_id="up",
            up_edge="up",
            vehicle_type="passenger",
        )
        self.assertEqual(down, (3.0, 23.97))
        self.assertEqual(up, (3.0, 28.47))

    def test_registration_is_applied_after_reference_frame(self) -> None:
        registration = CameraRegistration(
            reference_frame=0,
            stable_from_frame=1,
            stable_to_reference=((1.0, 0.0, 4.0), (0.0, 1.0, -3.0), (0.0, 0.0, 1.0)),
            feature_matches=100,
            inliers=90,
            reprojection_rmse_pixels=0.5,
        )
        self.assertEqual(register_image_point(10, 20, 0, registration), (10, 20))
        self.assertEqual(register_image_point(10, 20, 1, registration), (14, 17))

    def test_stationary_jitter_is_frozen_to_one_position(self) -> None:
        track = [
            Observation(
                frame=frame,
                stable_id=1,
                class_id=2,
                aerial_x=100 + (frame % 3 - 1) * 2,
                aerial_y=200 + (frame % 2) * 2,
            )
            for frame in range(15)
        ]

        corrected, result = stabilize_stop_tracks(
            {1: track},
            grid_meters=0.03,
            window_frames=7,
            radius_meters=0.45,
            minimum_frames=3,
            merge_gap_frames=15,
        )

        positions = {(row.aerial_x, row.aerial_y) for row in corrected[1]}
        self.assertEqual(len(positions), 1)
        self.assertEqual(result["stabilized_stop_tracks"], 1)
        self.assertEqual(result["stabilized_observations"], 15)

    def test_moving_track_is_not_frozen(self) -> None:
        track = [
            Observation(
                frame=frame,
                stable_id=2,
                class_id=2,
                aerial_x=100,
                aerial_y=200 + frame * 20,
            )
            for frame in range(15)
        ]

        corrected, result = stabilize_stop_tracks(
            {2: track},
            grid_meters=0.03,
            window_frames=7,
            radius_meters=0.45,
            minimum_frames=3,
            merge_gap_frames=15,
        )

        self.assertEqual(corrected[2], track)
        self.assertEqual(result["stabilized_observations"], 0)

    def test_slow_moving_track_inside_radius_is_not_frozen(self) -> None:
        track = [
            Observation(frame, 4, 2, 100, 200 + frame * 4)
            for frame in range(30)
        ]
        corrected, result = stabilize_stop_tracks(
            {4: track},
            grid_meters=0.03,
            window_frames=7,
            radius_meters=0.45,
            minimum_frames=3,
            merge_gap_frames=15,
            fps=18.0,
        )
        self.assertEqual(corrected[4], track)
        self.assertEqual(result["stabilized_observations"], 0)

    def test_distinct_stops_are_not_merged_across_short_movement(self) -> None:
        track = []
        for frame in range(20):
            track.append(Observation(frame, 3, 2, 100, 200 + frame % 2))
        for frame in range(20, 30):
            track.append(Observation(frame, 3, 2, 100, 200 + (frame - 19) * 10))
        for frame in range(30, 50):
            track.append(Observation(frame, 3, 2, 100, 300 + frame % 2))

        corrected, result = stabilize_stop_tracks(
            {3: track},
            grid_meters=0.03,
            window_frames=7,
            radius_meters=0.45,
            minimum_frames=3,
            merge_gap_frames=15,
        )

        first_stop = {row.aerial_y for row in corrected[3][:17]}
        second_stop = {row.aerial_y for row in corrected[3][33:]}
        self.assertEqual(len(first_stop), 1)
        self.assertEqual(len(second_stop), 1)
        self.assertGreater(next(iter(second_stop)) - next(iter(first_stop)), 90)
        self.assertEqual(result["stabilized_stop_segments"], 2)


if __name__ == "__main__":
    unittest.main()
