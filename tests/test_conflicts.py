import math

from conflicts import (
    ConflictParameters,
    ConflictSample,
    group_conflict_events,
    summarize,
)


def sample(
    frame: int,
    ttc: float | None,
    *,
    ego: int = 1,
    leader: int = 2,
    lane: str = "up_0",
    gap: float = 4.0,
    drac: float = 2.0,
    mdrac: float | None = 3.0,
    flags: tuple[str, ...] = (),
) -> ConflictSample:
    return ConflictSample(
        vehicle_id=ego,
        leader_vehicle_id=leader,
        frame_number=frame,
        time_seconds=frame * 0.25,
        lane_id=lane,
        x_m=float(frame),
        y_m=10.0,
        ego_speed_mps=10.0,
        leader_speed_mps=8.0,
        relative_speed_mps=2.0,
        space_gap_m=gap,
        time_gap_seconds=gap / 10.0,
        ttc_seconds=ttc,
        drac_mps2=drac,
        mdrac_mps2=mdrac,
        brake_rate_mps2=1.5,
        source_kind="detected",
        quality_flags=flags,
    )


def parameters(**changes) -> ConflictParameters:
    values = ConflictParameters().as_dict()
    values.update(changes)
    return ConflictParameters(**values)


def test_contiguous_below_threshold_samples_form_one_event_with_extremes():
    events = group_conflict_events(
        [
            sample(1, 1.4, gap=5.0, drac=1.0),
            sample(2, 0.8, gap=3.0, drac=2.0),
            sample(3, 0.4, gap=2.0, drac=4.0),
            sample(4, 1.6),
        ],
        parameters=parameters(minimum_duration_seconds=0.5),
    )
    assert len(events) == 1
    event = events[0]
    assert (event.begin_frame, event.critical_frame, event.end_frame) == (1, 3, 3)
    assert event.severity == "critical"
    assert event.encounter_type == "rear_end"
    assert event.metrics["TTC"].value == 0.4
    assert event.metrics["TTC"].time_seconds == 0.75
    assert event.metrics["DRAC"].value == 4.0
    assert event.metrics["SGAP"].value == 2.0
    assert event.qa_status == "pending"


def test_above_threshold_or_missing_frame_splits_events():
    events = group_conflict_events(
        [sample(1, 1.0), sample(3, 0.9), sample(4, 2.0), sample(5, 0.8)],
        parameters=parameters(minimum_duration_seconds=0.0),
    )
    assert [(event.begin_frame, event.end_frame) for event in events] == [
        (1, 1),
        (3, 3),
        (5, 5),
    ]


def test_role_reversal_or_lane_change_is_classified_as_lane_change():
    events = group_conflict_events(
        [
            sample(1, 1.2, lane="up_0"),
            sample(2, 0.9, ego=2, leader=1, lane="up_1"),
        ],
        parameters=parameters(minimum_duration_seconds=0.0),
    )
    assert len(events) == 1
    assert events[0].encounter_type == "lane_change"
    assert "role_reversal" in events[0].quality_flags
    assert events[0].qa_status == "needs_review"


def test_quality_flags_preserve_extreme_values_instead_of_dropping_event():
    events = group_conflict_events(
        [sample(1, 0.05, gap=0.01, drac=3000.0)],
        unreliable_vehicle_ids=[2],
        parameters=parameters(minimum_duration_seconds=0.0),
    )
    event = events[0]
    assert event.metrics["TTC"].value == 0.05
    assert event.metrics["DRAC"].value == 3000.0
    assert {
        "known_identity_fragmentation",
        "near_zero_space_gap",
        "extreme_drac",
        "ttc_below_method_resolution",
        "single_sample_event",
    }.issubset(event.quality_flags)
    assert event.qa_status == "needs_review"


def test_missing_mdrac_is_explicitly_unavailable():
    event = group_conflict_events(
        [sample(1, 0.5, mdrac=None, flags=("mdrac_undefined_at_or_below_prt",))],
        parameters=parameters(minimum_duration_seconds=0.0),
    )[0]
    assert event.metrics["MDRAC"].value is None
    assert event.metrics["MDRAC"].quality_flags == ("unavailable",)


def test_summary_uses_configured_ttc_severity_bins():
    events = group_conflict_events(
        [
            sample(1, 0.5, ego=1, leader=2),
            sample(10, 1.0, ego=3, leader=4),
            sample(20, 1.5, ego=5, leader=6),
        ],
        parameters=parameters(minimum_duration_seconds=0.0),
    )
    result = summarize(events)
    assert result["severity_counts"] == {"critical": 1, "high": 1, "moderate": 1}
    assert result["metric_distributions"]["TTC"]["count"] == 3
    assert math.isclose(result["metric_distributions"]["TTC"]["median"], 1.0)
    assert result["scope"]["excluded"] == [
        "PET",
        "PPET",
        "crossing",
        "roundabout",
        "intersection",
    ]


def test_parameter_validation_rejects_invalid_threshold_order():
    invalid = parameters(critical_ttc_seconds=1.2, high_ttc_seconds=1.0)
    try:
        group_conflict_events([], parameters=invalid)
    except ValueError as exc:
        assert "門檻" in str(exc)
    else:
        raise AssertionError("expected ValueError")
