import math

from pet import (
    PETParameters,
    calculate_event_pet,
    clearance_before_subsequent_arrival,
    summarize,
    vehicle_length_m,
)


def samples(vehicle_id, times_and_x, *, source_kind="detected"):
    return [
        {
            "vehicle_id": vehicle_id,
            "frame_number": index,
            "time_seconds": time,
            "x": x,
            "y": 0.0,
            "source_kind": source_kind,
            "quality_flags": [],
        }
        for index, (time, x) in enumerate(times_and_x)
    ]


def event(first_samples, second_samples, *, qa_status="pending", first_class=2):
    return {
        "id": "10000000-0000-0000-0000-000000000001",
        "run_id": "20000000-0000-0000-0000-000000000002",
        "encounter_type": "rear_end",
        "qa_status": qa_status,
        "seed": {"x": 5.0, "y": 0.0},
        "participants": [
            {"vehicle_id": 1, "participant_order": 1, "class_id": first_class},
            {"vehicle_id": 2, "participant_order": 2, "class_id": 2},
        ],
        "trajectories": {"1": first_samples, "2": second_samples},
    }


def test_clearance_time_uses_observed_path_distance():
    departure, covered, flags = clearance_before_subsequent_arrival(
        samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0)]),
        arrival_time_seconds=0.5,
        subsequent_arrival_time_seconds=2.0,
        vehicle_length_meters=4.0,
    )
    assert covered
    assert math.isclose(departure, 1.3)
    assert flags == ()


def test_pet_is_time_after_first_vehicle_clears_point():
    result = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0), (3.0, 15.0)]),
            samples(2, [(1.0, 0.0), (2.0, 5.0), (3.0, 10.0)]),
        ),
        PETParameters(),
    )
    assert result.geometry_valid
    assert result.applicability == "computed"
    assert math.isclose(result.encroaching_arrival_time_seconds, 1.0)
    assert math.isclose(result.encroaching_departure_time_seconds, 1.9)
    assert math.isclose(result.subsequent_arrival_time_seconds, 2.0)
    assert math.isclose(result.pet_seconds, 0.1)


def test_occupancy_overlap_is_zero_pet():
    result = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 6.0)]),
            samples(2, [(0.5, 0.0), (1.5, 5.0), (2.0, 6.0)]),
        ),
        PETParameters(),
    )
    assert result.applicability == "overlapping_occupancy"
    assert result.pet_seconds == 0.0
    assert "vehicle_occupancy_overlap" in result.quality_flags


def test_geometry_invalid_event_never_gets_pet():
    result = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 1.0)]),
            [
                {**sample, "y": 4.0}
                for sample in samples(2, [(0.0, 0.0), (1.0, 1.0)])
            ],
        ),
        PETParameters(),
    )
    assert not result.geometry_valid
    assert result.pet_seconds is None
    assert result.applicability == "geometry_invalid"


def test_rejected_valid_event_is_calculated_but_not_effective():
    result = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0), (3.0, 15.0)]),
            samples(2, [(1.0, 0.0), (2.0, 5.0), (3.0, 10.0)]),
            qa_status="rejected",
        ),
        PETParameters(),
    )
    assert result.pet_seconds is not None
    assert not result.effective_conflict
    assert "source_event_rejected" in result.quality_flags


def test_missing_vehicle_length_is_explicit():
    result = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0)]),
            samples(2, [(1.0, 0.0), (2.0, 5.0), (3.0, 10.0)]),
            first_class=99,
        ),
        PETParameters(),
    )
    assert result.geometry_valid
    assert result.pet_seconds is None
    assert result.applicability == "missing_vehicle_length"


def test_summary_separates_candidates_geometry_rejections_and_effective_pet():
    valid = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0), (3.0, 15.0)]),
            samples(2, [(1.0, 0.0), (2.0, 5.0), (3.0, 10.0)]),
        ),
        PETParameters(),
    )
    rejected = calculate_event_pet(
        event(
            samples(1, [(0.0, 0.0), (1.0, 5.0), (2.0, 10.0), (3.0, 15.0)]),
            samples(2, [(1.0, 0.0), (2.0, 5.0), (3.0, 10.0)]),
            qa_status="rejected",
        ),
        PETParameters(),
    )
    summary = summarize([valid, rejected], PETParameters())
    assert summary["candidate_total"] == 2
    assert summary["geometry_valid_total"] == 2
    assert summary["rejected_valid_total"] == 1
    assert summary["effective_conflict_total"] == 1
    assert summary["effective_pet_total"] == 1


def test_vehicle_lengths_match_ttc_and_sumo_parameters():
    assert vehicle_length_m(2) == 4.5
    assert vehicle_length_m(3) == 2.1
    assert vehicle_length_m(5) == 12.0
    assert vehicle_length_m(7) == 8.0
    assert vehicle_length_m(99) is None
