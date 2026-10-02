from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pytest

from api_client import ApiTestFailure
from api_test_runtime import load_backend, local_api_as_user, resolve_username, running_api_environment


class AccountPool:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    @contextmanager
    def connection(self):
        yield self

    @contextmanager
    def cursor(self):
        yield self

    def execute(self, query, params):
        self.queries.append((query, params))

    def fetchall(self):
        return self.rows


def backend_fixture(rows):
    lifecycle = []

    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append("open")
        try:
            yield
        finally:
            lifecycle.append("close")

    app = FastAPI(lifespan=lifespan)

    def current_user():
        raise HTTPException(status_code=401)

    @app.get("/api/identity")
    def identity(user=Depends(current_user)):
        return {"id": str(user["id"])}

    @app.delete("/api/forbidden")
    def forbidden(user=Depends(current_user)):
        raise HTTPException(status_code=403)

    @app.get("/api/request-client")
    def request_client(request: Request, user=Depends(current_user)):
        return {"ip": request.client.host if request.client else None}

    return SimpleNamespace(
        app=app, current_user=current_user, pool=AccountPool(rows),
        settings=SimpleNamespace(public_origin=f"http://{uuid4().hex}.test"),
        lifecycle=lifecycle,
    )


def account():
    return {"id": uuid4(), "email": f"{uuid4().hex}@example.test", "display_name": uuid4().hex, "status": "active"}


def test_username_override_is_local_has_no_cookie_and_is_restored(monkeypatch):
    user = account()
    backend = backend_fixture([user])
    monkeypatch.setattr("api_test_runtime.load_backend", lambda: backend)
    with TestClient(backend.app, base_url=backend.settings.public_origin) as before:
        assert before.get("/api/identity").status_code == 401
    with local_api_as_user(user["display_name"]) as api:
        response = api.request("GET", "/api/identity")
        assert response.status_code == 200
        assert response.json()["id"] == str(user["id"])
        assert "cookie" not in response.request.headers
        denied = api.request("DELETE", "/api/forbidden")
        assert denied.status_code == 403
        assert denied.request.headers["origin"] == backend.settings.public_origin
        assert not api.http.cookies
        # The actual backend writes client_ip to a nullable PostgreSQL inet.
        # An in-process request must not supply the non-IP "testclient" value.
        assert api.request("GET", "/api/request-client").json()["ip"] is None
    assert backend.app.dependency_overrides == {}
    assert backend.pool.queries[0][1] == (user["display_name"], user["display_name"])
    assert "auth_session" not in backend.pool.queries[0][0]
    with TestClient(backend.app, base_url=backend.settings.public_origin) as after:
        assert after.get("/api/identity").status_code == 401
    assert backend.lifecycle == ["open", "close"] * 3


@pytest.mark.parametrize("case", ["missing", "duplicate", "inactive"])
def test_username_must_resolve_to_one_active_existing_account(case, monkeypatch):
    user = account()
    rows = [] if case == "missing" else [user, account()] if case == "duplicate" else [{**user, "status": "disabled"}]
    backend = backend_fixture(rows)
    monkeypatch.setattr("api_test_runtime.load_backend", lambda: backend)
    with pytest.raises(ApiTestFailure):
        with local_api_as_user(user["email"]):
            raise AssertionError("invalid identity must not yield an API client")
    assert backend.app.dependency_overrides == {}
    assert backend.lifecycle == ["open", "close"]


def test_override_restores_previous_value_on_failed_test(monkeypatch):
    user = account()
    backend = backend_fixture([user])
    previous = lambda: user
    backend.app.dependency_overrides[backend.current_user] = previous
    monkeypatch.setattr("api_test_runtime.load_backend", lambda: backend)
    with pytest.raises(ApiTestFailure, match="request failed"):
        with local_api_as_user(user["email"]):
            assert backend.app.dependency_overrides[backend.current_user] is not previous
            raise ApiTestFailure("request failed")
    assert backend.app.dependency_overrides == {backend.current_user: previous}
    assert backend.lifecycle == ["open", "close"]


