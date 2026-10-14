"""Read traffic results through the local API with the selected Site member."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from api_client import ApiTestFailure, validate_base_url  # noqa: E402
from api_test_runtime import local_api_as_user  # noqa: E402


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Read one Run's traffic analysis through the local FastAPI endpoint; no login or mutation."
    )
    result.add_argument("--user", required=True, help="Existing API account email or unique display name")
    result.add_argument("--run-id", required=True, type=UUID, help="Run ID returned by the Project analysis job")
    result.add_argument("--base-url", help="Optional local API origin")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            parser().error(str(exc))
    report = {"test": "traffic_analysis_api", "mode": "local_test_client", "run_id": str(args.run_id), "passed": False}
    api = None
    try:
        with local_api_as_user(args.user, base_url=args.base_url) as api:
            response = api.request("GET", f"/api/runs/{args.run_id}/traffic-analysis")
            api.expect(response, 200)
            payload = api.json(response)
            analysis = payload.get("analysis") if isinstance(payload, dict) else None
            summary = (analysis or {}).get("summary") or {}
            metric = summary.get("running_space_mean_speed") or {}
            speed_mps = (summary.get("speed_mps") or {}).get("mean")
            method = metric.get("method")
            if method != "pooled_running_path_distance_over_running_time":
                raise ApiTestFailure("Traffic API does not expose the pooled running space-mean calculation")
            if speed_mps is None or metric.get("speed_kmh") is None:
                raise ApiTestFailure("Traffic API returned no calculated running speed")
            if abs(float(speed_mps) * 3.6 - float(metric["speed_kmh"])) > 1e-8:
                raise ApiTestFailure("Traffic API speed_mps and speed_kmh disagree")
            report.update({
                "site_name": analysis.get("site_name"),
                "project_name": analysis.get("project_name"),
                "traffic_analysis_run_id": str(analysis.get("id")),
                "running_speed_mps": speed_mps,
                "running_speed_kmh": metric["speed_kmh"],
                "effective_trajectory_count": (summary.get("volume") or {}).get("effective_count"),
                "running_track_count": metric.get("running_track_count"),
                "passed": True,
            })
    except ApiTestFailure as exc:
        report["error"] = str(exc)
    finally:
        report["requests"] = api.steps if api is not None else []
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
