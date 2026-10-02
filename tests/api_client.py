"""HTTP client shared by manually invoked frontend-style API tests."""

from __future__ import annotations

from time import perf_counter
from urllib.parse import urlsplit

import httpx


class ApiTestFailure(Exception):
    """An API response or postcondition failed the test."""


def validate_base_url(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
    ):
        raise ValueError("base URL must be an HTTP(S) origin without credentials or an API path")
    try:
        parts.port
    except ValueError as exc:
        raise ValueError("base URL has an invalid port") from exc
    return f"{parts.scheme}://{parts.netloc}"


class ApiClient:
    def __init__(self, base_url: str, *, timeout: float | None = None, transport=None, http_client=None):
        self.base_url = validate_base_url(base_url)
        self.steps: list[dict] = []
        self._owns_client = http_client is None
        self.http = http_client if http_client is not None else httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def request(self, method: str, path: str, *, payload: dict | None = None) -> httpx.Response:
        if not path.startswith("/api/"):
            raise ValueError("API paths must start with /api/")
        method = method.upper()
        headers = {"Origin": self.base_url} if method not in {"GET", "HEAD", "OPTIONS"} else {}
        step = {"method": method, "path": path, "status": None}
        started = perf_counter()
        try:
            response = self.http.request(method, path, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            # Do not print request bodies, credentials, cookies or server payloads.
            step["error"] = type(exc).__name__
            raise ApiTestFailure(f"{method} {path}: {type(exc).__name__}; request was not retried") from None
        else:
            step["status"] = response.status_code
            return response
        finally:
            step["elapsed_seconds"] = round(perf_counter() - started, 6)
            self.steps.append(step)

    @staticmethod
    def expect(response: httpx.Response, expected: int) -> None:
        if response.status_code != expected:
            raise ApiTestFailure(
                f"{response.request.method} {response.request.url.path}: "
                f"expected HTTP {expected}, received {response.status_code}"
            )

    @staticmethod
    def json(response: httpx.Response):
        try:
            return response.json()
        except ValueError:
            raise ApiTestFailure(f"{response.request.url.path}: invalid JSON response") from None

    def login(self, email: str, password: str) -> None:
        self.expect(self.request("POST", "/api/auth/login", payload={"email": email, "password": password}), 200)

    def use_session(self, token: str) -> None:
        self.http.cookies.set("ssas_session", token)

    def verify_session(self) -> None:
        self.expect(self.request("GET", "/api/auth/me"), 200)

    def logout(self) -> None:
        response = self.request("POST", "/api/auth/logout")
        self.expect(response, 204)
        if response.content:
            raise ApiTestFailure("logout HTTP 204 must have an empty body")

    def close(self) -> None:
        if self._owns_client:
            self.http.close()
