"""Keep existing API response shapes while sourcing observations from carlist."""
from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException
import pytest

# Isolated import configuration; these are not production credentials.
os.environ.setdefault('SSAS_DATABASE_DSN', 'postgresql://unused')
os.environ.setdefault('SSAS_JWT_SECRET', 'x' * 32)
os.environ.setdefault('SSAS_OTP_SECRET', 'y' * 32)

from ssas_api import main
from ssas_api.conflict_routes import _load_conflict_point_trajectories, register_conflict_routes
from ssas_api.traffic_routes import register_traffic_routes

RETIRED = (
    'tracking.normalized_track_sample', 'tracking.physical_track_sample',
    'tracking.physical_kinematics_sample', 'analysis.kinematics_sample',
    'tracking.raw_track_sample', 'tracking.track_sample_source',
)


class Cursor:
    def __init__(self, responses):
        self.responses = deepcopy(responses)
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def execute(self, query, parameters=()):
        assert query.count('%s') == len(parameters)
        assert all(table not in query for table in RETIRED)
        self.queries.append((' '.join(query.split()), tuple(parameters)))
        self.result = self.responses.pop(0)

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.result


class Pool:
    def __init__(self, cursor):
        self._cursor = cursor

    def connection(self):
        return self

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def configure_main(monkeypatch, responses):
    cursor = Cursor(responses)
    monkeypatch.setattr(main, 'pool', Pool(cursor))
    monkeypatch.setattr(main, '_authorized_run', lambda _cur, _user, run_id: {'id': run_id})
    return cursor


PHYSICAL = {'physical_track_run_id': uuid4(), 'physical_kinematics_run_id': uuid4()}
BOUNDS = {'min_x': 0.0, 'min_y': 0.0, 'max_x': 27.36, 'max_y': 75.6}


def test_track_list_keeps_pagination_search_and_summary_contract(monkeypatch):
    run_id = uuid4()
    item = {'vehicle_id': 12, 'mean_speed_mps': 4.0, 'motion_source': 'physical_kinematics'}
    cursor = configure_main(monkeypatch, [PHYSICAL, {'total': 1}, [item]])
    result = main.list_run_tracks(run_id, {'id': uuid4()}, search='12', limit=500, offset=-1)
    assert result == {'run': {'id': run_id}, 'items': [item], 'total': 1, 'limit': 200, 'offset': 0}
    assert cursor.queries[-1][1] == (run_id, run_id, 12, 200, 0)
    assert 'physical_sample.flag = track.vehicle_id' in cursor.queries[-1][0]
    assert 'sample.acceleration_mps2' in cursor.queries[-1][0]


def test_physical_samples_preserve_both_clocks_bbox_and_downsampling(monkeypatch):
    run_id = uuid4()
    samples = [dict(
        frame_number=i, time_seconds=i * 0.3, physical_time_seconds=i * 0.4,
        physical_timestamp=datetime(2026, 10, 2, tzinfo=timezone.utc),
        x=1.0, y=2.0, speed_mps=4.0, acceleration_mps2=-1.0,
        source_kind='detected', speed_valid=True, acceleration_valid=True,
        bbox_x1=5, bbox_y1=6, bbox_x2=15, bbox_y2=26,
    ) for i in range(200)]
    cursor = configure_main(monkeypatch, [PHYSICAL, {'vehicle_id': 12}, BOUNDS, samples])
    result = main.get_track_samples(run_id, 12, {'id': uuid4()}, max_points=100)
    assert set(result) == {'track', 'motion_source', 'coordinate_bounds', 'sample_count', 'samples', 'motion_summary'}
    assert result['motion_source'] == 'physical_kinematics'
    assert result['sample_count'] == 200 and len(result['samples']) == 100
    assert result['samples'][0]['frame_number'] == 0
    assert result['samples'][-1]['frame_number'] == 199
    assert result['samples'][-1]['time_seconds'] != result['samples'][-1]['physical_time_seconds']
    assert result['motion_summary']['mean_speed_mps'] == 4.0
    query = cursor.queries[-1][0]
    assert 'sample.image_time_seconds AS time_seconds' in query
    assert 'basis.actual_start_at + sample.physical_time_seconds' in query
    assert 'sample.bbox_left + sample.bbox_width AS bbox_x2' in query


