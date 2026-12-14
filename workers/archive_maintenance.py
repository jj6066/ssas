"""Coalesce completed project purges without blocking the HTTP or job scheduler threads."""
import logging
import time
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

log = logging.getLogger(__name__)

# Only complete deletions are eligible. Use the database's configured maintenance
# interval as a quiet period. Capture exact project IDs so later arrivals survive.
PENDING = """
WITH pending AS (
    SELECT m.schema_name,m.table_name,m.project_id,d.updated_at
      FROM core.archive_maintenance m
      JOIN core.archived_project_deletion d USING(project_id)
     WHERE m.finished_at IS NULL AND d.status='deleted'
)
SELECT schema_name,table_name,array_agg(project_id) AS projects,max(updated_at) AS newest
  FROM pending
 WHERE (SELECT max(updated_at) FROM pending)
          <= statement_timestamp() - current_setting('autovacuum_naptime')::interval
 GROUP BY schema_name,table_name ORDER BY schema_name,table_name
"""

SCOPE = """ WHERE schema_name=%s AND table_name=%s
             AND project_id=ANY(%s::uuid[]) AND finished_at IS NULL"""


def inspect_indexes(conn, oid):
    return conn.execute("""
        SELECT c.relname AS name, pg_relation_size(c.oid) AS bytes,
               i.indisvalid AS valid, i.indisready AS ready,
               CASE WHEN am.amname='btree' AND i.indisvalid AND i.indisready THEN
                   (SELECT jsonb_build_object(
                       'leaf_pages',s.leaf_pages,'empty_pages',s.empty_pages,
                       'deleted_pages',s.deleted_pages,
                       'avg_leaf_density',NULLIF(s.avg_leaf_density,'NaN'::float8),
                       'leaf_fragmentation',NULLIF(s.leaf_fragmentation,'NaN'::float8))
                    FROM public.pgstatindex(c.oid::regclass) s)
               END AS btree
          FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
          JOIN pg_am am ON am.oid=c.relam
         WHERE i.indrelid=%s ORDER BY c.relname
    """, (oid,)).fetchall()


def maintain_table(conn, item):
    schema, table = item['schema_name'], item['table_name']
    row = conn.execute("""
        SELECT relid,pg_table_size(relid) AS bytes,
               greatest(last_vacuum,last_autovacuum) AS vacuumed,
               greatest(last_analyze,last_autoanalyze) AS analyzed,
               pg_has_role(c.relowner,'USAGE') AS owner
          FROM pg_stat_user_tables s JOIN pg_class c ON c.oid=s.relid
         WHERE s.schemaname=%s AND s.relname=%s AND c.relkind='r'
    """, (schema, table)).fetchone()
    if not row or not row['owner']:
        raise RuntimeError('missing_table_or_owner')
    # A previous attempt may have vacuumed successfully before the index
    # inspection failed. Also respect maintenance already done by autovacuum.
    already_clean = all(row[key] and row[key] >= item['newest'] for key in ('vacuumed', 'analyzed'))
    if not already_clean:
        # Avoid the exclusive lock PostgreSQL can request to trim the table tail.
        conn.execute(sql.SQL('VACUUM (ANALYZE, TRUNCATE FALSE) {}').format(sql.Identifier(schema, table)))
    return {'vacuum': 'already_current' if already_clean else 'vacuum_analyze',
            'table_bytes': row['bytes'], 'indexes': inspect_indexes(conn, row['relid'])}


def run_batch(conn, stop):
    """One dedicated autocommit connection, with a session lock across VACUUMs."""
    from ssas_api.job_scheduler import ARCHIVE_MAINTENANCE_LOCK as LOCK
    if not conn.autocommit:
        raise ValueError('archive maintenance requires autocommit')
    if not conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS ok', (LOCK,)).fetchone()['ok']:
        return 0
    completed = 0
    try:
        # Never start a long batch in front of an accepted manual request.
        if conn.execute("SELECT 1 FROM core.database_maintenance_job WHERE status IN ('queued','running')").fetchone():
            return 0
        batch = str(uuid4())
        for item in conn.execute(PENDING).fetchall():
            if stop.is_set():
                break
            scope = (item['schema_name'], item['table_name'], item['projects'])
            conn.execute("""UPDATE core.archive_maintenance
                            SET attempts=attempts+1,last_attempt_at=clock_timestamp()""" + SCOPE, scope)
            try:
                result = maintain_table(conn, item)
            except (psycopg.Error, RuntimeError) as exc:
                error = getattr(exc, 'sqlstate', None) or type(exc).__name__
                log.warning('Archive maintenance failed on %s.%s (%s)', *scope[:2], error)
                conn.execute("""UPDATE core.archive_maintenance
                                SET last_failure_at=clock_timestamp(),last_error=%s""" + SCOPE, (error, *scope))
                continue
            conn.execute("""UPDATE core.archive_maintenance
                            SET finished_at=clock_timestamp(),result=%s""" + SCOPE,
                         (Jsonb(dict(result, batch_id=batch)), *scope))
            completed += 1
        return completed
    finally:
        if not conn.closed:
            conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (LOCK,))


