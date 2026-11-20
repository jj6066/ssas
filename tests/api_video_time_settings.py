"""Explicit frontend-style user/Site preference check. --save retains changes."""
import argparse
import json
from uuid import uuid4
from api_client import ApiClient
from api_test_runtime import local_api_as_user


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--user',required=True)
    p.add_argument('--sitename',required=True)
    p.add_argument('--base-url')
    p.add_argument('--deployment-url')
    p.add_argument('--save',choices=('true','false'))
    args=p.parse_args()
    if args.deployment_url:
        api=ApiClient(args.deployment_url)
        try:
            path=f'/api/sites/{uuid4()}/video-time-settings'
            for method in ('GET','PUT'):
                r=api.request(method,path,payload={'auto_recognize_time':True} if method=='PUT' else None)
                api.expect(r,401);assert isinstance(api.json(r)['detail'],str)
        finally:api.close()
    with local_api_as_user(args.user,base_url=args.base_url) as api:
        r=api.request('GET','/api/sites');api.expect(r,200)
        sites=[s for s in api.json(r) if s['name']==args.sitename]
        assert len(sites)==1,'Need exactly one accessible Site'
        path=f"/api/sites/{sites[0]['id']}/video-time-settings"
        r=api.request('GET',path);api.expect(r,200);before=api.json(r)
        assert set(before)=={'auto_recognize_time'} and type(before['auto_recognize_time']) is bool
        if args.save is not None:
            desired={'auto_recognize_time':args.save=='true'}
            r=api.request('PUT',path,payload=desired);api.expect(r,200);assert api.json(r)==desired
            r=api.request('GET',path);api.expect(r,200);assert api.json(r)==desired
        else:desired=before
        for method in ('GET','PUT'):
            r=api.request(method,f'/api/sites/{uuid4()}/video-time-settings',payload=desired if method=='PUT' else None)
            api.expect(r,404);assert isinstance(api.json(r)['detail'],str)
        for invalid in ({'auto_recognize_time':'false'},{'auto_recognize_time':1},
                        {'auto_recognize_time':True,'user_id':str(uuid4())},{}):
            r=api.request('PUT',path,payload=invalid);api.expect(r,422)
            assert isinstance(api.json(r)['detail'],str)
        r=api.request('GET',path);api.expect(r,200);assert api.json(r)==desired
        print(json.dumps({'passed':True,'settings':desired,'saved':args.save is not None}))


if __name__=='__main__':main()
