"""Check Site tracking-mode HTTP contracts. Only --save persists a selection."""
import argparse
import json
from uuid import uuid4

from api_client import ApiClient, ApiTestFailure
from api_test_runtime import load_backend, local_api_as_user


def check_mode(api, site_id, expected):
    path = f"/api/sites/{site_id}/tracking-mode"
    response = api.request("GET", path)
    api.expect(response, 200)
    result = api.json(response)
    if response.headers.get("cache-control") != "no-store" or result != expected:
        raise ApiTestFailure("Site selection, mode list or cache control differs from the expected contract")
    return result


def save_mode(api, site_id, mode_id):
    payload = {"tracking_mode_id": mode_id}
    response = api.request("PUT", f"/api/sites/{site_id}/tracking-mode", payload=payload)
    api.expect(response, 200)
    if response.headers.get("cache-control") != "no-store" or api.json(response) != payload:
        raise ApiTestFailure("PUT must return only the saved numeric tracking_mode_id")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True)
    parser.add_argument("--sitename", required=True)
    parser.add_argument("--base-url")
    parser.add_argument("--save", type=int, help="Persist this available mode on the selected Site")
    parser.add_argument("--deployment-url", help="Also check deployed health and anonymous rejection")
    args = parser.parse_args(argv)
    if args.deployment_url:
        live = ApiClient(args.deployment_url)
        try:
            response = live.request("GET", "/api/health")
            live.expect(response, 200)
            if live.json(response).get("status") != "ok":
                raise ApiTestFailure("Deployed API is not healthy")
            path = f"/api/sites/{uuid4()}/tracking-mode"
            live.expect(live.request("GET", path), 401)
            live.expect(live.request("PUT", path, payload={}), 401)
            print("Deployed health 200 and anonymous GET/PUT rejection 401 passed")
        finally:
            live.close()
    with local_api_as_user(args.user, base_url=args.base_url) as api:
        response = api.request("GET", "/api/sites")
        api.expect(response, 200)
        matches = [s for s in api.json(response) if s["name"] == args.sitename]
        if len(matches) != 1:
            raise ApiTestFailure("Expected exactly one accessible Site with the supplied name")
        site_id = matches[0]["id"]
        backend = load_backend()
        with backend.pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT tracking_mode_id FROM core.site WHERE id = %s", (site_id,))
            expected = dict(cur.fetchone())
            cur.execute("SELECT id, name FROM core.tracking_mode ORDER BY id")
            expected["modes"] = cur.fetchall()
        result = check_mode(api, site_id, expected)
        path = f"/api/sites/{site_id}/tracking-mode"
        if args.save is not None:
            if args.save not in {mode["id"] for mode in result["modes"]}:
                raise ApiTestFailure("Requested mode is not available")
            save_mode(api, site_id, args.save)
            expected["tracking_mode_id"] = args.save
            result = check_mode(api, site_id, expected)
        missing = f"/api/sites/{uuid4()}/tracking-mode"
        api.expect(api.request("GET", missing), 404)
        payload = {"tracking_mode_id": result["modes"][0]["id"]}
        api.expect(api.request("PUT", missing, payload=payload), 404)
        api.expect(api.request("GET", "/api/sites/invalid/tracking-mode"), 422)
        for invalid in ({}, {"tracking_mode_id": None}, {"tracking_mode_id": True},
                        {"tracking_mode_id": str(payload["tracking_mode_id"])},
                        {**payload, "site_id": str(uuid4())}):
            api.expect(api.request("PUT", path, payload=invalid), 422)
        check_mode(api, site_id, expected)
        # Only the local test app has an identity override. Exercise real session validation too.
        backend.app.dependency_overrides.pop(backend.current_user)
        api.expect(api.request("GET", path), 401)
        api.expect(api.request("PUT", path, payload=payload), 401)
        print(json.dumps({"passed": True, "result": result, "saved": args.save is not None}, ensure_ascii=False))


if __name__ == "__main__":
    main()