# Neither the API nor the job record accepts arbitrary table/index names.
# Derive the scope from committed, completed project deletions.
TARGETS = """
SELECT DISTINCT s.relid,s.schemaname,s.relname
  FROM core.archive_maintenance m
  JOIN core.archived_project_deletion d USING(project_id)
  JOIN pg_stat_user_tables s ON (s.schemaname,s.relname)=(m.schema_name,m.table_name)
  JOIN pg_class c ON c.oid=s.relid
 WHERE d.status='deleted' AND c.relkind='r'
   AND s.schemaname IN ('core','tracking','analysis','storage','reporting','review')
 ORDER BY s.schemaname,s.relname
"""


def failure_reason(exc):
    # Database messages can contain row values, SQL and filesystem paths.
    # Expose the SQLSTATE and a safe description, never the raw exception.
    reasons = {
        '55P03': '無法取得資料庫鎖，本次維護已停止，請由系統管理員另擇時間重新提交',
        '40P01': '資料庫偵測到死鎖，已中止本次操作，請稍後重新提交',
        '57014': '操作已取消或超過執行時間限制',
        '53100': '磁碟空間不足，請先釋放空間再重新提交',
        '53200': '資料庫記憶體不足，請先檢查資源使用狀況',
        '42501': '背景工作帳號沒有執行此操作的資料庫權限',
        '23505': '資料有重複的鍵值，無法建立唯一索引',
        '42P01': '要維護的資料表或索引已不存在，請重新檢查',
        '0A000': '資料庫不支援對此物件執行指定的維護操作',
        '25006': '資料庫目前為唯讀，無法執行維護',
        '58030': '資料庫讀寫失敗，請檢查儲存設備',
    }
    return reasons.get(exc.sqlstate, '資料庫維護失敗，請依任務編號和錯誤碼檢查服務紀錄')


def table_report(conn, target, operation, job_id):
    oid, schema, name = target['relid'], target['schemaname'], target['relname']

    def measure():
        return conn.execute('SELECT pg_total_relation_size(%s::regclass) AS bytes', (oid,)).fetchone()['bytes']

    table = sql.Identifier(schema, name)
    with conn.transaction():
        conn.execute(sql.SQL('LOCK TABLE {} IN ACCESS SHARE MODE NOWAIT').format(table))
        before = measure()
        initial = inspect_indexes(conn, oid)
    rebuilt = []
    # Neither maintenance command can run inside the lock probe transaction.
    # Check the required lock without waiting. The session's lock_timeout
    # still guards conflicts that appear after the probe releases its lock.
    if operation == 'vacuum_full':
        with conn.transaction():
            conn.execute(sql.SQL('LOCK TABLE {} IN ACCESS EXCLUSIVE MODE NOWAIT').format(table))
        conn.execute(sql.SQL('VACUUM (FULL, ANALYZE) {}').format(table))
    elif operation == 'reindex':
        for index in initial:
            stats = index['btree']
            if not stats or not (stats['deleted_pages'] or stats['empty_pages']):
                continue
            # Persist the target before the non-transactional command. On
            # failure or interruption it remains available to the status API.
            conn.execute('UPDATE core.database_maintenance_job SET current_index=%s WHERE id=%s',
                         (index['name'],job_id))
            # Also reject existing writers. A concurrent rebuild can initially
            # coexist with them but later has to wait for their transactions.
            with conn.transaction():
                conn.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE NOWAIT').format(table))
            conn.execute(sql.SQL('REINDEX INDEX CONCURRENTLY {}').format(
                sql.Identifier(schema, index['name'])))
            conn.execute('UPDATE core.database_maintenance_job SET current_index=NULL WHERE id=%s', (job_id,))
            rebuilt.append(index['name'])
    final = inspect_indexes(conn, oid) if rebuilt or operation == 'vacuum_full' else initial
    return {'table': f'{schema}.{name}', 'before_bytes': before, 'after_bytes': measure(),
            'indexes': final, 'reindexed': rebuilt, 'vacuum_full': operation == 'vacuum_full'}


