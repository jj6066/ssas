"""Explicit isolated PostgreSQL/HTTP/thread integration; never mutates SSAS data.

Uses local API database credentials privately to create a disposable test DB.
A failed test DB is retained for diagnosis, never rolled back to hide a failure.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import sys
from threading import Barrier, Event, Thread, Lock
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'tests')]
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from api_client import ApiClient
from api_test_runtime import running_api_environment
from ssas_api.job_scheduler import reserve,release,run_scheduler,job_counts
from ssas_api.system_resources import register_system_resources_routes

SCHEMA='''
CREATE SCHEMA iam; CREATE SCHEMA core; CREATE SCHEMA audit;
CREATE TABLE iam.app_user(id uuid PRIMARY KEY,status text);
CREATE TABLE core.video_intake(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),status text,
 created_at timestamptz DEFAULT now());
CREATE TABLE core.analysis_job(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),status text,
 queued_at timestamptz DEFAULT now(),lease_expires_at timestamptz,attempt int DEFAULT 0,max_attempts int DEFAULT 3);
CREATE TABLE core.calibration_job(LIKE core.analysis_job INCLUDING ALL);
CREATE TABLE audit.audit_event(id bigint GENERATED ALWAYS AS IDENTITY,actor_user_id uuid,
 action text,object_type text,before_summary jsonb,after_summary jsonb);
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true',required=True)
    args=parser.parse_args()
    dsn=running_api_environment()['SSAS_DATABASE_DSN']
    database='ssas_resource_test_'+uuid4().hex
    with psycopg.connect(dsn,autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
    test_dsn=make_conninfo(dsn,dbname=database)
    def connect(): return psycopg.connect(test_dsn,row_factory=dict_row)
    try:
        with connect() as c:
            c.execute(SCHEMA)
        with connect() as c:
            c.execute((ROOT/'migrations/054_system_resources.sql').read_text())
        administrator, ordinary = uuid4(),uuid4()
        with connect() as c:
            c.execute("INSERT INTO iam.app_user(id,status,is_system_admin) VALUES (%s,'active',true),(%s,'active',false)",
                      (administrator,ordinary))
        class Pool:
            @contextmanager
            def connection(self):
                with connect() as c: yield c
        actor={'id':administrator}
        def identity():
            if not actor: raise HTTPException(401,'Not authenticated')
            return actor
        app=FastAPI()
        register_system_resources_routes(app,Pool(),identity)
        @app.exception_handler(RequestValidationError)
        async def validation(request,error):
            return JSONResponse(status_code=422,content={'detail':'Invalid settings'})
        with TestClient(app) as http:
            api=ApiClient('http://testserver',http_client=http)
            path='/api/system/resources'
            def put(limit,mode='ocr_with_manual_fallback',expected=200):
                r=api.request('PUT',path,payload={'concurrency_limit':limit,'time_acquisition_mode':mode})
                api.expect(r,expected)
                if expected!=200: assert isinstance(api.json(r)['detail'],str)
                return api.json(r)
            api.expect(api.request('GET',path),200)
            actor.clear()
            api.expect(api.request('GET',path),401)
            put(2,expected=401)
            actor['id']=ordinary
            put(2,expected=403)
            actor['id']=administrator
            for bad in (0,-1,1.5,'2',True,None,2147483648): put(bad,expected=422)
            put(2,'unknown',422)
            r=api.request('PUT',path,payload={'concurrency_limit':2,'time_acquisition_mode':'ocr_only','extra':True})
            api.expect(r,422)
            assert put(2,'ocr_only')=={'concurrency_limit':2,'time_acquisition_mode':'ocr_only'}
            # Reconnect proves persistence; snapshots remain unchanged after PUT.
            with connect() as c:
                old=c.execute("INSERT INTO core.video_intake(status,time_acquisition_mode) SELECT 'input_required',time_acquisition_mode FROM core.system_resource_settings RETURNING id,time_acquisition_mode").fetchone()
            put(2)
            with connect() as c:
                assert c.execute('SELECT time_acquisition_mode FROM core.video_intake WHERE id=%s',(old['id'],)).fetchone()['time_acquisition_mode']=='ocr_only'
                c.execute("INSERT INTO core.video_intake(status) VALUES ('validating'),('validating')")
                c.execute("INSERT INTO core.analysis_job(status) VALUES ('queued'),('queued')")
                c.execute("INSERT INTO core.calibration_job(status) VALUES ('queued')")
            # Eight independent sessions compete; total includes all job types.
            barrier=Barrier(8)
            def compete(_):
                c=connect();barrier.wait();job=reserve(c,('intake','analysis','calibration'))
                if job is None: c.close()
                return (c,job) if job else None
            with ThreadPoolExecutor(max_workers=8) as executor:
                winners=[x for x in executor.map(compete,range(8)) if x]
            assert len(winners)==2
            assert len({j['job_id'] for _,j in winners})==2
            data=api.json(api.request('GET',path))
            assert (data['running_jobs'],data['queued_jobs'])==(2,3)
            # Lowering does not revoke live reservations, and blocks new starts.
            put(1)
            with connect() as c: assert reserve(c,('intake','analysis','calibration')) is None
            release(*winners[0]);winners[0][0].close()
            with connect() as c: assert reserve(c,('intake','analysis','calibration')) is None
            # Simulate process/connection death: stale reservation stops counting.
            winners[1][0].close()
            with connect() as c:
                replacement=reserve(c,('intake','analysis','calibration'));assert replacement
                release(c,replacement)
            # Real per-job threads overlap; stop drains them, no interruption.
            with connect() as c:
                c.execute('DELETE FROM core.video_intake');c.execute('DELETE FROM core.calibration_job')
                c.execute('DELETE FROM core.analysis_job')
                c.execute("INSERT INTO core.analysis_job(status) VALUES ('queued'),('queued'),('queued')")
            put(2)
            started=[];mutex=Lock();both=Event();finish=Event();stop=Event()
            def handle(c,job,token):
                with mutex:
                    started.append(job['job_id'])
                    if len(started)==2: both.set()
                assert finish.wait(10)
                c.execute("UPDATE core.analysis_job SET status='succeeded' WHERE id=%s",(job['job_id'],));c.commit()
                return True
            runner=Thread(target=run_scheduler,args=(connect,('analysis',),handle,stop),kwargs={'poll_seconds':0.02})
            runner.start()
            assert both.wait(5)
            put(1)
            time.sleep(0.1)
            assert len(started)==2
            stop.set();assert runner.is_alive()
            finish.set();runner.join(5);assert not runner.is_alive()
            with connect() as c:
                counts=job_counts(c.cursor());assert counts=={'running_jobs':0,'queued_jobs':1}
                assert c.execute('SELECT count(*) AS n FROM audit.audit_event').fetchone()['n']>=1
        print('PASS: HTTP auth/roles/validation, persistence, strategy snapshots, global contention, lower-limit drain, crash reclaim, concurrent job threads')
    except BaseException:
        print('Failed isolated database retained:',database)
        raise
    else:
        with psycopg.connect(dsn,autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))


if __name__=='__main__': main()
