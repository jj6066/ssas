from pathlib import Path

import cv2
import numpy as np
import pytest

from aerial_replay import ground_to_pixel, render_aerial_replay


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
