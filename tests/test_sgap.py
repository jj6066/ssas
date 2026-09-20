import math
from uuid import UUID

from sgap import (
    SGAPContext,
    SGAPSample,
    aggregate_events,
    calculate_sgap,
    source_signature,
    summarize,
    verify_source_gap,
)


EVENT_1 = UUID("10000000-0000-0000-0000-000000000001")
EVENT_2 = UUID("10000000-0000-0000-0000-000000000002")


def sample(
    event_id: UUID,
    frame: int,
    gap: float | None,
    *,
    applicability: str = "computed",
) -> SGAPSample:
    return SGAPSample(
        event_id=event_id,
        vehicle_id=10,
        leader_vehicle_id=20,
        frame_number=frame,
        time_seconds=frame / 10.0,
        sgap_m=gap,
        applicability=applicability,
        quality_flags=(),
    )


def context() -> SGAPContext:
    return SGAPContext(
        run_id=UUID("20000000-0000-0000-0000-000000000001"),
        conflict_analysis_run_id=UUID(
            "30000000-0000-0000-0000-000000000001"
        ),
        conflict_version=3,
        conflict_source_signature="conflict-signature",
        ttc_analysis_run_id=UUID("40000000-0000-0000-0000-000000000001"),
        ttc_version=1,
        ttc_source_signature="ttc-signature",
        sumo_version="1.20.0",
    )


def test_sgap_is_physical_bumper_clearance_without_min_gap():
    gap, applicability, flags = calculate_sgap(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=4.5,
    )
    assert math.isclose(gap, 15.5)
    assert applicability == "computed"
    assert flags == ()


def test_sgap_missing_input_is_not_zero():
    gap, applicability, flags = calculate_sgap(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=None,
    )
    assert gap is None
    assert applicability == "missing_input"
    assert flags == ("missing_sgap_input",)


def test_sgap_nonpositive_clearance_is_not_published_as_distance():
    gap, applicability, flags = calculate_sgap(
        ego_front_position_m=10.0,
        leader_front_position_m=14.0,
        leader_length_m=4.5,
    )
    assert gap is None
    assert applicability == "nonpositive_gap"
    assert flags == ("nonpositive_physical_gap",)


def test_near_zero_positive_sgap_is_preserved_and_flagged():
    gap, applicability, flags = calculate_sgap(
        ego_front_position_m=10.0,
        leader_front_position_m=14.6,
        leader_length_m=4.5,
    )
    assert math.isclose(gap, 0.1)
    assert applicability == "computed"
    assert flags == ("near_zero_space_gap",)


def test_sgap_rejects_nonpositive_vehicle_length():
    gap, applicability, flags = calculate_sgap(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=0.0,
    )
    assert gap is None
    assert applicability == "missing_input"
    assert flags == ("invalid_leader_vehicle_length",)


def test_source_gap_formula_audit_fails_closed():
    verify_source_gap(15.5, 15.5)
    try:
        verify_source_gap(15.5, 13.0)
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("mismatched source gap must fail closed")


def test_event_aggregation_uses_minimum_and_its_time():
    samples = [
        sample(EVENT_1, 10, 4.0),
        sample(EVENT_1, 11, 2.0),
        sample(EVENT_1, 12, 3.0),
    ]
    result = aggregate_events([EVENT_1], samples)[0]
    assert result.minimum_sgap_m == 2.0
    assert result.minimum_time_seconds == 1.1
    assert result.sample_count == 3
    assert result.computed_sample_count == 3
    assert result.applicability == "computed"


def test_event_without_computable_sample_remains_null():
    samples = [sample(EVENT_2, 20, None, applicability="missing_input")]
    result = aggregate_events([EVENT_2], samples)[0]
    assert result.minimum_sgap_m is None
    assert result.minimum_time_seconds is None
    assert result.applicability == "insufficient_input"
    assert "no_computable_sgap_sample" in result.quality_flags


def test_summary_counts_only_sgap():
    samples = [sample(EVENT_1, 10, 4.0), sample(EVENT_1, 11, 2.0)]
    results = aggregate_events([EVENT_1, EVENT_2], samples)
    result = summarize(results, samples)
    assert result["candidate_event_total"] == 2
    assert result["calculated_event_total"] == 1
    assert result["sample_total"] == 2
    assert result["scope"]["included"] == ["SGAP"]
    assert result["scope"]["excluded"] == ["TGAP", "DRAC", "MDRAC", "BR"]


def test_signature_is_deterministic_and_source_version_bound():
    samples = [sample(EVENT_1, 10, 4.0)]
    first = source_signature(context(), samples)
    second = source_signature(context(), samples)
    changed = SGAPContext(
        **{
            **context().__dict__,
            "conflict_source_signature": "new-conflict-signature",
        }
    )
    assert first == second
    assert first != source_signature(changed, samples)
