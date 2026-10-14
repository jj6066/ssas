"""Queue one Project analysis and verify traffic output and report artifacts."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from api_client import ApiTestFailure, validate_base_url  # noqa: E402
from api_test_runtime import local_api_as_user  # noqa: E402


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Run one complete local Project analysis through report publication; username only, no login."
    )
    result.add_argument("--user", required=True, help="Existing API account email or unique display name")
    result.add_argument("--sitename", help="Exact Site name")
    result.add_argument("--projectname", help="Exact project video filename")
    result.add_argument("--resume-job-id", help="Check an already queued analysis job without creating another Run")
    result.add_argument("--base-url", help="Optional local API origin")
    result.add_argument("--timeout-seconds", type=float, default=14_400, help="Maximum queued job runtime")
    return result


def get_json(api, path: str, expected: int = 200):
    response = api.request("GET", path)
    api.expect(response, expected)
    return api.json(response)


def resolve_project(api, site_name: str, project_name: str) -> tuple[str, str]:
    sites = get_json(api, "/api/sites")
    matches = [row for row in sites if row.get("name") == site_name and row.get("status") != "archived"]
    if len(matches) != 1:
        raise ApiTestFailure(f"Exact Site match count is {len(matches)}; analysis was not queued")
    site_id = str(matches[0]["id"])
    videos = get_json(api, f"/api/sites/{site_id}/project-videos")
    projects = [
        row for row in videos
        if row.get("filename") == project_name and row.get("project_id")
    ]
    if len(projects) != 1:
        raise ApiTestFailure(f"Exact project video match count is {len(projects)}; analysis was not queued")
    return site_id, str(projects[0]["project_id"])


def main(argv: list[str] | None = None) -> int:
    cli = parser()
    args = cli.parse_args(argv)
    if args.resume_job_id:
        if args.sitename or args.projectname:
            cli.error("--resume-job-id cannot be combined with --sitename or --projectname")
    elif not args.sitename or not args.projectname:
        cli.error("provide both --sitename and --projectname, or use --resume-job-id")
    else:
        args.sitename = args.sitename.strip()
        args.projectname = args.projectname.strip()
        if not args.sitename or not args.projectname:
            cli.error("--sitename and --projectname cannot be empty")
    if args.timeout_seconds <= 0:
        cli.error("--timeout-seconds must be positive")
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            cli.error(str(exc))
    report = {
        "test": "project_analysis_to_report",
        "mode": "local_test_client_and_durable_worker",
        "site_name": args.sitename,
        "project_name": args.projectname,
        "passed": False,
    }
    api = None
    try:
        with local_api_as_user(args.user, base_url=args.base_url) as api:
            if args.resume_job_id:
                job_id = args.resume_job_id
                job = get_json(api, f"/api/analysis-jobs/{job_id}")
                run_id = str(job["run_id"])
                report.update({"analysis_job_id": job_id, "run_id": run_id})
            else:
                _, project_id = resolve_project(api, args.sitename, args.projectname)
                report["project_id"] = project_id
                queued_response = api.request("POST", f"/api/projects/{project_id}/analysis", payload={})
                api.expect(queued_response, 202)
                queued = api.json(queued_response)
                job_id = str(queued["analysis_job_id"])
                run_id = str(queued["run_id"])
                report.update({"analysis_job_id": job_id, "run_id": run_id, "job_status": "queued"})

            deadline = time.monotonic() + args.timeout_seconds
            while True:
                job = get_json(api, f"/api/analysis-jobs/{job_id}")
                report["job_status"] = job.get("status")
                report["run_status"] = job.get("run_status")
                if job.get("status") in {"succeeded", "failed", "cancelled"}:
                    report["job_result_summary"] = job.get("result_summary")
                    if job.get("status") != "succeeded":
                        raise ApiTestFailure(f"Analysis job ended with status {job.get('status')}")
                    break
                if time.monotonic() >= deadline:
                    raise ApiTestFailure("Analysis job did not finish before --timeout-seconds")
                time.sleep(5)

            traffic_payload = get_json(api, f"/api/runs/{run_id}/traffic-analysis")
            traffic = traffic_payload.get("analysis") or {}
            summary = traffic.get("summary") or {}
            running = summary.get("running_space_mean_speed") or {}
            speed_mps = (summary.get("speed_mps") or {}).get("mean")
            if running.get("method") != "pooled_running_path_distance_over_running_time":
                raise ApiTestFailure("Completed traffic result does not use the pooled running space-mean calculation")
            if speed_mps is None or running.get("speed_kmh") is None:
                raise ApiTestFailure("Completed traffic result has no calculated running speed")
            if abs(float(speed_mps) * 3.6 - float(running["speed_kmh"])) > 1e-8:
                raise ApiTestFailure("Traffic API speed_mps and speed_kmh disagree")

            artifacts = get_json(api, f"/api/runs/{run_id}/artifacts")
            available_types = {row.get("artifact_type") for row in artifacts if isinstance(row, dict)}
            required_reports = {"analysis_report_html", "analysis_report_docx", "analysis_report_pdf"}
            missing_reports = sorted(required_reports - available_types)
            if missing_reports:
                raise ApiTestFailure("Completed Run is missing report artifacts: " + ", ".join(missing_reports))
            html_report = next(row for row in artifacts if row.get("artifact_type") == "analysis_report_html")
            if not html_report.get("content_url"):
                raise ApiTestFailure("HTML report artifact has no authorized download URL")
            html_response = api.request("GET", html_report["content_url"])
            api.expect(html_response, 200)
            rendered_report = html_response.text
            if "運行空間平均速度" not in rendered_report or f"{float(running['speed_kmh']):.1f} km/h" not in rendered_report:
                raise ApiTestFailure("HTML report does not render the traffic API's running speed")
            report.update({
                "traffic_analysis_run_id": str(traffic.get("id")),
                "running_speed_mps": speed_mps,
                "running_speed_kmh": running["speed_kmh"],
                "effective_trajectory_count": (summary.get("volume") or {}).get("effective_count"),
                "running_track_count": running.get("running_track_count"),
                "report_artifacts": sorted(required_reports),
                "report_html_contains_api_speed": True,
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
