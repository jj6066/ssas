"""Read-only public AI gateway route/CORS probe; never sends chat or audio."""
import argparse
import json
from urllib.parse import urlsplit
from api_client import ApiClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--origin', action='append', required=True)
    parser.add_argument('--path', action='append')
    args = parser.parse_args()
    parts = urlsplit(args.url)
    api = ApiClient(f'{parts.scheme}://{parts.netloc}', timeout=20)
    try:
        for suffix in (args.path or ['/', '/ssas/api/chat', '/ssas/api/transcribe']):
            url = args.url.rstrip('/') + suffix
            response = api.http.get(url)
            print(json.dumps({'url': url, 'method': 'GET', 'status': response.status_code,
                              'type': response.headers.get('content-type'),
                              'location': response.headers.get('location'),
                              'body': response.text[:400]}, ensure_ascii=False))
            if suffix:
                for origin in args.origin:
                    response = api.http.options(url, headers={
                        'Origin': origin, 'Access-Control-Request-Method': 'POST',
                        'Access-Control-Request-Headers': 'content-type'})
                    print(json.dumps({'url': url, 'method': 'OPTIONS', 'origin': origin,
                                      'status': response.status_code,
                                      'cors_origin': response.headers.get('access-control-allow-origin'),
                                      'cors_credentials': response.headers.get('access-control-allow-credentials'),
                                      'cors_methods': response.headers.get('access-control-allow-methods'),
                                      'cors_headers': response.headers.get('access-control-allow-headers')}))
    finally:
        api.close()


if __name__ == '__main__':
    main()
