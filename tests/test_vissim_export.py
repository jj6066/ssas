import csv
import json
import math
import shutil
import subprocess
from uuid import UUID, uuid4
import xml.etree.ElementTree as ET
import zipfile

import pytest

from vissim_export import BUNDLES, digest, observations, prepare, verify_export


def rows():
    return [dict(flag=7, frameid=frame, classid=2, physical_time_seconds=t,
                 center_x_m=4.0, center_y_m=y, safety_heading_rad=-math.pi / 2,
                 speed_mps=None, acceleration_mps2=None)
            for frame, t, y in ((3, .4, 8), (6, 1.1, 7))]


def test_preserves_time_gaps_pose_and_offset_without_lane_snapping():
    sample, excluded = observations(rows(), height_m=10, offset=(100, -30), frame_count=12)
    assert not excluded
    assert [r['time_seconds'] for r in sample] == [.4, 1.1]
    assert [r['frameid'] for r in sample] == [3, 6]
    assert sample[0]['center_x_m'] == 104
    assert sample[0]['center_y_m'] == -28
    assert sample[0]['front_y_m'] == -25.75
    assert sample[0]['rear_y_m'] == -30.25
    assert sample[0]['speed_mps'] is None


def test_missing_pose_is_accounted_for_and_never_fabricated():
    source = rows()
    source[1]['center_x_m'] = None
    samples, excluded = observations(source, height_m=10, offset=(0, 0), frame_count=12)
    assert len(samples) == len(excluded) == 1
    assert excluded[0]['frameid'] == 6


@pytest.mark.parametrize('problem', ['duplicate', 'negative_time', 'nonfinite'])
def test_bad_observation_rejected(problem):
    source = rows()
    if problem == 'duplicate':
        source[1]['physical_time_seconds'] = source[0]['physical_time_seconds']
    elif problem == 'negative_time':
        source[0]['physical_time_seconds'] = -1
    else:
        source[0]['center_y_m'] = float('nan')
    with pytest.raises(ValueError):
        observations(source, height_m=10, offset=(0, 0), frame_count=12)


@pytest.fixture
def export(tmp_path):
    exe = shutil.which('netconvert')
    if not exe:
        pytest.skip('Requires installed SUMO netconvert')
    source = tmp_path / 'sumo'
    source.mkdir()
    (source / 'nodes.xml').write_text('<nodes><node id="a" x="4" y="0"/>'
                                     '<node id="b" x="4" y="12"/></nodes>')
    (source / 'edges.xml').write_text('<edges><edge id="up" from="a" to="b" '
                                     'numLanes="1" width="3" speed="10"/></edges>')
    subprocess.run([exe, '-n', str(source / 'nodes.xml'), '-e', str(source / 'edges.xml'),
                    '-o', str(source / 'net.xml'), '--offset.disable-normalization', 'true'],
                   capture_output=True, check=True)
    (source / 'source-observations.json').write_text(json.dumps(rows()))
    (source / 'routes.rou.xml').write_text('<routes/>')
    for name in ('demand-assignments.json', 'existing-traffic.json'):
        (source / name).write_text('[]')
    run_id = uuid4()
    manifest = dict(run_id=str(run_id), project_id=str(uuid4()), calibration_id=str(uuid4()),
                    variant='sumo', height=101, grid_meters=.1, frame_count=12,
                    files={p.name: digest(p) for p in source.iterdir()})
    (source / 'display-manifest.json').write_text(json.dumps(manifest))
    return source, run_id, exe


def test_two_bundles_checksums_and_no_native_success_claim(export, tmp_path):
    source, run_id, exe = export
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    output = tmp_path / 'vissim'
    report = prepare(source, output, run_id=run_id, netconvert=exe)
    assert report['status'] == 'prepared_not_native_validated'
    assert set(report['native_validation'].values()) == {'not_run'}
    assert ET.parse(output / 'network.xodr').find('header').get('revMinor') == '4'
    assert len(list(csv.DictReader((output / 'observations.csv').open()))) == 2
    for name in ('simulation-inputs.zip', 'replay-inputs.zip'):
        with zipfile.ZipFile(output / name) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            import hashlib
            for member, expected in manifest['files'].items():
                assert hashlib.sha256(archive.read(member)).hexdigest() == expected
    assert before == {p.name: p.read_bytes() for p in source.iterdir()}
    with pytest.raises(FileExistsError):
        prepare(source, output, run_id=run_id, netconvert=exe)


def test_wrong_run_and_corrupt_source_never_published(export, tmp_path):
    source, run_id, exe = export
    output = tmp_path / 'vissim'
    with pytest.raises(ValueError, match='different Run'):
        prepare(source, output, run_id=uuid4(), netconvert=exe)
    (source / 'source-observations.json').write_text('[]')
    with pytest.raises(ValueError, match='checksum'):
        prepare(source, output, run_id=run_id, netconvert=exe)
    assert not output.exists()


