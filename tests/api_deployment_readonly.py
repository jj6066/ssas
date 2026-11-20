"""Manual read-only deployment check of existing Run artifacts and downloads."""
import argparse
import hashlib
import json
from uuid import UUID

from api_client import ApiTestFailure
from api_project_analysis_report import get_json
from api_test_runtime import load_backend, local_api_as_user


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--run-id', type=UUID, required=True)
    args = parser.parse_args()
    with local_api_as_user(args.user) as api:
        get_json(api, '/api/auth/me')
        sites = get_json(api, '/api/sites')
        sites = [site for site in sites if site['name'] == args.sitename]
        if len(sites) != 1:
            raise ApiTestFailure('Expected one accessible Site')
        with load_backend().pool.connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT p.site_id FROM core.processing_run r '
                        'JOIN core.project p ON p.id=r.project_id WHERE r.id=%s', (args.run_id,))
            row = cur.fetchone()
        if not row or str(row['site_id']) != str(sites[0]['id']):
            raise ApiTestFailure('Run is not in the requested Site')
        artifacts = get_json(api, f'/api/runs/{args.run_id}/artifacts')
        manifests = [a for a in artifacts if a['artifact_type'] == 'run_manifest' and a['content_url']]
        if len(manifests) != 1:
            raise ApiTestFailure('Expected one downloadable Run manifest')
        item = manifests[0]
        response = api.request('GET', item['content_url'])
        api.expect(response, 200)
        if (len(response.content) != item['size_bytes'] or
                hashlib.sha256(response.content).hexdigest() != item['checksum_sha256']):
            raise ApiTestFailure('Downloaded Run manifest checksum or size differs')
        if 'attachment' not in response.headers.get('content-disposition', ''):
            raise ApiTestFailure('Missing attachment header')
        print(json.dumps({'passed': True, 'run_id': str(args.run_id),
                          'artifact_count': len(artifacts), 'steps': api.steps}, ensure_ascii=False))


if __name__ == '__main__':
    main()
