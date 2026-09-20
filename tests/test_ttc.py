import math

from ttc import calculate_ttc, vehicle_length_m


def test_ttc_uses_physical_bumper_clearance_without_min_gap():
    gap, closing, ttc, applicability, flags = calculate_ttc(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=4.5,
        ego_speed_mps=12.0,
        leader_speed_mps=9.0,
    )
    assert gap == 15.5
    assert closing == 3.0
    assert math.isclose(ttc, 15.5 / 3.0)
    assert applicability == "computed"
    assert flags == ()


def test_nonclosing_pair_has_no_ttc():
    gap, closing, ttc, applicability, flags = calculate_ttc(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=4.5,
        ego_speed_mps=8.0,
        leader_speed_mps=9.0,
    )
    assert gap == 15.5
    assert closing == -1.0
    assert ttc is None
    assert applicability == "not_closing"
    assert flags == ()


def test_nonpositive_physical_gap_is_flagged_and_not_divided():
    gap, closing, ttc, applicability, flags = calculate_ttc(
        ego_front_position_m=10.0,
        leader_front_position_m=14.0,
        leader_length_m=4.5,
        ego_speed_mps=12.0,
        leader_speed_mps=9.0,
    )
    assert gap == -0.5
    assert closing == 3.0
    assert ttc is None
    assert applicability == "nonpositive_gap"
    assert flags == ("nonpositive_physical_gap",)


def test_missing_input_is_explicit():
    gap, closing, ttc, applicability, flags = calculate_ttc(
        ego_front_position_m=10.0,
        leader_front_position_m=30.0,
        leader_length_m=None,
        ego_speed_mps=12.0,
        leader_speed_mps=9.0,
    )
    assert (gap, closing, ttc) == (None, None, None)
    assert applicability == "missing_input"
    assert flags == ("missing_ttc_input",)


def test_vehicle_lengths_match_the_sumo_replay_types():
    assert vehicle_length_m(2) == 4.5
    assert vehicle_length_m(3) == 2.1
    assert vehicle_length_m(5) == 12.0
    assert vehicle_length_m(7) == 8.0
    assert vehicle_length_m(99) is None
