"""System administrator listing and resumable, project-scoped permanent deletion."""
import logging
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from psycopg_pool import PoolTimeout
from psycopg.types.json import Jsonb

from . import archive_files
from .account_admin import require_admin
from .job_scheduler import MAINTENANCE_LOCK

logger = logging.getLogger(__name__)
BUSY = '專案仍有排隊或執行中的工作'
UNSAFE = '無法安全確認專案檔案範圍，請檢查儲存設定及檔案'
PENDING = '專案資料已清除，檔案清理尚未完成，請再次執行永久刪除'
CONFLICT = '專案正在變更或仍有其他資料相依，目前無法刪除'


class ArchiveRoute(APIRoute):
    """Keep the archive error contract local, including session errors."""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except HTTPException as exc:
                if isinstance(exc.detail, dict):
                    raise HTTPException(exc.status_code, exc.detail.get('message', '無法使用此帳號')) from None
                raise
            except RequestValidationError:
                raise HTTPException(422, '請提供有效的專案 UUID 及正整數分頁參數') from None
            except (psycopg.Error, PoolTimeout):
                raise HTTPException(503, '目前無法確認封存專案狀態，請重新讀取清單') from None
        return handle


PROJECT = """
    SELECT p.id AS project_id,p.name AS project_name,s.name AS site_name,p.status,
           s.casename,s.id AS site_id,
           COALESCE((SELECT max(e.created_at) FROM audit.audit_event e
                      WHERE e.action='project.archived' AND e.object_type='site'
                        AND e.object_id=s.id::text AND e.after_summary->>'project_id'=p.id::text),
                    p.updated_at) AS archived_at
      FROM core.project p JOIN core.site s ON s.id=p.site_id
"""

# A cancelled job can still own a live worker lease.
BUSY_QUERY = """
    WITH runs AS (SELECT id,status FROM core.processing_run WHERE project_id=%(id)s),
    jobs AS (
        SELECT 'analysis' AS kind,j.id,j.status IN ('queued','running') AS busy
          FROM core.analysis_job j WHERE j.run_id IN (SELECT id FROM runs)
        UNION ALL
        SELECT 'calibration',j.id,j.status IN ('queued','processing')
          FROM core.calibration_job j WHERE j.project_id=%(id)s OR j.run_id IN (SELECT id FROM runs)
        UNION ALL
        SELECT 'intake',i.id,i.status IN ('validating','recognizing_time')
          FROM core.video_intake i JOIN core.video_asset v ON v.id=i.video_asset_id
         WHERE v.project_id=%(id)s
    )
    SELECT EXISTS(SELECT FROM runs WHERE status IN ('uploading','queued','processing'))
        OR EXISTS(SELECT FROM jobs j LEFT JOIN core.active_job_execution e
                  ON e.kind=j.kind AND e.job_id=j.id WHERE j.busy OR e.job_id IS NOT NULL) AS busy
"""


def check_admin(cur, user):
    try:
        require_admin(cur, user)
    except HTTPException:
        raise HTTPException(403, '只有系統管理員可以管理封存專案') from None


