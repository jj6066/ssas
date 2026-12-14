"""Explicit HTTP login regression in an isolated database; no production writes.

Run with --run --user <fixture-email>. Failed databases are retained.
Only connections belonging to this test's pool are terminated.
"""
import argparse
import os
from pathlib import Path
import secrets
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from fastapi.testclient import TestClient

from api_client import ApiClient
from api_test_runtime import load_backend, running_api_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', required=True)
    parser.add_argument('--user', required=True, help='Email for an isolated fixture only')
    args = parser.parse_args()
    source = running_api_environment()['SSAS_DATABASE_DSN']
    database = 'ssas_login_test_' + uuid4().hex
    with psycopg.connect(source, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
    dsn = make_conninfo(source, dbname=database)
    succeeded = False
    try:
        root = Path(__file__).resolve().parents[1]
        with psycopg.connect(dsn, autocommit=True) as conn:
            for name in ['001_initial_schema.sql', '003_auth.sql']:
                conn.execute((root / 'migrations' / name).read_text())
            conn.execute('ALTER TABLE iam.app_user ADD COLUMN is_system_admin boolean NOT NULL DEFAULT false')
        os.environ['SSAS_DATABASE_DSN'] = dsn
        backend = load_backend()
        password = secrets.token_urlsafe()
        uid = uuid4()
        with psycopg.connect(dsn) as conn:
            conn.execute('INSERT INTO iam.app_user(id,email,password_hash) VALUES (%s,%s,%s)',
                         (uid, args.user, backend.hash_password(password)))
        with TestClient(backend.app, base_url=backend.settings.public_origin,
                        client=None, raise_server_exceptions=True) as http:
            api = ApiClient(backend.settings.public_origin, http_client=http)
            # Hold every pool connection, then return them dead. No healthy idle
            # connection can accidentally hide the regression.
            connections = [backend.pool.getconn() for _ in range(backend.pool.max_size)]
            try:
                with psycopg.connect(dsn, autocommit=True) as control:
                    for connection in connections:
                        pid = connection.info.backend_pid
                        assert control.execute(
                            'SELECT pg_terminate_backend(pid) FROM pg_stat_activity '
                            'WHERE pid=%s AND datname=current_database()', (pid,)
                        ).fetchone() == (True,)
            finally:
                for connection in connections:
                    backend.pool.putconn(connection)
            api.login(args.user, password)  # Exactly one request; no retry.
            api.verify_session()
            with psycopg.connect(dsn) as conn:
                assert conn.execute('SELECT count(*) FROM iam.auth_session').fetchone() == (1,)
                assert conn.execute('SELECT count(*) FROM iam.login_attempt').fetchone() == (1,)
            api.logout()
            api.expect(api.request('POST', '/api/auth/login', payload={
                'email': args.user, 'password': secrets.token_urlsafe()}), 401)
            with psycopg.connect(dsn) as conn:
                conn.execute("UPDATE iam.app_user SET status='disabled' WHERE id=%s", (uid,))
            response = api.request('POST', '/api/auth/login', payload={
                'email': args.user, 'password': password})
            api.expect(response, 403)
            assert api.json(response)['detail']['code'] == 'account_disabled'
        succeeded = True
        print('PASS: dead pool recovery, single login/session, logout, wrong password and disabled account')
    finally:
        if succeeded:
            with psycopg.connect(source, autocommit=True) as conn:
                conn.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
        else:
            print('Failed isolated database retained:', database)


if __name__ == '__main__':
    main()
