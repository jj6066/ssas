"""Explicit manual publication of VISSIM inputs only; no analysis job/retry.

Requires an existing authorized account, exact Site/Run and --apply.
Never collected by pytest. Source data is already exported and checksummed.
"""
import argparse
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from api_test_runtime import resolve_username, running_api_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--run-id', required=True, type=UUID)
    parser.add_argument('--apply', required=True, action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'aerialdata'))
    from full_analysis import Pipeline, _subprocess_environment, _safe_child
    from vissim_export import digest
    dsn = os.environ.get('SSAS_DATABASE_DSN') or running_api_environment()['SSAS_DATABASE_DSN']
    with ConnectionPool(dsn, min_size=1, max_size=1, kwargs={'row_factory': dict_row}) as pool:
        user = resolve_username(pool, args.user)
    with psycopg.connect(dsn, row_factory=dict_row, autocommit=True) as conn:
        row = conn.execute('''SELECT r.id,r.project_id,r.calibration_id,r.status,r.created_by,
            p.site_id,p.status AS project_status,s.name,m.role,a.relative_path,a.checksum_sha256
            FROM core.processing_run r JOIN core.project p ON p.id=r.project_id
            JOIN core.site s ON s.id=p.site_id
            JOIN iam.workspace_member m ON m.workspace_id=s.workspace_id AND m.user_id=%s
            JOIN storage.artifact a ON a.run_id=r.id AND a.artifact_type='sumo_display_manifest'
                AND a.available WHERE r.id=%s''', (user['id'], args.run_id)).fetchall()
        if len(row) != 1:
            raise ValueError('Expected one accessible Run with published SUMO manifest')
        row = row[0]
        if (row['name'] != args.sitename or row['role'] not in ('owner', 'admin', 'analyst')
                or row['status'] not in ('qa_required', 'approved') or row['project_status'] == 'archived'):
            raise ValueError('Run is not an authorized completed target')
        busy = conn.execute("SELECT 1 FROM core.analysis_job WHERE run_id=%s AND status IN ('queued','running')",
                            (args.run_id,)).fetchone()
        if busy:
            raise ValueError('Run still has active analysis work')
        locked = conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS acquired',
                              ('vissim_export:' + str(args.run_id),)).fetchone()['acquired']
        if not locked:
            raise ValueError('Another manual VISSIM publication owns this Run')
        settings = conn.execute("SELECT config_value #>> '{}' AS value FROM public._systeminfo "
                                "WHERE config_key='root_path'").fetchone()
        data_root = Path(settings['value']).resolve()
        source = _safe_child(data_root, row['relative_path'])
        if source.parent.name != 'sumo' or source.name != 'display-manifest.json':
            raise ValueError('Unexpected source export layout')
        if digest(source) != row['checksum_sha256']:
            raise ValueError('Published source manifest checksum mismatch')
        def snapshot():
            return {name: conn.execute(query, (args.run_id,)).fetchall() for name, query in {
                'run': 'SELECT * FROM core.processing_run WHERE id=%s',
                'job': 'SELECT * FROM core.analysis_job WHERE run_id=%s ORDER BY id',
                'stages': "SELECT * FROM core.run_stage WHERE run_id=%s AND name<>'vissim_export' ORDER BY id",
                'artifacts': "SELECT * FROM storage.artifact WHERE run_id=%s AND stage IS DISTINCT FROM 'vissim_export' ORDER BY id",
            }.items()}
        before = snapshot()
        pipeline = object.__new__(Pipeline)
        pipeline.run_id = args.run_id
        pipeline.context = SimpleNamespace(run_root=source.parent.parent, data_root=data_root,
            project_id=row['project_id'], calibration_id=row['calibration_id'],
            site_id=row['site_id'], created_by=user['id'])
        pipeline.dsn, pipeline.password = dsn, None
        pipeline.analysis_root, pipeline.python = root / 'aerialdata', Path(sys.executable)
        pipeline.environment = _subprocess_environment(dsn, None)
        pipeline.heartbeat = lambda: None
        result = pipeline.vissim_export()
        if snapshot() != before:
            raise RuntimeError('Original analysis or source artifacts changed')
        print(json.dumps({'run_id': str(args.run_id), 'result': result,
                          'original_rows_unchanged': True}, ensure_ascii=False))
        return 0 if result['status'] == 'succeeded' else 1


if __name__ == '__main__':
    raise SystemExit(main())