def project_files(cur, project, config, *, lock=False):
    pid = project['project_id']
    suffix = ' FOR UPDATE NOWAIT' if lock else ''
    cur.execute('SELECT id FROM core.processing_run WHERE project_id=%s' + suffix, (pid,))
    runs = [row['id'] for row in cur]
    cur.execute('SELECT id FROM core.video_asset WHERE project_id=%s' + suffix, (pid,))
    assets = [row['id'] for row in cur]
    if lock:
        cur.execute('SELECT id FROM core.analysis_job WHERE run_id=ANY(%s::uuid[]) FOR UPDATE NOWAIT', (runs,))
        cur.execute("""SELECT id FROM core.calibration_job WHERE project_id=%s OR run_id=ANY(%s::uuid[])
                       FOR UPDATE NOWAIT""", (pid, runs))
    cur.execute("""SELECT metadata #>> '{frames,start,relative_path}' AS first,
                          metadata #>> '{frames,end,relative_path}' AS last
                     FROM core.video_intake WHERE video_asset_id=ANY(%s::uuid[])""" + suffix, (assets,))
    frames = {path for row in cur for path in row.values() if path}
    cur.execute(BUSY_QUERY, {'id': pid})
    if cur.fetchone()['busy']:
        raise HTTPException(409, BUSY)

    cur.execute("SELECT to_regclass('simulation.experiment') AS experiments")
    if cur.fetchone()['experiments']:
        cur.execute("""SELECT 1 FROM simulation.experiment WHERE run_id=ANY(%s::uuid[])
                       AND status IN ('queued','running','cancelling') LIMIT 1""", (runs,))
        if cur.fetchone():
            raise HTTPException(409, BUSY)

    # Lock before checking references. FK writers must finish before we decide
    # what belongs to a surviving video, calibration, report or other run.
    cur.execute("""SELECT id,project_id,run_id,site_id,artifact_type,relative_path,storage_key,storage_backend,
                          metadata->>'source_artifact_id' AS source_id
                     FROM storage.artifact WHERE project_id=%s OR run_id=ANY(%s::uuid[])""" + suffix, (pid, runs))
    owned = cur.fetchall()
    if any(a['site_id'] not in (None, project['site_id']) or a['project_id'] not in (None, pid)
           or (a['run_id'] and a['run_id'] not in runs) for a in owned):
        raise archive_files.UnsafeFile
    cur.execute("""
        SELECT artifact_id AS id FROM core.video_asset WHERE project_id<>%(pid)s
        UNION SELECT src.id FROM storage.artifact a
            JOIN storage.artifact src ON a.metadata->>'source_artifact_id'=src.id::text
            WHERE (a.project_id IS DISTINCT FROM %(pid)s
                   AND (a.run_id IS NULL OR a.run_id<>ALL(%(runs)s::uuid[])))
               OR a.artifact_type='calibration_aerialmap'
        UNION SELECT artifact_id FROM core.video_intake
            WHERE video_asset_id IS NULL OR video_asset_id<>ALL(%(assets)s::uuid[])
        UNION SELECT source_artifact_id FROM core.aerialdata_dataset
        UNION SELECT unnest(ARRAY[reference_video_artifact_id,output_artifact_id])
            FROM core.calibration_job WHERE project_id IS DISTINCT FROM %(pid)s
        UNION SELECT unnest(ARRAY[json_artifact_id,html_artifact_id,pdf_artifact_id])
            FROM reporting.long_term_report
        UNION SELECT evidence_artifact_id FROM analysis.conflict_event
            WHERE evidence_artifact_id IS NOT NULL AND run_id<>ALL(%(runs)s::uuid[])
        UNION SELECT artifact_id FROM storage.run_manifest WHERE run_id<>ALL(%(runs)s::uuid[])
        UNION SELECT source_video_artifact_id FROM core.analysis_job WHERE run_id<>ALL(%(runs)s::uuid[])
    """, {'pid': pid, 'assets': assets, 'runs': runs})
    shared = {row['id'] for row in cur}
    cur.execute('SELECT artifact_id::text AS id FROM core.video_asset WHERE project_id<>%s', (pid,))
    other_videos = {row['id'] for row in cur}
    removable = [a for a in owned if a['id'] not in shared
                 and not a['artifact_type'].startswith('calibration_')
                 and not (a['artifact_type'] == 'video_thumbnail' and a['source_id'] in other_videos)]
    ids = [a['id'] for a in removable]
    manifest = archive_files.inventory(config, project['casename'], runs, frames, removable,
                                       archive_files.shared_paths(cur, ids, assets))
    return runs, assets, ids, manifest


