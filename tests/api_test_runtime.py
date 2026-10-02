"""Username identity injection confined to the local API test process."""

from __future__ import annotations

from contextlib import contextmanager
import importlib
import os
from pathlib import Path
import secrets
import subprocess
import sys

from api_client import ApiClient, ApiTestFailure, validate_base_url


def running_api_environment() -> dict[str, str]:
    """Read the running local API's settings using the caller's normal access."""
    service = Path(__file__).resolve().parents[1] / "deploy" / "ssas-api.service"
    try:
        pid = subprocess.check_output(
            ["systemctl", "show", service.name, "-p", "MainPID", "--value"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
        entries = (Path("/proc") / str(int(pid)) / "environ").read_bytes().split(b"\0")
        values = {}
        for entry in entries:
            key, separator, value = entry.partition(b"=")
            if separator and key in {b"SSAS_DATABASE_DSN", b"SSAS_PUBLIC_BASE_URL"}:
                values[key.decode()] = value.decode()
        if not values.get("SSAS_DATABASE_DSN", "").strip():
            raise ValueError("database setting absent")
        return values
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise ApiTestFailure("Cannot read local API database settings; start the local API or set SSAS_DATABASE_DSN") from None


def load_backend():
    values = {} if os.environ.get("SSAS_DATABASE_DSN", "").strip() else running_api_environment()
    backend_path = str(Path(__file__).resolve().parents[1] / "backend")
    if backend_path not in sys.path:
        sys.path.insert(0, backend_path)
    # Settings require signing secrets even though these tests issue no tokens.
    # Use ephemeral test-only values when the configured environment omits them.
    added = []
    try:
        for key, value in values.items():
            if not os.environ.get(key, "").strip():
                added.append((key, os.environ.get(key)))
                os.environ[key] = value
        for key in ("SSAS_JWT_SECRET", "SSAS_OTP_SECRET"):
            if not os.environ.get(key):
                added.append((key, os.environ.get(key)))
                os.environ[key] = secrets.token_urlsafe()
        return importlib.import_module("ssas_api.main")
    except Exception as exc:
        raise ApiTestFailure(f"Cannot initialize local backend: {type(exc).__name__}") from None
    finally:
        for key, previous in added:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous


def resolve_username(pool, username: str) -> dict:
    username = username.strip()
    if not username:
        raise ApiTestFailure("username cannot be empty")
    with pool.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, email, display_name, status
            FROM iam.app_user
            WHERE lower(email) = lower(%s) OR display_name = %s
            """,
            (username, username),
        )
        matches = cursor.fetchall()
    if not matches:
        raise ApiTestFailure("username does not match an existing API account")
    if len(matches) != 1:
        raise ApiTestFailure("username matches multiple accounts; supply a unique account email")
    if matches[0]["status"] != "active":
        raise ApiTestFailure("The selected API account is not active")
    return matches[0]


@contextmanager
def local_api_as_user(username: str, *, base_url: str | None = None):
    from fastapi.testclient import TestClient

    backend = load_backend()
    origin = validate_base_url(base_url or backend.settings.public_origin)
    original_overrides = dict(backend.app.dependency_overrides)
    api = None
    try:
        # No real network peer exists. Leave client unset rather than using
        # TestClient's "testclient" hostname, which is invalid for audit inet.
        with TestClient(backend.app, base_url=origin, raise_server_exceptions=False,
                        follow_redirects=False, client=None) as http:
            user = resolve_username(backend.pool, username)

            def test_current_user():
                return user

            # Only this in-process app is changed; the running API/service is not.
            # Site membership and owner/admin checks remain the real route checks.
            backend.app.dependency_overrides[backend.current_user] = test_current_user
            api = ApiClient(origin, http_client=http)
            yield api
    except ApiTestFailure:
        raise
    except Exception as exc:
        raise ApiTestFailure(f"Local API test failed: {type(exc).__name__}") from None
    finally:
        if api is not None:
            api.close()
        backend.app.dependency_overrides.clear()
        backend.app.dependency_overrides.update(original_overrides)
