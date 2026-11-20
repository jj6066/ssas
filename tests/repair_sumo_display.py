"""Explicit manual mutation: publish only a completed Run's supplementary SUMO stage.

Uses the live worker configuration. Never queues/retries an analysis job or changes
its historical summary. Not collected by pytest.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', type=UUID, required=True)
    parser.add_argument('--worker-service', required=True)
    parser.add_argument('--apply', action='store_true', required=True)
    parser.add_argument('--execute', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    pid = int(subprocess.check_output(
        ['systemctl', 'show', args.worker_service, '-p', 'MainPID', '--value'], text=True))
    process = Path('/proc') / str(pid)
    command = (process / 'cmdline').read_text().split('\0')
    analysis_root = Path(command[command.index('--analysis-root') + 1])
    python = command[command.index('--python') + 1]
    hls_root = Path(command[command.index('--hls-root') + 1])
    if not args.execute:
        environment = dict(entry.split('=', 1) for entry in
                           (process / 'environ').read_text().split('\0') if '=' in entry)
        environment['PYTHONNOUSERSITE'] = '1'
        return subprocess.run([python, str(Path(__file__).resolve()), *sys.argv[1:], '--execute'],
                              env=environment).returncode
    sys.path.insert(0, str(analysis_root))
    from full_analysis import Pipeline, _connect, _worker_credentials, _subprocess_environment, load_pipeline_context
    subprocess.run([python, str(analysis_root.parent / 'workers/analysis_healthcheck.py')], check=True)
    dsn, password = _worker_credentials()

    def snapshot(connection):
        return {
            'run': connection.execute('SELECT * FROM core.processing_run WHERE id=%s', (args.run_id,)).fetchall(),
            'job': connection.execute('SELECT * FROM core.analysis_job WHERE run_id=%s', (args.run_id,)).fetchall(),
            'stages': connection.execute("SELECT * FROM core.run_stage WHERE run_id=%s AND name<>'sumo_display_export' ORDER BY id", (args.run_id,)).fetchall(),
            'artifacts': connection.execute("SELECT * FROM storage.artifact WHERE run_id=%s AND stage<>'sumo_display_export' ORDER BY id", (args.run_id,)).fetchall(),
        }

    with _connect(dsn, password) as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        before = snapshot(connection)
        if len(before['job']) != 1 or before['job'][0]['status'] != 'succeeded':
            raise RuntimeError('Only a completed analysis job may receive supplementary export')
        if len(before['run']) != 1 or before['run'][0]['status'] not in ('qa_required', 'approved'):
            raise RuntimeError('Run has not completed original analysis')
        context = load_pipeline_context(connection, args.run_id, analysis_root=analysis_root)
    # Avoid Pipeline.__init__, which also writes original analysis-config.json.
    pipeline = object.__new__(Pipeline)
    pipeline.run_id, pipeline.context = args.run_id, context
    pipeline.analysis_root, pipeline.python, pipeline.hls_root = analysis_root, Path(python), hls_root
    pipeline.dsn, pipeline.password = dsn, password
    pipeline.environment = _subprocess_environment(dsn, password)
    pipeline.heartbeat = lambda: None
    result = pipeline.sumo_display_export()
    with _connect(dsn, password) as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        if snapshot(connection) != before:
            raise RuntimeError('Original Run/job/stages/artifact rows changed during supplementary export')
        binding = connection.execute('SELECT s.name AS sitename,u.email AS username '
                                     'FROM core.site s JOIN iam.app_user u ON u.id=%s WHERE s.id=%s',
                                     (context.created_by, context.site_id)).fetchone()
    print(json.dumps({'run_id': str(args.run_id), 'result': result,
                      'original_rows_unchanged': True, 'api_test_target': binding}, default=str))
    return 0 if result.get('status') == 'succeeded' else 1


if __name__ == '__main__':
    raise SystemExit(main())
