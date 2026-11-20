from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from ssas_api.video_intake import validate_interval
from ssas_api.analysis_jobs import require_physical_time, PhysicalTimeRequiredError
from workers.video_intake_worker import parse_clock, clock_anchors, UnreliableClock, validate_video, InvalidVideo


def test_manual_interval_requires_zone_and_positive_elapsed():
    now = datetime.now(timezone.utc)
    for start,end in ((now.replace(tzinfo=None),now),(now,now),(now,now-timedelta(seconds=1))):
        with pytest.raises(HTTPException) as error:
            validate_interval(start,end)
        assert error.value.status_code == 422
        assert error.value.detail["code"] == "invalid_physical_time"
    validate_interval(now,now+timedelta(seconds=1))


def test_clock_does_not_invent_missing_date_or_choose_ambiguous_clock():
    for text in ("12:00:00", "no clock", "2026-11-13 12:00:00 2026-11-13 12:00:01"):
        with pytest.raises(UnreliableClock):
            parse_clock(text,"Asia/Taipei")
    assert parse_clock("2026-11-13 12:00:00","Asia/Taipei").utcoffset() == timedelta(hours=8)
    with pytest.raises(UnreliableClock):
        parse_clock("2026-11-01 01:30:00","America/New_York")


def test_clock_interval_uses_only_two_endpoints():
    start=datetime(2026,11,13,tzinfo=timezone.utc)
    endpoints=[(0,start),(60,start+timedelta(seconds=20))]
    assert clock_anchors(endpoints,61) == endpoints
    assert clock_anchors([(1,start),(59,start+timedelta(seconds=20))],61) == endpoints
    for bad in (endpoints[:1], [(0,start),(60,start)],
                [(0,start),(60,start-timedelta(seconds=1))],list(reversed(endpoints))):
        with pytest.raises(UnreliableClock):
            clock_anchors(bad,61)


def test_endpoint_recognition_skips_missing_end_frames_and_never_reads_middle(monkeypatch):
    from workers import video_intake_worker as worker
    start=datetime(2026,11,13,tzinfo=timezone.utc)
    calls=[]
    def read(image,*args):
        calls.append(image)
        if image in (0,99):
            raise UnreliableClock("unreadable")
        return start if image==1 else start+timedelta(seconds=20)
    monkeypatch.setattr(worker,'read_clock',read)
    monkeypatch.setattr(worker.shutil,'which',lambda _: '/test/tesseract')
    anchors,evidence=worker.recognize([(f,f) for f in (0,1,50,98,99)],'UTC',100,window_frames=2)
    assert calls==[0,1,99,98]
    assert anchors==[(0,start),(99,start+timedelta(seconds=20))]
    assert [x['frame_number'] for x in evidence['observations']]==[1,98]
    assert evidence['boundary_times_approximate'] is True


def test_missing_endpoint_requires_manual_but_engine_error_does_not(monkeypatch):
    from workers import video_intake_worker as worker
    monkeypatch.setattr(worker.shutil,'which',lambda _: '/test/tesseract')
    for error in (UnreliableClock("no clock"),RuntimeError("engine failed")):
        def read(*args):
            raise error
        monkeypatch.setattr(worker,'read_clock',read)
        with pytest.raises(type(error)):
            worker.recognize([(0,0),(99,99)],'UTC',100,window_frames=1)


def test_endpoint_window_uses_frame_rate_and_does_not_overlap():
    from workers.video_intake_worker import endpoint_window
    assert endpoint_window(13443,3.75)==4
    assert endpoint_window(2,30)==1
    assert endpoint_window(3,30)==1


def test_analysis_gate_reports_pending_state_without_creating_work():
    cur=Mock()
    cur.fetchone.side_effect=[None,{"status":"recognizing_time"}]
    with pytest.raises(PhysicalTimeRequiredError) as error:
        require_physical_time(cur,uuid4())
    assert error.value.state == "recognizing_time"
    assert all("INSERT" not in call.args[0] for call in cur.execute.call_args_list)


def test_real_decoder_rejects_fake_video(tmp_path):
    bad=tmp_path/"invalid.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(InvalidVideo):
        validate_video(bad,tmp_path)


def test_route_dependency_is_identity_not_query_parameter():
    from fastapi import FastAPI
    from ssas_api.video_intake import register_video_intake_routes
    app = FastAPI()
    register_video_intake_routes(app,Mock(),lambda: {"id":uuid4()},Mock())
    schema=app.openapi()
    for path, methods in schema["paths"].items():
        for operation in methods.values():
            assert not any(p["name"]=="user" for p in operation.get("parameters",[])),path


def test_deferred_queue_waits_for_calibration_and_reuses_existing_job(monkeypatch):
    import ssas_api.video_intake as intake_module
    cur=Mock()
    video_id,project_id,calibration_id,job_id=uuid4(),uuid4(),uuid4(),uuid4()
    intake={"id":uuid4(),"video_asset_id":video_id,"created_by":uuid4(),"analysis_job_id":None}
    project={"id":calibration_id,"project_id":project_id,"project_status":"draft",
             "pending_run_id":None,"current_run_id":None,"status":"draft"}
    monkeypatch.setattr(intake_module,"reliable_basis",lambda *a:{"id":uuid4()})
    enqueue=Mock()
    monkeypatch.setattr(intake_module,"enqueue_project_reanalysis",enqueue)
    cur.fetchone.return_value=project
    intake_module.continue_analysis(cur,intake)
    enqueue.assert_not_called()
    project=project|{"status":"active","pending_run_id":uuid4()}
    cur.fetchone.side_effect=[project,{"id":job_id}]
    intake_module.continue_analysis(cur,intake)
    enqueue.assert_not_called()
    assert cur.execute.call_args.args[1] == (job_id,intake["id"])


