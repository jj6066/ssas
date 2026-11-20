"""Read one analysis job through the frontend polling API; never enqueue/delete."""
import argparse
import json
from api_project_analysis_report import get_json
from api_test_runtime import local_api_as_user
from api_client import ApiTestFailure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--job-id', required=True)
    args = parser.parse_args()
    with local_api_as_user(args.user) as api:
        sites = [s for s in get_json(api, '/api/sites') if s['name'] == args.sitename]
        if len(sites) != 1:
            raise ApiTestFailure('Expected exactly one accessible Site')
        videos = get_json(api, f"/api/sites/{sites[0]['id']}/project-videos")
        job = get_json(api, f'/api/analysis-jobs/{args.job_id}')
        if job['project_id'] not in {v['project_id'] for v in videos}:
            raise ApiTestFailure('Job is not an accessible Project video on this Site')
        if job['status'] == 'failed' and not (job.get('error_summary') and job.get('finished_at')):
            raise ApiTestFailure('Failed job must expose reason and finish time')
        print(json.dumps({'status': job['status'], 'error_summary': job.get('error_summary'),
                          'finished_at': job.get('finished_at'), 'steps': api.steps}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
