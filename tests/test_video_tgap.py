import unittest
from unittest.mock import Mock
from uuid import uuid4

import pytest

from fhwa_ttc import TrackPoint, make_vehicle_track
from metric_descriptions import tgap_description
from publish_video_tgap import publish
from video_sgap import METHOD as SGAP_METHOD
from video_tgap import calculate, calculate_tgap


class VideoTGAPUnitTests(unittest.TestCase):
    def test_time_gap_uses_follower_speed(self):
        value, applicability, flags = calculate_tgap(6.0, 3.0)
        self.assertEqual(value, 2.0)
        self.assertEqual(applicability, "computed")
        self.assertEqual(flags, ())

    def test_zero_sgap_produces_valid_zero_when_follower_moves(self):
        value, applicability, _ = calculate_tgap(0.0, 3.0)
        self.assertEqual(value, 0.0)
        self.assertEqual(applicability, "computed")

    def test_stationary_follower_and_nonapplicable_sgap_are_null(self):
        value, applicability, _ = calculate_tgap(2.0, 0.0)
        self.assertIsNone(value)
        self.assertEqual(applicability, "follower_not_moving")
        value, applicability, _ = calculate_tgap(None, 3.0)
        self.assertIsNone(value)
        self.assertEqual(applicability, "source_sgap_not_applicable")

    def test_descriptions_use_physical_time_and_fit_limit(self):
        rows = [
            {
                "minimum_tgap_seconds": 0.5,
                "minimum_time_seconds": 1746.133,
                "leader_vehicle_id": 267,
                "follower_vehicle_id": 274,
                "source_sgap_m": 1.5,
                "follower_speed_mps": 3.0,
                "applicability": "computed",
            },
            {
                "minimum_tgap_seconds": 0.0,
                "minimum_time_seconds": 1746.133,
                "leader_vehicle_id": 267,
                "follower_vehicle_id": 274,
                "source_sgap_m": 0.0,
                "follower_speed_mps": 3.0,
                "applicability": "computed",
            },
            {"minimum_tgap_seconds": None, "applicability": "follower_not_moving"},
            {"minimum_tgap_seconds": None, "applicability": "source_sgap_not_applicable"},
        ]
        for row in rows:
            description = tgap_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)
            if row["minimum_tgap_seconds"] is not None:
                self.assertIn("物理時間", description)

    def test_physical_follower_speed_and_censored_sgap_are_retained(self):
        leader = make_vehicle_track(
            1,
            2,
            [
                TrackPoint(10, 1.0, 0.0, 0.0, 2.0, 0.0),
                TrackPoint(11, 1.3, 0.6, 0.0, 2.0, 0.0),
            ],
        )
        follower = make_vehicle_track(
            2,
            2,
            [
                TrackPoint(10, 1.0, -6.0, 0.0, 4.0, 0.0),
                TrackPoint(11, 1.3, -4.8, 0.0, 4.0, 0.0),
            ],
        )
        source_results = [
            {
                "event_key": "1:2:10:10:11",
                "vehicle_1_id": 1,
                "vehicle_2_id": 2,
                "encounter_type": "following_or_lane_change",
                "applicability": "computed",
                "quality_flags": [],
                "calculation_inputs": {"method": SGAP_METHOD},
            },
            {
                "event_key": "3:4:20:20:20",
                "vehicle_1_id": 3,
                "vehicle_2_id": 4,
                "encounter_type": "following_or_lane_change",
                "applicability": "not_applicable_observed_obb_overlap",
                "quality_flags": ["event_contains_observed_obb_overlap"],
                "calculation_inputs": {"method": SGAP_METHOD},
            },
        ]
        source_samples = [
            {
                "event_key": "1:2:10:10:11",
                "frame_number": 10,
                "time_seconds": 1.0,
                "sgap_m": 0.03,
                "raw_sgap_m": 0.02,
                "sgap_resolution_m": 0.03,
                "sgap_interval_censored": True,
                "follower_vehicle_id": 2,
                "leader_vehicle_id": 1,
                "quality_flags": ["sgap_below_spatial_resolution"],
            }
        ]
        results, samples = calculate(
            source_results,
            source_samples,
            {1: leader, 2: follower},
            {1: {10: 0, 11: 1}, 2: {10: 0, 11: 1}},
        )

        self.assertAlmostEqual(samples[0].tgap_seconds, 0.0075)
        self.assertAlmostEqual(samples[0].raw_tgap_seconds, 0.005)
        self.assertEqual(samples[0].follower_speed_mps, 4.0)
        self.assertIn(
            "tgap_derived_from_interval_censored_sgap",
            samples[0].quality_flags,
        )
        self.assertEqual(results[0].minimum_tgap_seconds, samples[0].tgap_seconds)
        self.assertEqual(
            results[1].applicability,
            "source_sgap_not_applicable_observed_obb_overlap",
        )
        self.assertIn("不代表影片中實際碰撞", results[1].calculation_description)


def test_publisher_rejects_nonphysical_input(tmp_path):
    result_dir = tmp_path / "tgap"
    result_dir.mkdir()
    (result_dir / "summary.json").write_text(
        '{"method":"physical-vehicle-center-space-gap-over-follower-speed-tgap-v3",'
        '"event_count":0,"sample_count":0,"parameters":'
        '{"track_adapter":{"input_adapter":"postgres_normalized_track_sample_csv_v1"}}}',
        encoding="utf-8",
    )
    (result_dir / "results.json").write_text("[]", encoding="utf-8")
    (result_dir / "samples.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="persisted physical vehicle-pose lineage"):
        publish(Mock(), uuid4(), result_dir)


if __name__ == "__main__":
    unittest.main()