def test_deferred_queue_uses_current_project_calibration(monkeypatch):
    import ssas_api.video_intake as intake_module
    from types import SimpleNamespace
    cur=Mock()
    intake={"id":uuid4(),"video_asset_id":uuid4(),"created_by":uuid4(),"analysis_job_id":None}
    project={"id":uuid4(),"project_id":uuid4(),"etag":uuid4(),"project_status":"draft",
             "pending_run_id":None,"current_run_id":None,"status":"active",
             "image_control_points":{},"geographic_control_points":{},
             "homography_image_to_ground":[],"aerial_grid_width":1,"aerial_grid_height":1,"grid_meters":1}
    monkeypatch.setattr(intake_module,"reliable_basis",lambda *a:{"id":uuid4()})
    enqueue=Mock(return_value=SimpleNamespace(job_id=uuid4()))
    monkeypatch.setattr(intake_module,"enqueue_project_reanalysis",enqueue)
    cur.fetchone.side_effect=[project,{"ready":1}]
    intake_module.continue_analysis(cur,intake)
    assert enqueue.call_args.kwargs["project_id"] == project["project_id"]
    assert enqueue.call_args.kwargs["calibration_etag"] == project["etag"]


@pytest.mark.parametrize('mode,expected',[('ocr_only','time_recognition_failed'),
                                        ('ocr_with_manual_fallback','input_required')])
def test_worker_missing_clock_honors_saved_policy(tmp_path,monkeypatch,mode,expected):
    from unittest.mock import MagicMock
    from types import SimpleNamespace
    import hashlib
    from workers import video_intake_worker as worker
    source=tmp_path/'source.mp4';source.write_bytes(b'test source')
    intake={'id':uuid4(),'video_asset_id':uuid4(),'reference_id':uuid4(),'status':'validating',
            'artifact_id':uuid4(),'metadata':{},'time_acquisition_mode':mode}
    artifact={'relative_path':source.name,'size_bytes':source.stat().st_size,
              'checksum_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'timezone':'UTC'}
    cur=MagicMock();cur.fetchone.side_effect=[artifact,{'value':str(tmp_path)},intake]
    conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
    monkeypatch.setattr(worker,'validate_video',lambda *args:(SimpleNamespace(frame_count=10,fps=5),[(0,source),(9,source)]))
    monkeypatch.setattr(worker,'command',lambda *args,**kwargs:'')
    def no_clock(*args,**kwargs): raise worker.UnreliableClock('missing clock')
    monkeypatch.setattr(worker,'recognize',no_clock)
    publish=Mock();monkeypatch.setattr(worker,'publish_basis',publish)
    worker.process_intake(conn,intake)
    assert conn.execute.call_args.args[1][0]==expected
    publish.assert_not_called()


def test_ocr_only_refuses_manual_time_even_with_valid_membership():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from unittest.mock import MagicMock
    from api_client import ApiClient
    from ssas_api.video_intake import register_video_intake_routes
    cur=MagicMock();cur.fetchone.side_effect=[{'membership_role':'owner'},
        {'time_acquisition_mode':'ocr_only','reference_id':uuid4()}]
    conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
    pool=MagicMock();pool.connection.return_value.__enter__.return_value=conn
    app=FastAPI();register_video_intake_routes(app,pool,lambda:{'id':uuid4()},Mock())
    with TestClient(app) as http:
        api=ApiClient('http://testserver',http_client=http)
        response=api.request('PUT',f'/api/videos/{uuid4()}/physical-time',payload={
            'reference_id':str(uuid4()),'actual_start_at':'2026-01-01T00:00:00Z','actual_end_at':'2026-01-01T00:01:00Z'})
        api.expect(response,403)
        assert isinstance(api.json(response)['detail'],str)
    assert cur.execute.call_count==2


def test_manual_preference_validates_video_but_never_invokes_ocr(tmp_path,monkeypatch):
    from unittest.mock import MagicMock
    from types import SimpleNamespace
    import hashlib
    from workers import video_intake_worker as worker
    source=tmp_path/'source.mp4';source.write_bytes(b'validated video')
    intake={'id':uuid4(),'video_asset_id':uuid4(),'reference_id':uuid4(),'status':'validating',
            'artifact_id':uuid4(),'metadata':{},'time_acquisition_mode':'ocr_with_manual_fallback',
            'auto_recognize_time':False}
    artifact={'relative_path':source.name,'size_bytes':source.stat().st_size,
              'checksum_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'timezone':'UTC'}
    cur=MagicMock();cur.fetchone.side_effect=[artifact,{'value':str(tmp_path)},intake]
    conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
    validate=Mock(return_value=(SimpleNamespace(frame_count=10,fps=5),[(0,source),(9,source)]))
    monkeypatch.setattr(worker,'validate_video',validate)
    monkeypatch.setattr(worker,'command',lambda *args,**kwargs:'')
    ocr=Mock(side_effect=AssertionError('OCR must not run'))
    monkeypatch.setattr(worker,'recognize',ocr)
    publish=Mock();monkeypatch.setattr(worker,'publish_basis',publish)
    worker.process_intake(conn,intake)
    validate.assert_called_once();ocr.assert_not_called();publish.assert_not_called()
    assert "status='input_required'" in cur.execute.call_args.args[0]
    assert intake['metadata']['time_reason']['code']=='manual_time_requested'
