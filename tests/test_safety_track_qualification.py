from types import SimpleNamespace

from safety_track_qualification import ClassObservation, assess_safety_track


def _samples(*, synthetic_run=0):
    source = []
    kinematics = []
    pose_flags = []
    for index in range(9):
        synthetic = 3 <= index < 3 + synthetic_run
        source.append(
            SimpleNamespace(
                aerial_x_m=float(index), aerial_y_m=0.0, synthetic=synthetic
            )
        )
        kinematics.append(
            SimpleNamespace(
                x_smooth_m=float(index),
                y_smooth_m=0.0,
                derivative_valid=2 <= index <= 6,
                quality_flags=(),
            )
        )
        pose_flags.append(())
    return source, kinematics, pose_flags


def _assess(
    class_observations,
    *,
    normalized_class=2,
    synthetic_run=0,
    pose_flag=None,
):
    source, kinematics, pose_flags = _samples(synthetic_run=synthetic_run)
    if pose_flag is not None:
        pose_flags[4] = (pose_flag,)
    return assess_safety_track(
        vehicle_id=7,
        normalized_class_id=normalized_class,
        source_samples=source,
        kinematics_samples=kinematics,
        pose_quality_flags=pose_flags,
        class_observations=class_observations,
        observation_interval_seconds=0.265487,
    )


def test_stable_class_and_continuous_motion_are_safety_eligible():
    result = _assess(
        [
            ClassObservation(2, 90, 70.0),
            ClassObservation(7, 10, 8.0),
        ]
    )
    assert result.safety_eligible
    assert result.nominal_class_id == 2
    assert result.reasons == ()
    assert result.evidence["class_acceptance_semantics"].endswith(
        "not_confidence_interval"
    )


def test_persistent_car_truck_ambiguity_is_not_safety_eligible():
    result = _assess(
        [
            ClassObservation(7, 191, 90.715),
            ClassObservation(2, 147, 73.759),
            ClassObservation(5, 2, 0.690),
        ],
        normalized_class=7,
    )
    assert not result.safety_eligible
    assert result.nominal_class_id == 7
    assert result.reasons == ("ambiguous_vehicle_dimensions",)
    assert result.evidence["possible_length_spread_m"] == 3.5


def test_long_interpolation_gap_is_not_hidden_as_continuous_observation():
    result = _assess(
        [ClassObservation(2, 100, 80.0)], synthetic_run=2
    )
    assert not result.safety_eligible
    assert "observation_gap_exceeds_supported_interpolation" in result.reasons
    assert result.evidence["maximum_unobserved_span_seconds"] == 3 * 0.265487


def test_single_interpolated_sample_is_retained_with_explicit_flag():
    result = _assess(
        [ClassObservation(2, 100, 80.0)], synthetic_run=1
    )
    assert result.safety_eligible
    assert "contains_single_sample_interpolation" in result.quality_flags


def test_changing_bottom_center_ground_role_is_not_safety_eligible():
    result = _assess(
        [ClassObservation(2, 100, 80.0)],
        pose_flag="bottom_center_front_rear_role_inconsistent",
    )
    assert not result.safety_eligible
    assert result.reasons == ("bottom_center_ground_role_changes_within_track",)
    assert result.evidence["bottom_center_role_inconsistent_fraction"] == 1 / 9