def purge(cur, pid, runs, assets, ids):
    # Detach first so the project/run cascades cannot remove shared artifacts.
    cur.execute("""UPDATE storage.artifact a SET run_id=NULL,project_id=(
                       SELECT v.project_id FROM core.video_asset v JOIN core.project p ON p.id=v.project_id
                        WHERE v.project_id<>%s AND p.site_id=a.site_id
                          AND ((a.artifact_type='project_source_video' AND v.artifact_id=a.id)
                            OR (a.artifact_type='video_thumbnail' AND v.artifact_id::text=a.metadata->>'source_artifact_id'))
                        ORDER BY v.project_id LIMIT 1)
                   WHERE a.project_id=%s OR a.run_id=ANY(%s::uuid[])""", (pid, pid, runs))
    cur.execute("""DELETE FROM review.review_task WHERE object_id=%s OR object_id=ANY(%s::uuid[])
                   OR object_id IN (SELECT id FROM analysis.conflict_event WHERE run_id=ANY(%s::uuid[]))""",
                (pid, runs, runs))
    cur.execute("""DELETE FROM core.job_execution WHERE
                   (kind='analysis' AND job_id IN (SELECT id FROM core.analysis_job WHERE run_id=ANY(%s::uuid[])))
                OR (kind='calibration' AND job_id IN (SELECT id FROM core.calibration_job WHERE project_id=%s))
                OR (kind='intake' AND job_id IN (SELECT id FROM core.video_intake WHERE video_asset_id=ANY(%s::uuid[])))""",
                (runs, pid, assets))
    cur.execute('DELETE FROM core.calibration_job WHERE project_id=%s', (pid,))
    # Restrictive dependencies in the same order as migration 051, scoped to
    # this project's runs. Legacy per-frame rows lost their sample FKs in 049.
    for table in (
        'reporting.site_analysis_period_run', 'analysis.conflict_zone_observation',
        'analysis.conflict_zone_run', 'analysis.traffic_analysis_run', 'analysis.br_analysis_run',
        'analysis.mdrac_analysis_run', 'analysis.drac_analysis_run', 'analysis.tgap_analysis_run',
        'analysis.sgap_analysis_run', 'analysis.ppet_analysis_run', 'analysis.pet_analysis_run',
        'analysis.ttc_analysis_run', 'analysis.conflict_analysis_run', 'analysis.sumo_run',
        'tracking.safety_track_qualification', 'analysis.kinematics_sample', 'tracking.track_sample_source',
    ):
        cur.execute(f'DELETE FROM {table} WHERE run_id=ANY(%s::uuid[])', (runs,))
    for table in ('tracking.physical_kinematics_sample', 'tracking.physical_kinematics_run'):
        cur.execute(f"""DELETE FROM {table} WHERE physical_track_run_id IN
                         (SELECT id FROM tracking.physical_track_run WHERE run_id=ANY(%s::uuid[]))""", (runs,))
    cur.execute('DELETE FROM tracking.physical_track_sample WHERE run_id=ANY(%s::uuid[])', (runs,))
    cur.execute('DELETE FROM tracking.physical_track_run WHERE run_id=ANY(%s::uuid[])', (runs,))
    cur.execute('UPDATE core.processing_run SET manifest_id=NULL WHERE id=ANY(%s::uuid[])', (runs,))
    cur.execute('DELETE FROM storage.run_manifest WHERE run_id=ANY(%s::uuid[])', (runs,))
    cur.execute('UPDATE core.project SET current_run_id=NULL,pending_run_id=NULL WHERE id=%s', (pid,))
    cur.execute('DELETE FROM core.processing_run WHERE id=ANY(%s::uuid[])', (runs,))
    cur.execute("""DELETE FROM core.video_time_anchor WHERE time_basis_id IN
                   (SELECT id FROM core.video_time_basis WHERE video_asset_id=ANY(%s::uuid[]))""", (assets,))
    cur.execute('DELETE FROM core.video_time_basis WHERE video_asset_id=ANY(%s::uuid[])', (assets,))
    cur.execute('DELETE FROM core.project WHERE id=%s', (pid,))
    cur.execute('DELETE FROM storage.artifact WHERE id=ANY(%s::uuid[])', (ids,))


def audit(cur, user, pid, result, reason=None, cleanup=None):
    summary = {'status': result, 'reason': reason}
    if cleanup is not None:
        summary['file_cleanup'] = cleanup
    cur.execute("""INSERT INTO audit.audit_event(actor_user_id,action,object_type,object_id,after_summary,created_at)
                   VALUES (%s,'project.permanent_delete','project',%s,%s,clock_timestamp())""",
                (user['id'], str(pid), Jsonb(summary)))


def check_maintenance(cur):
    cur.execute('SELECT pg_try_advisory_xact_lock_shared(hashtextextended(%s,0)) AS ok', (MAINTENANCE_LOCK,))
    if not cur.fetchone()['ok']:
        raise HTTPException(409, '資料庫正在重整，請稍後再執行永久刪除')


def deletion_counts(cur):
    # A pooled backend may still have unflushed counts from earlier attempts,
    # even a rollback. Only the difference inside this transaction belongs to us.
    cur.execute("""SELECT schemaname,relname,n_tup_del FROM pg_stat_xact_user_tables
                   WHERE n_tup_del>0 AND schemaname IN
                         ('core','tracking','analysis','storage','reporting','review')""")
    return {(row['schemaname'], row['relname']): row['n_tup_del'] for row in cur}


def prepare(cur, user, pid, hls_root):
    check_maintenance(cur)
    cur.execute(PROJECT + ' WHERE p.id=%s FOR UPDATE OF p NOWAIT', (pid,))
    project = cur.fetchone()
    if not project:
        cur.execute("""SELECT 1 FROM core.archived_project_deletion
                        WHERE project_id=%s AND status='files_pending'""", (pid,))
        if cur.fetchone():
            return
        raise HTTPException(404, '找不到封存專案')
    if project['status'] != 'archived':
        raise HTTPException(409, '只能永久刪除已封存的專案')
    config = archive_files.roots(cur, hls_root)
    runs, assets, ids, manifest = project_files(cur, project, config, lock=True)
    before = deletion_counts(cur)
    purge(cur, pid, runs, assets, ids)
    cur.execute("""INSERT INTO core.archived_project_deletion
                     (project_id,project_name,site_name,archived_at,started_by,status,manifest)
                   VALUES (%s,%s,%s,%s,%s,'files_pending',%s)""",
                (pid, project['project_name'], project['site_name'], project['archived_at'],
                 user['id'], Jsonb(manifest)))
    changed = [(pid, *key, count - before.get(key, 0))
               for key, count in deletion_counts(cur).items() if count > before.get(key, 0)]
    cur.executemany("""INSERT INTO core.archive_maintenance
                       (project_id,schema_name,table_name,deleted_rows) VALUES (%s,%s,%s,%s)""", changed)
    audit(cur, user, pid, 'files_pending')


