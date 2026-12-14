"""Read account list; explicit --disable-user-id performs retained disablement."""
import argparse
from api_test_runtime import local_api_as_user


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--search', default='')
    parser.add_argument('--deployment-url')
    parser.add_argument('--disable-user-id')
    parser.add_argument('--expect-forbidden', action='store_true')
    args = parser.parse_args()
    if args.deployment_url:
        from api_client import ApiClient
        from uuid import uuid4
        live = ApiClient(args.deployment_url)
        try:
            r = live.request('GET', '/api/health'); live.expect(r, 200)
            assert live.json(r)['status'] == 'ok'
            import httpx
            r = httpx.get(args.deployment_url.rstrip('/') + '/openapi.json', timeout=10)
            r.raise_for_status()
            paths = r.json()['paths']
            assert 'get' in paths['/api/admin/users']
            assert 'post' in paths['/api/admin/users/{user_id}/disable']
            for method, path in [('GET', '/api/admin/users'),
                                 ('POST', f'/api/admin/users/{uuid4()}/disable')]:
                live.expect(live.request(method, path), 401)
            print('Deployed health, routes and anonymous rejection passed')
        finally:
            live.close()
    with local_api_as_user(args.user) as api:
        from urllib.parse import urlencode
        r = api.request('GET', '/api/admin/users?' + urlencode({'search': args.search}))
        api.expect(r, 403 if args.expect_forbidden else 200)
        if not args.expect_forbidden:
            data = api.json(r)
            assert {'items','total','page','page_size'} == set(data)
            assert all('password_hash' not in row and 'workspaces' in row for row in data['items'])
        if args.disable_user_id:
            r = api.request('POST', f'/api/admin/users/{args.disable_user_id}/disable')
            api.expect(r, 403 if args.expect_forbidden else 200)
            if not args.expect_forbidden:
                assert api.json(r) == {'id': args.disable_user_id, 'status': 'disabled'}
    print('Account admin HTTP checks passed')


if __name__ == '__main__':
    main()
