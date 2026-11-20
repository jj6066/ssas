from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from api_client import ApiClient
from ssas_api import system_resources as resources


@pytest.mark.parametrize('value',[0,-1,True,'2',1.1,2147483648])
def test_concurrency_requires_database_integer_range(value):
    with pytest.raises(ValidationError):
        resources.ResourceSettings(concurrency_limit=value,time_acquisition_mode='ocr_only')


def test_unavailable_usage_is_null_and_no_unmeasured_recommendation(monkeypatch):
    import psutil
    monkeypatch.setattr(psutil,'cpu_percent',lambda **kwargs: 35.0)
    monkeypatch.setattr(psutil,'virtual_memory',lambda: SimpleNamespace(percent=48))
    monkeypatch.setattr(resources.shutil,'which',lambda _:None)
    assert resources.resource_usage()==dict(cpu_usage_percent=35,memory_usage_percent=48,
        gpu_usage_percent=None,gpu_memory_usage_percent=None,recommended_concurrency=None)


def test_gpu_busiest_device_and_failed_query(monkeypatch):
    monkeypatch.setattr(resources.shutil,'which',lambda _: '/test/nvidia-smi')
    monkeypatch.setattr(resources.subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=0,stdout='20, 20, 100\n90, 80, 100\n'))
    data=resources.resource_usage()
    assert data['gpu_usage_percent']==90 and data['gpu_memory_usage_percent']==80
    monkeypatch.setattr(resources.subprocess,'run',lambda *a,**kw:SimpleNamespace(returncode=1,stdout=''))
    assert resources.resource_usage()['gpu_usage_percent'] is None


def test_resource_database_failure_has_plain_500_detail():
    class Pool:
        @contextmanager
        def connection(self):
            raise RuntimeError('private database information')
            yield
    app=FastAPI()
    resources.register_system_resources_routes(app,Pool(),lambda:{'id':uuid4()})
    with TestClient(app) as http:
        api=ApiClient('http://testserver',http_client=http)
        for method in ('GET','PUT'):
            r=api.request(method,'/api/system/resources',payload=(
                {'concurrency_limit':2,'time_acquisition_mode':'ocr_only'} if method=='PUT' else None))
            api.expect(r,500)
            assert isinstance(r.json()['detail'],str)
            assert 'private' not in r.text


def test_site_admin_is_not_system_admin():
    cursor=MagicMock();cursor.fetchone.return_value={'is_system_admin':False}
    conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cursor
    pool=MagicMock();pool.connection.return_value.__enter__.return_value=conn
    app=FastAPI()
    resources.register_system_resources_routes(app,pool,lambda:{'id':uuid4(),'role':'admin','is_system_admin':True})
    with TestClient(app) as http:
        api=ApiClient('http://testserver',http_client=http)
        api.expect(api.request('PUT','/api/system/resources',payload={
            'concurrency_limit':2,'time_acquisition_mode':'ocr_only'}),403)
    assert cursor.execute.call_count==1


def test_linux_cpu_uses_counter_delta_and_handles_no_elapsed_ticks(monkeypatch):
    values=iter([(1000,700),(1200,750)])
    monkeypatch.setattr(resources,'cpu_ticks',lambda:next(values))
    monkeypatch.setattr(resources.time,'sleep',lambda _:None)
    assert resources.linux_cpu_usage()==75
    monkeypatch.setattr(resources,'cpu_ticks',lambda:(1000,700))
    assert resources.linux_cpu_usage() is None


def test_linux_memory_uses_available_not_free(monkeypatch):
    monkeypatch.setattr(resources.Path,'read_text',lambda _: 'MemTotal: 1000 kB\nMemFree: 10 kB\nMemAvailable: 400 kB\n')
    assert resources.linux_memory_usage()==60