def finish(cur, user, pid, hls_root):
    check_maintenance(cur)
    cur.execute("""SELECT manifest FROM core.archived_project_deletion
                   WHERE project_id=%s AND status='files_pending' FOR UPDATE NOWAIT""", (pid,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, '找不到封存專案')
    manifest = row['manifest']
    # No new aliases may be registered between the final check and unlink.
    cur.execute('LOCK TABLE storage.artifact, core.video_intake IN SHARE MODE NOWAIT')
    try:
        cleanup = archive_files.remove_files(archive_files.roots(cur, hls_root), manifest, archive_files.shared_paths(cur))
    except (OSError, archive_files.UnsafeFile) as exc:
        cur.execute("""UPDATE core.archived_project_deletion SET manifest=%s,last_error=%s,updated_at=clock_timestamp()
                       WHERE project_id=%s""", (Jsonb(manifest), type(exc).__name__, pid))
        audit(cur, user, pid, 'files_pending', type(exc).__name__, manifest.get('cleanup'))
        return False
    cur.execute("""UPDATE core.archived_project_deletion SET status='deleted',manifest=NULL,
                   updated_at=clock_timestamp(),last_error=NULL WHERE project_id=%s""", (pid,))
    audit(cur, user, pid, 'deleted', cleanup=cleanup)
    return True


def list_page(cur, page, page_size, hls_root):
    cur.execute("""WITH archived AS (""" + PROJECT + """ WHERE p.status='archived'
        UNION ALL SELECT project_id,project_name,site_name,status,NULL,NULL,archived_at
                    FROM core.archived_project_deletion WHERE status='files_pending'),
        selected AS (SELECT * FROM archived ORDER BY archived_at DESC,project_id LIMIT %s OFFSET %s)
        SELECT selected.*,counts.total FROM (SELECT count(*) AS total FROM archived) counts
          LEFT JOIN selected ON true ORDER BY archived_at DESC,project_id""", (page_size, (page - 1) * page_size))
    rows = cur.fetchall()
    items = []
    for project in rows:
        if project['project_id'] is None:
            break
        item = {key: project[key] for key in ('project_id','project_name','site_name','archived_at')}
        size, reason = None, None
        if project['status'] != 'files_pending':
            try:
                *_, manifest = project_files(cur, project, archive_files.roots(cur, hls_root))
                size = sum(size for _, size in manifest['files'].values())
            except HTTPException as exc:
                reason = exc.detail
            except (OSError, archive_files.UnsafeFile):
                reason = UNSAFE
        items.append(dict(item, size_bytes=size, can_delete=reason is None, blocked_reason=reason))
    return {'items': items, 'total': rows[0]['total']}


def register_archived_project_routes(app, pool, current_user, hls_root):
    router = APIRouter(route_class=ArchiveRoute)

    @router.get('/api/admin/archived-projects')
    def archived_projects(response: Response, user: Annotated[dict, Depends(current_user)],
                          page: Annotated[int, Query(ge=1)] = 1,
                          page_size: Annotated[int, Query(ge=1)] = 20):
        response.headers['Cache-Control'] = 'no-store'
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            check_admin(cur, user)
            return list_page(cur, page, page_size, hls_root)

    @router.delete('/api/admin/archived-projects/{project_id}')
    def delete_archived_project(project_id: UUID, user: Annotated[dict, Depends(current_user)]):
        with pool.connection() as conn, conn.cursor() as cur:
            prepared = False
            try:
                with conn.transaction():
                    check_admin(cur, user)
                    prepare(cur, user, project_id, hls_root)
                prepared = True
                with conn.transaction():
                    check_admin(cur, user)
                    done = finish(cur, user, project_id, hls_root)
            except (HTTPException, psycopg.Error, OSError, archive_files.UnsafeFile) as exc:
                if isinstance(exc, HTTPException):
                    if exc.status_code == 403:
                        raise
                    error = exc
                elif isinstance(exc, psycopg.Error):
                    logger.warning('Archived project deletion %s SQLSTATE %s', project_id, exc.sqlstate)
                    error = HTTPException(409, PENDING if prepared else CONFLICT)
                else:
                    error = HTTPException(409, UNSAFE)
                with conn.transaction():
                    audit(cur, user, project_id, 'failed', error.detail)
                raise error from None
            if not done:
                # Raise only after persisting the remaining work and audit event.
                raise HTTPException(409, PENDING)
        return {'project_id': project_id, 'status': 'deleted'}

    app.include_router(router)
