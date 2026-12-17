import math
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from sumo_depart_speed import estimated_depart_speeds
from sumo_display_export import export_demand


def test_physical_order_invalid_values_and_real_zero(tmp_path):
    rows = [dict(flag=vehicle, physical_time_seconds=float(t), speed_mps=speed,
                 classid=2, center_x_m=float(t), center_y_m=0., safety_heading_rad=0.)
            for t in (0, 6, 2, 3, 4, 1, 5)
            for vehicle, first in [(1, 0.), (2, 3.25)]
            for speed in [[None, math.nan, math.inf, -math.inf, -1., first, 8.][t]]]
    geometry = SimpleNamespace(lanes=[SimpleNamespace(
        lane_id='road_0', edge_id='road', shape=[(0., 0.), (20., 0.)])])
    export_demand(rows, geometry, tmp_path, height_m=0., offset=(0., 0.))
    for name, tag, start in [('routes', 'vehicle', 'depart'), ('flows', 'flow', 'begin')]:
        entries = ET.parse(tmp_path / f'{name}.rou.xml').findall(tag)
        assert [float(e.get('departSpeed')) for e in entries] == [0., 3.25]
        assert [float(e.get(start)) for e in entries] == [0., 0.]


def test_all_missing_vehicles_reported():
    rows = [dict(flag=vehicle, physical_time_seconds=t, speed_mps=v)
            for vehicle in (8, 4) for t, v in enumerate([None, math.inf, -1., math.nan])]
    rows.append(dict(flag=3, physical_time_seconds=0., speed_mps=0.))
    with pytest.raises(ValueError, match=r'departSpeed.*vehicle IDs \[4, 8\]'):
        estimated_depart_speeds(rows)
