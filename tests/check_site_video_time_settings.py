"""Explicit isolated DB/HTTP verification; no production settings or receipts changed."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'tests')]
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from api_client import ApiClient
from api_test_runtime import running_api_environment
from ssas_api.site_video_time_settings import register_site_video_time_settings,create_intake


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true',required=True);p.parse_args()
    dsn=running_api_environment()['SSAS_DATABASE_DSN'];name='ssas_site_time_test_'+uuid4().hex
    with psycopg.connect(dsn,autocommit=True) as c:c.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    def connect():return psycopg.connect(make_conninfo(dsn,dbname=name),row_factory=dict_row)
    try:
        with connect() as c:
            c.execute('''CREATE SCHEMA core;CREATE SCHEMA iam;CREATE SCHEMA audit;
                CREATE TABLE iam.app_user(id uuid PRIMARY KEY);
                CREATE TABLE core.site(id uuid PRIMARY KEY,workspace_id uuid);
                CREATE TABLE iam.test_membership(user_id uuid,site_id uuid);
                CREATE TABLE core.video_intake(id uuid DEFAULT gen_random_uuid(),site_id uuid,artifact_id uuid,
                    created_by uuid,status text,metadata jsonb,time_acquisition_mode text);
                CREATE TABLE audit.audit_event(workspace_id uuid,actor_user_id uuid,action text,object_type text,
                    object_id text,before_summary jsonb,after_summary jsonb);''')
            old_id=c.execute("INSERT INTO core.video_intake(time_acquisition_mode,status) VALUES ('ocr_only','time_recognition_failed') RETURNING id").fetchone()['id']
        with connect() as c:c.execute((ROOT/'migrations/055_site_video_time_settings.sql').read_text())
        users=[uuid4(),uuid4()];sites=[uuid4(),uuid4()]
        with connect() as c:
            for user in users:c.execute('INSERT INTO iam.app_user VALUES (%s)',(user,))
            for site in sites:
                c.execute('INSERT INTO core.site VALUES (%s,%s)',(site,uuid4()))
                for user in users:c.execute('INSERT INTO iam.test_membership VALUES (%s,%s)',(user,site))
        class Pool:
            @contextmanager
            def connection(self):
                with connect() as c:yield c
        actor={'id':users[0]}
        def identity():
            if not actor:raise HTTPException(401,'Not authenticated')
            return actor
        def site_row(cur,user,site):
            cur.execute('SELECT s.* FROM core.site s JOIN iam.test_membership m ON m.site_id=s.id WHERE m.user_id=%s AND s.id=%s',(user,site))
            row=cur.fetchone()
            if not row:raise HTTPException(404,'Site unavailable')
            return row
        app=FastAPI();register_site_video_time_settings(app,Pool(),identity,site_row)
        @app.exception_handler(RequestValidationError)
        async def invalid(request,exc):return JSONResponse(status_code=422,content={'detail':'Invalid input'})
        with TestClient(app) as http:
            api=ApiClient('http://testserver',http_client=http)
            def request(method,site,value=None,expected=200):
                r=api.request(method,f'/api/sites/{site}/video-time-settings',payload=value)
                api.expect(r,expected);return api.json(r)
            for user in users:
                actor['id']=user
                for site in sites:assert request('GET',site)=={'auto_recognize_time':True}
            actor['id']=users[0]
            with connect() as c:
                default=create_intake(c.cursor(),site_id=sites[0],artifact_id=uuid4(),user_id=users[0],metadata={})
                assert default['auto_recognize_time'] is True
            assert request('PUT',sites[0],{'auto_recognize_time':False})=={'auto_recognize_time':False}
            with connect() as c:
                manual=create_intake(c.cursor(),site_id=sites[0],artifact_id=uuid4(),user_id=users[0],metadata={})
                assert manual['auto_recognize_time'] is False
                assert manual['time_acquisition_mode']=='ocr_with_manual_fallback'
            assert request('GET',sites[1])=={'auto_recognize_time':True}
            actor['id']=users[1];assert request('GET',sites[0])=={'auto_recognize_time':True}
            actor['id']=users[0]
            request('PUT',sites[0],{'auto_recognize_time':True})
            with connect() as c:
                row=c.execute('SELECT * FROM core.video_intake WHERE id=%s',(manual['id'],)).fetchone()
                assert row['auto_recognize_time'] is False
                old=c.execute('SELECT * FROM core.video_intake WHERE id=%s',(old_id,)).fetchone()
                assert old['auto_recognize_time'] is None and old['time_acquisition_mode']=='ocr_only'
                assert old['status']=='time_recognition_failed'
            for method in ('GET','PUT'):request(method,uuid4(),{'auto_recognize_time':True} if method=='PUT' else None,404)
            for data in ({'auto_recognize_time':'false'},{'auto_recognize_time':False,'user_id':str(users[1])},{}):
                assert isinstance(request('PUT',sites[0],data,422)['detail'],str)
            actor.clear()
            for method in ('GET','PUT'):request(method,sites[0],{'auto_recognize_time':True} if method=='PUT' else None,401)
        print('PASS: default true, user+site isolation, persistent updates, immutable upload snapshots, legacy preservation, no user-ID injection, membership/auth/validation')
    except BaseException:
        print('Failed isolated database retained:',name);raise
    else:
        with psycopg.connect(dsn,autocommit=True) as c:c.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))


if __name__=='__main__':main()
