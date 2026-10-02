from contextlib import contextmanager
import json
from uuid import uuid4

import httpx
import pytest

from api_client import ApiClient, ApiTestFailure, validate_base_url
from api_delete_site import create_test_site, delete_site, main


def site_server(
    *, delete_status=204, delete_body=b"", keep_detail=False, keep_list=False,
    site_name=None, site_status="draft", extra_sites=(), detail_name=None,
):
    site_id = str(uuid4())
    origin = f"http://{uuid4().hex}.test"
    token = uuid4().hex
    site = {"id": site_id, "casename": uuid4().hex, "name": site_name or uuid4().hex, "status": site_status}
    calls = []
    deleted = False

    def handle(request):
        nonlocal deleted
        calls.append(request)
        if request.method in {"POST", "DELETE"}:
            assert request.headers["origin"] == origin
        if request.url.path == "/api/auth/login":
            assert json.loads(request.content) == {"email": "user@example.test", "password": token}
            return httpx.Response(200, json={}, headers={"Set-Cookie": f"ssas_session={token}; HttpOnly; Path=/"})
        if request.headers.get("cookie"):
            assert request.headers["cookie"] == f"ssas_session={token}"
        if request.url.path == "/api/auth/me":
            return httpx.Response(200, json={})
        if request.url.path == "/api/auth/logout":
            return httpx.Response(204)
        if request.method == "POST" and request.url.path == "/api/sites":
            payload = json.loads(request.content)
            assert set(payload) == {"name"}
            assert payload["name"]
            return httpx.Response(201, json=site)
        if request.url.path == f"/api/sites/{site_id}":
            if request.method == "DELETE":
                assert not request.content
                assert "content-type" not in request.headers
                deleted = delete_status == 204
                return httpx.Response(delete_status, content=delete_body)
            detail = site if detail_name is None else {**site, "name": detail_name}
            return httpx.Response(200, json=detail) if not deleted or keep_detail else httpx.Response(404, json={})
        if request.url.path == "/api/sites":
            visible = ([site] if not deleted or keep_list else []) + list(extra_sites)
            return httpx.Response(200, json=visible)
        raise AssertionError(f"unexpected request: {request.method} {request.url.path}")

    api = ApiClient(origin, transport=httpx.MockTransport(handle))
    return api, site_id, token, calls


def use_local_client(monkeypatch, api):
    @contextmanager
    def local_client(username, *, base_url=None):
        assert username == "test-user"
        assert base_url == api.base_url
        try:
            yield api
        finally:
            api.close()

    monkeypatch.setattr("api_delete_site.local_api_as_user", local_client)


def test_real_http_request_contract_cookie_origin_and_delete_postconditions():
    api, site_id, token, calls = site_server()
    report = {}
    try:
        api.login("user@example.test", token)
        api.verify_session()
        returned_id = create_test_site(api, report)
        assert returned_id == site_id
        delete_site(api, returned_id, report)
        api.logout()
        assert report["created_test_site"]
        assert all(report["checks"].values())
        assert report["delete_elapsed_seconds"] >= 0
        assert [(item.method, item.url.path) for item in calls] == [
            ("POST", "/api/auth/login"),
            ("GET", "/api/auth/me"),
            ("POST", "/api/sites"),
            ("GET", f"/api/sites/{site_id}"),
            ("DELETE", f"/api/sites/{site_id}"),
            ("GET", f"/api/sites/{site_id}"),
            ("GET", "/api/sites"),
            ("POST", "/api/auth/logout"),
        ]
        assert token not in json.dumps(api.steps)
    finally:
        api.close()


@pytest.mark.parametrize("status", [403, 404, 500])
def test_failed_delete_is_reported_once_without_retry_or_restore(status):
    api, site_id, token, calls = site_server(delete_status=status)
    try:
        api.use_session(token)
        with pytest.raises(ApiTestFailure, match=f"received {status}"):
            delete_site(api, site_id, {})
        assert [item.method for item in calls] == ["GET", "DELETE"]
    finally:
        api.close()


@pytest.mark.parametrize(
    "options,message",
    [
        ({"delete_body": b"unexpected"}, "empty body"),
        ({"keep_detail": True}, "received 200"),
        ({"keep_list": True}, "still present"),
    ],
)
def test_http_204_is_insufficient_when_postconditions_fail(options, message):
    api, site_id, token, calls = site_server(**options)
    try:
        api.use_session(token)
        with pytest.raises(ApiTestFailure, match=message):
            delete_site(api, site_id, {})
        assert sum(item.method == "DELETE" for item in calls) == 1
    finally:
        api.close()


