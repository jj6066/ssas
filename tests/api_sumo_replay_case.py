"""Replay a read-only production snapshot through HTTP in a disposable DB only."""
import argparse
import json
import os
from pathlib import Path
import shutil
import time
from uuid import UUID,uuid4
from psycopg.types.json import Jsonb

from api_sumo_simulations import disposable,fixture
from api_sumo_replays import OPTIONS
from api_test_runtime import running_api_environment,local_api_as_user
from ssas_api.sumo import replay_source
from ssas_api.sumo.common import RUN,directory,source_file,observed_query,signature,policy,encode,file_hash
from ssas_api.sumo.worker import connect,Worker,check_sources


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--user',required=True);p.add_argument('--sitename',required=True)
    p.add_argument('--run-id',type=UUID,required=True);p.add_argument('--step-s',type=float,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    cfg=policy(Path(__file__).resolve().parents[1]/'deploy/sumo-policy.json')
    with connect(running_api_environment()['SSAS_DATABASE_DSN']) as src:
        src.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        run=src.execute(RUN+' WHERE r.id=%s',(args.run_id,)).fetchone()
        if not src.execute('SELECT 1 FROM core.site WHERE id=%s AND name=%s',(run['site_id'],args.sitename)).fetchone():
            raise ValueError('Requested site mismatch')
        artifact=src.execute("SELECT * FROM storage.artifact WHERE run_id=%s AND artifact_type='sumo_export_bundle' AND available",(args.run_id,)).fetchone()
        bundle=source_file(src,run,artifact);before=signature(src,args.run_id)
        dimension=replay_source.snapshot(src,run,cfg)
        da=src.execute('SELECT * FROM storage.artifact WHERE id=%s',(dimension['artifact_id'],)).fetchone()
        root,_=directory(src,run);dim_path=root/da['relative_path']
        rows=src.execute(observed_query(),(args.run_id,)).fetchall()
    with disposable() as (db,testroot,dsn):
        _,aid,old=fixture(db,testroot,args)
        fake=db.execute(RUN+' WHERE r.id=%s',(args.run_id,)).fetchone()
        db.execute('DELETE FROM storage.artifact');db.execute('DELETE FROM tracking.carlist')
        db.execute('UPDATE core.project SET current_run_id=NULL');db.execute('DELETE FROM core.processing_run')
        db.execute('DELETE FROM core.project');db.execute('DELETE FROM core.calibration_version')
        db.execute('UPDATE core.site SET casename=%s',(run['casename'],))
        db.execute('INSERT INTO core.calibration_version(id,camera_id,version) SELECT %s,id,1 FROM core.camera',(run['calibration_id'],))
        db.execute("INSERT INTO core.project(id,site_id,calibration_id,name,status) VALUES(%s,%s,%s,%s,'ready')",
                   (run['project_id'],fake['site_id'],run['calibration_id'],args.sitename))
        db.execute("""INSERT INTO core.processing_run(id,project_id,calibration_id,status,finished_at,parameters)
          VALUES(%s,%s,%s,'qa_required',now(),%s)""",(args.run_id,run['project_id'],run['calibration_id'],
            Jsonb(dict(calibration_snapshot=run['calibration']))))
        test_run=db.execute(RUN+' WHERE r.id=%s',(args.run_id,)).fetchone()
        _,base=directory(db,test_run)
        for original,relative,kind in [(bundle,Path('sumo/sumo-export.zip'),'sumo_export_bundle'),
                                      (dim_path,Path('safety/ttc/summary.json'),'safety_analysis_result')]:
            dest=base/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(original,dest)
            db.execute('''INSERT INTO storage.artifact(site_id,project_id,run_id,artifact_type,
                relative_path,checksum_sha256,size_bytes) VALUES(%s,%s,%s,%s,%s,%s,%s)''',
                (fake['site_id'],run['project_id'],args.run_id,kind,str(dest.relative_to(testroot)),file_hash(dest),dest.stat().st_size))
        with db.cursor().copy('COPY tracking.carlist(run_id,image_time_seconds,bottom_center_x_px,bottom_center_y_px,'+
                             ','.join(rows[0])+') FROM STDIN') as cp:
            for row in rows:cp.write_row((args.run_id,row['physical_time_seconds'],1,1,*row.values()))
        cfg=policy(os.environ['SSAS_SUMO_POLICY']);worker=Worker(dsn,cfg);worker.beat(db);check_sources(dsn,cfg)
        with local_api_as_user(args.user) as api:
            def get(url):
                res=api.request('GET',url);api.expect(res,200);return res.json()
            baseurl=f'/api/runs/{args.run_id}'
            opt=get(baseurl+'/sumo-capabilities')['source_options'][0]
            assert opt['replay']['ready'],opt['replay']['blockers']
            body=dict(source_artifact_id=opt['source_artifact_id'],source_token=opt['replay']['source_token'],
                mode='observed_replay',step_length_s=args.step_s,seed=cfg['parameter_policy']['seed']['default'],
                drain_time_s=0.0,replay=OPTIONS)
            response=api.http.post(baseurl+'/sumo-simulations',json=body,
                headers={'Origin':api.base_url,'Idempotency-Key':str(uuid4())})
            api.expect(response,202);loc=response.headers['Location'];sid=response.json()['simulation_id']
            started=time.monotonic();worker.once();detail=get(loc)
            (args.output/'detail.json').write_bytes(encode(detail));print(detail['status'],detail['error'],flush=True)
            dest=base/'simulations'/sid
            if dest.is_dir():
                for f in dest.iterdir():
                    if f.is_file():shutil.copyfile(f,args.output/f.name)
            assert detail['results_ready'],detail
            summary=get(loc+'/comparison');records=[];url=loc+'/vehicles'
            while True:
                page=get(url);records.extend(page['items'])
                if not page['next_cursor']:break
                url=loc+'/vehicles?cursor='+page['next_cursor']
            (args.output/'vehicles.json').write_bytes(encode(records))
            (args.output/'case-evidence.json').write_bytes(encode(dict(elapsed_s=time.monotonic()-started,
                source_signature=before,source_bundle_sha256=file_hash(bundle),source_dimension=dimension,
                engine=summary['engine'],counts=summary['counts'])))
            assert signature(db,args.run_id)==before
            print(summary['counts'],flush=True)
    with connect(running_api_environment()['SSAS_DATABASE_DSN']) as src:
        src.execute('BEGIN READ ONLY')
        assert signature(src,args.run_id)==before
        assert file_hash(bundle)==artifact['checksum_sha256'] and file_hash(dim_path)==dimension['checksum_sha256']
    print('Production source unchanged; all POSTs used the disposable database.',flush=True)


if __name__=='__main__':main()
