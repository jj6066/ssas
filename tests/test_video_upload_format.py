"""Exercise the real upload handler's format and role gates without a database."""
import ast
from contextlib import nullcontext
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.testclient import TestClient
import pytest

from api_client import ApiClient
from ssas_api.video_intake import problem


@pytest.mark.parametrize('route', ['project-video', 'calibration/reference-video'])
@pytest.mark.parametrize('filename,mime,expected', [
    ('clip.3gp', 'video/3gpp', 403),
    ('clip.3GP', 'application/octet-stream', 403),
    ('clip.mp4', 'video/mp4', 403),
    ('clip.txt', 'video/3gpp', 415),
    ('clip.3gp', 'text/plain', 415),
])
def test_format_acceptance_preserves_role_checks(route, filename, mime, expected):
    source = Path(__file__).resolve().parents[1] / 'backend/ssas_api/main.py'
    function = next(n for n in ast.parse(source.read_text()).body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == 'upload_calibration_reference_video')
    app = FastAPI()
    conn = SimpleNamespace(cursor=lambda: nullcontext(None))
    scope = dict(problem=problem, app=app, status=status, UUID=UUID, Request=Request, Annotated=Annotated,
                 Depends=Depends, HTTPException=HTTPException, Path=Path, re=re,
                 current_user=lambda: {'id': uuid4()},
                 pool=SimpleNamespace(connection=lambda: nullcontext(conn)),
                 _site_row=lambda *args: {'membership_role': 'viewer'})
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec'), scope)
    with TestClient(app) as http:
        api = ApiClient('http://testserver', http_client=http)
        response = api.http.put(f'/api/sites/{uuid4()}/{route}', params={'filename': filename},
                                content=b'not decoded before permission checks',
                                headers={'Content-Type': mime})
        api.expect(response, expected)
        if expected == 403:
            assert response.json()['detail'] == '您沒有上傳此調查地點影片的權限'
