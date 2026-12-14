from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from ssas_api.account_admin import register_account_admin_routes, DISABLED_DETAIL
from api_test_runtime import load_backend


def setup_api(rows):
    cur = MagicMock(); cur.fetchone.side_effect = rows
    conn = MagicMock(); conn.cursor.return_value.__enter__.return_value = cur
    pool = MagicMock(); pool.connection.return_value.__enter__.return_value = conn
    return cur, pool


@pytest.mark.parametrize('method,path', [('GET','/api/admin/users'),('POST',f'/api/admin/users/{uuid4()}/disable')])
def test_user_cannot_admin(method,path):
    cur,pool = setup_api([{'is_system_admin':False}])
    app=FastAPI();register_account_admin_routes(app,pool,lambda:{'id':uuid4(),'is_system_admin':True})
    with TestClient(app) as client:
        assert client.request(method,path).status_code==403
    assert cur.execute.call_count==1


@pytest.mark.parametrize('target_admin,expected',[(True,403),(False,200)])
def test_disable_preserves_data_and_revokes_sessions(target_admin,expected):
    target=uuid4();actor=uuid4()
    cur,pool=setup_api([{'is_system_admin':True},{'id':target,'status':'active','is_system_admin':target_admin}])
    app=FastAPI();register_account_admin_routes(app,pool,lambda:{'id':actor})
    with TestClient(app) as client:
        r=client.post(f'/api/admin/users/{target}/disable');assert r.status_code==expected
    sql=' '.join(call.args[0] for call in cur.execute.call_args_list)
    assert 'DELETE' not in sql and 'UPDATE iam.workspace' not in sql
    if not target_admin:
        assert 'UPDATE iam.auth_session' in sql and 'audit.audit_event' in sql
        assert r.json()=={'id':str(target),'status':'disabled'}


def test_self_and_repeat_disable():
    actor=uuid4()
    cur,pool=setup_api([{'is_system_admin':True}])
    app=FastAPI();register_account_admin_routes(app,pool,lambda:{'id':actor})
    with TestClient(app) as client:
        assert client.post(f'/api/admin/users/{actor}/disable').status_code==403
    cur.fetchone.side_effect=[{'is_system_admin':True},{'status':'disabled','is_system_admin':False}]
    with TestClient(app) as client:
        assert client.post(f'/api/admin/users/{uuid4()}/disable').status_code==200
    assert not any('INSERT INTO audit' in c.args[0] for c in cur.execute.call_args_list)


@pytest.fixture
def auth(monkeypatch):
    backend=load_backend()
    cur,pool=setup_api([])
    monkeypatch.setattr(backend,'pool',pool)
    monkeypatch.setattr(backend,'verify_password',lambda *a:True)
    monkeypatch.setattr(backend,'hash_password',lambda *a:'test-hash')
    return backend,cur


@pytest.mark.parametrize('path,payload,rows',[
 ('register',{'email':'disabled@example.org','password':'test-password'},[{'status':'disabled'}]),
 ('login',{'email':'disabled@example.org','password':'test-password'},[{'failures':0},{'status':'disabled','password_hash':'test-hash'}]),
 ('resend-otp',{'email':'disabled@example.org'},[{'status':'disabled'}]),
 ('verify-otp',{'email':'disabled@example.org','otpCode':'123456'},[{'status':'disabled'}]),
])
def test_disabled_auth_http(auth,path,payload,rows):
    backend,cur=auth;cur.fetchone.side_effect=rows
    # No context manager: do not open the real database lifespan.
    client=TestClient(backend.app)
    r=client.post('/api/auth/'+path,json=payload)
    assert r.status_code==403,r.text
    assert r.json()['detail']==DISABLED_DETAIL
    assert not any("SET status = 'active'" in c.args[0] for c in cur.execute.call_args_list)


def test_disabled_and_invalid_sessions(auth,monkeypatch):
    backend,cur=auth;uid=uuid4();jti=uuid4()
    monkeypatch.setattr(backend,'decode_session_token',lambda *a:{'sub':str(uid),'jti':str(jti)})
    client=TestClient(backend.app);client.cookies.set('ssas_session','test')
    for row,expected in [({'status':'disabled','revoked_at':'revoked'},403),({'status':'active','revoked_at':'revoked'},401),(None,401)]:
        cur.fetchone.side_effect=[row]
        r=client.get('/api/auth/me');assert r.status_code==expected
        if expected==403:assert r.json()['detail']==DISABLED_DETAIL


@pytest.mark.parametrize('linked',[True,False])
def test_disabled_oauth_cannot_activate(auth,monkeypatch,linked):
    backend,cur=auth
    async def identity(*args):return 'provider-id','disabled@example.org',None
    monkeypatch.setattr(backend,'fetch_oauth_identity',identity)
    cur.fetchone.side_effect=[{'code_verifier':'test','return_to':'/'}]+([{'status':'disabled'}] if linked else [None,{'status':'disabled'}])
    r=TestClient(backend.app).get('/api/auth/oauth/google/callback?code=test&state=test')
    assert r.status_code==403 and r.json()['detail']==DISABLED_DETAIL
    assert not any("SET status = 'active'" in c.args[0] for c in cur.execute.call_args_list)


def test_list_contract_and_missing_target():
    cur,pool=setup_api([{'is_system_admin':True},{'total':0,'items':[]}])
    app=FastAPI();register_account_admin_routes(app,pool,lambda:{'id':uuid4()})
    with TestClient(app) as client:
        r=client.get('/api/admin/users?search=example&status=disabled&page=2')
        assert r.status_code==200 and r.json()=={'total':0,'items':[],'page':2,'page_size':20}
        assert r.headers['cache-control']=='no-store'
        assert client.get('/api/admin/users?page=0').status_code==422
        cur.fetchone.side_effect=[{'is_system_admin':True},None]
        assert client.post(f'/api/admin/users/{uuid4()}/disable').status_code==404


def test_anonymous_admin_routes(auth):
    backend,_=auth
    client=TestClient(backend.app)
    assert client.get('/api/admin/users').status_code==401
    assert client.post(f'/api/admin/users/{uuid4()}/disable').status_code==401
