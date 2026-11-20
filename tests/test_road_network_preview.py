"""Offline road-rendering checks; no API, database, or production files."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from aerial_replay import render_aerial_replay
from road_network_preview import (
    Canvas, create_preview, draw_candidates, marking_candidates,
    sample_indices, temporal_background,
)


def canvas():
    # Explicit synthetic test geometry, never a runtime default.
    return Canvas.from_dict({"width": 96, "height": 128, "grid_meters": 0.2,
                             "homography": [[1, 0, 8], [0, 1, 0], [0, 0, 1]]})


def source_video(tmp_path: Path, *, blank=False):
    path = tmp_path / "source.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 12.0, (96, 128))
    assert writer.isOpened()
    for index in range(9):
        frame = np.full((128, 96, 3), 70, np.uint8)
        if not blank:
            cv2.line(frame, (32, 8), (32, 119), (240, 240, 240), 4)
            cv2.rectangle(frame, (index*10, 50), (index*10+6, 65), (15, 15, 200), -1)
        writer.write(frame)
    writer.release()
    return path


def test_sampling_uses_supplied_length_and_count():
    assert sample_indices(101, 5) == [0, 25, 50, 75, 100]
    assert sample_indices(3, 3) == [0, 1, 2]
    for total, samples in [(0, 1), (3, 0), (3, 4)]:
        with pytest.raises(ValueError):
            sample_indices(total, samples)


@pytest.mark.parametrize("field,value", [
    ("width", 0), ("height", 2.5), ("grid_meters", float("nan")),
    ("grid_meters", 0), ("homography", [[0, 0, 0]]*3),
])
def test_invalid_calibration_rejected(field, value):
    values = canvas().as_dict()
    values[field] = value
    with pytest.raises(ValueError):
        Canvas.from_dict(values)


def test_temporal_median_preserves_transform_and_removes_moving_object(tmp_path):
    background, metadata = temporal_background(source_video(tmp_path), canvas(), sample_count=9)
    assert metadata["sample_frames"] == list(range(9))
    assert metadata["source_fps"] == 12.0
    # Source x=32 becomes canvas x=40. No fitting, lane snapping, or recentering.
    assert background[30, 40].min() > 200
    assert background[30, 32].max() < 100
    assert background[60, 20].max() < 100
    candidates = marking_candidates(background, canvas())
    assert candidates
    for candidate in candidates:
        pixels = np.asarray(candidate["pixel_points"])
        aerial = np.asarray(candidate["aerial_points_m"])
        sumo = np.asarray(candidate["sumo_points_m"])
        assert aerial == pytest.approx(pixels * 0.2)
        assert sumo[:, 0] == pytest.approx(aerial[:, 0])
        assert sumo[:, 1] == pytest.approx(25.4 - aerial[:, 1])
        assert candidate["semantic_status"] == "unclassified"
    # This known fixture really contains the observed vertical stripe.
    assert any(np.all(np.abs(np.asarray(c["pixel_points"])[:, 0] - 40) < 5)
               for c in candidates)


def test_preview_requires_review_and_never_overwrites(tmp_path):
    output = tmp_path / "preview"
    source = source_video(tmp_path)
    manifest = create_preview(source, canvas(), output, sample_count=9)
    assert manifest["status"] == "needs_review"
    assert manifest["published"] is False
    assert set(manifest["checksums"]) == {
        "source-median.png", "candidate-background.png", "candidate-overlay.png"}
    old = (output / "geometry.json").read_bytes()
    with pytest.raises(FileExistsError):
        create_preview(source, canvas(), output, sample_count=9)
    assert (output / "geometry.json").read_bytes() == old


def test_empty_detection_does_not_publish_an_invented_road(tmp_path):
    empty = np.zeros((128, 96, 3), np.uint8)
    assert marking_candidates(empty, canvas()) == []
    with pytest.raises(ValueError, match="No marking candidates"):
        create_preview(source_video(tmp_path, blank=True), canvas(), tmp_path/"preview", sample_count=9)
    assert not (tmp_path/"preview").exists()


def test_existing_video_renderer_retains_timing_and_measured_points(tmp_path, monkeypatch):
    import aerial_replay
    calibration = canvas()
    source = source_video(tmp_path)
    image, _ = temporal_background(source, calibration, sample_count=9)
    schematic = draw_candidates(calibration, marking_candidates(image, calibration))
    observed = []
    original_overlay = aerial_replay.draw_vehicle_overlay

    def capture_overlay(frame, vehicle_id, point, colour, *, scale):
        observed.append((vehicle_id, point))
        original_overlay(frame, vehicle_id, point, colour, scale=scale)

    monkeypatch.setattr(aerial_replay, "draw_vehicle_overlay", capture_overlay)
    tracks = {0: [(7, 8.0, 6.0)], 1: [(7, 8.4, 6.2)], 3: [(9, 10.0, 12.0)]}
    for name, background in [("original", image), ("schematic", schematic)]:
        observed.clear()
        path = tmp_path/f"{name}.png"
        assert cv2.imwrite(str(path), background)
        output = tmp_path/f"{name}.mp4"
        result = render_aerial_replay(path, output, tracks, grid_meters=0.2,
                                      fps=12.0, frame_count=9)
        assert observed == [(7, (40, 30)), (7, (42, 31)), (9, (50, 60))]
        assert result["frames"] == 9
        cap = cv2.VideoCapture(str(output))
        try:
            assert cap.get(cv2.CAP_PROP_FPS) == pytest.approx(12.0)
            assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == 9
            assert (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (96, 128)
        finally:
            cap.release()