def run_manual(conn, stop):
    """A crashed heavy operation needs a fresh administrator decision, never automatic replay."""
    from ssas_api.job_scheduler import (
        ARCHIVE_MAINTENANCE_LOCK, CHECK_WORK_NOWAIT, MAINTENANCE_LOCK, WORK_IN_PROGRESS,
    )

    if not conn.autocommit:
        raise ValueError('manual maintenance requires autocommit')
    job = None
    locks = []

    def acquire(key):
        if not conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS ok', (key,)).fetchone()['ok']:
            return False
        locks.append(key)
        return True

    def fail(code, reason):
        conn.execute("""UPDATE core.database_maintenance_job SET status='failed',error_code=%s,error=%s,
                        finished_at=clock_timestamp() WHERE id=%s""", (code, reason, job['id']))

    try:
        with conn.transaction():
            job = conn.execute("""SELECT id,status,operation FROM core.database_maintenance_job
                                  WHERE status IN ('queued','running') FOR UPDATE SKIP LOCKED""").fetchone()
            if not job:
                return
            if not acquire(ARCHIVE_MAINTENANCE_LOCK):
                # A running job belongs to another live worker. Never fail it
                # on behalf of a second poller.
                if job['status'] == 'queued':
                    fail('maintenance_busy', '其他資料庫維護正在執行，本次任務已停止')
                return
            if job['status'] == 'running':
                fail('worker_interrupted', '先前工作中斷，請先檢查已完成項目再重新提交')
                return
            if job['operation'] != 'check':
                if not acquire(MAINTENANCE_LOCK):
                    fail('jobs_busy', '正在派發工作或刪除專案，本次任務已停止')
                    return
                conn.execute(CHECK_WORK_NOWAIT)
                if conn.execute(WORK_IN_PROGRESS).fetchone()['busy']:
                    fail('jobs_busy', '已有工作進入佇列或執行中，請稍後重新提交')
                    return
            targets = conn.execute(TARGETS).fetchall()
            conn.execute("""UPDATE core.database_maintenance_job SET status='running',
                            started_at=clock_timestamp(),total_tables=%s WHERE id=%s""", (len(targets),job['id']))
        for target in targets:
            if stop.is_set():
                fail('worker_stopping', '服務正在停止，請重新檢查維護結果')
                return
            label = f"{target['schemaname']}.{target['relname']}"
            conn.execute('UPDATE core.database_maintenance_job SET current_table=%s WHERE id=%s',
                         (label,job['id']))
            report = table_report(conn, target, job['operation'], job['id'])
            conn.execute("""UPDATE core.database_maintenance_job SET results=results || %s
                            WHERE id=%s""", (Jsonb([report]), job['id']))
        conn.execute("""UPDATE core.database_maintenance_job SET status='succeeded',current_table=NULL,
                        finished_at=clock_timestamp() WHERE id=%s""", (job['id'],))
    except psycopg.Error as exc:
        if conn.closed or not job:
            raise
        log.warning('Manual maintenance %s failed: %s', job['id'], exc.sqlstate)
        fail(exc.sqlstate or 'database_error', failure_reason(exc))
    except Exception as exc:
        if not job:
            raise
        log.error('Manual maintenance %s failed: %s', job['id'], type(exc).__name__)
        fail('worker_error', '背景程式執行異常，請依任務編號檢查服務紀錄')
        raise
    finally:
        if not conn.closed:
            for key in reversed(locks):
                conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (key,))


def run_maintenance(connect, stop, poll_seconds):
    """Poll manual requests at the worker cadence, ordinary cleanup at the DB cadence."""
    next_batch = 0
    while not stop.is_set():
        try:
            with connect() as conn:
                conn.autocommit = True
                settings = conn.execute("""
                    SELECT current_setting('autovacuum_naptime')::interval AS cadence,
                           set_config('lock_timeout',current_setting('deadlock_timeout'),false)
                """).fetchone()
                delay = settings['cadence'].total_seconds()
                while not stop.is_set():
                    if conn.execute("""SELECT 1 FROM core.database_maintenance_job
                                       WHERE status IN ('queued','running')""").fetchone():
                        run_manual(conn, stop)
                    if time.monotonic() >= next_batch:
                        completed = run_batch(conn, stop)
                        if not next_batch:
                            print(f'archive maintenance ready, interval {delay:g}s', flush=True)
                        next_batch = time.monotonic() + delay
                        if completed:
                            print(f'archive maintenance completed for {completed} tables', flush=True)
                    stop.wait(poll_seconds)
        except Exception as exc:
            log.error('Archive maintenance interrupted (%s)', type(exc).__name__)
            stop.wait(poll_seconds)
