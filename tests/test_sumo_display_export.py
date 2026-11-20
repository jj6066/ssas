import json
import math
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4
import xml.etree.ElementTree as ET

import cv2
import numpy as np
import pytest

import aerial_replay
from full_analysis import Pipeline
from sumo_display_export import (
    build_export, digest, export_observations, network_canvas, validate_network_source,
)


@pytest.fixture
def sample(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    context = SimpleNamespace(
        run_id=uuid4(), project_id=uuid4(), calibration_id=uuid4(),
        grid_meters=0.1, fps=12.0, frame_count=9,
        aerialmap=tmp_path / 'aerial.png', case_root=tmp_path / 'fixture-case',
        calibration_config={'lt': [0, 0], 'rt': [95, 0], 'rb': [95, 127], 'lb': [0, 127]},
    )
    for name in ('car.png', 'motorcycle.png'):
        cv2.imwrite(str(tmp_path / name), np.full((16, 16, 4), (0, 200, 240, 255), np.uint8))
    cv2.imwrite(str(context.aerialmap), np.full((128, 96, 3), 180, np.uint8))
    (source / 'nodes.xml').write_text('<nodes><node id="a" x="4" y="0" type="dead_end"/>'
                                     '<node id="b" x="4" y="12.7" type="dead_end"/></nodes>')
    (source / 'edges.xml').write_text('<edges><edge id="up" from="a" to="b" speed="10" '
                                     'spreadType="center"><lane index="0" width="3" '
                                     'shape="4,0 4,12.7"/></edge></edges>')
    subprocess.run(['netconvert', '-n', str(source / 'nodes.xml'), '-e', str(source / 'edges.xml'),
                    '-o', str(source / 'net.xml'), '--offset.disable-normalization', 'true'],
                   check=True, capture_output=True)
    (source / 'geometry-evidence.json').write_text(json.dumps({
        'calibration': {'homography': [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}}))
    manifest = {'context': {'project_id': str(context.project_id),
                           'calibration_id': str(context.calibration_id),
                           'current_run_id': str(uuid4()),
                           'aerial_grid_width': 96, 'aerial_grid_height': 128, 'grid_meters': 0.1},
                'files': {name: digest(source / name) for name in ('net.xml', 'geometry-evidence.json')}}
    (source / 'network-export-manifest.json').write_text(json.dumps(manifest))
    rows = [dict(flag=5, frameid=frame, classid=2, physical_time_seconds=frame / 12,
                 center_x_m=4.0, center_y_m=8.0 - frame * .1, safety_heading_rad=-math.pi/2,
                 bottom_center_x_m=4.0, bottom_center_y_m=10.25 - frame * .1,
                 speed_mps=None if frame == 2 else 1.2, acceleration_mps2=None)
            for frame in (2, 3, 5, 8)]
    return context, source, rows


def test_two_variants_have_identical_overlay_positions_timing_and_gaps(sample, tmp_path, monkeypatch):
    # Reproduce the actual systemd environment, which has no SUMO_HOME.
    monkeypatch.delenv('SUMO_HOME', raising=False)
    context, source, rows = sample
    old_digest = digest(context.aerialmap)
    calls = []
    original = aerial_replay.draw_vehicle_overlay
    def record(frame, vehicle_id, point, colour, **kwargs):
        calls.append((vehicle_id, point))
        original(frame, vehicle_id, point, colour, **kwargs)
    import sumo_native_display
    original_labels = sumo_native_display.draw_vehicle_labels
    def record_labels(frame, labels, **kwargs):
        calls.extend((int(vehicle), point) for vehicle, point in labels)
        original_labels(frame, labels, **kwargs)
    with patch.object(aerial_replay, 'draw_vehicle_overlay', side_effect=record), \
         patch.object(sumo_native_display, 'draw_vehicle_labels', side_effect=record_labels):
        result = build_export(context, rows, {}, source, tmp_path / 'output',
                              tmp_path / 'streams' / 'sumo' / 'index.m3u8')
        sumo_points = list(calls)
        calls.clear()
        aerial_replay.render_aerial_replay(
            context.aerialmap, tmp_path / 'original.mp4',
            {r['frameid']: [(r['flag'], r['bottom_center_x_m'], r['bottom_center_y_m'])] for r in rows},
            grid_meters=context.grid_meters, fps=context.fps, frame_count=context.frame_count)
    assert sumo_points == calls
    assert len(calls) == len(rows)
    background = cv2.imread(str(tmp_path / 'output/network.png'))
    assert background[50, 40].max() < 20  # known lane centre: x=4m
    assert background[50, 10].min() > 230  # outside the native road
    assert digest(context.aerialmap) == old_digest
    assert result['frame_count'] == context.frame_count
    for video in (tmp_path / 'output' / 'sumo-replay.mp4', tmp_path / 'original.mp4'):
        cap = cv2.VideoCapture(str(video))
        assert cap.get(cv2.CAP_PROP_FRAME_COUNT) == context.frame_count
        assert cap.get(cv2.CAP_PROP_FPS) == context.fps
        assert (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (96, 128)
        cap.release()
    playlist = tmp_path / 'streams' / 'sumo' / 'index.m3u8'
    assert '#EXT-X-ENDLIST' in playlist.read_text()
    assert (tmp_path / 'output' / 'sumo-export.zip').is_file()
    with pytest.raises(FileExistsError):
        build_export(context, rows, {}, source, tmp_path / 'output', playlist)


def test_missing_home_fix_does_not_disable_xml_validation(sample, tmp_path, monkeypatch):
    import sumo_display_export as exporter
    monkeypatch.delenv('SUMO_HOME', raising=False)
    original = exporter.export_demand
    def invalid_demand(rows, geometry, output, **kwargs):
        original(rows, geometry, output, **kwargs)
        path = output / 'routes.rou.xml'
        tree = ET.parse(path)
        ET.SubElement(tree.getroot(), 'notASumoElement')
        tree.write(path)
    monkeypatch.setattr(exporter, 'export_demand', invalid_demand)
    context, source, rows = sample
    output = tmp_path / 'output'
    playlist = tmp_path / 'streams/sumo/index.m3u8'
    with pytest.raises(ValueError, match='SUMO XML rejected routes.rou.xml'):
        build_export(context, rows, {}, source, output, playlist)
    assert not output.exists()
    assert not playlist.parent.exists()


def test_fcd_preserves_time_front_pose_and_missing_speed(sample, tmp_path):
    context, source, rows = sample
    export_observations(rows, tmp_path, height_m=12.7, offset=(2, -3))
    steps = ET.parse(tmp_path / 'observed.fcd.xml').getroot()
    assert [float(s.attrib['time']) for s in steps] == [r['physical_time_seconds'] for r in rows]
    assert 'speed' not in steps[0][0].attrib
    for step, row in zip(steps, rows):
        attrs = step[0].attrib
        assert float(attrs['x']) == pytest.approx(6.0)
        assert 12.7 - (float(attrs['y']) + 3) - 2.25 * math.sin(row['safety_heading_rad']) == pytest.approx(row['center_y_m'])


def test_reject_foreign_or_changed_network_before_any_output(sample, tmp_path):
    context, source, rows = sample
    context.project_id = uuid4()
    with pytest.raises(ValueError, match='project_id'):
        build_export(context, rows, {}, source, tmp_path / 'out', tmp_path / 'hls' / 'index.m3u8')
    assert not (tmp_path / 'out').exists()


def test_network_offset_preserves_canvas(sample):
    context, source, _ = sample
    network = source / 'net.xml'
    first, _, _ = network_canvas(network, width=96, height=128, grid_meters=.1)
    tree = ET.parse(network)
    tree.getroot().find('location').set('netOffset', '2,-3')
    for element in tree.getroot().iter():
        if 'shape' in element.attrib:
            points = [tuple(map(float, point.split(','))) for point in element.attrib['shape'].split()]
            element.set('shape', ' '.join(f'{x+2},{y-3}' for x, y in points))
    tree.write(network)
    shifted, _, _ = network_canvas(network, width=96, height=128, grid_meters=.1)
    np.testing.assert_array_equal(first, shifted)


def test_corrupt_network_rejected(sample):
    context, source, _ = sample
    (source / 'net.xml').write_text('<net/>')
    with pytest.raises(ValueError, match='checksum'):
        validate_network_source(source, context, 96, 128)


def test_unqualified_physical_pose_still_appears_in_display_and_is_audited(sample, tmp_path):
    context, source, rows = sample
    rows[0]['center_x_m'] = None
    tracks = export_observations(rows, tmp_path, height_m=12.7, offset=(0., 0.))
    assert sum(map(len, tracks.values())) == len(rows)
    fcd = ET.parse(tmp_path / 'observed.fcd.xml').getroot()
    assert sum(len(step) for step in fcd) == len(rows)-1
    excluded = json.loads((tmp_path/'fcd-exclusions.json').read_text())
    assert excluded == [{'flag': rows[0]['flag'], 'frameid': rows[0]['frameid'],
                         'reason': 'missing_or_nonfinite_center_x_m'}]


def test_append_runs_after_original_finalization(tmp_path):
    pipeline = object.__new__(Pipeline)
    pipeline.run_id = uuid4()
    pipeline.context = SimpleNamespace(project_id=uuid4(), run_root=tmp_path)
    pipeline.dsn, pipeline.password = '', None
    calls = []
    names = ['preflight', 'tracking', 'verify_tracks', 'aerial_replay', 'physical_time',
             'physical_kinematics', 'traffic', 'ttc_and_geometry', 'pet_and_ppet',
             'remaining_metrics', 'descriptions', 'report', 'manifest', 'audit', 'finalize',
             'sumo_display_export', 'vissim_export']
    for name in names:
        setattr(pipeline, name, Mock(side_effect=lambda *args, name=name: calls.append(name)))
    with patch('full_analysis._connect', return_value=MagicMock()):
        pipeline.run()
    assert calls == names


def test_supplementary_failure_does_not_recompute_or_finalize_original(tmp_path):
    pipeline = object.__new__(Pipeline)
    pipeline.run_id = uuid4()
    pipeline.context = SimpleNamespace(run_root=tmp_path, casename='fixture')
    pipeline.hls_root = tmp_path / 'streams'
    pipeline.stage_complete = Mock(return_value=False)
    pipeline._begin_stage = Mock(return_value=1)
    pipeline._finish_stage = Mock()
    pipeline.python_command = Mock(side_effect=RuntimeError('missing network'))
    pipeline.finalize = Mock()
    result = pipeline.sumo_display_export()
    assert result['status'] == 'failed'
    pipeline._finish_stage.assert_called_once()
    assert pipeline._finish_stage.call_args.kwargs['status'] == 'failed'
    pipeline.finalize.assert_not_called()


def test_frontend_http_can_select_both_variants_and_download_sumo_files(tmp_path):
    import hashlib
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from api_client import ApiClient
    from api_sumo_display import verify_variants
    from test_run_artifact_routes import FakeCursor, RunArtifactRouteTest
    run_id = uuid4()
    artifacts = []
    for kind in ('aerial_replay_hls', 'sumo_replay_hls', 'sumo_network_image',
                 'sumo_export_bundle', 'sumo_display_manifest'):
        content = json.dumps({'run_id': str(run_id), 'variant': 'sumo'}).encode()
        path = tmp_path / kind
        path.write_bytes(content)
        artifacts.append(dict(id=uuid4(), run_id=run_id, artifact_type=kind,
            stage='sumo_display_export', storage_backend='local', storage_key=kind,
            relative_path=kind, checksum_sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content), mime_type='application/json', version=1,
            metadata={'path_url': f'/hls/fixture/{run_id}/{kind}/index.m3u8'},
            created_at=datetime.now(timezone.utc)))
    class Cursor(FakeCursor):
        def fetchone(self):
            if 'public._systeminfo' in self.query:
                return {'value': str(tmp_path)}
            return next((a for a in artifacts if a['id'] == self.parameters[0]), None)
    cursor = Cursor(artifacts=artifacts)
    helper = RunArtifactRouteTest()
    app = helper._app(cursor)
    with TestClient(app) as http:
        api = ApiClient('http://testserver', http_client=http)
        result = verify_variants(api, str(run_id))
    assert result['passed']
    denied = helper._app(cursor, authorize=False)
    with TestClient(denied) as http:
        assert http.get(f'/api/runs/{run_id}/artifacts').status_code == 404


def test_registration_is_separate_and_retry_validates_bundle(sample, tmp_path):
    context, source, rows = sample
    context.run_root = tmp_path / 'run'
    context.casename = 'fixture'
    context.data_root = tmp_path
    output = context.run_root / 'sumo'
    playlist = tmp_path / 'streams' / context.casename / str(context.run_id) / 'sumo' / 'index.m3u8'
    build_export(context, rows, {}, source, output, playlist)
    pipeline = object.__new__(Pipeline)
    pipeline.context, pipeline.run_id = context, context.run_id
    pipeline.hls_root = tmp_path / 'streams'
    pipeline.dsn, pipeline.password = '', None
    pipeline.stage_complete = Mock(return_value=False)
    pipeline._begin_stage = Mock(return_value=1)
    pipeline._finish_stage = Mock()
    pipeline.python_command = Mock()
    pipeline._register_artifact = Mock()
    with patch('full_analysis._connect', return_value=MagicMock()):
        result = pipeline.sumo_display_export()
    assert result['status'] == 'succeeded'
    assert {call.args[2] for call in pipeline._register_artifact.call_args_list} == {
        'sumo_network_image', 'sumo_replay_video', 'sumo_export_bundle',
        'sumo_display_manifest', 'sumo_replay_hls'}
    pipeline.python_command.assert_not_called()
    pipeline._register_artifact.reset_mock()
    (output / 'sumo-export.zip').write_bytes(b'corrupted')
    result = pipeline.sumo_display_export()
    assert result['status'] == 'failed'
    assert 'checksum mismatch' in result['error']
    pipeline._register_artifact.assert_not_called()