def test_network_timeout_is_recorded_without_retry():
    calls = []

    def timeout(request):
        calls.append(request)
        raise httpx.ReadTimeout("sensitive server detail", request=request)

    api = ApiClient(f"http://{uuid4().hex}.test", transport=httpx.MockTransport(timeout))
    try:
        with pytest.raises(ApiTestFailure, match="ReadTimeout; request was not retried"):
            api.request("DELETE", f"/api/sites/{uuid4()}")
        assert len(calls) == 1
        assert api.steps[0]["status"] is None
        assert api.steps[0]["error"] == "ReadTimeout"
    finally:
        api.close()


def test_cli_emits_failure_and_keeps_secrets_out_of_report(monkeypatch, capsys):
    api, site_id, token, calls = site_server(delete_status=500)
    monkeypatch.setenv("SSAS_TEST_SESSION", token)
    use_local_client(monkeypatch, api)
    result = main(["--username", "test-user", "--base-url", api.base_url, "--site-id", site_id])
    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 1
    assert not report["passed"]
    assert report["site_id"] == site_id
    assert token not in output
    assert [item.method for item in calls] == ["GET", "DELETE"]


def test_cli_creates_and_deletes_with_username_without_login(monkeypatch, capsys):
    api, site_id, token, calls = site_server()
    monkeypatch.delenv("SSAS_TEST_SESSION", raising=False)
    monkeypatch.setenv("SSAS_TEST_PASSWORD", token)
    use_local_client(monkeypatch, api)
    result = main(["--username", "test-user", "--base-url", api.base_url, "--create-site"])
    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 0
    assert report["passed"]
    assert report["created_test_site"]
    assert report["site_id"] == site_id
    assert report["created_site_id"] == site_id
    assert report["selection_source"] == "api_site_list"
    methods_paths = [(item.method, item.url.path) for item in calls]
    assert methods_paths[:3] == [
        ("POST", "/api/sites"), ("GET", "/api/sites"), ("GET", f"/api/sites/{site_id}"),
    ]
    assert not any(item.url.path.startswith("/api/auth/") for item in calls)
    assert not any("cookie" in item.headers for item in calls)
    assert report["username"] == "test-user"
    assert report["mode"] == "local_test_client"
    assert token not in output


def test_cli_selects_chinese_name_from_api_list_before_delete(monkeypatch, capsys):
    name = "臺北市松山路一段"
    other = {"id": str(uuid4()), "name": f"{name}延伸", "status": "draft"}
    api, site_id, token, calls = site_server(site_name=name, extra_sites=[other])
    monkeypatch.setenv("SSAS_TEST_SESSION", token)
    use_local_client(monkeypatch, api)
    result = main(["--user", "test-user", "--base-url", api.base_url, "--sitename", name])
    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 0
    assert report["passed"]
    assert report["site_name"] == name
    assert report["site_id"] == site_id
    assert report["name_match_count"] == 1
    assert report["selection_source"] == "api_site_list"
    assert all(report["checks"].values())
    assert name in output
    assert [(item.method, item.url.path) for item in calls] == [
        ("GET", "/api/sites"),
        ("GET", f"/api/sites/{site_id}"),
        ("DELETE", f"/api/sites/{site_id}"),
        ("GET", f"/api/sites/{site_id}"),
        ("GET", "/api/sites"),
    ]
    assert all(item.url.path != f"/api/sites/{other['id']}" for item in calls)
    assert not any("cookie" in item.headers for item in calls)


@pytest.mark.parametrize("delete_status", [204, 500])
def test_calibration_fixture_is_created_only_for_returned_site_and_checked_after_delete(delete_status, monkeypatch, capsys):
    api, site_id, token, calls = site_server(delete_status=delete_status)
    use_local_client(monkeypatch, api)
    fixture = {"dataset_id": str(uuid4())}
    seeded = []
    verified = []

    def seed(created_id):
        assert created_id == site_id
        assert [request.method for request in calls] == ["POST", "GET"]
        seeded.append(created_id)
        return fixture

    def verify(value):
        assert value is fixture
        assert sum(request.method == "DELETE" for request in calls) == 1
        assert calls[-1].method == "GET" and calls[-1].url.path == "/api/sites"
        verified.append(value)

    monkeypatch.setattr("api_delete_site.seed_calibration_fixture", seed)
    monkeypatch.setattr("api_delete_site.verify_calibration_fixture_deleted", verify)
    result = main(["--user", "test-user", "--base-url", api.base_url,
                   "--create-site", "--with-calibration"])
    report = json.loads(capsys.readouterr().out)
    assert seeded == [site_id]
    assert report["calibration_fixture"] == fixture
    assert sum(request.method == "DELETE" for request in calls) == 1
    if delete_status == 204:
        assert result == 0 and report["passed"]
        assert verified == [fixture]
        assert report["checks"]["calibration_fixture_removed"]
    else:
        assert result == 1 and not report["passed"]
        assert not verified


