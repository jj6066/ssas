import unittest
from dataclasses import asdict

from fhwa_ttc import METHOD as TTC_METHOD, TrackPoint, make_vehicle_track
from metric_descriptions import br_description
from publish_video_br import _validate_payload
from video_br import METHOD, calculate_event, participant_br


def track_with_speeds(speeds, *, vehicle_id=7):
    return make_vehicle_track(
        vehicle_id,
        2,
        tuple(
            TrackPoint(index, index * 0.25, index * 1.0, 0.0, speed)
            for index, speed in enumerate(speeds)
        ),
    )


class VideoBRUnitTests(unittest.TestCase):
    def test_central_speed_difference_returns_braking_magnitude(self):
        result = participant_br(track_with_speeds((4.0, 3.0, 2.0)), 1)
        self.assertEqual(result.central_acceleration_mps2, -4.0)
        self.assertEqual(result.br_mps2, 4.0)
        self.assertEqual(result.applicability, "computed_braking")

    def test_acceleration_returns_valid_zero(self):
        result = participant_br(track_with_speeds((2.0, 3.0, 4.0)), 1)
        self.assertEqual(result.central_acceleration_mps2, 4.0)
        self.assertEqual(result.br_mps2, 0.0)
        self.assertEqual(result.applicability, "computed_not_braking")

    def test_track_edge_is_null(self):
        result = participant_br(track_with_speeds((2.0, 3.0, 4.0)), 0)
        self.assertIsNone(result.br_mps2)
        self.assertEqual(result.applicability, "missing_central_speed_triplet")

    def test_central_difference_uses_physical_timestamps(self):
        track = make_vehicle_track(
            7,
            2,
            (
                TrackPoint(0, 10.0, 0.0, 0.0, 5.0),
                TrackPoint(1, 10.2, 1.0, 0.0, 4.0),
                TrackPoint(2, 10.7, 2.0, 0.0, 2.2),
            ),
        )
        result = participant_br(track, 1)
        self.assertAlmostEqual(result.central_acceleration_mps2, -4.0)
        self.assertAlmostEqual(result.br_mps2, 4.0)

    def test_event_uses_both_participants_and_earliest_maximum(self):
        tracks = {
            7: track_with_speeds((4.0, 3.0, 2.0), vehicle_id=7),
            8: track_with_speeds((4.0, 2.0, 0.0), vehicle_id=8),
        }
        indices = {
            vehicle_id: {point.frame_number: index for index, point in enumerate(track.points)}
            for vehicle_id, track in tracks.items()
        }
        event = {
            "vehicle_1_id": 7,
            "vehicle_2_id": 8,
            "begin_frame": 0,
            "critical_frame": 1,
            "end_frame": 2,
            "encounter_type": "crossing",
        }
        result, samples = calculate_event(event, tracks, indices)
        self.assertEqual(result.maximum_br_mps2, 8.0)
        self.assertEqual(result.braking_vehicle_id, 8)
        self.assertEqual(result.maximum_time_seconds, 0.25)
        self.assertEqual(result.sample_count, 3)
        self.assertEqual(result.computed_sample_count, 1)
        self.assertEqual(len(samples), 3)

    def test_descriptions_use_video_time_and_fit_limit(self):
        rows = [
            {
                "maximum_br_mps2": 4.0,
                "maximum_time_seconds": 10.0,
                "braking_vehicle_id": 7,
                "previous_time_seconds": 9.75,
                "following_time_seconds": 10.25,
                "previous_speed_mps": 4.0,
                "following_speed_mps": 2.0,
                "central_acceleration_mps2": -4.0,
            },
            {"maximum_br_mps2": 0.0, "maximum_time_seconds": 10.0},
            {"maximum_br_mps2": None, "maximum_time_seconds": None},
        ]
        for row in rows:
            description = br_description(row)
            self.assertLessEqual(len(description), 150)
            self.assertNotIn("影格", description)
            self.assertIn("物理", description)

    def test_publisher_validation_reconstructs_formula_and_aggregation(self):
        tracks = {
            7: track_with_speeds((4.0, 3.0, 2.0), vehicle_id=7),
            8: track_with_speeds((4.0, 2.0, 0.0), vehicle_id=8),
        }
        indices = {
            vehicle_id: {point.frame_number: index for index, point in enumerate(track.points)}
            for vehicle_id, track in tracks.items()
        }
        event = {
            "vehicle_1_id": 7,
            "vehicle_2_id": 8,
            "begin_frame": 0,
            "critical_frame": 1,
            "end_frame": 2,
            "encounter_type": "crossing",
        }
        result, samples = calculate_event(event, tracks, indices)
        lineage = {
            "time_basis_id": "10000000-0000-0000-0000-000000000001",
            "physical_track_run_id": "20000000-0000-0000-0000-000000000001",
            "physical_kinematics_run_id": "30000000-0000-0000-0000-000000000001",
            "time_source_kind": "burned_in_video_clock",
            "actual_start_at": "2022-07-29 12:58:08+08:00",
            "actual_end_at": "2022-07-29 13:58:07+08:00",
            "seconds_per_frame": 0.25,
            "time_uncertainty_seconds": 1.0,
        }
        summary = {
            "method": METHOD,
            "source_ttc_method": TTC_METHOD,
            "event_count": 1,
            "sample_count": 3,
            "computed_event_total": 1,
            "zero_event_total": 0,
            "computed_sample_total": 1,
            "zero_sample_total": 0,
            "braking_sample_total": 1,
            "hard_braking_event_total": 1,
            "hard_braking_sample_total": 1,
            "parameters": {
                "network_fields_used": [],
                "sumo_dependency": False,
                "ttc_values_used": False,
                "trajectory_source": "tracking.physical_kinematics_sample.speed_mps",
                "time_source": "tracking.physical_kinematics_sample.physical_time_seconds",
                "derivative": "central physical-speed difference over physical time",
                "sub_resolution_policy": "not_applicable_observed_rate_over_explicit_interval",
                "track_adapter": {"input_adapter": "postgres_physical_kinematics_csv_v1", **lineage},
            },
        }
        result_payload = [asdict(result)]
        sample_payload = [asdict(row) for row in samples]
        _validate_payload(summary, result_payload, sample_payload)
        sample_payload[1]["participant_results"][1]["br_mps2"] = 7.0
        with self.assertRaisesRegex(ValueError, "participant value"):
            _validate_payload(summary, result_payload, sample_payload)


if __name__ == "__main__":
    unittest.main()
