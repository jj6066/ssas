import math
from uuid import UUID

from br import (
    BRContext,
    BRSourceRow,
    BRSample,
    aggregate_events,
    calculate_br,
    source_signature,
    summarize,
    verify_current_speed,
)


EVENT_1 = UUID("10000000-0000-0000-0000-000000000001")
EVENT_2 = UUID("10000000-0000-0000-0000-000000000002")


def source(**changes) -> BRSourceRow:
    values = {
        "event_id": EVENT_1,
        "vehicle_id": 10,
        "leader_vehicle_id": 20,
        "frame_number": 11,
        "time_seconds": 1.1,
        "previous_frame_number": 10,
        "previous_time_seconds": 1.0,
        "previous_speed_mps": 10.0,
        "previous_speed_valid": True,
        "previous_lane_id": "lane_0",
        "previous_source_kind": "detected",
        "current_speed_mps": 9.0,
        "current_speed_valid": True,
        "current_lane_id": "lane_0",
        "current_source_kind": "detected",
        "ttc_ego_speed_mps": 9.0,
        "legacy_br_mps2": 10.0,
        "following_frame_number": 12,
        "following_time_seconds": 1.2,
        "following_speed_mps": 8.0,
        "following_speed_valid": True,
        "following_lane_id": "lane_0",
        "following_source_kind": "detected",
        "ego_identity_unreliable": False,
        "event_identity_fragmentation": False,
    }
    values.update(changes)
    return BRSourceRow(**values)


def sample(
    event_id: UUID,
    frame: int,
    value: float | None,
    *,
    applicability: str = "computed",
    quality_flags: tuple[str, ...] = (),
) -> BRSample:
    return BRSample(
        event_id=event_id,
        vehicle_id=10,
        leader_vehicle_id=20,
        frame_number=frame,
        time_seconds=frame / 10.0,
        previous_time_seconds=(frame - 1) / 10.0,
        previous_speed_mps=10.0,
        current_speed_mps=9.0,
        following_time_seconds=(frame + 1) / 10.0,
        following_speed_mps=8.0,
        central_acceleration_mps2=-10.0,
        legacy_br_mps2=10.0,
        br_mps2=value,
        applicability=applicability,
        quality_flags=quality_flags,
    )


def context() -> BRContext:
    return BRContext(
        run_id=UUID("20000000-0000-0000-0000-000000000001"),
        conflict_analysis_run_id=UUID(
            "30000000-0000-0000-0000-000000000001"
        ),
        conflict_version=3,
        conflict_source_signature="conflict-signature",
        ttc_analysis_run_id=UUID("40000000-0000-0000-0000-000000000001"),
        ttc_version=1,
        ttc_source_signature="ttc-signature",
        kinematics_run_id=UUID("50000000-0000-0000-0000-000000000001"),
        kinematics_version=1,
        kinematics_source_signature="kinematics-signature",
        sumo_run_id=UUID("60000000-0000-0000-0000-000000000001"),
        sumo_version="1.20.0",
        sumo_source_signature="sumo-signature",
        unreliable_vehicle_ids=(144, 145),
    )


def test_br_uses_central_speed_difference():
    acceleration, value, applicability, flags = calculate_br(source())
    assert math.isclose(acceleration, -10.0)
    assert math.isclose(value, 10.0)
    assert applicability == "computed_braking"
    assert flags == ("br_at_or_above_3_mps2",)


def test_positive_acceleration_has_zero_br():
    acceleration, value, applicability, flags = calculate_br(
        source(previous_speed_mps=8.0, following_speed_mps=10.0)
    )
    assert math.isclose(acceleration, 10.0)
    assert value == 0.0
    assert applicability == "computed_not_braking"
    assert flags == ()


def test_unreliable_ego_identity_is_null():
    acceleration, value, applicability, flags = calculate_br(
        source(ego_identity_unreliable=True)
    )
    assert acceleration is None and value is None
    assert applicability == "unreliable_ego_identity"
    assert flags == ("known_ego_identity_fragmentation",)


def test_missing_triplet_is_null():
    acceleration, value, applicability, flags = calculate_br(
        source(following_frame_number=None, following_speed_mps=None)
    )
    assert acceleration is None and value is None
    assert applicability == "missing_triplet"
    assert flags == ("missing_br_speed_triplet",)


def test_off_network_triplet_is_null():
    _, value, applicability, flags = calculate_br(source(previous_lane_id=""))
    assert value is None
    assert applicability == "off_network_triplet"
    assert flags == ("off_network_br_triplet",)


def test_interpolated_speed_is_computed_and_flagged():
    _, value, applicability, flags = calculate_br(
        source(current_source_kind="interpolated")
    )
    assert math.isclose(value, 10.0)
    assert applicability == "computed_braking"
    assert "contains_interpolated_speed" in flags


def test_current_speed_cross_check_fails_closed():
    verify_current_speed(9.0, 9.0)
    try:
        verify_current_speed(9.0, 8.0)
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("mismatched speed source must fail closed")


def test_event_aggregation_uses_maximum_and_time():
    samples = [sample(EVENT_1, 10, 1.0), sample(EVENT_1, 11, 4.0)]
    result = aggregate_events([EVENT_1], samples)[0]
    assert result.maximum_br_mps2 == 4.0
    assert result.maximum_time_seconds == 1.1
    assert result.computed_sample_count == 2


def test_event_with_only_invalid_samples_remains_null():
    samples = [
        sample(
            EVENT_2,
            20,
            None,
            applicability="missing_triplet",
            quality_flags=("missing_br_speed_triplet",),
        )
    ]
    result = aggregate_events([EVENT_2], samples)[0]
    assert result.maximum_br_mps2 is None
    assert result.maximum_time_seconds is None
    assert "no_computable_br_sample" in result.quality_flags


def test_summary_contains_only_br_scope():
    samples = [sample(EVENT_1, 10, 1.0), sample(EVENT_1, 11, 4.0)]
    results = aggregate_events([EVENT_1, EVENT_2], samples)
    result = summarize(results, samples)
    assert result["candidate_event_total"] == 2
    assert result["calculated_event_total"] == 1
    assert result["scope"]["included"] == ["BR"]
    assert result["scope"]["excluded"] == []


def test_signature_is_deterministic_and_kinematics_bound():
    samples = [sample(EVENT_1, 10, 1.0)]
    first = source_signature(context(), samples)
    assert first == source_signature(context(), samples)
    changed = BRContext(
        **{
            **context().__dict__,
            "kinematics_source_signature": "new-kinematics-signature",
        }
    )
    assert first != source_signature(changed, samples)
