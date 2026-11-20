"""Per-login-user/per-Site preference and immutable upload-time snapshot."""
import logging
from typing import Annotated
from uuid import UUID
from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from psycopg.types.json import Jsonb

log = logging.getLogger(__name__)


class VideoTimeSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    auto_recognize_time: StrictBool


def read_preference(cur,user_id,site_id):
    cur.execute('''SELECT COALESCE((SELECT auto_recognize_time
        FROM core.user_site_video_time_settings WHERE user_id=%s AND site_id=%s),true)
        AS auto_recognize_time''',(user_id,site_id))
    return dict(cur.fetchone())


def create_intake(cur,*,site_id,artifact_id,user_id,metadata):
    # One statement snapshots the current user's preference. System-wide time
    # settings no longer influence new uploads; old receipts are not rewritten.
    cur.execute('''INSERT INTO core.video_intake
        (site_id,artifact_id,created_by,status,metadata,time_acquisition_mode,auto_recognize_time)
        SELECT %s,%s,%s,'validating',%s,'ocr_with_manual_fallback',
          COALESCE((SELECT auto_recognize_time FROM core.user_site_video_time_settings
                    WHERE user_id=%s AND site_id=%s),true)
        RETURNING *''',(site_id,artifact_id,user_id,Jsonb(metadata),user_id,site_id))
    return cur.fetchone()


def register_site_video_time_settings(app,pool,current_user,site_row):
    @app.get('/api/sites/{site_id}/video-time-settings')
    def get_setting(site_id:UUID,response:Response,user:Annotated[dict,Depends(current_user)]):
        response.headers['Cache-Control']='no-store'
        try:
            with pool.connection() as conn,conn.cursor() as cur:
                site_row(cur,user['id'],site_id)
                return read_preference(cur,user['id'],site_id)
        except HTTPException:
            raise
        except Exception as exc:
            log.error('Video time setting query failed: %s',type(exc).__name__)
            raise HTTPException(500,'無法取得影片日期時間設定') from None

    @app.put('/api/sites/{site_id}/video-time-settings')
    def put_setting(site_id:UUID,payload:VideoTimeSettings,response:Response,
                    user:Annotated[dict,Depends(current_user)]):
        response.headers['Cache-Control']='no-store'
        try:
            with pool.connection() as conn,conn.transaction(),conn.cursor() as cur:
                site=site_row(cur,user['id'],site_id)
                before=read_preference(cur,user['id'],site_id)
                cur.execute('''INSERT INTO core.user_site_video_time_settings(user_id,site_id,auto_recognize_time)
                    VALUES (%s,%s,%s) ON CONFLICT(user_id,site_id) DO UPDATE
                    SET auto_recognize_time=EXCLUDED.auto_recognize_time,updated_at=now()
                    RETURNING auto_recognize_time''',(user['id'],site_id,payload.auto_recognize_time))
                saved=dict(cur.fetchone())
                cur.execute('''INSERT INTO audit.audit_event
                    (workspace_id,actor_user_id,action,object_type,object_id,before_summary,after_summary)
                    VALUES (%s,%s,'site.video_time_settings.updated','site',%s,%s,%s)''',
                    (site['workspace_id'],user['id'],str(site_id),Jsonb(before),Jsonb(saved)))
                return saved
        except HTTPException:
            raise
        except Exception as exc:
            log.error('Video time setting save failed: %s',type(exc).__name__)
            raise HTTPException(500,'無法儲存影片日期時間設定') from None
