"""Read-only local GET, or exercise both HTTP routes in a fresh disposable database."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from api_client import ApiClient
from api_test_runtime import load_backend, local_api_as_user, running_api_environment

BASE = '/api/admin/archived-projects'
MAINTENANCE = '/api/admin/database-maintenance'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'workers'))
import archive_maintenance as maintenance


def request(api, method, path, status):
    response = api.request(method, path)
    api.expect(response, status)
    body = api.json(response)
    if status >= 400:
        assert set(body) == {'detail'} and isinstance(body['detail'], str) and body['detail']
    return body


def submit(api, operation, status, **extra):
    response = api.request('POST', MAINTENANCE, payload=dict(operation=operation, **extra))
    api.expect(response, status)
    body = api.json(response)
    if status == 202:
        assert body['operation'] == operation and body['status'] == 'queued' and body['job_id']
    else:
        assert isinstance(body['detail'], str)
    return body


def listing(api, page=1, size=20):
    body = request(api, 'GET', f'{BASE}?page={page}&page_size={size}', 200)
    assert set(body) == {'total', 'items'} and len(body['items']) <= min(body['total'], size)
    for item in body['items']:
        assert set(item) == {'project_id','site_name','project_name','archived_at','size_bytes','can_delete','blocked_reason'}
        assert item['can_delete'] == (item['blocked_reason'] is None)
        assert item['size_bytes'] is None or item['size_bytes'] >= 0
    return body


def fixture(db, user, sitename, root, hls):
    def insert(stmt, *args):
        return db.execute('INSERT INTO ' + stmt + ' RETURNING id', args).fetchone()[0]

    def file(name, data=b'fixture'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    case = uuid4().hex
    trans = uuid4().hex
    directory = f'{trans}/{case}/projects'
    db.execute("INSERT INTO public._systeminfo(config_key,config_value) VALUES ('root_path',%s),('trans_directory',%s)",
               (Jsonb(str(root)), Jsonb(trans)))
    actor = insert('iam.app_user(email,display_name,is_system_admin) VALUES (%s,%s,true)', f'{uuid4()}@example.test', user)
    other = insert('iam.app_user(email) VALUES (%s)', f'{uuid4()}@example.test')
    workspace = insert('iam.workspace(name,owner_user_id) VALUES (%s,%s)', case, actor)
    site = insert('core.site(workspace_id,name,casename) VALUES (%s,%s,%s)', workspace, sitename, case)
    camera = insert('core.camera(site_id,name) VALUES (%s,%s)', site, case)
    calibration = insert('core.calibration_version(camera_id,version) VALUES (%s,1)', camera)

    def project(status):
        return insert('core.project(site_id,calibration_id,name,status) VALUES (%s,%s,%s,%s)',
                      site, calibration, str(uuid4()), status)

    def artifact(pid, path, kind='project_source_video', run=None):
        return insert('storage.artifact(site_id,project_id,artifact_type,relative_path,run_id) VALUES (%s,%s,%s,%s,%s)',
                      site, pid, kind, path, run)

    target, live, blocked = project('archived'), project('ready'), project('archived')
    video_path = f'{directory}/uploads/{uuid4()}.mp4'
    video = artifact(target, video_path)
    keep = [file(video_path)]
    asset = insert('core.video_asset(project_id,artifact_id) VALUES (%s,%s)', target, video)
    insert('core.video_asset(project_id,artifact_id) VALUES (%s,%s)', live, video)
    thumbnail = f'{directory}/uploads/{uuid4()}.jpg'
    thumb_id = artifact(target, thumbnail, 'video_thumbnail')
    db.execute('UPDATE storage.artifact SET metadata=%s WHERE id=%s',
               (Jsonb({'source_artifact_id':str(video)}), thumb_id))
    keep.append(file(thumbnail))
    exclusive = f'{directory}/uploads/{uuid4()}.mp4'
    exclusive_id = artifact(blocked, exclusive)
    insert('core.video_asset(project_id,artifact_id) VALUES (%s,%s)', blocked, exclusive_id)
    exclusive_path = file(exclusive)
    dataset_path = f'{directory}/uploads/{uuid4()}.mp4'
    dataset_video = artifact(target, dataset_path)
    keep.append(file(dataset_path))
    insert('core.aerialdata_dataset(calibration_id,source_artifact_id) VALUES (%s,%s)', calibration, dataset_video)
    map_path = f'{trans}/{case}/calibration/{calibration}/aerial.jpg'
    artifact(target, map_path, 'calibration_aerialmap')
    keep.append(file(map_path))
    alias = f'{directory}/uploads/{uuid4()}.mp4'
    artifact(target, alias)
    artifact(live, alias)
    keep.append(file(alias))
    ref = uuid4()
    frames = {key: {'relative_path': f'{directory}/uploads/{ref}/{key}.jpg'} for key in ('start','end')}
    delete = [file(frame['relative_path']) for frame in frames.values()]
    artifact(target, frames['start']['relative_path'], 'video_thumbnail')
    intake = insert("""core.video_intake(site_id,artifact_id,video_asset_id,created_by,status,metadata)
                       VALUES (%s,%s,%s,%s,'time_confirmed',%s)""", site, video, asset, actor, Jsonb({'frames': frames}))
    calibration_job = insert("""core.calibration_job(site_id,camera_id,calibration_id,reference_video_artifact_id,
                                 project_id,base_etag,input_snapshot,status)
                                 VALUES (%s,%s,%s,%s,%s,%s,'{}','completed')""",
                             site, camera, calibration, video, target, uuid4())
    basis = None
    for version in (1, 2):
        basis = insert("""core.video_time_basis(video_asset_id,version,supersedes_id,status,source_kind,mapping_kind,
                          video_checksum_sha256,actual_start_at,actual_end_at,actual_elapsed_seconds,decoded_frame_count,
                          seconds_per_frame) VALUES (%s,%s,%s,'candidate','user_supplied_capture_interval','linear_interval',
                          %s,now(),now()+interval '1 second',1,2,1)""", asset, version, basis, uuid4().hex)
        db.execute("""INSERT INTO core.video_time_anchor(time_basis_id,frame_number,physical_timestamp)
                      VALUES (%s,0,now())""", (basis,))
    runs = []
    for status in ('superseded','qa_required'):
        run = insert('core.processing_run(project_id,calibration_id,status,supersedes_run_id) VALUES (%s,%s,%s,%s)',
                     target, calibration, status, runs[-1] if runs else None)
        runs.append(run)
        insert("""tracking.physical_track_run(run_id,time_basis_id,version,status,source_checksum_sha256)
                  VALUES (%s,%s,1,'succeeded',%s)""", run, basis, uuid4().hex)
        manifest = insert("storage.run_manifest(run_id,schema_version,manifest,checksum_sha256) VALUES (%s,'1','{}',%s)",
                          run, uuid4().hex)
        db.execute('UPDATE core.processing_run SET manifest_id=%s WHERE id=%s', (manifest,run))
        job = insert("core.analysis_job(run_id,source_video_artifact_id,status) VALUES (%s,%s,'succeeded')", run, video)
        db.execute("""INSERT INTO tracking.carlist(run_id,frameid,image_time_seconds,bottom_center_x_px,bottom_center_y_px)
                      VALUES (%s,1,0,1,1)""", (run,))
        insert("review.review_task(workspace_id,object_type,object_id) VALUES (%s,'run',%s)", workspace, run)
        dest = f'{directory}/runs/{run}/videos/overlay.mp4'
        artifact(target, dest, 'tracking_overlay_video', run)
        delete.extend([file(dest),file(f'{directory}/runs/{run}/analysis-config.json')])
        playlist = f'{hls.name}/{case}/{run}/tracking/index.m3u8'
        artifact(target, playlist, 'tracking_overlay_hls', run)
        delete.extend([file(playlist), file(str(Path(playlist).with_name('part.ts')))])
    db.execute('UPDATE core.project SET current_run_id=%s WHERE id=%s', (runs[-1], target))
    insert("core.processing_run(project_id,calibration_id,status) VALUES (%s,%s,'queued')", blocked, calibration)
    db.execute("""INSERT INTO audit.audit_event(actor_user_id,action,object_type,object_id,after_summary)
                  VALUES (%s,'project.archived','site',%s,%s)""", (actor,str(site),Jsonb({'project_id': str(target)})))
    return locals()


def exercise(db, user, sitename, root, maintenance_rows):
    hls = root / 'hls'
    f = fixture(db, user, sitename, root, hls)
    target, live = f['target'], f['live']
    path = f'{BASE}/{target}'
    backend = load_backend()
    if conninfo_to_dict(backend.settings.database_dsn)['dbname'] != db.info.dbname:
        raise RuntimeError('Unexpected API database')
    from ssas_api import archive_files
    original_roots = archive_files.roots

    def test_roots(cur, unused):
        locations, trans = original_roots(cur, hls)
        assert all(root in location.parents for location in locations.values())
        return locations, trans

    with patch.object(archive_files, 'roots', test_roots), local_api_as_user(user) as api:
        overrides = backend.app.dependency_overrides
        admin = overrides.pop(backend.current_user)
        for identity, status in [(None,401),(lambda: {'id':f['other']},403)]:
            if identity:
                overrides[backend.current_user] = identity
            request(api, 'GET', BASE, status)
            request(api, 'DELETE', path, status)
            request(api, 'GET', MAINTENANCE, status)
            submit(api, 'vacuum_full', status)
        overrides[backend.current_user] = admin
        assert request(api, 'GET', MAINTENANCE, 200) == {'status':'idle'}
        request(api, 'GET', f'{MAINTENANCE}?job_id={uuid4()}', 404)
        submit(api, 'invalid', 422)
        submit(api, 'check', 422, table='iam.app_user')
        submit(api, 'vacuum_full', 409)
        api.expect(api.http.post(MAINTENANCE, json={'operation':'check'},
                                 headers={'Origin':'https://invalid.example'}),403)
        request(api, 'GET', BASE+'?page=0', 422)
        request(api, 'DELETE', f'{BASE}/invalid', 422)
        api.expect(api.http.delete(path,headers={'Origin':'https://invalid.example'}),403)
        request(api, 'DELETE', f'{BASE}/{uuid4()}', 404)
        request(api, 'DELETE', f'{BASE}/{live}', 409)
        request(api, 'DELETE', f"{BASE}/{f['blocked']}", 409)
        assert listing(api,3,1) == {'items': [], 'total': 2}
        items = {r['project_id']:r for i in (1,2) for r in listing(api,i,1)['items']}
        assert items[str(target)]['can_delete'] and not items[str(f['blocked'])]['can_delete']
        assert items[str(target)]['size_bytes'] == sum(p.stat().st_size for p in f['delete'])
        with db.transaction():
            db.execute('SELECT id FROM core.project WHERE id=%s FOR UPDATE', (target,))
            request(api, 'DELETE', path,409)
        print('PASS authentication, roles, origin, pagination, size estimate, missing, active and queued')
        for table, key, busy, previous in [('analysis_job','job','running','succeeded'),
                                            ('calibration_job','calibration_job','processing','completed'),
                                            ('video_intake','intake','recognizing_time','time_confirmed')]:
            db.execute(f'UPDATE core.{table} SET status=%s WHERE id=%s', (busy,f[key]))
            request(api, 'DELETE', path,409)
            db.execute(f'UPDATE core.{table} SET status=%s WHERE id=%s', (previous,f[key]))
        db.execute("""INSERT INTO core.job_execution(kind,job_id,backend_pid,backend_start)
                      SELECT 'analysis',%s,pid,backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()""", (f['job'],))
        request(api, 'DELETE', path,409)
        db.execute("DELETE FROM core.job_execution WHERE job_id=%s", (f['job'],))
        outside = root / 'outside'
        outside.write_bytes(b'untouched')
        link = f['delete'][2].with_name('link')
        link.symlink_to(outside)
        request(api, 'DELETE', path,409)
        link.unlink()
        assert all(p.is_file() for p in f['delete'])
        print('PASS running jobs, intake, active worker, symlink refusal')
        db.execute('CREATE TABLE prevent_delete(project_id uuid REFERENCES core.project(id))')
        db.execute('INSERT INTO prevent_delete VALUES (%s)', (target,))
        request(api, 'DELETE', path,409)
        assert all(p.is_file() for p in f['delete'])
        assert db.execute('SELECT count(*) FROM tracking.carlist').fetchone() == (2,)
        assert db.execute('SELECT count(*) FROM core.archived_project_deletion').fetchone() == (0,)
        assert db.execute('SELECT count(*) FROM core.archive_maintenance').fetchone() == (0,)
        db.execute('DELETE FROM prevent_delete')
        print('PASS database constraint failure commits no purge or file removal')
        original = os.unlink
        def fail_second(*args, **kwargs):
            if fault.call_count == 2:
                raise PermissionError
            return original(*args, **kwargs)
        with patch.object(archive_files.os, 'unlink', side_effect=fail_second) as fault:
            failure = request(api, 'DELETE', path,409)
            assert fault.call_count == 2, failure
        assert sum(not p.exists() for p in f['delete']) == 1
        assert db.execute("SELECT status,last_error FROM core.archived_project_deletion WHERE project_id=%s",
                          (target,)).fetchone() == ('files_pending','PermissionError')
        assert not db.execute('SELECT FROM core.project WHERE id=%s', (target,)).fetchall()
        assert db.execute("""SELECT deleted_rows FROM core.archive_maintenance
                              WHERE project_id=%s AND schema_name='tracking' AND table_name='carlist'""",
                          (target,)).fetchone() == (2,)
        with maintenance_connection() as worker:
            assert not worker.execute(maintenance.PENDING).fetchall()
        assert any(i['project_id']==str(target) and i['can_delete'] for i in listing(api)['items'])
        changed = next(p for p in f['delete'] if p.exists() and p.suffix=='.mp4')
        changed.write_bytes(b'replacement')
        request(api,'DELETE',path,409)
        assert changed.read_bytes()==b'replacement'
        f['artifact'](live,str(changed.relative_to(root)))
        f['keep'].append(changed)
        f['delete'].remove(changed)
        assert request(api,'DELETE',path,200) == {'status':'deleted','project_id':str(target)}
        assert listing(api)['total'] == 1
        assert all(not p.exists() for p in f['delete'])
        cleanup = db.execute("""SELECT after_summary->'file_cleanup' FROM audit.audit_event
                                WHERE object_id=%s AND after_summary->>'status'='deleted'""",
                             (str(target),)).fetchone()[0]
        assert cleanup == dict(removed_files=len(f['delete']), removed_bytes=len(b'fixture')*len(f['delete']),
                               protected_files=1,missing_files=0)
        assert all(p.read_bytes()==(b'replacement' if p==changed else b'fixture') for p in f['keep'])
        assert outside.read_bytes()==b'untouched'
        for table in ('tracking.carlist','core.analysis_job','core.video_intake','review.review_task',
                      'core.calibration_job','core.video_time_basis','core.video_time_anchor','storage.run_manifest',
                      'tracking.physical_track_run'):
            assert db.execute(f'SELECT count(*) FROM {table}').fetchone()==(0,)
        assert db.execute('SELECT project_id,artifact_id FROM core.video_asset WHERE project_id=%s',(live,)).fetchall()==[(live,f['video'])]
        assert db.execute('SELECT source_artifact_id FROM core.aerialdata_dataset').fetchone()==(f['dataset_video'],)
        assert db.execute("SELECT count(*) FROM storage.artifact WHERE project_id=%s OR run_id=ANY(%s)",
                          (target, f['runs'])).fetchone()==(0,)
        assert db.execute("""SELECT actor_user_id,after_summary->>'status',created_at IS NOT NULL
                             FROM audit.audit_event WHERE object_id=%s ORDER BY created_at DESC LIMIT 2""",
                          (str(target),)).fetchall()==[(f['actor'],'deleted',True),(f['actor'],'files_pending',True)]
        request(api, 'DELETE', path,404)
        print('PASS partial failure, resumable cleanup, shared video, aliases, calibration, HLS, runs, audit')
        assert f['exclusive_path'].is_file()
        if maintenance_rows:
            db.execute("""INSERT INTO tracking.carlist(run_id,frameid,image_time_seconds,bottom_center_x_px,bottom_center_y_px)
                          SELECT r.id,n,0,1,1 FROM core.processing_run r CROSS JOIN generate_series(1,%s::integer) n
                          WHERE r.project_id=%s""", (maintenance_rows, f['blocked']))
        # An unaffected project must survive both the purge and maintenance.
        survivor = db.execute("""INSERT INTO core.processing_run(project_id,calibration_id,status)
                                 VALUES (%s,%s,'qa_required') RETURNING id""", (live,f['calibration'])).fetchone()[0]
        db.execute("""INSERT INTO tracking.carlist(run_id,frameid,image_time_seconds,bottom_center_x_px,bottom_center_y_px)
                      VALUES (%s,1,0,1,1)""", (survivor,))
        db.execute("UPDATE core.processing_run SET status='cancelled' WHERE project_id=%s", (f['blocked'],))
        assert request(api, 'DELETE', f"{BASE}/{f['blocked']}", 200)['status'] == 'deleted'
        assert not f['exclusive_path'].exists()
        assert listing(api) == {'items': [], 'total': 0}
        print('PASS exclusive upload removed after queued work cancelled, empty list')
        check_maintenance(db, maintenance_rows, survivor)
        check_manual(api, db, f, survivor, maintenance_rows)


def maintenance_connection():
    return psycopg.connect(os.environ['SSAS_DATABASE_DSN'], autocommit=True, row_factory=dict_row)


def check_maintenance(db, rows, survivor):
    from ssas_api.job_scheduler import ARCHIVE_MAINTENANCE_LOCK
    stop = Event()
    with maintenance_connection() as worker:
        assert maintenance.run_batch(worker, stop) == 0
        # Advance the synthetic projects beyond the quiet period, without
        # overriding the server configuration or waiting in the HTTP client.
        db.execute("""UPDATE core.archived_project_deletion SET updated_at=clock_timestamp()
                      - current_setting('autovacuum_naptime')::interval""")
        batch = worker.execute(maintenance.PENDING).fetchall()
        assert len(batch) > 1
        assert any(t['table_name']=='project' and len(t['projects'])==2 for t in batch)
        assert db.execute("""SELECT sum(deleted_rows) FROM core.archive_maintenance
                             WHERE schema_name='tracking' AND table_name='carlist'""").fetchone()[0] == 2 + rows
        with db.transaction():
            db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (ARCHIVE_MAINTENANCE_LOCK,))
            assert maintenance.run_batch(worker, stop) == 0
        with db.transaction():
            db.execute('LOCK TABLE tracking.carlist IN ACCESS EXCLUSIVE MODE')
            worker.execute("SELECT set_config('lock_timeout',current_setting('deadlock_timeout'),false)")
            assert maintenance.run_batch(worker, stop) == len(batch)-1
        missing = db.execute("""SELECT DISTINCT table_name,last_error FROM core.archive_maintenance
                                WHERE finished_at IS NULL""").fetchall()
        assert missing == [('carlist','55P03')], missing
    # Restart with a fresh worker connection. Only the interrupted table runs.
    cadence = db.execute("SELECT current_setting('autovacuum_naptime')::interval").fetchone()[0].total_seconds()
    with patch.object(stop, 'wait', side_effect=lambda seconds: stop.set()) as wait:
        maintenance.run_maintenance(maintenance_connection, stop, cadence)
        wait.assert_called_once_with(cadence)
    with maintenance_connection() as worker:
        assert maintenance.run_batch(worker, Event()) == 0
    assert db.execute("SELECT count(*) FROM core.archive_maintenance WHERE finished_at IS NULL").fetchone() == (0,)
    assert db.execute("""SELECT count(DISTINCT result->>'batch_id'),max(attempts) FROM core.archive_maintenance
                         WHERE table_name<>'carlist'""").fetchone() == (1,1)
    reports = db.execute("""SELECT attempts,result FROM core.archive_maintenance
                            WHERE schema_name='tracking' AND table_name='carlist'""").fetchall()
    assert len(reports)==(2 if rows else 1)
    assert len({report['batch_id'] for _,report in reports})==1
    for attempts, report in reports:
        assert attempts == 2 and report['vacuum']=='vacuum_analyze'
        assert report['indexes'] and all(idx['btree']['avg_leaf_density'] > 0 for idx in report['indexes'])
    assert db.execute('SELECT run_id FROM tracking.carlist').fetchall()==[(survivor,)]
    print('PASS archive maintenance, tables:',len(batch),'observations:',2+rows,
          'quiet period, session lock, failed table resumed, VACUUM ANALYZE, physical index statistics')


def check_manual(api, db, f, survivor, rows):
    from ssas_api.job_scheduler import ARCHIVE_MAINTENANCE_LOCK, MAINTENANCE_LOCK, reserve
    def get(job):
        return request(api, 'GET', MAINTENANCE+'?job_id='+job['job_id'], 200)

    def process():
        with maintenance_connection() as worker:
            worker.execute("SELECT set_config('lock_timeout',current_setting('deadlock_timeout'),false)")
            maintenance.run_manual(worker, Event())

    assert db.info.dbname.startswith('archive_test_')
    for key in (ARCHIVE_MAINTENANCE_LOCK, MAINTENANCE_LOCK):
        with db.transaction():
            db.execute('SELECT pg_advisory_xact_lock_shared(hashtextextended(%s,0))', (key,))
            submit(api,'reindex',409)
            submit(api,'vacuum_full',409)
    with db.transaction():
        db.execute('LOCK TABLE core.analysis_job IN ACCESS EXCLUSIVE MODE')
        submit(api,'reindex',409)
    assert request(api,'GET',MAINTENANCE,200)=={'status':'idle'}
    print('PASS busy admission returns 409 without creating a job')
    job = submit(api,'check',202)
    submit(api,'vacuum_full',409)
    assert get(job)['status']=='queued'
    # Exercise the same queue poll and dispatch path as the resident worker.
    stop = Event()
    cadence = db.execute("SELECT current_setting('autovacuum_naptime')::interval").fetchone()[0].total_seconds()
    with patch.object(stop, 'wait', side_effect=lambda seconds: stop.set()):
        maintenance.run_maintenance(maintenance_connection, stop, cadence)
    checked = get(job)
    assert checked['status']=='succeeded'
    assert checked['total_tables']==checked['completed_tables']>0
    assert all(not item['reindexed'] and not item['vacuum_full'] for item in checked['results'])
    assert request(api,'GET',MAINTENANCE,200)==checked
    print('PASS maintenance request, role checks, conflicts, background index inspection')
    overtaken = submit(api,'vacuum_full',202)
    db.execute("UPDATE core.processing_run SET status='queued' WHERE id=%s", (survivor,))
    process()
    assert get(overtaken)['status']=='failed' and not get(overtaken)['results']
    db.execute("UPDATE core.processing_run SET status='qa_required' WHERE id=%s", (survivor,))
    interrupted = submit(api,'vacuum_full',202)
    db.execute("UPDATE core.database_maintenance_job SET status='running' WHERE id=%s",(interrupted['job_id'],))
    process()
    assert get(interrupted)['status']=='failed'
    with db.transaction():
        db.execute('LOCK TABLE tracking.carlist IN ACCESS SHARE MODE')
        locked = submit(api,'vacuum_full',202)
        process()
        result = get(locked)
        assert result['status']=='failed' and result['current_table']=='tracking.carlist'
    print('PASS interrupted maintenance not replayed, FULL lock conflict reported')
    def table_files():
        return db.execute("""SELECT indexrelid,pg_relation_filenode(indexrelid) FROM pg_index
                             WHERE indrelid='tracking.carlist'::regclass ORDER BY indexrelid""").fetchall()
    initial = table_files()
    candidates = [idx['name'] for table in checked['results'] if table['table']=='tracking.carlist'
                  for idx in table['indexes'] if idx['btree']['empty_pages'] or idx['btree']['deleted_pages']]
    if candidates:
        # This lock allows inspection but prevents the concurrent rebuild.
        with db.transaction():
            db.execute('LOCK TABLE tracking.carlist IN SHARE UPDATE EXCLUSIVE MODE')
            failed_job = submit(api,'reindex',202)
            process()
            failure = get(failed_job)
            assert failure['status']=='failed' and failure['finished_at']
            assert failure['current_table']=='tracking.carlist' and failure['current_index']==candidates[0]
            assert failure['error_code']=='55P03' and '無法取得資料庫鎖' in failure['error']
            assert failure['completed_tables'] < failure['total_tables']
        process()
        assert get(failed_job)==failure and table_files()==initial
        with db.transaction():
            db.execute('LOCK TABLE tracking.carlist IN ROW EXCLUSIVE MODE')
            writer_busy = submit(api,'reindex',202)
            process()
            result = get(writer_busy)
            assert result['status']=='failed' and result['error_code']=='55P03'
            assert result['current_index']==candidates[0]
        process()
        assert get(writer_busy)==result and table_files()==initial
        print('PASS reindex NOWAIT conflict, GET failure reason and exact index, no replay after unlock')
    for key,code in [(MAINTENANCE_LOCK,'jobs_busy'),(ARCHIVE_MAINTENANCE_LOCK,'maintenance_busy')]:
        busy = submit(api,'reindex',202)
        with db.transaction():
            db.execute('SELECT pg_advisory_xact_lock_shared(hashtextextended(%s,0))',(key,))
            process()
            outcome = get(busy)
            assert outcome['status']=='failed' and outcome['error_code']==code and outcome['finished_at']
        process()
        assert get(busy)==outcome and table_files()==initial
    print('PASS post-acceptance contention stops the job until a new admin request')
    reindex = submit(api,'reindex',202)
    execute_table = maintenance.table_report
    def while_running(conn, target, operation, job_id):
        if target['relname']=='carlist':
            progress = get(reindex)
            assert progress['status']=='running' and progress['current_table']=='tracking.carlist'
            assert progress['completed_tables'] < progress['total_tables']
            process()
            assert get(reindex)==progress
            with maintenance_connection() as scheduler:
                scheduler.execute("SELECT set_config('lock_timeout',current_setting('deadlock_timeout'),false)")
                assert reserve(scheduler,['analysis','intake','calibration']) is None
            request(api,'DELETE',f"{BASE}/{f['live']}",409)
            submit(api,'check',409)
        return execute_table(conn, target, operation, job_id)
    with patch.object(maintenance,'table_report',side_effect=while_running):
        process()
    report = get(reindex)
    assert report['status']=='succeeded'
    assert report['current_index'] is None and report['error_code'] is None and report['error'] is None
    if candidates:
        assert get(failed_job)==failure
    carlist = next(t for t in report['results'] if t['table']=='tracking.carlist')
    if rows and any(idx['btree']['deleted_pages'] or idx['btree']['empty_pages']
                    for t in checked['results'] if t['table']=='tracking.carlist' for idx in t['indexes']):
        assert carlist['reindexed'] and table_files()!=initial
    print('PASS concurrent rebuild, carlist indexes rebuilt:',len(carlist['reindexed']))
    initial = table_files()
    full = submit(api,'vacuum_full',202)
    process()
    report = get(full)
    assert report['status']=='succeeded' and table_files()!=initial
    assert all(t['vacuum_full'] and not t['reindexed'] for t in report['results'])
    assert db.execute('SELECT run_id FROM tracking.carlist').fetchall()==[(survivor,)]
    assert db.execute('SELECT DISTINCT requested_by FROM core.database_maintenance_job').fetchall()==[(f['actor'],)]
    assert all(p.exists() for p in f['keep'])
    print('PASS full rewrite, durable progress and actor, surviving project and files unchanged')


def isolated(user, sitename, maintenance_rows):
    source = os.environ.get('SSAS_DATABASE_DSN') or running_api_environment()['SSAS_DATABASE_DSN']
    name = 'archive_test_' + uuid4().hex
    params = conninfo_to_dict(source)
    env = dict(os.environ, **{'PG'+k.upper():v for k,v in params.items()})
    env['PGDATABASE'] = params['dbname']
    schema = subprocess.check_output(['pg_dump','--schema-only','--no-owner','--no-privileges'], env=env)
    with psycopg.connect(source, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            subprocess.run(['psql','-X','-q','-v','ON_ERROR_STOP=1'], input=schema,
                           env=dict(env, PGDATABASE=name), check=True, stdout=subprocess.DEVNULL)
            os.environ['SSAS_DATABASE_DSN'] = make_conninfo(source, dbname=name)
            with psycopg.connect(os.environ['SSAS_DATABASE_DSN'],autocommit=True) as db, TemporaryDirectory() as tmp:
                if db.execute('SELECT current_database()').fetchone() != (name,):
                    raise RuntimeError('Unexpected test database')
                db.execute((ROOT/'migrations/057_archived_project_deletion.sql').read_text())
                db.execute((ROOT/'migrations/058_archive_maintenance.sql').read_text())
                db.execute((ROOT/'migrations/059_database_maintenance.sql').read_text())
                exercise(db, user, sitename, Path(tmp), maintenance_rows)
        except BaseException:
            print('Failed isolated database retained:', name)
            raise
        else:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--exercise-delete', action='store_true', help='Only in a new synthetic database')
    parser.add_argument('--maintenance-rows', type=int, default=0, help='Extra synthetic rows in the isolated database')
    parser.add_argument('--deployment-url')
    args = parser.parse_args()
    if args.exercise_delete:
        isolated(args.user, args.sitename, args.maintenance_rows)
    else:
        with local_api_as_user(args.user) as api:
            result = listing(api)
            assert any(row['site_name']==args.sitename for row in result['items']) or any(
                row['site_name']==args.sitename for page in range(2,(result['total']+19)//20+1)
                for row in listing(api,page)['items'])
            print('PASS read-only list', result['total'], 'archived projects')
        if args.deployment_url:
            client = ApiClient(args.deployment_url)
            try:
                assert request(client,'GET','/api/health',200)['status'] == 'ok'
                request(client,'GET',BASE,401)
                request(client,'DELETE',f'{BASE}/{uuid4()}',401)
                request(client,'GET',MAINTENANCE,401)
                submit(client,'check',401)
                print('PASS deployment anonymous GET/DELETE 401')
            finally:
                client.close()
