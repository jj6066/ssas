from pathlib import Path

import cv2
import numpy as np
import pytest

from verified_tracking_video import (Observation, draw_verified_frame,
                                     group_observations, render_verified_tracking)


def record(flag, raw=8, frame=0, box=True):
    return dict(flag=flag,raw_track_id=raw,frameid=frame,
                bottom_center_x_px=120.0,bottom_center_y_px=100.0,
                bbox_left=100.0 if box else None,bbox_top=60.0 if box else None,
                bbox_width=40.0 if box else None,bbox_height=40.0 if box else None)


def test_loader_excludes_rejected_tracks_and_uses_final_merged_ids():
    frames = group_observations([record(-1,8),record(None,9),record(1,3),
                                record(1,18,frame=1,box=False)])
    assert [item.vehicle_id for item in frames[0]] == [1]
    assert frames[0][0].raw_track_id == 3
    assert frames[1][0].vehicle_id == 1
    assert frames[1][0].box is None


def test_loader_rejects_duplicate_vehicle_observations_in_a_frame():
    with pytest.raises(ValueError,match="重複"):
        group_observations([record(1,3),record(1,18)])


def test_frame_draws_valid_box_but_leaves_rejected_vehicle_unmarked():
    source = np.zeros((240,400,3),dtype=np.uint8)
    output = draw_verified_frame(source,[Observation(1,3,120,100,(100,60,40,40)),
                                         Observation(-1,8,240,100,(220,60,40,40))])
    assert tuple(output[100,120]) == (0,255,0)
    assert np.all(output[50:120,210:280] == 0)
    assert np.all(source == 0)


def test_video_preserves_all_frames_and_snapshots_even_without_observations(tmp_path: Path):
    source = tmp_path/"source.mp4"
    writer = cv2.VideoWriter(str(source),cv2.VideoWriter_fourcc(*"mp4v"),
                             3.75,(400,240))
    for _ in range(3):
        writer.write(np.zeros((240,400,3),dtype=np.uint8))
    writer.release()
    output = tmp_path/"tracking.mp4"
    observations = group_observations([record(1,3),record(1,18,frame=1,box=False)])
    result = render_verified_tracking(source,output,observations,
        fps=3.75,frame_count=3,snapshots=tmp_path/"images")
    capture = cv2.VideoCapture(str(output))
    assert int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 3
    assert capture.get(cv2.CAP_PROP_FPS) == pytest.approx(3.75)
    capture.release()
    assert result["vehicle_ids"] == [1]
    assert result["raw_track_ids"] == [3,18]
    assert len(result["snapshots"]) == 2
    assert [image["frame"] for image in result["snapshots"]] == [0,1]
    assert (tmp_path/"images"/"tracking-frame-000001.jpg").is_file()
    result = render_verified_tracking(source,output,observations,
        fps=3.75,frame_count=3,snapshots=tmp_path/"images",snapshot_frames=(2,),force=True)
    assert result["snapshots"][0]["vehicle_ids"] == []
    assert (tmp_path/"images"/"tracking-frame-000002.jpg").is_file()


def test_snapshot_frames_outside_source_are_rejected_before_rendering(tmp_path):
    source = tmp_path/"source.mp4"
    source.touch()
    with pytest.raises(ValueError,match="抽圖"):
        render_verified_tracking(source,tmp_path/"output.mp4",{},fps=8,
                                 frame_count=5,snapshot_frames=(5,))
