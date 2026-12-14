"""Explicit HTTP/PostgreSQL account lifecycle checks in a disposable database.
Run: python tests/check_account_admin_integration.py --run
No production account writes. Failed test databases are retained for diagnosis.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import secrets
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'tests')]
from api_client import ApiClient
from api_test_runtime import running_api_environment, load_backend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', required=True)
    parser.parse_args()
    production_dsn = running_api_environment()['SSAS_DATABASE_DSN']
    database = 'ssas_account_test_' + uuid4().hex
    with psycopg.connect(production_dsn, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
    dsn = make_conninfo(production_dsn, dbname=database)
    succeeded = False
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            for name in ['001_initial_schema.sql', '003_auth.sql']:
                conn.execute((ROOT / 'migrations' / name).read_text())
            conn.execute('ALTER TABLE iam.app_user ADD COLUMN is_system_admin boolean NOT NULL DEFAULT false')
        os.environ['SSAS_DATABASE_DSN'] = dsn
        os.environ['SSAS_JWT_SECRET'] = secrets.token_urlsafe(48)
        os.environ['SSAS_OTP_SECRET'] = secrets.token_urlsafe(48)
        backend = load_backend()
        password = secrets.token_urlsafe(20)
        admin, target, other, workspace = uuid4(), uuid4(), uuid4(), uuid4()
        with psycopg.connect(dsn) as conn:
            for uid, name, email, is_admin in [(admin,'管理員','admin@example.org',True), (target,'測試姓名','disabled@example.org',False), (other,'保留帳號','retained@example.org',False)]:
                conn.execute('INSERT INTO iam.app_user(id,email,display_name,password_hash,is_system_admin) VALUES (%s,%s,%s,%s,%s)', (uid,email,name,backend.hash_password(password),is_admin))
            conn.execute("INSERT INTO iam.workspace(id,owner_user_id,name) VALUES (%s,%s,'共同工作區')", (workspace,target))
            conn.execute("INSERT INTO iam.workspace_member(workspace_id,user_id,role) VALUES (%s,%s,'owner'),(%s,%s,'viewer')", (workspace,target,workspace,other))
            site=conn.execute("INSERT INTO core.site(workspace_id,casename,name) VALUES (%s,'isolated-account-test','保留地點') RETURNING id", (workspace,)).fetchone()[0]
            camera=conn.execute("INSERT INTO core.camera(site_id,name) VALUES (%s,'保留攝影機') RETURNING id",(site,)).fetchone()[0]
            calibration=conn.execute('INSERT INTO core.calibration_version(camera_id,version) VALUES (%s,1) RETURNING id',(camera,)).fetchone()[0]
            project=conn.execute("INSERT INTO core.project(site_id,calibration_id,name) VALUES (%s,%s,'保留專案') RETURNING id",(site,calibration)).fetchone()[0]
            conn.execute('INSERT INTO core.video_asset(project_id) VALUES (%s)',(project,))
            run=conn.execute('INSERT INTO core.processing_run(project_id,calibration_id) VALUES (%s,%s) RETURNING id',(project,calibration)).fetchone()[0]
            conn.execute("INSERT INTO storage.artifact(project_id,run_id,artifact_type,relative_path) VALUES (%s,%s,'test_result','isolated-test.json')",(project,run))
        with TestClient(backend.app, base_url=backend.settings.public_origin, client=None, raise_server_exceptions=False) as http:
            api = ApiClient(backend.settings.public_origin, http_client=http)
            def request(method,path,payload=None,expected=200):
                response=api.request(method,path,payload=payload)
                api.expect(response,expected)
                return response.json()
            def as_user(uid,hours=1):
                token,jti,expiry=backend.create_session_token(backend.settings.jwt_secret,uid,hours)
                with psycopg.connect(dsn) as conn:
                    conn.execute('INSERT INTO iam.auth_session(jti,user_id,expires_at) VALUES (%s,%s,%s)',(jti,uid,expiry))
                http.cookies.clear();http.cookies.set('ssas_session',token)
                return token,jti
            request('GET','/api/admin/users',expected=401)
            old_token,old_jti=as_user(target)
            request('GET','/api/admin/users',expected=403)
            request('POST',f'/api/admin/users/{other}/disable',expected=403)
            as_user(admin)
            listed=request('GET','/api/admin/users?page=1&page_size=1&search=測試姓名&status=active')
            assert listed['total']==1 and listed['items'][0]['id']==str(target)
            assert listed['items'][0]['workspaces'][0]['role']=='owner'
            assert 'password_hash' not in listed['items'][0] and 'password' not in listed['items'][0]
            assert request('GET','/api/admin/users?search=%25')['total']==0
            assert request('GET','/api/admin/users?page=5&page_size=1')['items']==[]
            request('POST',f'/api/admin/users/{admin}/disable',expected=403)
            # Failing audit insert must leave both account and sessions untouched.
            with psycopg.connect(dsn) as conn:
                conn.execute("CREATE FUNCTION audit.reject_test() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'isolated audit failure'; END $$")
                conn.execute('CREATE TRIGGER reject_test BEFORE INSERT ON audit.audit_event FOR EACH ROW EXECUTE FUNCTION audit.reject_test()')
            api.expect(api.request('POST',f'/api/admin/users/{target}/disable'),500)
            with psycopg.connect(dsn,row_factory=dict_row) as conn:
                assert conn.execute('SELECT status FROM iam.app_user WHERE id=%s',(target,)).fetchone()['status']=='active'
                assert conn.execute('SELECT revoked_at FROM iam.auth_session WHERE jti=%s',(old_jti,)).fetchone()['revoked_at'] is None
                conn.execute('DROP TRIGGER reject_test ON audit.audit_event')
                before={table:conn.execute(sql.SQL('SELECT jsonb_agg(to_jsonb(t)) AS data FROM {} t').format(sql.Identifier(*table.split('.')))).fetchone()['data'] for table in ['iam.workspace','iam.workspace_member','core.site','core.project','core.video_asset','storage.artifact','core.processing_run']}
            # Concurrent duplicate disable requests serialize and only one audit is recorded.
            with ThreadPoolExecutor(max_workers=2) as executor:
                results=list(executor.map(lambda _:request('POST',f'/api/admin/users/{target}/disable'),range(2)))
            assert all(row=={'id':str(target),'status':'disabled'} for row in results)
            with psycopg.connect(dsn,row_factory=dict_row) as conn:
                assert conn.execute('SELECT revoked_at FROM iam.auth_session WHERE jti=%s',(old_jti,)).fetchone()['revoked_at'] is not None
                audit=conn.execute("SELECT actor_user_id,created_at FROM audit.audit_event WHERE action='account.disabled' AND object_id=%s",(str(target),)).fetchall()
                assert len(audit)==1 and audit[0]['actor_user_id']==admin and audit[0]['created_at']
                after={table:conn.execute(sql.SQL('SELECT jsonb_agg(to_jsonb(t)) AS data FROM {} t').format(sql.Identifier(*table.split('.')))).fetchone()['data'] for table in before}
                assert before==after
            assert request('GET','/api/admin/users?status=disabled')['total']==1
            http.cookies.clear();http.cookies.set('ssas_session',old_token)
            for path in ['/api/auth/me','/api/admin/users','/api/sites']:
                assert request('GET',path,expected=403)['detail']['code']=='account_disabled'
            for path,payload in [('login',{'email':'disabled@example.org','password':password}),('register',{'email':'disabled@example.org','password':password}),('resend-otp',{'email':'disabled@example.org'}),('verify-otp',{'email':'disabled@example.org','otpCode':'123456'})]:
                assert request('POST','/api/auth/'+path,payload,403)['detail']['code']=='account_disabled'
            as_user(target,hours=-1)
            request('GET','/api/auth/me',expected=401)
            http.cookies.clear();http.cookies.set('ssas_session','invalid')
            request('GET','/api/auth/me',expected=401)
        succeeded=True
        print('PASS: real PostgreSQL + HTTP permission, search/pagination, atomicity, concurrency, audit, retained data, disabled/expired sessions and auth reactivation checks')
    finally:
        if succeeded:
            with psycopg.connect(production_dsn,autocommit=True) as conn:
                conn.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
        else:
            print('Failed isolated database retained:',database)


if __name__=='__main__': main()