def test_calibration_fixture_option_does_not_seed_an_existing_site(monkeypatch):
    def unexpected_client(*args, **kwargs):
        raise AssertionError("invalid fixture option must fail before runtime starts")

    monkeypatch.setattr("api_delete_site.local_api_as_user", unexpected_client)
    with pytest.raises(SystemExit) as failure:
        main(["--user", "test-user", "--site-id", str(uuid4()), "--with-calibration"])
    assert failure.value.code == 2


@pytest.mark.parametrize("case", ["missing", "partial", "duplicate", "archived", "renamed"])
def test_name_selection_failure_does_not_send_delete(case, monkeypatch, capsys):
    name = "臺北市松山路一段"
    options = {"site_name": name}
    if case == "missing":
        options["site_name"] = uuid4().hex
    elif case == "partial":
        options["site_name"] = f"{name}延伸"
    elif case == "duplicate":
        options["extra_sites"] = [{"id": str(uuid4()), "name": name, "status": "draft"}]
    elif case == "archived":
        options["site_status"] = "archived"
    elif case == "renamed":
        options["detail_name"] = uuid4().hex
    api, site_id, token, calls = site_server(**options)
    monkeypatch.setenv("SSAS_TEST_SESSION", token)
    use_local_client(monkeypatch, api)
    result = main(["--username", "test-user", "--base-url", api.base_url, "--site-name", name])
    report = json.loads(capsys.readouterr().out)
    assert result == 1
    assert not report["passed"]
    assert report["site_name"] == name
    assert not any(item.method == "DELETE" for item in calls)
    assert not any(item.method == "POST" for item in calls)
    if case == "duplicate":
        assert report["name_match_count"] == 2
        assert {item["id"] for item in report["matching_sites"]} == {site_id, options["extra_sites"][0]["id"]}


def test_cli_rejects_blank_name_before_http_requests(monkeypatch):
    def unexpected_client(*args, **kwargs):
        raise AssertionError("blank name must not send requests")

    monkeypatch.setattr("api_delete_site.local_api_as_user", unexpected_client)
    with pytest.raises(SystemExit) as failure:
        main(["--username", "test-user", "--base-url", f"http://{uuid4().hex}.test", "--site-name", "   "])
    assert failure.value.code == 2


def test_cli_requires_an_explicit_target_before_making_requests(monkeypatch):
    def unexpected_client(*args, **kwargs):
        raise AssertionError("missing target must not send requests")

    monkeypatch.setattr("api_delete_site.local_api_as_user", unexpected_client)
    with pytest.raises(SystemExit) as failure:
        main(["--username", "test-user", "--base-url", f"http://{uuid4().hex}.test"])
    assert failure.value.code == 2


@pytest.mark.parametrize("args", [[], ["--username", "   "]])
def test_cli_requires_nonempty_username_without_starting_runtime(args, monkeypatch):
    def unexpected_client(*args, **kwargs):
        raise AssertionError("invalid username must not start the runtime")

    monkeypatch.setattr("api_delete_site.local_api_as_user", unexpected_client)
    with pytest.raises(SystemExit) as failure:
        main([*args, "--site-name", "臺北市松山路一段"])
    assert failure.value.code == 2


def test_cli_reports_runtime_setup_failure_without_request(monkeypatch, capsys):
    @contextmanager
    def failed_runtime(*args, **kwargs):
        raise ApiTestFailure("username does not match an existing API account")
        yield

    monkeypatch.setattr("api_delete_site.local_api_as_user", failed_runtime)
    result = main(["--username", "test-user", "--site-name", "臺北市松山路一段"])
    report = json.loads(capsys.readouterr().out)
    assert result == 1
    assert not report["passed"]
    assert report["requests"] == []
    assert "username" in report["error"]


@pytest.mark.parametrize("origin", ["http://user:secret@example.test", "http://example.test/api", "http://example.test?secret=value"])
def test_origin_rejects_embedded_credentials_and_api_paths(origin):
    with pytest.raises(ValueError):
        validate_base_url(origin)
