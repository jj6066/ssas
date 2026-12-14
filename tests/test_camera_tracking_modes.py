"""Run with the analysis environment and backend, aerialdata on PYTHONPATH."""
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import numpy as np
import pytest

import camera_tracking as camera
from camera_tracking import low, high
from camera_tracking.common import Observation
from ssas_api.analysis_jobs import AnalysisNotReadyError, enqueue_project_reanalysis
from track_oc import prepare_postgres_tracking_run


def enqueue(selection):
    cursor = MagicMock()
    project = dict(
        calibration_id=uuid4(), calibration_status="active", calibration_etag=uuid4(),
        pending_run_id=None, current_run_id=uuid4(), tracking_mode_id=selection,
        video_asset_id=uuid4(), source_video_artifact_id=uuid4(), source_video_checksum="fixture",
    )
    cursor.fetchone.side_effect = [project, {"id": uuid4()}, {"ready": True}]
    job = enqueue_project_reanalysis(cursor, project_id=uuid4(), created_by=uuid4(),
                                      calibration_etag=project["calibration_etag"],
                                      calibration_snapshot={})
    statements = [call.args for call in cursor.execute.call_args_list]
    assert "site.tracking_mode_id" in statements[0][0]
    assert "site.id=project.site_id" in statements[0][0]
    run_args, = [args for sql, args in statements if "INSERT INTO core.processing_run" in sql]
    job_args, = [args for sql, args in statements if "INSERT INTO core.analysis_job" in sql]
    assert job.run_id == run_args[0] == job_args[1]
    assert run_args[-2].obj == job_args[-1].obj
    return run_args[-2].obj, run_args[4]


@pytest.mark.parametrize("selection,mode", [(None, 1), (1, 1), (2, 2)])
def test_enqueue_snapshots_site_and_worker_consumes_run(selection, mode):
    parameters, tracker = enqueue(selection)
    assert parameters["tracking_mode_id"] == mode
    assert parameters["tracking_mode_defaulted"] == (selection is None)
    assert tracker == camera.config_name(mode)
    assert prepare(mode, tracker).tracking_mode_id == mode


def prepare(mode, tracker):
    calibration = uuid4()
    with patch("track_oc._connect_postgres") as connect:
        cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [
            (uuid4(), uuid4(), calibration, "queued", "active", 1, 2, 2, uuid4(),
             "ready", 4, 0, 1, 0, 1, calibration, mode, tracker), (0,), (0, 0)
        ]
        context = prepare_postgres_tracking_run("fixture", uuid4())
        sql = cursor.execute.call_args_list[0].args[0]
        assert "run.parameters->'tracking_mode_id'" in sql and "core.site " not in sql
        return context


def test_old_run_retains_legacy_tracker_and_invalid_modes_fail_closed():
    assert prepare(None, "road_ocsort.yaml").tracking_mode_id is None
    with pytest.raises(AnalysisNotReadyError):
        enqueue(max(camera.CONFIGS) + 1)
    with pytest.raises(ValueError):
        prepare(camera.LOW, camera.config_name(camera.HIGH))
    with pytest.raises(ValueError):
        prepare(None, camera.config_name(camera.LOW))


def region(registration=None):
    mask = np.ones((100, 100), bool)
    mask[40, 30] = False
    return camera.RoadRegion([[10, 10], [90, 10], [90, 90], [10, 90]], mask, registration)


def test_registered_bottom_center_must_be_on_both_polygon_and_road():
    matrix = np.eye(3)
    matrix[0, 2] = -10
    roi = region(SimpleNamespace(matrix_for_frame=lambda f: matrix if f else np.eye(3)))
    box = np.array([35, 10, 45, 40])
    assert roi.contains(0, box)
    assert not roi.contains(1, box)
    assert not roi.contains(1, np.array([10, 0, 20, 20]))
    np.testing.assert_allclose(roi.project(1, (40, 40)), roi.project(0, (30, 40)))
    np.testing.assert_array_equal(roi.raw_polygon(1), roi.polygon + [10, 0])


def test_iterative_low_keeps_observed_frames_and_prunes_short_track():
    cfg = camera.load_config(camera.LOW)
    minimum = cfg["tracking"]["minimum_tracklet_observations"]
    for count in (minimum - 1, minimum):
        frames = [[Observation(f+1, f, float(f), np.array([20., 20.+f, 40., 40.+f]),
                               .95, 2, 0, None, np.ones(1))] for f in range(count)]
        rows = low.associate(frames, region(), defaultdict(list), cfg)
        ids = {o.identity for row in rows for o in row}
        assert len(ids) == 1
        assert (None in ids) == (count < minimum)


def test_high_combines_views_and_reuses_id_at_stationary_location():
    cfg = camera.load_config(camera.HIGH)
    roi = region()
    frames = {}
    count = cfg["minimum_observations"]
    end = count * 2 + cfg["max_missing_frames"] + 1
    for f in range(end):
        rows = [[40, 15, 60, 60, .9, 3]] if f < count or f >= end - count else []
        record = dict(frame=f, native=rows, small=rows, zoom=rows)
        frames[f] = high.observations(record, cfg["mode"], lambda box: roi.contains(f, box), cfg)
        assert len(frames[f]) == len(rows)
    high.associate(frames, cfg)
    assert frames[0][0].identity != frames[end-1][0].identity
    images = ((f, np.zeros((100, 100, 3), np.uint8)) for f in frames)
    high.resolve_stationary(frames, images, 1, cfg)
    assert {d.identity for row in frames.values() for d in row} == {frames[0][0].identity}
    assert frames[0][0].identity is not None
    assert sum(map(len, frames.values())) == 2 * count
