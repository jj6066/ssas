"""Runnable replay HTTP checks. All automatic POSTs require --isolated."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
from uuid import UUID, uuid4

from api_sumo_simulations import disposable, fixture
from api_test_runtime import local_api_as_user, load_backend
from ssas_api.sumo.common import RUN, directory, encode, file_hash, policy, signature
from ssas_api.sumo.worker import Worker, check_sources


OPTIONS=dict(interpolation='linear_consecutive_frames',max_gap_s=0.5,
             endpoint_policy='inside_observed_interval',missing_speed_policy='preserve_null',
             assessment='measurements_only')


def dimensions_fixture(db,run_id):
    run=db.execute(RUN+' WHERE r.id=%s',(run_id,)).fetchone()
    root,base=directory(db,run)
    path=base/'safety'/'ttc'/'summary.json';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(encode(dict(method='isolated-fixture',parameters=dict(
        trajectory_position_source='tracking.carlist.center_x_m/center_y_m',
        trajectory_heading_source='tracking.carlist.safety_heading_rad',
        vehicle_dimensions_by_class={'2':dict(length_m=4.0,width_m=2.0)}))))
    aid=db.execute('''INSERT INTO storage.artifact(site_id,project_id,run_id,artifact_type,
        relative_path,checksum_sha256,size_bytes) VALUES(%s,%s,%s,'safety_analysis_result',%s,%s,%s)
        RETURNING id''',(run['site_id'],run['project_id'],run_id,str(path.relative_to(root)),
                         file_hash(path),path.stat().st_size)).fetchone()['id']
    return path,aid


def exercise(args,db,root,dsn):
    pid,aid,old=fixture(db,root,args)
    cfg=policy(os.environ['SSAS_SUMO_POLICY']);worker=Worker(dsn,cfg)
    worker.beat(db);check_sources(dsn,cfg)
    backend=load_backend()
    base=f'/api/runs/{args.run_id}'
    with local_api_as_user(args.user) as api:
        def call(method,path,expected=200,body=None,key=None):
            if key:
                response=api.http.request(method,path,json=body,
                    headers={'Origin':api.base_url,'Idempotency-Key':str(key)})
            else:response=api.request(method,path,payload=body)
            if response.status_code!=expected:print(response.status_code,response.text[:1000],flush=True)
            api.expect(response,expected)
            return response.json()

        def capabilities():return call('GET',base+'/sumo-capabilities')
        caps=capabilities();assert all(not x['replay']['ready'] for x in caps['source_options'])
        dim_path,dim_id=dimensions_fixture(db,args.run_id)
        before=signature(db,args.run_id);checksum=file_hash(dim_path)
        def body():
            opt=next(x for x in capabilities()['source_options'] if x['source_artifact_id']==str(aid))
            assert opt['replay']['ready'] and 'observed_replay' in opt['modes']
            return dict(source_artifact_id=str(aid),source_token=opt['replay']['source_token'],
                mode='observed_replay',seed=cfg['parameter_policy']['seed']['default'],step_length_s=0.001,
                drain_time_s=0.0,replay=OPTIONS)
        url=base+'/sumo-simulations'
        actor=backend.app.dependency_overrides.pop(backend.current_user)
        call('GET',base+'/sumo-capabilities',401)
        backend.app.dependency_overrides[backend.current_user]=lambda:dict(id=uuid4())
        call('GET',base+'/sumo-capabilities',404)
        backend.app.dependency_overrides[backend.current_user]=actor
        req=body()
        db.execute("UPDATE iam.workspace_member SET role='viewer'")
        call('POST',url,403,req,uuid4())
        db.execute("UPDATE iam.workspace_member SET role='analyst'")
        for update in [dict(replay=None),dict(step_length_s=0.0001),dict(step_length_s=0.0015),
                       dict(drain_time_s=1.0),dict(replay=dict(OPTIONS,max_gap_s=0)),
                       dict(replay=dict(OPTIONS,assessment='consistent'))]:
            call('POST',url,422,dict(req,**update),uuid4())
        key=uuid4();job=call('POST',url,202,req,key);loc=job['links']['self']
        assert call('POST',url,200,req,key)['simulation_id']==job['simulation_id']
        call('POST',url,409,dict(req,step_length_s=0.01),key)
        call('GET',loc+'/comparison',409)
        worker.once();done=call('GET',loc)
        print('replay worker',done['status'],done['error'],flush=True)
        assert done['status']=='succeeded',done
        summary=call('GET',loc+'/comparison')
        assert summary['assessment']=='measurements_only' and summary['metrics']=={}
        assert not summary['safety_metrics']['TTC']['available']
        assert 'passed' not in summary and 'verdict' not in summary
        scene=call('GET',loc+'/scene');assert scene['mode']=='observed_replay'
        assert scene['time_basis']['origin_shift_s']==0
        records=call('GET',loc+'/vehicles')['items'];assert len(records)==2
        assert all(r['observed_segment_count']==2 and r['unpaired_samples']==[] for r in records)
        assert all(r['commanded_errors']['width_m']['maximum']==0 for r in records)
        q='/trajectories?source=both&start_s=2&end_s=5&limit=1'
        page=call('GET',loc+q);points=page['samples']
        while page['next_cursor']:
            page=call('GET',loc+q+'&cursor='+page['next_cursor']);points+=page['samples']
        assert points==call('GET',loc+q.rsplit('&limit=',1)[0])['samples']
        assert not any(2.5<r['time_s']<4 for r in points)
        simulated=[r for r in points if r['source']=='simulated']
        assert all(r['speed_mps'] is None for r in simulated if r['time_s']==2)
        assert {r['vehicle_id'] for r in simulated}=={'1','2'}
        original_files=call('GET',base+'/artifacts')
        for item in call('GET',loc+'/artifacts')['items']:
            response=api.request('GET',item['content_url']);api.expect(response,200)
            assert response.headers['cache-control']=='private, no-store'
        assert all(not x['artifact_type'].startswith('simulation_') for x in original_files)
        # Independently compare getters with SUMO's native FCD time and pose output.
        from ssas_api.sumo.common import source_file
        from ssas_api.sumo.source import validate
        from ssas_api.sumo.replay import execute
        import shutil
        run=db.execute(RUN+' WHERE r.id=%s',(args.run_id,)).fetchone()
        artifact=db.execute('SELECT * FROM storage.artifact WHERE id=%s',(aid,)).fetchone()
        saved=db.execute('SELECT * FROM simulation.experiment WHERE simulation_id=%s',
                         (job['simulation_id'],)).fetchone()
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            path=Path(tmp)
            data=validate(db,source_file(db,run,artifact),run,artifact,cfg,path,'routes')
            execute(path,saved,run,data,shutil.which('sumo'),native_audit=True)
            native={(step.get('time'),v.get('id')):v.attrib
                    for step in ET.parse(path/'native-audit.fcd.xml').getroot()
                    for v in step}
            for step in ET.parse(path/'simulated.fcd.xml').getroot():
                for v in step:
                    match=next(value for (t,vid),value in native.items()
                               if float(t)==float(step.get('time')) and vid==v.get('id'))
                    for field in ('x','y','angle'):
                        assert abs(float(match[field])-float(v.get(field)))<1e-10
        # Repeat computation with the same source/request settings and compare numerical payloads.
        next_job=call('POST',url,202,body(),uuid4());worker.once()
        assert call('GET',next_job['links']['self']+'/vehicles')['items']==records
        cancel=call('POST',url,202,body(),uuid4())
        call('POST',cancel['links']['self']+'/cancel',202)
        assert call('GET',cancel['links']['self'])['status']=='cancelled'
        pending=call('POST',url,202,body(),uuid4());stale=body()
        # Change the isolated dimension snapshot, never production input.
        value=json.loads(dim_path.read_bytes());value['parameters']['vehicle_dimensions_by_class']['2']['width_m']=2.1
        dim_path.write_bytes(encode(value))
        db.execute('UPDATE storage.artifact SET checksum_sha256=%s,size_bytes=%s WHERE id=%s',
                   (file_hash(dim_path),dim_path.stat().st_size,dim_id))
        call('POST',url,409,stale,uuid4());worker.once()
        failed=call('GET',pending['links']['self']);assert failed['error']['code']=='source_changed',failed
        call('GET',pending['links']['self']+'/comparison',409)
        run=db.execute(RUN+' WHERE r.id=%s',(args.run_id,)).fetchone()
        assert (directory(db,run)[1]/'simulations'/pending['simulation_id']).is_dir()
        assert signature(db,args.run_id)==before
        assert checksum!=file_hash(dim_path)  # deliberate isolated fixture change is visible
        backend.app.dependency_overrides[backend.current_user]=lambda:dict(id=uuid4())
        call('GET',loc+'/comparison',404)
        backend.app.dependency_overrides[backend.current_user]=actor
        queued=call('POST',url,202,body(),uuid4())
        db.execute("UPDATE core.project SET status='archived' WHERE id=%s",(pid,))
        call('GET',loc,404)
        assert db.execute('SELECT status FROM simulation.experiment WHERE simulation_id=%s',
                          (queued['simulation_id'],)).fetchone()['status']=='cancelled'
    print('Isolated replay HTTP lifecycle, permissions, native gap reentry, NULLs and source binding verified.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--user',required=True);p.add_argument('--sitename',required=True)
    p.add_argument('--run-id',type=UUID,required=True);p.add_argument('--isolated',action='store_true')
    args=p.parse_args()
    if args.isolated:
        with disposable() as resources:exercise(args,*resources)
    else:
        backend=load_backend()
        with local_api_as_user(args.user) as api:
            with backend.pool.connection() as db:
                assert db.execute('''SELECT 1 FROM core.processing_run r JOIN core.project p ON p.id=r.project_id
                   JOIN core.site s ON s.id=p.site_id WHERE r.id=%s AND s.name=%s''',
                                  (args.run_id,args.sitename)).fetchone()
            for endpoint in ('sumo-capabilities','sumo-simulations'):
                response=api.request('GET',f'/api/runs/{args.run_id}/{endpoint}');api.expect(response,200)
                print(endpoint,response.status_code)
