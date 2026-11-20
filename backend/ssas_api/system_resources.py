"""Authenticated system resources and administrator-only persistent settings."""
import logging
import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from psycopg.types.json import Jsonb

from .job_scheduler import GATE, settings_row, job_counts

log = logging.getLogger(__name__)


class ResourceSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    concurrency_limit: StrictInt = Field(ge=1,le=2147483647)
    time_acquisition_mode: Literal['ocr_only','ocr_with_manual_fallback']


def percentage(value):
    try:
        result = float(value)
        return result if math.isfinite(result) and 0 <= result <= 100 else None
    except (TypeError,ValueError):
        return None


def cpu_ticks():
    line = Path('/proc/stat').read_text().splitlines()[0].split()
    if line[0] != 'cpu' or len(line) < 9:
        raise ValueError('CPU counters unavailable')
    counters = [int(x) for x in line[1:9]]  # Guest time is already included in user/nice.
    return sum(counters),counters[3]+counters[4]


def linux_cpu_usage():
    total,idle = cpu_ticks()
    time.sleep(0.1)
    after,after_idle = cpu_ticks()
    return percentage(100*(1-(after_idle-idle)/(after-total))) if after>total else None


def linux_memory_usage():
    values = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key,value = line.split(':',1)
        if key in ('MemTotal','MemAvailable'):
            values[key] = int(value.split()[0])
    return percentage(100*(1-values['MemAvailable']/values['MemTotal']))


def resource_usage():
    result = dict.fromkeys(('cpu_usage_percent','memory_usage_percent','gpu_usage_percent',
                            'gpu_memory_usage_percent','recommended_concurrency'))
    try:
        import psutil
        result['cpu_usage_percent'] = percentage(psutil.cpu_percent(interval=0.1))
        result['memory_usage_percent'] = percentage(psutil.virtual_memory().percent)
    except (ImportError,OSError,RuntimeError):
        pass
    # The deployed API and analysis runtimes have different optional packages.
    # Linux counters provide actual measurements without installing dependencies.
    for field,sample in (('cpu_usage_percent',linux_cpu_usage),('memory_usage_percent',linux_memory_usage)):
        if result[field] is None:
            try:
                result[field] = sample()
            except (OSError,ValueError,KeyError,IndexError,ZeroDivisionError):
                pass
    executable = shutil.which('nvidia-smi')
    if executable:
        try:
            process = subprocess.run([executable,'--query-gpu=utilization.gpu,memory.used,memory.total',
                                      '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2)
            if process.returncode == 0:
                rows = [line.split(',') for line in process.stdout.splitlines() if line.strip()]
                gpu, memory = [], []
                for row in rows:
                    gpu.append(percentage(row[0]))
                    try:
                        used,total = float(row[1]),float(row[2])
                        memory.append(percentage(used/total*100) if total>0 else None)
                    except (ValueError,IndexError,ZeroDivisionError):
                        memory.append(None)
                # Report the busiest device; averaging can conceal a saturated GPU.
                if gpu and all(x is not None for x in gpu):
                    result['gpu_usage_percent'] = max(gpu)
                if memory and all(x is not None for x in memory):
                    result['gpu_memory_usage_percent'] = max(memory)
        except (OSError,subprocess.SubprocessError,IndexError):
            pass
    # Instantaneous host load does not establish per-job peak demand. Until
    # representative workload measurements exist, a concurrency estimate is unknown.
    return result


def register_system_resources_routes(app,pool,current_user):
    def authenticated_user(user: Annotated[dict,Depends(current_user)]):
        return user

    @app.get('/api/system/resources')
    def get_resources(response: Response, user: Annotated[dict,Depends(authenticated_user)]):
        response.headers['Cache-Control'] = 'no-store'
        try:
            with pool.connection() as conn, conn.cursor() as cur:
                saved = settings_row(cur)
                counts = job_counts(cur)
            return {**saved,**counts,**resource_usage()}
        except Exception as exc:
            log.error('Resource query failed: %s',type(exc).__name__)
            raise HTTPException(500,'無法取得系統工作與資源資料') from None

    @app.put('/api/system/resources')
    def put_resources(payload: ResourceSettings, response: Response,
                      user: Annotated[dict,Depends(authenticated_user)]):
        response.headers['Cache-Control'] = 'no-store'
        try:
            with pool.connection() as conn, conn.transaction(),conn.cursor() as cur:
                # Read the role from the database on every write, never trust the
                # frontend, session claims, or a workspace owner/admin role.
                cur.execute('SELECT is_system_admin FROM iam.app_user WHERE id=%s AND status=\'active\'',(user['id'],))
                actor = cur.fetchone()
                if not actor or not actor['is_system_admin']:
                    raise HTTPException(403,'只有系統管理員可以修改工作與資源設定')
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(GATE,))
                before = settings_row(cur)
                cur.execute('''UPDATE core.system_resource_settings
                    SET concurrency_limit=%s,time_acquisition_mode=%s,updated_by=%s,updated_at=now()
                    WHERE singleton RETURNING concurrency_limit,time_acquisition_mode''',
                    (payload.concurrency_limit,payload.time_acquisition_mode,user['id']))
                saved = dict(cur.fetchone())
                cur.execute('''INSERT INTO audit.audit_event(actor_user_id,action,object_type,before_summary,after_summary)
                    VALUES (%s,'system.resources.updated','system_resource_settings',%s,%s)''',
                    (user['id'],Jsonb(before),Jsonb(saved)))
            return saved
        except HTTPException:
            raise
        except Exception as exc:
            log.error('Resource settings update failed: %s',type(exc).__name__)
            raise HTTPException(500,'無法儲存系統工作與資源設定') from None
