from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import HTTPException
import pytest

from ssas_api.project_calibrations import (
    GeographicControlPoint,
    ImageControlPoint,
    ProjectCalibrationRequest,
    calibration_snapshot,
    format_etag,
    parse_if_match,
)


def _payload() -> ProjectCalibrationRequest:
    return ProjectCalibrationRequest(
        lt=ImageControlPoint(x=10, y=20),
        rt=ImageControlPoint(x=110, y=20),
        lb=ImageControlPoint(x=10, y=120),
        rb=ImageControlPoint(x=110, y=120),
        lte=GeographicControlPoint(latitude=25.001, longitude=121.001),
        rte=GeographicControlPoint(latitude=25.001, longitude=121.002),
        lbe=GeographicControlPoint(latitude=25.000, longitude=121.001),
        rbe=GeographicControlPoint(latitude=25.000, longitude=121.002),
    )


def test_etag_round_trip_accepts_quoted_and_weak_header() -> None:
    value = uuid4()
    assert parse_if_match(format_etag(value)) == value
    assert parse_if_match(f'W/"{value}"') == value
    assert parse_if_match(str(value)) == value


@pytest.mark.parametrize("value", [None, "", "*", "one,two", "invalid"])
def test_etag_rejects_missing_or_ambiguous_values(value: str | None) -> None:
    with pytest.raises(HTTPException):
        parse_if_match(value)


def test_snapshot_is_flat_and_keeps_canonical_control_point_objects() -> None:
    snapshot = calibration_snapshot(_payload())
    assert snapshot["lt_image_x"] == 10
    assert snapshot["rb_image_y"] == 120
    assert snapshot["rte_longitude"] == 121.002
    assert snapshot["image_control_points"]["lb"] == {"x": 10, "y": 120}
    assert snapshot["geographic_control_points"]["rbe"] == {
        "latitude": 25.0,
        "longitude": 121.002,
    }


def test_snapshot_rejects_duplicate_image_points() -> None:
    payload = _payload()
    payload.rb = ImageControlPoint(x=payload.lb.x, y=payload.lb.y)
    with pytest.raises(HTTPException) as error:
        calibration_snapshot(payload)
    assert error.value.status_code == 422


def test_format_etag_uses_http_quoted_form() -> None:
    value = UUID("00000000-0000-0000-0000-000000000001")
    assert format_etag(value) == '"00000000-0000-0000-0000-000000000001"'