def test_publication_checks_lineage_and_corruption(export, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock, MagicMock, patch
    from full_analysis import Pipeline
    source, run_id, exe = export
    output = tmp_path / 'vissim'
    report = prepare(source, output, run_id=run_id, netconvert=exe)
    pipeline = object.__new__(Pipeline)
    pipeline.run_id = run_id
    pipeline.context = SimpleNamespace(run_root=tmp_path, project_id=UUID(report['project_id']),
                                       calibration_id=UUID(report['calibration_id']))
    pipeline.dsn, pipeline.password = '', None
    pipeline.stage_complete = Mock(return_value=False)
    pipeline._begin_stage = Mock(return_value=1)
    pipeline._finish_stage = Mock()
    pipeline.python_command = Mock()
    pipeline._register_artifact = Mock()
    with patch('full_analysis._connect', return_value=MagicMock()):
        result = pipeline.vissim_export()
        assert result['status'] == 'succeeded'
        assert result['validation_status'] == 'prepared_not_native_validated'
        assert len(pipeline._register_artifact.call_args_list) == 3
        pipeline.python_command.assert_not_called()
        pipeline._register_artifact.reset_mock()
        (output / 'simulation-inputs.zip').write_bytes(b'corrupted')
        result = pipeline.vissim_export()
        assert result['status'] == 'failed'
        pipeline._register_artifact.assert_not_called()
        assert pipeline._finish_stage.call_args.kwargs['status'] == 'failed'


def test_http_downloads_verify_both_archives_and_preserve_authorization(export, tmp_path):
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from api_client import ApiClient
    from api_vissim_export import verify_downloads
    from test_run_artifact_routes import FakeCursor, RunArtifactRouteTest
    source, run_id, exe = export
    output = tmp_path / 'vissim'
    report = prepare(source, output, run_id=run_id, netconvert=exe)
    artifacts = []
    for filename, kind in {**BUNDLES, 'manifest.json': 'vissim_export_manifest'}.items():
        path = output / filename
        artifacts.append(dict(id=uuid4(), run_id=run_id, artifact_type=kind,
            stage='vissim_export', storage_backend='local', storage_key=str(path.relative_to(tmp_path)),
            relative_path=str(path.relative_to(tmp_path)), checksum_sha256=digest(path),
            size_bytes=path.stat().st_size, mime_type='application/zip' if kind.endswith('_bundle') else 'application/json',
            version=1, created_at=datetime.now(timezone.utc), metadata={
                'validation_status': report['status'], 'native_validation': report['native_validation'],
                'target_versions': report['target_versions'], 'format_scope': 'input_data_only'}))
    class Cursor(FakeCursor):
        allowed = True
        def fetchone(self):
            if 'public._systeminfo' in self.query:
                return {'value': str(tmp_path)}
            assert 'member.user_id=%s' in self.query
            return next((a for a in artifacts if a['id'] == self.parameters[0]), None) if self.allowed else None
    cursor = Cursor(artifacts=artifacts)
    helper = RunArtifactRouteTest()
    with TestClient(helper._app(cursor)) as http:
        api = ApiClient('http://testserver', http_client=http)
        assert verify_downloads(api, run_id)['passed']
        cursor.allowed = False
        assert http.get(f'/api/artifacts/{artifacts[0]["id"]}/content').status_code == 404
    with TestClient(helper._app(cursor, authorize=False)) as http:
        assert http.get(f'/api/runs/{run_id}/artifacts').status_code == 404


def test_vissim_failure_does_not_replace_original_analysis_result():
    from types import SimpleNamespace
    from unittest.mock import Mock, MagicMock, patch
    from full_analysis import Pipeline
    pipeline = object.__new__(Pipeline)
    pipeline.run_id = uuid4()
    pipeline.context = SimpleNamespace(project_id=uuid4(), run_root='/fixture')
    pipeline.dsn, pipeline.password = '', None
    calls = []
    names = ('preflight', 'tracking', 'verify_tracks', 'aerial_replay', 'physical_time',
             'physical_kinematics', 'traffic', 'ttc_and_geometry', 'pet_and_ppet',
             'remaining_metrics', 'descriptions', 'report', 'manifest', 'audit', 'finalize',
             'sumo_display_export', 'vissim_export')
    def effect(name):
        def invoke(*args):
            calls.append(name)
            return {'status': 'failed', 'error': 'fixture export error'} if name == 'vissim_export' else {}
        return invoke
    for name in names:
        setattr(pipeline, name, Mock(side_effect=effect(name)))
    with patch('full_analysis._connect', return_value=MagicMock()):
        result = pipeline.run()
    assert calls == list(names)
    assert result['status'] == 'qa_required'
    assert result['vissim_export']['status'] == 'failed'
