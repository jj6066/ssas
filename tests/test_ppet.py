import math

from pet import VEHICLE_LENGTHS_M
from ppet import (
    PPETParameters,
    calculate_event_ppet,
    calculate_prediction_sample,
    remaining_observed_path_distance,
    summarize,
)


def samples(vehicle_id, rows):
    return [
        {
            "vehicle_id": vehicle_id,
            "frame_number": frame,
            "time_seconds": time,
            "x": x,
            "y": y,
            "speed_mps": speed,
            "source_kind": "detected",
            "quality_flags": [],
        }
        for frame, time, x, y, speed in rows
    ]


def event(*, qa_status="pending", valid=True, first_speed=5.0, second_speed=5.0):
    first = samples(1, [
        (0, 0.0, 0.0, 0.0, first_speed),
        (1, 1.0, 5.0, 0.0, first_speed),
        (2, 2.0, 10.0, 0.0, first_speed),
    ])
    second = samples(2, [
        (0, 0.0, -5.0, 0.0, second_speed),
        (1, 1.0, 0.0, 0.0, second_speed),
        (2, 2.0, 5.0, 0.0, second_speed),
        (3, 3.0, 10.0, 0.0, second_speed),
    ])
    return {
        "id": "10000000-0000-0000-0000-000000000001",
        "run_id": "20000000-0000-0000-0000-000000000002",
        "encounter_type": "rear_end",
        "qa_status": qa_status,
        "participants": [
            {"vehicle_id": 1, "participant_order": 1, "class_id": 2},
            {"vehicle_id": 2, "participant_order": 2, "class_id": 2},
        ],
        "geometry": {
            "valid": valid,
            "reason": None if valid else "paths_do_not_share_location",
            "x": 10.0 if valid else None,
            "y": 0.0 if valid else None,
            "path_separation_m": 0.0 if valid else None,
            "arrival_times_by_vehicle": {"1": 2.0, "2": 3.0} if valid else {},
        },
        "trajectories": {"1": first, "2": second},
    }


def test_remaining_distance_uses_curved_observed_path():
    trajectory = samples(1, [
        (0, 0.0, 0.0, 0.0, 2.0),
        (1, 1.0, 3.0, 0.0, 2.0),
        (2, 2.0, 3.0, 4.0, 2.0),
    ])
    distance, flags = remaining_observed_path_distance(
        trajectory,
        time_seconds=0.0,
        arrival_time_seconds=2.0,
    )
    assert math.isclose(distance, 7.0)
    assert flags == ()


def test_prediction_sample_subtracts_first_vehicle_clearance():
    prediction = calculate_prediction_sample(
        source_event_id="event",
        run_id="run",
        frame_number=0,
        time_seconds=0.0,
        first_vehicle_id=1,
        second_vehicle_id=2,
        first_remaining_distance_m=10.0,
        second_remaining_distance_m=15.0,
        first_speed_mps=5.0,
        second_speed_mps=5.0,
        first_vehicle_length_m=4.5,
        second_vehicle_length_m=4.5,
        parameters=PPETParameters(),
    )
    assert prediction is not None
    assert math.isclose(prediction.first_predicted_arrival_time_seconds, 2.0)
    assert math.isclose(prediction.first_predicted_clearance_time_seconds, 2.9)
    assert math.isclose(prediction.subsequent_predicted_arrival_time_seconds, 3.0)
    assert math.isclose(prediction.ppet_seconds, 0.1)


def test_prediction_overlap_is_zero():
    prediction = calculate_prediction_sample(
        source_event_id="event",
        run_id="run",
        frame_number=0,
        time_seconds=10.0,
        first_vehicle_id=1,
        second_vehicle_id=2,
        first_remaining_distance_m=10.0,
        second_remaining_distance_m=12.5,
        first_speed_mps=5.0,
        second_speed_mps=5.0,
        first_vehicle_length_m=4.5,
        second_vehicle_length_m=4.5,
        parameters=PPETParameters(),
    )
    assert prediction is not None
    assert prediction.ppet_seconds == 0.0
    assert prediction.occupancy_overlap
    assert "predicted_occupancy_overlap" in prediction.quality_flags


def test_low_speed_prediction_is_not_fabricated():
    prediction = calculate_prediction_sample(
        source_event_id="event",
        run_id="run",
        frame_number=0,
        time_seconds=0.0,
        first_vehicle_id=1,
        second_vehicle_id=2,
        first_remaining_distance_m=10.0,
        second_remaining_distance_m=15.0,
        first_speed_mps=0.1,
        second_speed_mps=5.0,
        first_vehicle_length_m=4.5,
        second_vehicle_length_m=4.5,
        parameters=PPETParameters(),
    )
    assert prediction is None


def test_event_ppet_keeps_time_series_and_minimum():
    result, predictions = calculate_event_ppet(event(), PPETParameters())
    assert result.geometry_valid
    assert result.prediction_sample_count == len(predictions) == 2
    assert math.isclose(result.minimum_ppet_seconds, 0.1)
    assert result.applicability == "computed"
    assert all(math.isclose(prediction.ppet_seconds, 0.1) for prediction in predictions)


def test_geometry_invalid_never_gets_ppet():
    result, predictions = calculate_event_ppet(
        event(valid=False),
        PPETParameters(),
    )
    assert not result.geometry_valid
    assert result.minimum_ppet_seconds is None
    assert result.applicability == "geometry_invalid"
    assert predictions == []


def test_rejected_valid_event_is_calculated_but_not_effective():
    result, predictions = calculate_event_ppet(
        event(qa_status="rejected"),
        PPETParameters(),
    )
    assert predictions
    assert result.minimum_ppet_seconds is not None
    assert not result.effective_conflict
    assert "source_event_rejected" in result.quality_flags


def test_no_valid_prediction_is_explicit():
    result, predictions = calculate_event_ppet(
        event(first_speed=0.1),
        PPETParameters(),
    )
    assert predictions == []
    assert result.applicability == "insufficient_prediction"
    assert result.minimum_ppet_seconds is None


def test_summary_separates_rejected_and_effective():
    valid, valid_samples = calculate_event_ppet(event(), PPETParameters())
    rejected, rejected_samples = calculate_event_ppet(
        event(qa_status="rejected"),
        PPETParameters(),
    )
    summary = summarize(
        [valid, rejected],
        [*valid_samples, *rejected_samples],
        PPETParameters(),
    )
    assert summary["candidate_total"] == 2
    assert summary["geometry_valid_total"] == 2
    assert summary["rejected_valid_total"] == 1
    assert summary["effective_conflict_total"] == 1
    assert summary["effective_ppet_total"] == 1


def test_vehicle_lengths_remain_aligned_with_pet_and_ttc():
    assert VEHICLE_LENGTHS_M == {2: 4.5, 3: 2.1, 5: 12.0, 7: 8.0}
