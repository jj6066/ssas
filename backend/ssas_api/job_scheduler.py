"""Shared database admission for per-job threads in every SSAS worker.

The connection holding a reservation lives for the entire job. Session identity
and an advisory job lock prevent duplicate dispatch; process exit releases locks.
No worker-local limit can override the database's system-wide total.
"""
import logging
import threading
from uuid import uuid4

log = logging.getLogger(__name__)
GATE = 'ssas:system-job-admission'
ARCHIVE_MAINTENANCE_LOCK = 'ssas:archive-maintenance'
MAINTENANCE_LOCK = 'ssas:manual-database-maintenance'
CHECK_WORK_NOWAIT = """LOCK TABLE core.job_execution,core.processing_run,core.analysis_job,
                        core.calibration_job,core.video_intake IN ACCESS SHARE MODE NOWAIT"""
WORK_IN_PROGRESS = """
    SELECT EXISTS(SELECT FROM core.active_job_execution)
        OR EXISTS(SELECT FROM core.processing_run WHERE status IN ('uploading','queued','processing'))
        OR EXISTS(SELECT FROM core.analysis_job WHERE status IN ('queued','running'))
        OR EXISTS(SELECT FROM core.calibration_job WHERE status IN ('queued','processing'))
        OR EXISTS(SELECT FROM core.video_intake WHERE status IN ('validating','recognizing_time')) AS busy
"""
CANDIDATES = """
SELECT 'intake'::text AS kind,id AS job_id,created_at AS queued_at
FROM core.video_intake WHERE status IN ('validating','recognizing_time')
UNION ALL
SELECT 'analysis',id,queued_at FROM core.analysis_job
WHERE (status='queued' OR (status='running' AND lease_expires_at<now())) AND attempt<max_attempts
UNION ALL
SELECT 'calibration',id,queued_at FROM core.calibration_job
WHERE (status='queued' OR (status='processing' AND (lease_expires_at IS NULL OR lease_expires_at<now())))
AND attempt<max_attempts
"""


def settings_row(cur):
    cur.execute('SELECT concurrency_limit,time_acquisition_mode FROM core.system_resource_settings WHERE singleton')
    row = cur.fetchone()
    if row is None:
        raise RuntimeError('system_resource_settings_missing')
    return dict(row)


def job_counts(cur):
    cur.execute('SELECT count(*) AS value FROM core.active_job_execution')
    running = cur.fetchone()['value']
    cur.execute(f"""SELECT count(*) AS value FROM ({CANDIDATES}) q
        WHERE NOT EXISTS (SELECT 1 FROM core.active_job_execution e
                          WHERE e.kind=q.kind AND e.job_id=q.job_id)""")
    return {'running_jobs':running,'queued_jobs':cur.fetchone()['value']}


def reserve(connection, kinds, job_id=None):
    """Atomic global admission. Caller retains connection until release()."""
    key = None
    try:
        with connection.transaction(),connection.cursor() as cur:
            # Do not wait with an open statement snapshot: concurrent index
            # rebuilds must be able to drain older snapshots to finish.
            cur.execute('SELECT pg_try_advisory_xact_lock_shared(hashtextextended(%s,0)) AS ok',
                        (MAINTENANCE_LOCK,))
            if not cur.fetchone()['ok']:
                return None
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(GATE,))
            cur.execute('DELETE FROM core.job_execution e WHERE NOT EXISTS '
                        '(SELECT 1 FROM core.active_job_execution a WHERE a.kind=e.kind AND a.job_id=e.job_id)')
            limit = settings_row(cur)['concurrency_limit']
            cur.execute('SELECT count(*) AS value FROM core.active_job_execution')
            if cur.fetchone()['value'] >= limit:
                return None
            cur.execute(f"""SELECT * FROM ({CANDIDATES}) q WHERE kind=ANY(%s)
                AND (%s::uuid IS NULL OR job_id=%s::uuid)
                AND NOT EXISTS (SELECT 1 FROM core.active_job_execution e
                                WHERE e.kind=q.kind AND e.job_id=q.job_id)
                ORDER BY queued_at,job_id LIMIT 1""",(list(kinds),job_id,job_id))
            candidate = cur.fetchone()
            if candidate is None:
                return None
            key = 'ssas:job:'+candidate['kind']+':'+str(candidate['job_id'])
            cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked',(key,))
            if not cur.fetchone()['locked']:
                key = None
                return None
            cur.execute("""INSERT INTO core.job_execution(kind,job_id,backend_pid,backend_start)
                SELECT %s,%s,pid,backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()""",
                (candidate['kind'],candidate['job_id']))
            return {**candidate,'lock_key':key}
    except BaseException:
        if key:
            connection.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))',(key,))
            connection.commit()
        raise


def release(connection, job):
    connection.rollback()
    with connection.transaction():
        connection.execute('DELETE FROM core.job_execution WHERE kind=%s AND job_id=%s AND backend_pid=pg_backend_pid()',
                           (job['kind'],job['job_id']))
    connection.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))',(job['lock_key'],))
    connection.commit()


def run_scheduler(connect, kinds, handler, stop, *, poll_seconds, once=False, job_id=None, maintenance=None):
    """One thread per admitted job; lowering the limit never interrupts a thread."""
    threads = []
    outcomes = []

    def execute(connection, job):
        try:
            result = handler(connection,job,str(uuid4()))
            if once or job_id:
                outcomes.append(result is not False)
        except Exception:
            if once or job_id:
                outcomes.append(False)
            log.exception('Job dispatch failed: %s %s',job['kind'],job['job_id'])
        finally:
            try:
                release(connection,job)
            finally:
                connection.close()

    try:
        while not stop.is_set():
            threads = [t for t in threads if t.is_alive()]
            if maintenance:
                try:
                    maintenance()
                except Exception:
                    log.exception('Pending prerequisite reconciliation failed')
                    if once or job_id:
                        return 1
                    stop.wait(poll_seconds)
                    continue
            connection = None
            try:
                connection = connect()
                job = reserve(connection,kinds,job_id)
            except Exception:
                if connection is not None:
                    connection.close()
                log.exception('Job admission unavailable')
                if once or job_id:
                    return 1
                stop.wait(poll_seconds)
                continue
            if job is None:
                connection.close()
                if once or job_id:
                    return 0
                stop.wait(poll_seconds)
                continue
            thread = threading.Thread(target=execute,args=(connection,job),name=f"ssas-{job['kind']}-{job['job_id']}")
            try:
                thread.start()
            except BaseException:
                release(connection,job)
                connection.close()
                raise
            threads.append(thread)
            if once or job_id:
                thread.join()
                return 0 if outcomes[-1] else 1
    finally:
        for thread in threads:
            thread.join()
    return 0
