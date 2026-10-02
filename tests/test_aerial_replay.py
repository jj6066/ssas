from pathlib import Path

import cv2
import numpy as np
import pytest

from aerial_replay import (
    draw_vehicle_overlay,
    ground_to_pixel,
    overlay_scale,
    render_aerial_replay,
)


def test_ground_to_pixel_uses_calibration_grid_and_rejects_outside_points() -> None:
    assert ground_to_pixel(0.06, 0.09, 0.03, 10, 10) == (2, 3)
    assert ground_to_pixel(-0.03, 0.0, 0.03, 10, 10) is None
    with pytest.raises(ValueError, match="grid_meters"):
        ground_to_pixel(0.0, 0.0, 0.0, 10, 10)


def test_renderer_preserves_source_frame_count(tmp_path: Path) -> None:
    aerialmap = tmp_path / "aerialmap.jpg"
    assert cv2.imwrite(str(aerialmap), np.zeros((48, 64, 3), dtype=np.uint8))
    output = tmp_path / "aerial.mp4"
    result = render_aerial_replay(
        aerialmap,
        output,
        {0: [(7, 0.30, 0.30)], 1: [(7, 0.33, 0.30)]},
        grid_meters=0.03,
        fps=10.0,
        frame_count=3,
    )
    capture = cv2.VideoCapture(str(output))
    try:
        assert capture.isOpened()
        assert int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 3
    finally:
        capture.release()
    assert result["frames"] == 3


def test_vehicle_overlay_uses_scaled_marker_and_red_white_id_badge() -> None:
    frame = np.zeros((2520, 912, 3), dtype=np.uint8)
    point = (200, 400)
    draw_vehicle_overlay(
        frame, 17, point, (10, 200, 30), scale=overlay_scale(912, 2520)
    )

    # The location marker remains at the measured point and grows from the
    # retired 8 px radius to the legible 14 px reference-canvas radius.
    assert tuple(frame[point[1], point[0]]) == (10, 200, 30)
    assert tuple(frame[point[1], point[0] + 14]) == (255, 255, 255)
    # Badge fill is red in BGR; its surrounding border is white.
    assert np.any(np.all(frame == (0, 0, 220), axis=2))
    assert np.any(np.all(frame == (255, 255, 255), axis=2))


def test_overlay_scale_tracks_canvas_size_without_changing_coordinates() -> None:
    assert overlay_scale(912, 2520) == pytest.approx(1.0)
    assert overlay_scale(1824, 5040) == pytest.approx(2.0)
