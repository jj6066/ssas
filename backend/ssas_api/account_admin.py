"""System-administrator account inspection and non-destructive disablement."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb

DISABLED_DETAIL = {"code": "account_disabled", "message": "此帳號已停用，請聯絡系統管理員。"}


def reject_blocked_account(user):
    if user and user['status'] == 'disabled':
        raise HTTPException(403, DISABLED_DETAIL)
    if user and user['status'] == 'suspended':
        raise HTTPException(403, {"code": "account_suspended", "message": "此帳號目前暫停使用。"})


def require_admin(cur, user):
    cur.execute("SELECT is_system_admin FROM iam.app_user WHERE id=%s AND status='active' FOR SHARE", (user['id'],))
    actor = cur.fetchone()
    if not actor or not actor['is_system_admin']:
        raise HTTPException(403, '只有系統管理員可以管理帳號')


def register_account_admin_routes(app, pool, current_user):
    @app.get('/api/admin/users')
    def list_users(response: Response, user: Annotated[dict, Depends(current_user)],
                   page: Annotated[int, Query(ge=1)] = 1,
                   page_size: Annotated[int, Query(ge=1)] = 20,
                   search: str = '',
                   status: Literal['pending', 'active', 'suspended', 'disabled'] | None = None):
        response.headers['Cache-Control'] = 'no-store'
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            require_admin(cur, user)
            # Count and page share a single statement snapshot, even during registration.
            cur.execute('''WITH matched AS (
                SELECT id,email,display_name AS full_name,is_system_admin,status,created_at,last_login_at
                FROM iam.app_user
                WHERE (%s::text IS NULL OR status=%s)
                  AND (strpos(lower(email),lower(%s))>0 OR strpos(lower(COALESCE(display_name,'')),lower(%s))>0)
            ), selected AS (
                SELECT * FROM matched ORDER BY created_at DESC,id LIMIT %s OFFSET %s
            ) SELECT (SELECT count(*) FROM matched) AS total,
              COALESCE((SELECT jsonb_agg(to_jsonb(s) || jsonb_build_object('workspaces',
                COALESCE((SELECT jsonb_agg(jsonb_build_object('id',w.id,'name',w.name,'role',m.role) ORDER BY w.id)
                  FROM iam.workspace_member m JOIN iam.workspace w ON w.id=m.workspace_id
                  WHERE m.user_id=s.id),'[]'::jsonb)) ORDER BY s.created_at DESC,s.id)
                FROM selected s),'[]'::jsonb) AS items''',
                (status,status,search,search,page_size,(page-1)*page_size))
            result = cur.fetchone()
        return {**result, 'page': page, 'page_size': page_size}

    @app.post('/api/admin/users/{user_id}/disable')
    def disable_user(user_id: UUID, response: Response, user: Annotated[dict, Depends(current_user)]):
        response.headers['Cache-Control'] = 'no-store'
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            require_admin(cur, user)
            if str(user_id) == str(user['id']):
                raise HTTPException(403, '不可停用自己的帳號')
            cur.execute('SELECT id,status,is_system_admin FROM iam.app_user WHERE id=%s FOR UPDATE', (user_id,))
            target = cur.fetchone()
            if not target:
                raise HTTPException(404, '找不到帳號')
            if target['is_system_admin']:
                raise HTTPException(403, '不可停用系統管理員')
            cur.execute("UPDATE iam.auth_session SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL", (user_id,))
            if target['status'] != 'disabled':
                cur.execute("UPDATE iam.app_user SET status='disabled',updated_at=now() WHERE id=%s", (user_id,))
                cur.execute('''INSERT INTO audit.audit_event
                    (actor_user_id,action,object_type,object_id,before_summary,after_summary)
                    VALUES (%s,'account.disabled','app_user',%s,%s,%s)''',
                    (user['id'],str(user_id),Jsonb({'status':target['status']}),Jsonb({'status':'disabled'})))
        return {'id': str(user_id), 'status': 'disabled'}