def test_missing_vehicle_remains_404(monkeypatch):
    configure_main(monkeypatch, [PHYSICAL, None])
    with pytest.raises(HTTPException) as error:
        main.get_track_samples(uuid4(), 999, {'id': uuid4()})
    assert error.value.status_code == 404


def test_trajectory_only_fallback_still_derives_motion_from_media_time(monkeypatch):
    samples = [dict(frame_number=i, time_seconds=float(i), x=float(i * 2), y=0.0,
                    source_kind='detected', bbox_x1=None, bbox_y1=None, bbox_x2=None, bbox_y2=None)
               for i in range(3)]
    configure_main(monkeypatch, [None, {'vehicle_id': 12}, BOUNDS, None, samples])
    result = main.get_track_samples(uuid4(), 12, {'id': uuid4()})
    assert result['motion_source'] == 'trajectory_derived'
    assert result['motion_summary']['mean_speed_mps'] == 2.0
    assert all(sample['acceleration_mps2'] == 0.0 for sample in result['samples'])


def test_conflict_geometry_uses_same_run_canonical_centres_and_physical_clock():
    event_id = uuid4()
    cursor = Cursor([[dict(event_id=event_id, vehicle_id=12, participant_order=1,
                           time_seconds=8.0, x=2.0, y=3.0)]])
    result = _load_conflict_point_trajectories(cursor, {'parameters': {'physical_kinematics_run_id': str(uuid4())}}, [event_id])
    assert result[event_id]['12'] == [{'time_seconds': 8.0, 'x': 2.0, 'y': 3.0}]
    assert 'physical.run_id=participant.run_id' in cursor.queries[0][0]
    assert 'kinematics.center_x_m AS x' in cursor.queries[0][0]


def test_conflict_detail_preserves_media_seek_aliases_and_canonical_pose():
    run_id, event_id = uuid4(), uuid4()
    analysis = dict(id=uuid4(), kinematics_run_id=None, version=1,
                    parameters={'physical_kinematics_run_id': str(uuid4())}, summary={})
    event = dict(id=event_id, event_type='rear_end', encounter_type='rear_end',
                 begin_time_seconds=8.0, critical_time_seconds=9.0, end_time_seconds=10.0,
                 severity='high', qa_status='needs_review', source_system='video',
                 metadata={'conflict_point_geometry': {'valid': False}},
                 aerial_x=None, aerial_y=None, latitude=None, longitude=None,
                 participants=[{'vehicle_id': 12}, {'vehicle_id': 13}], metrics={})
    sample = dict(vehicle_id=12, role='ego', frame_number=30, time_seconds=7.5,
                  x=2.0, y=3.0, speed_mps=4.0, longitudinal_acceleration_mps2=-1.0,
                  bbox_x1=5, bbox_y1=6, bbox_x2=15, bbox_y2=26)
    cursor = Cursor([analysis, event, [], [], [sample], []])
    app = FastAPI()
    register_conflict_routes(app, Pool(cursor), lambda: {}, lambda *_: {})
    endpoint = next(route.endpoint for route in app.routes if route.path == '/api/runs/{run_id}/conflicts/{event_id}')
    result = endpoint(run_id, event_id, {'id': uuid4()})
    assert set(result) == {'analysis', 'event', 'metric_samples', 'metric_registry', 'participant_samples', 'qa_reviews'}
    assert result['participant_samples']['12'] == [sample]
    query = cursor.queries[-2][0]
    assert 'sample.image_time_seconds AS time_seconds' in query
    assert 'sample.physical_time_seconds BETWEEN' in query
    assert 'sample.center_x_m AS x' in query


