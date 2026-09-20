import math
from uuid import UUID

from mdrac import (
    MDRACContext,
    MDRACSample,
    aggregate_events,
    calculate_mdrac,
    source_signature,
    summarize,
    verify_source_values,
)


EVENT_1 = UUID("10000000-0000-0000-0000-000000000001")
EVENT_2 = UUID("10000000-0000-0000-0000-000000000002")


def sample(
    event_id: UUID,
    frame: int,
    mdrac: float | None,
    *,
    applicability: str = "computed",
    quality_flags: tuple[str, ...] = (),
) -> MDRACSample:
    return MDRACSample(
        event_id=event_id,
        vehicle_id=10,
        leader_vehicle_id=20,
        frame_number=frame,
        time_seconds=frame / 10.0,
        source_sgap_m=20.0,
        source_ttc_seconds=5.0,
        source_drac_mps2=0.4,
        closing_speed_mps=4.0,
        mdrac_mps2=mdrac,
        applicability=applicability,
        quality_flags=quality_flags,
    )


def context() -> MDRACContext:
    return MDRACContext(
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
        drac_analysis_run_id=UUID("70000000-0000-0000-0000-000000000001"),
        drac_version=1,
        drac_metric_version_id=UUID(
            "80000000-0000-0000-0000-000000000001"
        ),
        drac_source_signature="drac-signature",
        sumo_version="1.20.0",
    )


def test_mdrac_formula_with_one_second_prt():
    value, applicability, flags = calculate_mdrac(
        sgap_m=20.0,
        closing_speed_mps=4.0,
        ttc_seconds=5.0,
    )
    assert math.isclose(value, 0.5)
    assert applicability == "computed"
    assert flags == ()


def test_mdrac_matches_equivalent_gap_formula():
    value, _, _ = calculate_mdrac(
        sgap_m=20.0,
        closing_speed_mps=4.0,
        ttc_seconds=5.0,
    )
    equivalent = 4.0**2 / (2.0 * (20.0 - 4.0 * 1.0))
    assert math.isclose(value, equivalent)


def test_mdrac_at_prt_is_null_with_explicit_flag():
    value, applicability, flags = calculate_mdrac(
        sgap_m=4.0,
        closing_speed_mps=4.0,
        ttc_seconds=1.0,
    )
    assert value is None
    assert applicability == "ttc_at_or_below_prt"
    assert flags == ("mdrac_undefined_at_or_below_prt",)


def test_mdrac_below_prt_is_null_not_negative():
    value, applicability, _ = calculate_mdrac(
        sgap_m=2.0,
        closing_speed_mps=4.0,
        ttc_seconds=0.5,
    )
    assert value is None
    assert applicability == "ttc_at_or_below_prt"


def test_finite_value_near_prt_boundary_is_flagged_without_clipping():
    value, applicability, flags = calculate_mdrac(
        sgap_m=4.2,
        closing_speed_mps=4.0,
        ttc_seconds=1.05,
    )
    assert math.isclose(value, 40.0)
    assert applicability == "computed"
    assert flags == ("mdrac_near_prt_boundary",)


def test_mdrac_missing_input_is_not_zero():
    value, applicability, flags = calculate_mdrac(
        sgap_m=None,
        closing_speed_mps=4.0,
        ttc_seconds=5.0,
    )
    assert value is None
    assert applicability == "missing_input"
    assert flags == ("missing_mdrac_input",)


def test_mdrac_nonpositive_gap_is_not_divided():
    value, applicability, flags = calculate_mdrac(
        sgap_m=0.0,
        closing_speed_mps=4.0,
        ttc_seconds=1.5,
    )
    assert value is None
    assert applicability == "nonpositive_gap"
    assert flags == ("nonpositive_physical_gap",)


def test_source_cross_checks_sgap_ttc_and_drac():
    verify_source_values(
        sgap_m=20.0,
        physical_gap_m=20.0,
        closing_speed_mps=4.0,
        ttc_seconds=5.0,
        drac_mps2=0.4,
    )
    try:
        verify_source_values(
            sgap_m=20.0,
            physical_gap_m=20.0,
            closing_speed_mps=4.0,
            ttc_seconds=4.0,
            drac_mps2=0.4,
        )
    except ValueError as exc:
        assert "TTC" in str(exc)
    else:
        raise AssertionError("mismatched TTC source must fail closed")


def test_event_aggregation_uses_maximum_finite_value_and_time():
    samples = [
        sample(EVENT_1, 10, 0.5),
        sample(EVENT_1, 11, 2.4),
        sample(
            EVENT_1,
            12,
            None,
            applicability="ttc_at_or_below_prt",
            quality_flags=("mdrac_undefined_at_or_below_prt",),
        ),
    ]
    result = aggregate_events([EVENT_1], samples)[0]
    assert result.maximum_finite_mdrac_mps2 == 2.4
    assert result.maximum_time_seconds == 1.1
    assert result.computed_sample_count == 2
    assert result.applicability == "computed_finite_maximum"
    assert "contains_mdrac_undefined_at_or_below_prt" in result.quality_flags


def test_event_without_finite_sample_remains_null():
    samples = [
        sample(
            EVENT_2,
            20,
            None,
            applicability="ttc_at_or_below_prt",
            quality_flags=("mdrac_undefined_at_or_below_prt",),
        )
    ]
    result = aggregate_events([EVENT_2], samples)[0]
    assert result.maximum_finite_mdrac_mps2 is None
    assert result.maximum_time_seconds is None
    assert result.applicability == "insufficient_finite_input"
    assert "no_computable_mdrac_sample" in result.quality_flags


def test_summary_contains_only_mdrac_scope():
    samples = [sample(EVENT_1, 10, 0.5)]
    results = aggregate_events([EVENT_1, EVENT_2], samples)
    result = summarize(results, samples)
    assert result["candidate_event_total"] == 2
    assert result["calculated_event_total"] == 1
    assert result["unavailable_event_total"] == 1
    assert result["scope"]["included"] == ["MDRAC"]
    assert result["scope"]["excluded"] == ["BR"]


def test_signature_is_deterministic_and_drac_version_bound():
    samples = [sample(EVENT_1, 10, 0.5)]
    first = source_signature(context(), samples)
    second = source_signature(context(), samples)
    changed = MDRACContext(
        **{
            **context().__dict__,
            "drac_source_signature": "new-drac-signature",
        }
    )
    assert first == second
    assert first != source_signature(changed, samples)
