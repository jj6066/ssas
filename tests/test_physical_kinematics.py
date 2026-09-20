import pytest

from physical_kinematics import TimedPosition, calculate_physical_track


def track(times, position):
    return [
        TimedPosition(7, frame, float(time), float(position(time)), 0.0)
        for frame, time in enumerate(times)
    ]


def test_irregular_physical_time_constant_velocity() -> None:
    samples = calculate_physical_track(
        track([0, 1, 2, 4, 6, 8, 10], lambda time: 3 * time)
    )
    center = samples[3]
    assert center.derivative_valid
    assert center.speed_mps == pytest.approx(3.0)
    assert center.acceleration_mps2 == pytest.approx(0.0, abs=1e-10)


def test_irregular_physical_time_quadratic_acceleration() -> None:
    samples = calculate_physical_track(
        track([0, 1, 2, 4, 6, 8, 10], lambda time: time * time)
    )
    center = samples[3]
    assert center.vx_mps == pytest.approx(8.0)
    assert center.ax_mps2 == pytest.approx(2.0)
    assert center.longitudinal_acceleration_mps2 == pytest.approx(2.0)


def test_doubling_physical_elapsed_halves_speed() -> None:
    media = calculate_physical_track(track(range(7), lambda time: time))
    physical = calculate_physical_track(
        [TimedPosition(7, frame, frame * 2.0, float(frame), 0.0) for frame in range(7)]
    )
    assert physical[3].speed_mps == pytest.approx(media[3].speed_mps / 2)


def test_rejects_non_monotonic_physical_time() -> None:
    with pytest.raises(ValueError, match="嚴格遞增"):
        calculate_physical_track(
            [TimedPosition(7, frame, float(min(frame, 3)), float(frame), 0.0) for frame in range(7)]
        )
