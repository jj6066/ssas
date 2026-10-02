"""Local Site DELETE test. Run explicitly; pytest never invokes real deletion.

Username identity is injected only in this test process; see tests/README.md.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from uuid import UUID, uuid4

from api_client import ApiClient, ApiTestFailure, validate_base_url
from api_test_runtime import local_api_as_user
from api_site_calibration_fixture import seed_calibration_fixture, verify_calibration_fixture_deleted


def site_uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise argparse.ArgumentTypeError("Site ID must be a UUID") from None


def site_name(value: str) -> str:
    result = value.strip()
    if not result:
        raise argparse.ArgumentTypeError("Site name cannot be empty")
    return result


def username(value: str) -> str:
    result = value.strip()
    if not result:
        raise argparse.ArgumentTypeError("username cannot be empty")
    return result


def list_sites(api: ApiClient) -> list[dict]:
    # The API defaults match the frontend's updated-date descending Site list.
    response = api.request("GET", "/api/sites")
    api.expect(response, 200)
    sites = api.json(response)
    if not isinstance(sites, list) or any(not isinstance(item, dict) or "id" not in item for item in sites):
        raise ApiTestFailure("Site list must be an array of objects with IDs")
    return sites


def find_site_by_name(api: ApiClient, name: str, report: dict) -> str:
    name = site_name(name)
    report["site_name"] = name
    # Match the selected visible name exactly; never choose the first partial
    # match or fall back to a database lookup or a hardcoded UUID.
    matches = [site for site in list_sites(api) if site.get("name") == name and site.get("status") != "archived"]
    report["name_match_count"] = len(matches)
    if not matches:
        raise ApiTestFailure("No visible Site exactly matches the supplied name; DELETE was not sent")
    if len(matches) != 1:
        report["matching_sites"] = [
            {key: site.get(key) for key in ("id", "name", "address", "casename")}
            for site in matches
        ]
        raise ApiTestFailure("Site name is ambiguous; DELETE was not sent")
    try:
        site_id = site_uuid(matches[0]["id"])
    except (argparse.ArgumentTypeError, TypeError, AttributeError):
        raise ApiTestFailure("Site list returned an invalid Site ID; DELETE was not sent") from None
    report["site_id"] = site_id
    report["selection_source"] = "api_site_list"
    return site_id


def delete_site(api: ApiClient, site_id: str, report: dict, *, expected_name: str | None = None) -> None:
    site_id = site_uuid(site_id)
    report["site_id"] = site_id
    path = f"/api/sites/{site_id}"
    before = api.request("GET", path)
    api.expect(before, 200)
    site = api.json(before)
    if not isinstance(site, dict) or site.get("id") != site_id:
        raise ApiTestFailure("Site detail did not return the requested Site ID")
    if expected_name is not None and site.get("name") != expected_name:
        raise ApiTestFailure("Site name changed after list selection; DELETE was not sent")
    report["casename"] = site.get("casename")

    response = api.request("DELETE", path)
    report["delete_elapsed_seconds"] = api.steps[-1]["elapsed_seconds"]
    api.expect(response, 204)
    if response.content:
        raise ApiTestFailure("Site DELETE HTTP 204 must have an empty body")

    api.expect(api.request("GET", path), 404)
    # The same injected user must still be able to list Sites after deletion.
    # Do not retry DELETE or poll until a failing result disappears.
    sites = list_sites(api)
    if any(item["id"] == site_id for item in sites):
        raise ApiTestFailure("Deleted Site is still present in the Site list")
    report["checks"] = {
        "delete_204_empty_body": True,
        "detail_404": True,
        "absent_from_authenticated_list": True,
    }


def create_test_site(api: ApiClient, report: dict) -> str:
    # API generates Site UUID/casename; the disposable name is unique per run.
    response = api.request("POST", "/api/sites", payload={"name": f"{Path(__file__).stem}-{uuid4().hex}"})
    api.expect(response, 201)
    site = api.json(response)
    if not isinstance(site, dict) or not isinstance(site.get("id"), str):
        raise ApiTestFailure("Site create did not return a Site ID")
    try:
        site_id = site_uuid(site["id"])
    except argparse.ArgumentTypeError:
        raise ApiTestFailure("Site create returned an invalid Site ID") from None
    report["site_id"] = site_id
    report["created_site_id"] = site_id
    report["site_name"] = site.get("name")
    report["created_test_site"] = True
    return site_id


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Test Site DELETE through the local FastAPI app with a username; no login.")
    result.add_argument("--user", "--username", dest="username", required=True, type=username, help="Existing account email or unique display name; no password or session needed")
    result.add_argument("--base-url", help="Optional request origin; default comes from backend configuration (no network server is used)")
    target = result.add_mutually_exclusive_group(required=True)
    target.add_argument("--sitename", "--site-name", dest="site_name", type=site_name, help="Exact visible Site name; fetch the Site list and resolve its unique returned ID")
    target.add_argument("--site-id", type=site_uuid, help="Existing Site to actually delete")
    target.add_argument("--create-site", action="store_true", help="Create a disposable Site, select its name from the API list, then delete it")
    result.add_argument("--with-calibration", action="store_true", help="With --create-site, seed committed calibration/grid/source-Artifact rows and verify their deletion")
    return result


def main(argv: list[str] | None = None) -> int:
    cli = parser()
    args = cli.parse_args(argv)
    if args.with_calibration and not args.create_site:
        cli.error("--with-calibration requires --create-site")
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            cli.error(str(exc))

    report = {"test": "delete_site", "mode": "local_test_client", "username": args.username,
              "passed": False, "created_test_site": False}
    if args.site_name:
        report["site_name"] = args.site_name
    if args.site_id:
        report["site_id"] = args.site_id
    api = None
    try:
        with local_api_as_user(args.username, base_url=args.base_url) as api:
            selected_name = args.site_name
            if args.create_site:
                created_id = create_test_site(api, report)
                selected_name = report["site_name"]
                if not isinstance(selected_name, str) or not selected_name.strip():
                    raise ApiTestFailure("Site create did not return a valid Site name")
                selected_id = find_site_by_name(api, selected_name, report)
                if selected_id != created_id:
                    raise ApiTestFailure("Site list selection differs from the newly created Site; DELETE was not sent")
                if args.with_calibration:
                    report["calibration_fixture"] = seed_calibration_fixture(created_id)
            elif selected_name:
                selected_id = find_site_by_name(api, selected_name, report)
            else:
                selected_id = args.site_id
            delete_site(api, selected_id, report, expected_name=selected_name)
            if args.with_calibration:
                verify_calibration_fixture_deleted(report["calibration_fixture"])
                report["checks"]["calibration_fixture_removed"] = True
            report["passed"] = True
    except ApiTestFailure as exc:
        report["error"] = str(exc)
    finally:
        report["requests"] = api.steps if api is not None else []
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
