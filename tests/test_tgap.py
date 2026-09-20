import math
from uuid import UUID

from tgap import (
    TGAPContext,
    TGAPSample,
    aggregate_events,
    calculate_tgap,
    source_signature,
    summarize,
    verify_source_sgap,
)


EVENT_1 = UUID("10000000-0000-0000-0000-000000000001")
EVENT_2 = UUID("10000000-0000-0000-0000-000000000002")


def sample(
    event_id: UUID,
    frame: int,
    tgap: float | None,
    *,
    applicability: str = "computed",
) -> TGAPSample:
    return TGAPSample(
        event_id=event_id,
        vehicle_id=10,
        leader_vehicle_id=20,
        frame_number=frame,
        time_seconds=frame / 10.0,
        source_sgap_m=4.0,
        ego_speed_mps=2.0,
        tgap_seconds=tgap,
        applicability=applicability,
        quality_flags=(),
    )


def context() -> TGAPContext:
    return TGAPContext(
        run_id=UUID("20000000-0000-0000-0000-000000000001"),
        conflict_analysis_run_id=UUID(
            "30000000-0000-0000-0000-000000000001"
        ),
        conflict_version=3,
        conflict_source_signature="conflict-signature",
        sgap_analysis_run_id=UUID("40000000-0000-0000-0000-000000000001"),
        sgap_version=1,
        sgap_metric_version_id=UUID(
            "50000000-0000-0000-0000-000000000001"
        ),
        sgap_source_signature="sgap-signature",
        ttc_analysis_run_id=UUID("60000000-0000-0000-0000-000000000001"),
        ttc_version=1,
        ttc_source_signature="ttc-signature",
        sumo_version="1.20.0",
    )


def test_tgap_uses_physical_sgap_and_ego_speed():
    value, applicability, flags = calculate_tgap(
        sgap_m=15.5,
        ego_speed_mps=10.0,
    )
    assert math.isclose(value, 1.55)
    assert applicability == "computed"
    assert flags == ()


def test_tgap_missing_input_is_not_zero():
    value, applicability, flags = calculate_tgap(
        sgap_m=None,
        ego_speed_mps=10.0,
    )
    assert value is None
    assert applicability == "missing_input"
    assert flags == ("missing_tgap_input",)


def test_tgap_nonpositive_gap_is_not_divided():
    value, applicability, flags = calculate_tgap(
        sgap_m=0.0,
        ego_speed_mps=10.0,
    )
    assert value is None
    assert applicability == "nonpositive_gap"
    assert flags == ("nonpositive_physical_gap",)


def test_tgap_low_speed_is_null_instead_of_infinite():
    value, applicability, flags = calculate_tgap(
        sgap_m=4.0,
        ego_speed_mps=0.0,
    )
    assert value is None
    assert applicability == "low_speed"
    assert flags == ("ego_speed_at_or_below_tgap_epsilon",)


def test_source_sgap_audit_fails_closed():
    verify_source_sgap(4.0, 4.0)
    try:
        verify_source_sgap(4.0, 1.5)
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("mismatched SGAP source must fail closed")


def test_event_aggregation_uses_minimum_and_its_time():
    samples = [
        sample(EVENT_1, 10, 1.5),
        sample(EVENT_1, 11, 0.4),
        sample(EVENT_1, 12, 0.8),
    ]
    result = aggregate_events([EVENT_1], samples)[0]
    assert result.minimum_tgap_seconds == 0.4
    assert result.minimum_time_seconds == 1.1
    assert result.sample_count == 3
    assert result.computed_sample_count == 3
    assert result.applicability == "computed"


def test_event_without_computable_sample_remains_null():
    samples = [sample(EVENT_2, 20, None, applicability="low_speed")]
    result = aggregate_events([EVENT_2], samples)[0]
    assert result.minimum_tgap_seconds is None
    assert result.minimum_time_seconds is None
    assert result.applicability == "insufficient_input"
    assert "no_computable_tgap_sample" in result.quality_flags


def test_summary_contains_only_tgap_scope():
    samples = [sample(EVENT_1, 10, 1.5), sample(EVENT_1, 11, 0.4)]
    results = aggregate_events([EVENT_1, EVENT_2], samples)
    result = summarize(results, samples)
    assert result["candidate_event_total"] == 2
    assert result["calculated_event_total"] == 1
    assert result["sample_total"] == 2
    assert result["scope"]["included"] == ["TGAP"]
    assert result["scope"]["excluded"] == ["DRAC", "MDRAC", "BR"]


def test_signature_is_deterministic_and_sgap_version_bound():
    samples = [sample(EVENT_1, 10, 1.5)]
    first = source_signature(context(), samples)
    second = source_signature(context(), samples)
    changed = TGAPContext(
        **{
            **context().__dict__,
            "sgap_source_signature": "new-sgap-signature",
        }
    )
    assert first == second
    assert first != source_signature(changed, samples)