def test_username_lookup_is_parameterized():
    user = account()
    pool = AccountPool([user])
    supplied = "an input with ' quotes"
    assert resolve_username(pool, supplied) is user
    query, params = pool.queries[0]
    assert supplied not in query
    assert params == (supplied, supplied)
    assert query.strip().startswith("SELECT")


def test_missing_database_configuration_fails_before_backend_import(monkeypatch):
    monkeypatch.delenv("SSAS_DATABASE_DSN", raising=False)

    def unavailable():
        raise ApiTestFailure("Cannot read local API database settings; start the local API or set SSAS_DATABASE_DSN")

    monkeypatch.setattr("api_test_runtime.running_api_environment", unavailable)
    with pytest.raises(ApiTestFailure, match="SSAS_DATABASE_DSN"):
        load_backend()


def test_missing_signing_secrets_are_ephemeral_and_not_left_in_environment(monkeypatch):
    import os

    monkeypatch.setenv("SSAS_DATABASE_DSN", "postgresql://unused")
    monkeypatch.delenv("SSAS_JWT_SECRET", raising=False)
    monkeypatch.delenv("SSAS_OTP_SECRET", raising=False)
    loaded = object()

    def import_backend(name):
        assert name == "ssas_api.main"
        assert len(os.environ["SSAS_JWT_SECRET"]) >= 32
        assert len(os.environ["SSAS_OTP_SECRET"]) >= 32
        assert os.environ["SSAS_JWT_SECRET"] != os.environ["SSAS_OTP_SECRET"]
        return loaded

    monkeypatch.setattr("api_test_runtime.importlib.import_module", import_backend)
    assert load_backend() is loaded
    assert "SSAS_JWT_SECRET" not in os.environ
    assert "SSAS_OTP_SECRET" not in os.environ


def test_running_api_settings_select_only_database_and_origin(monkeypatch):
    from pathlib import Path

    dsn = f"postgresql://{uuid4().hex}"
    origin = f"http://{uuid4().hex}.test"
    unrelated = uuid4().hex
    pid = str(uuid4().int)

    def service_pid(command, **kwargs):
        assert command == ["systemctl", "show", "ssas-api.service", "-p", "MainPID", "--value"]
        return f"{pid}\n"

    def process_environment(path):
        assert path == Path("/proc") / pid / "environ"
        return f"SSAS_DATABASE_DSN={dsn}\0SSAS_PUBLIC_BASE_URL={origin}\0OTHER_SECRET={unrelated}\0".encode()

    monkeypatch.setattr("api_test_runtime.subprocess.check_output", service_pid)
    monkeypatch.setattr(Path, "read_bytes", process_environment)
    assert running_api_environment() == {"SSAS_DATABASE_DSN": dsn, "SSAS_PUBLIC_BASE_URL": origin}


def test_backend_uses_running_api_database_without_sudo_or_manual_environment(monkeypatch):
    import os

    dsn = f"postgresql://{uuid4().hex}"
    origin = f"http://{uuid4().hex}.test"
    for key in ("SSAS_DATABASE_DSN", "SSAS_PUBLIC_BASE_URL", "SSAS_JWT_SECRET", "SSAS_OTP_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("api_test_runtime.running_api_environment", lambda: {
        "SSAS_DATABASE_DSN": dsn, "SSAS_PUBLIC_BASE_URL": origin,
    })
    loaded = object()

    def import_backend(name):
        assert os.environ["SSAS_DATABASE_DSN"] == dsn
        assert os.environ["SSAS_PUBLIC_BASE_URL"] == origin
        return loaded

    monkeypatch.setattr("api_test_runtime.importlib.import_module", import_backend)
    assert load_backend() is loaded
    for key in ("SSAS_DATABASE_DSN", "SSAS_PUBLIC_BASE_URL", "SSAS_JWT_SECRET", "SSAS_OTP_SECRET"):
        assert key not in os.environ
