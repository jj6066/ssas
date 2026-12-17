"""Estimated initial speeds for SUMO demand only, in m/s."""
import math

DEPART_SPEED_NOTE = (
    'departSpeed is an estimated initial speed (估計初速), taken from the first '
    'finite non-negative speed_mps in physical time order, including zero.'
)


def valid_speed(value):
    return value is not None and math.isfinite(value) and value >= 0


def estimated_depart_speeds(rows):
    """Select by physical time without reordering the pose or FCD samples."""
    vehicles = set()
    speeds = {}
    for row in sorted(rows, key=lambda item: item['physical_time_seconds']):
        vehicle = row['flag']
        vehicles.add(vehicle)
        speed = row['speed_mps']
        if vehicle not in speeds and valid_speed(speed):
            speeds[vehicle] = float(speed)
    missing = vehicles.difference(speeds)
    if missing:
        raise ValueError('Cannot estimate departSpeed: no finite non-negative speed_mps '
                         f'for vehicle IDs {sorted(missing)}')
    return speeds
