import math
from uuid import UUID

from drac import (
    DRACContext,
    DRACSample,
    aggregate_events,
    calculate_drac,
    source_signature,
    summarize,
    verify_source_sgap,
)


EVENT_1 = UUID("10000000-0000-0000-0000-000000000001")
EVENT_2 = UUID("10000000-0000-0000-0000-000000000002")


def sample(
    event_id: UUID,
    frame: int,
    drac: float | None,
    *,
    applicability: str = "computed",
    quality_flags: tuple[str, ...] = (),
) -> DRACSample:
    return DRACSample(
        event_id=event_id,
        vehicle_id=10,
        leader_vehicle_id=20,
        frame_number=frame,
        time_seconds=frame / 10.0,
        source_sgap_m=4.0,
        closing_speed_mps=2.0,
        drac_mps2=drac,
        applicability=applicability,
        quality_flags=quality_flags,
    )


def context() -> DRACContext:
    return DRACContext(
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


def test_drac_uses_physical_sgap_and_closing_speed():
    value, applicability, flags = calculate_drac(
        sgap_m=10.0,
        closing_speed_mps=4.0,
    )
    assert math.isclose(value, 0.8)
    assert applicability == "computed"
    assert flags == ()


def test_drac_missing_input_is_not_zero():
    value, applicability, flags = calculate_drac(
        sgap_m=None,
        closing_speed_mps=4.0,
    )
    assert value is None
    assert applicability == "missing_input"
    assert flags == ("missing_drac_input",)


def test_drac_nonpositive_gap_is_not_divided():
    value, applicability, flags = calculate_drac(
        sgap_m=0.0,
        closing_speed_mps=4.0,
    )
    assert value is None
    assert applicability == "nonpositive_gap"
    assert flags == ("nonpositive_physical_gap",)


def test_drac_not_closing_is_null():
    value, applicability, flags = calculate_drac(
        sgap_m=10.0,
        closing_speed_mps=0.0,
    )
    assert value is None
    assert applicability == "not_closing"
    assert flags == ()


def test_extreme_drac_is_retained_and_flagged():
    value, applicability, flags = calculate_drac(
        sgap_m=0.1,
        closing_speed_mps=4.0,
    )
    assert math.isclose(value, 80.0)
    assert applicability == "computed"
    assert flags == ("extreme_drac",)


def test_source_sgap_audit_fails_closed():
    verify_source_sgap(4.0, 4.0)
    try:
        verify_source_sgap(4.0, 1.5)
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("mismatched SGAP source must fail closed")


def test_event_aggregation_uses_maximum_and_its_time():
    samples = [
        sample(EVENT_1, 10, 0.5),
        sample(EVENT_1, 11, 2.4, quality_flags=("extreme_drac",)),
        sample(EVENT_1, 12, 0.8),
    ]
    result = aggregate_events([EVENT_1], samples)[0]
    assert result.maximum_drac_mps2 == 2.4
    assert result.maximum_time_seconds == 1.1
    assert result.sample_count == 3
    assert result.computed_sample_count == 3
    assert result.applicability == "computed"
    assert result.quality_flags == ("extreme_drac",)


def test_event_without_computable_sample_remains_null():
    samples = [sample(EVENT_2, 20, None, applicability="not_closing")]
    result = aggregate_events([EVENT_2], samples)[0]
    assert result.maximum_drac_mps2 is None
    assert result.maximum_time_seconds is None
    assert result.applicability == "insufficient_input"
    assert "no_computable_drac_sample" in result.quality_flags


def test_summary_contains_only_drac_scope():
    samples = [sample(EVENT_1, 10, 0.5), sample(EVENT_1, 11, 2.4)]
    results = aggregate_events([EVENT_1, EVENT_2], samples)
    result = summarize(results, samples)
    assert result["candidate_event_total"] == 2
    assert result["calculated_event_total"] == 1
    assert result["sample_total"] == 2
    assert result["scope"]["included"] == ["DRAC"]
    assert result["scope"]["excluded"] == ["MDRAC", "BR"]
    assert result["scope"]["event_aggregation"] == "maximum"


def test_signature_is_deterministic_and_source_version_bound():
    samples = [sample(EVENT_1, 10, 0.5)]
    first = source_signature(context(), samples)
    second = source_signature(context(), samples)
    changed = DRACContext(
        **{
            **context().__dict__,
            "sgap_source_signature": "new-sgap-signature",
        }
    )
    assert first == second
    assert first != source_signature(changed, samples)
