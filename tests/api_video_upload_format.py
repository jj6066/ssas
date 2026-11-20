"""Manual HTTP upload-format checks; empty probes create no Project or Artifact.

Use --file with --upload to explicitly create a Project from a real video.
Successful uploads are retained; this program never deletes or retries them.
"""
import argparse
import json
import mimetypes
from pathlib import Path

from api_client import ApiTestFailure
from api_test_runtime import local_api_as_user


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--base-url')
    parser.add_argument('--file', type=Path)
    parser.add_argument('--upload', action='store_true')
    args = parser.parse_args()
    if bool(args.file) != args.upload:
        parser.error('--file and --upload must be supplied together')
    with local_api_as_user(args.user, base_url=args.base_url) as api:
        response = api.request('GET', '/api/sites')
        api.expect(response, 200)
        sites = [s for s in api.json(response) if s['name'] == args.sitename]
        if len(sites) != 1:
            raise ApiTestFailure('Expected one accessible Site with the exact name')
        prefix = f"/api/sites/{sites[0]['id']}"
        results = []
        for route in ('project-video', 'calibration/reference-video'):
            for name, mime, expected in (
                ('format-probe.3gp', 'video/3gpp', 400),
                ('format-probe.3GP', 'application/octet-stream', 400),
                ('format-probe.mp4', 'video/mp4', 400),
                ('format-probe.txt', 'video/3gpp', 415),
                ('format-probe.3gp', 'text/plain', 415),
            ):
                response = api.http.put(prefix + '/' + route, params={'filename': name},
                                        content=b'', headers={'Content-Type': mime, 'Origin': api.base_url})
                api.expect(response, expected)
                if expected == 400:
                    detail = response.json().get('detail')
                    if (detail.get('code') if isinstance(detail, dict) else detail) not in ('empty_video', '影片檔案是空的'):
                        raise ApiTestFailure('Accepted extension did not reach empty-video validation')
                results.append({'route': route, 'filename': name, 'mime': mime,
                                'status': response.status_code})
        if args.upload:
            response = api.http.put(prefix + '/project-video', params={'filename': args.file.name},
                                    content=args.file.read_bytes(), headers={
                                        'Content-Type': mimetypes.guess_type(args.file.name)[0] or 'application/octet-stream',
                                        'Origin': api.base_url, 'X-Upload-Size': str(args.file.stat().st_size)})
            api.expect(response, 202)
            results.append({'upload': response.json()})
        print(json.dumps({'passed': True, 'checks': results}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
