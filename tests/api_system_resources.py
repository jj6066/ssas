"""Explicit frontend-style resources API check; PUT requires --save and is retained."""
import argparse
from contextlib import contextmanager
from getpass import getpass
import json
from api_client import ApiClient, ApiTestFailure
from api_test_runtime import local_api_as_user

FIELDS = {'concurrency_limit','time_acquisition_mode','running_jobs','queued_jobs',
          'cpu_usage_percent','memory_usage_percent','gpu_usage_percent','gpu_memory_usage_percent',
          'recommended_concurrency'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user',required=True)
    parser.add_argument('--base-url')
    parser.add_argument('--live',action='store_true',help='Use real deployed login; password is entered invisibly')
    parser.add_argument('--deployment-url')
    parser.add_argument('--save',action='store_true')
    parser.add_argument('--concurrency-limit',type=int)
    parser.add_argument('--time-acquisition-mode',choices=('ocr_only','ocr_with_manual_fallback'))
    parser.add_argument('--expect-forbidden',action='store_true')
    args=parser.parse_args()
    if args.save and (args.concurrency_limit is None or args.time_acquisition_mode is None):
        parser.error('--save requires both settings')
    if not args.save and (args.concurrency_limit is not None or args.time_acquisition_mode is not None):
        parser.error('setting values require --save')
    if args.expect_forbidden and args.save:
        parser.error('--expect-forbidden cannot be combined with --save')
    if args.deployment_url:
        live=ApiClient(args.deployment_url)
        try:
            for method in ('GET','PUT'):
                response=live.request(method,'/api/system/resources',payload=(
                    {'concurrency_limit':1,'time_acquisition_mode':'ocr_only'} if method=='PUT' else None))
                live.expect(response,401)
                assert isinstance(live.json(response)['detail'],str)
            print('Deployed unauthenticated GET/PUT: 401')
        finally:
            live.close()
    @contextmanager
    def selected_client():
        if args.live:
            if not args.base_url:
                parser.error('--live requires --base-url')
            api=ApiClient(args.base_url)
            try:
                api.login(args.user,getpass('Password (hidden): '))
                yield api
                api.logout()
            finally:
                api.close()
        else:
            with local_api_as_user(args.user,base_url=args.base_url) as api:
                yield api
    with selected_client() as api:
        if args.live:
            identity=api.request('GET','/api/auth/me');api.expect(identity,200)
            assert isinstance(api.json(identity).get('is_system_admin'),bool)
            if args.save:
                assert api.json(identity)['is_system_admin'] is True
        response=api.request('GET','/api/system/resources');api.expect(response,200)
        data=api.json(response)
        assert set(data)==FIELDS
        assert data['concurrency_limit']>=1
        assert data['running_jobs']>=0 and data['queued_jobs']>=0
        for field in FIELDS:
            if field.endswith('_percent'):
                assert data[field] is None or 0<=data[field]<=100
        if args.save or args.expect_forbidden:
            values={'concurrency_limit':args.concurrency_limit if args.save else data['concurrency_limit'],
                    'time_acquisition_mode':args.time_acquisition_mode if args.save else data['time_acquisition_mode']}
            response=api.request('PUT','/api/system/resources',payload=values)
            api.expect(response,403 if args.expect_forbidden else 200)
            if args.expect_forbidden:
                assert isinstance(api.json(response)['detail'],str)
            else:
                assert api.json(response)==values
            response=api.request('GET','/api/system/resources');api.expect(response,200)
            current=api.json(response)
            expected=data if args.expect_forbidden else values
            assert all(current[key]==expected[key] for key in values)
        print(json.dumps({'passed':True,'resources':data,'saved':args.save,
                          'forbidden_verified':args.expect_forbidden}))


if __name__=='__main__':
    main()
