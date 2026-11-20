"""Explicit live registration/login check. Created account is retained; no retries."""
import argparse
from getpass import getpass
import json
from api_client import ApiClient, ApiTestFailure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--user', required=True, help='Email login')
    parser.add_argument('--create', action='store_true', help='Explicitly create and retain an account')
    args = parser.parse_args()
    password = getpass('Password (hidden): ')
    api = ApiClient(args.base_url)
    try:
        if args.create:
            response = api.request('POST', '/api/auth/register', payload={'email': args.user, 'password': password})
            api.expect(response, 201)
            if api.json(response)['email'].lower() != args.user.lower():
                raise ApiTestFailure('Unexpected registration identity')
            api.logout()
        api.login(args.user, password)
        response = api.request('GET', '/api/auth/me')
        api.expect(response, 200)
        user = api.json(response)
        if user['email'].lower() != args.user.lower() or user['status'] != 'active':
            raise ApiTestFailure('Unexpected authenticated identity or status')
        api.logout()
        print(json.dumps({'passed': True, 'email': user['email'], 'role': user['role'],
                          'status': user['status'], 'created': args.create}))
    finally:
        api.close()


if __name__ == '__main__':
    main()
