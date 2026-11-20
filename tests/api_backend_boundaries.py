"""Manual HTTP checks that SSAS serves its own APIs without an AI proxy."""
import argparse
from contextlib import nullcontext
import json

from api_client import ApiClient, ApiTestFailure
from api_test_runtime import local_api_as_user


def verify(api, *, sitename=None, check_schema=True):
    api.expect(api.request('GET', '/api/health'), 200)
    api.expect(api.request('GET', '/api/auth/providers'), 200)
    if check_schema:
        schema = api.http.get('/openapi.json')
        api.expect(schema, 200)
        paths = api.json(schema)['paths']
        for path in ('/api/chat', '/api/transcribe'):
            if path in paths:
                raise ApiTestFailure(f'Retired AI endpoint remains: {path}')
        for path in ('/api/auth/login', '/api/auth/me',
                     '/api/projects/{project_id}/analysis', '/api/runs/{run_id}/artifacts'):
            if path not in paths:
                raise ApiTestFailure(f'Required SSAS endpoint missing: {path}')
    # Verify the schema first, so this cannot call a still-active AI proxy.
    api.expect(api.request('POST', '/api/chat', payload={}), 404)
    api.expect(api.request('POST', '/api/transcribe', payload={}), 404)
    if sitename is not None:
        api.expect(api.request('GET', '/api/auth/me'), 200)
        response = api.request('GET', '/api/sites')
        api.expect(response, 200)
        matches = [site for site in api.json(response) if site['name'] == sitename]
        if len(matches) != 1:
            raise ApiTestFailure('Expected one accessible Site with the supplied name')
    return {'passed': True, 'schema_checked': check_schema, 'steps': api.steps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user')
    parser.add_argument('--sitename')
    parser.add_argument('--base-url')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--skip-openapi', action='store_true',
                        help='For proxies without /openapi.json; check direct API schema separately')
    args = parser.parse_args()
    if args.live:
        if not args.base_url:
            parser.error('--live requires --base-url')
        api = ApiClient(args.base_url)
        context = nullcontext(api)
    else:
        if not args.user or not args.sitename:
            parser.error('Local identity test requires --user and --sitename')
        context = local_api_as_user(args.user, base_url=args.base_url)
    try:
        with context as api:
            print(json.dumps(verify(api, sitename=None if args.live else args.sitename,
                                    check_schema=not args.skip_openapi),
                             ensure_ascii=False, indent=2))
    finally:
        if args.live:
            api.close()


if __name__ == '__main__':
    main()
