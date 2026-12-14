"""Read-only HTTP check of trajectory paging for a Site's current physical run."""

import argparse
import json
from uuid import UUID, uuid4

from api_client import ApiClient, ApiTestFailure
from api_test_runtime import load_backend, local_api_as_user, resolve_username


def reference_page_source(backend, args):
    user = resolve_username(backend.pool, args.user)
    with backend.pool.connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT p.current_run_id AS run_id
            FROM core.project p
            JOIN core.site s ON s.id = p.site_id
            JOIN iam.workspace_member m ON m.workspace_id = s.workspace_id
            WHERE m.user_id = %s AND s.name = %s AND p.status <> 'archived'
              AND p.current_run_id IS NOT NULL
              AND (%s::uuid IS NULL OR p.current_run_id = %s)
              AND EXISTS (SELECT 1 FROM tracking.physical_track_run r
                          WHERE r.run_id = p.current_run_id AND r.status = 'succeeded')
            ORDER BY p.updated_at DESC, p.id LIMIT 1
            """, (user["id"], args.sitename, args.run_id, args.run_id))
        row = cur.fetchone()
        if not row:
            raise ApiTestFailure("No accessible current physical run for this Site")
        run = row["run_id"]
        # Independent reference using the complete set of timed observations.
        cur.execute("""
            SELECT vehicle_id FROM tracking.normalized_track WHERE run_id = %s
            INTERSECT
            SELECT flag FROM tracking.carlist
            WHERE run_id = %s AND physical_time_seconds IS NOT NULL
            ORDER BY vehicle_id
            """, (run, run))
        return run, [r["vehicle_id"] for r in cur.fetchall()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True)
    parser.add_argument("--sitename", required=True)
    parser.add_argument("--run-id", type=UUID, help="Defaults to the latest current physical run")
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--deployment-url", help="Also check deployed health and anonymous access")
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 200:
        parser.error("Choose a limit in the supported range 1–200")
    with local_api_as_user(args.user) as api:
        backend = load_backend()
        run, ids = reference_page_source(backend, args)
        path = f"/api/runs/{run}/tracks"
        limit = args.limit
        timings = {}

        def page(name, offset, search=None):
            query = f"?limit={limit}&offset={offset}"
            expected = ids
            if search is not None:
                query += f"&search={search}"
                expected = [v for v in ids if v == search]
            response = api.request("GET", path + query)
            api.expect(response, 200)
            timings[name] = round(api.steps[-1]["elapsed_seconds"] * 1000, 2)
            data = api.json(response)
            if (data["run"]["id"] != str(run) or data["total"] != len(expected)
                    or data["limit"] != limit or data["offset"] != offset
                    or [v["vehicle_id"] for v in data["items"]] != expected[offset:offset+limit]):
                raise ApiTestFailure(f"Incorrect IDs, order, total or pagination on {name}")
            return data["items"]

        first = page("first", 0)
        page("next", limit)
        if page("previous", 0) != first:
            raise ApiTestFailure("Returning to the first page changed its contents")
        page("last", max(0, (len(ids)-1)//limit) * limit)
        page("past_end", len(ids))
        if ids:
            found = page("search", 0, ids[0])
            if found[0]["motion_source"] != first[0]["motion_source"]:
                raise ApiTestFailure("Motion source changed during search")
            page("search_past_end", limit, ids[0])
            page("missing", 0, ids[-1] + 1)
        api.expect(api.request("GET", f"/api/runs/{uuid4()}/tracks"), 404)
        backend.app.dependency_overrides.pop(backend.current_user)
        api.expect(api.request("GET", path), 401)
        print(json.dumps({"total": len(ids), "limit": limit, "http_ms": timings}))
    if args.deployment_url:
        live = ApiClient(args.deployment_url)
        try:
            live.expect(live.request("GET", "/api/health"), 200)
            live.expect(live.request("GET", path), 401)
            print("Deployed health and unauthenticated rejection passed")
        finally:
            live.close()


if __name__ == "__main__":
    main()
