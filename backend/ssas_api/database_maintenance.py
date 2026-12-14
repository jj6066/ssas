"""System administrator requests for the existing maintenance worker."""
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, ConfigDict

from .account_admin import require_admin
from .job_scheduler import ARCHIVE_MAINTENANCE_LOCK, CHECK_WORK_NOWAIT, GATE, MAINTENANCE_LOCK, WORK_IN_PROGRESS


PATH = '/api/admin/database-maintenance'
BUSY = '目前有排隊或執行中的工作，請稍後再進行資料庫重整'
DUPLICATE = '已有資料庫維護任務排隊或執行中'


class MaintenanceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation: Literal['check', 'reindex', 'vacuum_full']


class MaintenanceRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, '請提供有效的維護操作或任務 UUID') from None
            except HTTPException as exc:
                if isinstance(exc.detail, dict):
                    raise HTTPException(exc.status_code, exc.detail.get('message', '帳號無法使用')) from None
                raise
            except psycopg.errors.LockNotAvailable:
                raise HTTPException(409, '資料庫正在使用中，本次未建立任務') from None
            except (psycopg.Error, PoolTimeout):
                raise HTTPException(503, '目前無法確認資料庫維護狀態') from None
        return handle


def admin(cur, user):
    try:
        require_admin(cur, user)
    except HTTPException:
        raise HTTPException(403, '只有系統管理員可以執行資料庫維護') from None


def register_maintenance_routes(app, pool, current_user):
    router = APIRouter(route_class=MaintenanceRoute)

    @router.post(PATH, status_code=202)
    def enqueue(body: MaintenanceRequest, user: Annotated[dict, Depends(current_user)]):
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            admin(cur, user)
            cur.execute("SELECT 1 FROM core.database_maintenance_job WHERE status IN ('queued','running')")
            if cur.fetchone():
                raise HTTPException(409, DUPLICATE)
            cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS ok',
                        (ARCHIVE_MAINTENANCE_LOCK,))
            if not cur.fetchone()['ok']:
                raise HTTPException(409, '其他資料庫維護正在執行，本次未建立任務')
            if body.operation != 'check':
                for key in (GATE, MAINTENANCE_LOCK):
                    cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS ok', (key,))
                    if not cur.fetchone()['ok']:
                        raise HTTPException(409, '正在派發工作或刪除專案，本次未建立任務')
                cur.execute(CHECK_WORK_NOWAIT)
                cur.execute(WORK_IN_PROGRESS)
                if cur.fetchone()['busy']:
                    raise HTTPException(409, BUSY)
            cur.execute("""INSERT INTO core.database_maintenance_job(requested_by,operation)
                           VALUES (%s,%s) ON CONFLICT DO NOTHING
                           RETURNING id AS job_id,operation,status""", (user['id'],body.operation))
            job = cur.fetchone()
            if not job:
                raise HTTPException(409, DUPLICATE)
            return job

    @router.get(PATH)
    def status(response: Response, user: Annotated[dict, Depends(current_user)], job_id: UUID | None = None):
        response.headers['Cache-Control'] = 'no-store'
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            admin(cur, user)
            cur.execute("""SELECT id AS job_id,operation,status,requested_at,started_at,finished_at,
                                  total_tables,jsonb_array_length(results) AS completed_tables,
                                  current_table,current_index,results,error_code,error
                           FROM core.database_maintenance_job WHERE %s::uuid IS NULL OR id=%s
                           ORDER BY requested_at DESC,id DESC LIMIT 1""", (job_id,job_id))
            row = cur.fetchone()
            if not row and job_id:
                raise HTTPException(404, '找不到資料庫維護任務')
            return row or {'status':'idle'}

    app.include_router(router)
