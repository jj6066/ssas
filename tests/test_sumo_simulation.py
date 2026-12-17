import math
import xml.etree.ElementTree as ET

import pytest

from ssas_api.sumo.common import Failure
from ssas_api.sumo.compare import compare, metric, passage, sample_at, summarize
from ssas_api.sumo.source import xml
from ssas_api.sumo.results import identities

GEO = {"width": 10, "height": 10}


def point(t, x, speed=None, segment="a"):
    return dict(time_s=t, x_m=x, y_m=1.0, segment_id=segment, speed_mps=speed)


def test_gaps_and_passages():
    pts = [point(1, -1), point(2, 1), point(3, 11)]
    assert passage(pts, GEO) == (pytest.approx(1.4), None)
    assert passage(pts[1:], GEO)[1] == "truncated"
    assert passage(pts + [point(4, 1), point(5, -1)], GEO)[1] == "multiple_passages"
    pts[2]["segment_id"] = "b"
    assert passage(pts, GEO)[1] == "gap"
    assert sample_at(pts, [1, 2, 3], 2.5) is None
    assert sample_at(pts, [1, 2, 3], 0) is None
    assert sample_at(pts, [1, 2, 3], 4) is None


def test_metrics_nulls_and_shared_population():
    obs = [point(5, 1), point(6, 2, 0), point(7, 3, 4)]
    sim = [point(5, 1, 2), point(7, 5, 4)]
    trip = dict(actual_depart_s=5, arrival_status="running_at_end")
    row = compare("1", dict(requested_depart_s=4), trip, obs, sim, GEO, False)
    assert row["entry_delay_s"] == 1 and row["position_paired_sample_count"] == 3
    assert row["speed_paired_sample_count"] == 2 and row["speed_mae_mps"] == 1.5
    assert row["position_rmse_m"] == pytest.approx(math.sqrt(5 / 3))
    assert row["speed_coverage"] == row["position_coverage"] == 1
    counts, metrics = summarize([row], set(), 0, {})
    assert counts["unfinished_vehicles"] == 1
    assert metrics["travel_time_delta_s"] == dict(
        unit="s", n=0, excluded_count=1, mean=None, p50=None, p95=None
    )
    assert metric([dict(x=0), dict(x=10)], "x", "s")["p95"] == 9.5
    complete = [point(0, -1), point(1, 5), point(2, 12)]
    assert (
        compare("1", dict(requested_depart_s=4), trip, complete, complete, GEO, True)[
            "travel_time_delta_s"
        ]
        is None
    )


@pytest.mark.parametrize(
    "data",
    [
        b"<!DOCTYPE routes><routes/>",
        b'<routes><include href="other"/></routes>',
        b'<routes><vType imgFile="other"/></routes>',
        b'<routes><flow file="other"/></routes>',
    ],
)
def test_external_references_rejected(data):
    with pytest.raises(Failure, match="XML"):
        xml(data, "routes")


def test_identity_and_removal(tmp_path):
    routes = {str(i): {"type_id": "x"} for i in range(3)}
    trips = ET.Element("tripinfos")
    for i in range(3):
        ET.SubElement(
            trips,
            "tripinfo",
            id=f"flow_{i}.0",
            vType="x",
            depart="-1" if not i else "1",
            arrival="-1",
            vaporized="collision" if i == 1 else "",
        )
    ET.ElementTree(trips).write(tmp_path / "tripinfo.xml")
    mapped, values, removed = identities(tmp_path, routes, "flows")
    assert len(mapped) == 3 and removed == {"collision": 1}
    assert [v["arrival_status"] for v in values.values()] == [
        "not_departed",
        "removed",
        "running_at_end",
    ]
    trips[-1].set("id", trips[0].get("id"))
    ET.ElementTree(trips).write(tmp_path / "tripinfo.xml")
    with pytest.raises(Failure):
        identities(tmp_path, routes, "flows")