def test_traffic_event_speeds_keep_existing_names_and_missing_validity():
    analysis = dict(id=uuid4(), site_id=uuid4(), calibration_id=uuid4(), parameters={}, summary={}, availability={})
    event = dict(vehicle_id=12, critical_speed_mps=4.0, speed_valid=True)
    cursor = Cursor([analysis, None, [], [], [], [event], []])
    app = FastAPI()
    register_traffic_routes(app, Pool(cursor), lambda: {}, None, None)
    endpoint = next(route.endpoint for route in app.routes if route.path == '/api/runs/{run_id}/traffic-analysis')
    result = endpoint(uuid4(), bucket_seconds=300, user={'id': uuid4()})
    assert result['event_details']['hard_braking'] == [event]
    assert result['event_details']['hard_acceleration'] == []
    assert 'sample.run_id=event.run_id' in cursor.queries[-2][0]
    assert 'COALESCE(sample.derivative_valid,false) AS speed_valid' in cursor.queries[-2][0]


@pytest.mark.parametrize('name', ['main.py', 'conflict_routes.py', 'traffic_routes.py'])
def test_active_api_readers_never_use_retired_observation_tables(name):
    source = (Path(__file__).resolve().parents[1] / 'backend/ssas_api' / name).read_text()
    assert all(table not in source for table in RETIRED)


@pytest.mark.parametrize("kinematics", [True, False])
def test_physical_paging_uses_only_page_ids_for_motion(monkeypatch, kinematics):
    run_id = uuid4()
    physical = dict(PHYSICAL)
    if not kinematics:
        physical["physical_kinematics_run_id"] = None
    page = {"total": 5, "page_ids": [7, 11]}
    items = [{"vehicle_id": key} for key in page["page_ids"]]
    cursor = configure_main(monkeypatch, [physical, page, items])
    result = main.list_run_tracks(run_id, {"id": uuid4()}, limit=2, offset=2)
    assert result == {"run": {"id": run_id}, "items": items, "total": 5, "limit": 2, "offset": 2}
    selection, args = cursor.queries[1]
    assert args == (run_id, run_id, 2, 2)
    assert "physical_sample.flag = track.vehicle_id" in selection
    assert "physical_sample.physical_time_seconds IS NOT NULL LIMIT 1" in selection
    summary, args = cursor.queries[2]
    assert "track.vehicle_id = ANY" in summary and "OFFSET" not in summary
    if kinematics:
        assert "sample.flag = ANY" in summary and "GROUP BY sample.flag" in summary
        assert args == (run_id, [7, 11], run_id, [7, 11])
    else:
        assert "analysis.vehicle_kinematics_summary" in summary
        assert args == (run_id, [7, 11])


def test_physical_page_past_end_preserves_total_without_motion_query(monkeypatch):
    run_id = uuid4()
    cursor = configure_main(monkeypatch, [PHYSICAL, {"total": 3, "page_ids": []}])
    result = main.list_run_tracks(run_id, {"id": uuid4()}, limit=2, offset=4)
    assert result == {"run": {"id": run_id}, "items": [], "total": 3, "limit": 2, "offset": 4}
    assert len(cursor.queries) == 2


def test_unprocessed_tracks_keep_legacy_eligibility_and_order(monkeypatch):
    run_id = uuid4()
    cursor = configure_main(monkeypatch, [None, {"total": 3}, [{"vehicle_id": 5}]])
    result = main.list_run_tracks(run_id, {"id": uuid4()}, limit=2, offset=2)
    assert result["total"] == 3 and result["items"] == [{"vehicle_id": 5}]
    assert all("track.unusable_reason IS NULL" in q for q, _ in cursor.queries[1:])
    assert "ORDER BY track.vehicle_id LIMIT %s OFFSET %s" in cursor.queries[-1][0]
    assert cursor.queries[-1][1] == (run_id, 2, 2)
