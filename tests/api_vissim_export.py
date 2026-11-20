"""Manual read-only VISSIM input bundle download and checksum verification."""
import argparse
import hashlib
import io
import json
from uuid import UUID
import zipfile

from api_client import ApiTestFailure
from api_project_analysis_report import get_json
from api_test_runtime import load_backend, local_api_as_user


def verify_downloads(api, run_id):
    artifacts = get_json(api, f'/api/runs/{run_id}/artifacts')
    result = []
    for kind in ('vissim_simulation_bundle', 'vissim_replay_bundle', 'vissim_export_manifest'):
        matches = [item for item in artifacts if item['artifact_type'] == kind]
        if len(matches) != 1:
            raise ApiTestFailure(f'Expected exactly one {kind}')
        item = matches[0]
        validation = item.get('export_validation') or {}
        if validation.get('status') != 'prepared_not_native_validated':
            raise ApiTestFailure('Missing explicit unvalidated-native status')
        response = api.request('GET', item['content_url'])
        api.expect(response, 200)
        if hashlib.sha256(response.content).hexdigest() != item['checksum_sha256']:
            raise ApiTestFailure('Downloaded checksum mismatch')
        if len(response.content) != item['size_bytes']:
            raise ApiTestFailure('Downloaded size mismatch')
        if 'attachment' not in response.headers.get('content-disposition', ''):
            raise ApiTestFailure('Missing attachment download header')
        if kind.endswith('_bundle'):
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                document = json.loads(archive.read('manifest.json'))
                for name, checksum in document['files'].items():
                    if hashlib.sha256(archive.read(name)).hexdigest() != checksum:
                        raise ApiTestFailure('ZIP member checksum mismatch')
        else:
            document = response.json()
        if document['run_id'] != str(run_id) or document['status'] != validation['status']:
            raise ApiTestFailure('Downloaded lineage/validation differs from API')
        if set(document['native_validation'].values()) != {'not_run'}:
            raise ApiTestFailure('Unsubstantiated VISSIM validation claim')
        result.append({'artifact_type': kind, 'id': item['id'],
                       'content_url': item['content_url'], 'http': 200,
                       'filename': item['filename'], 'size_bytes': item['size_bytes']})
    return {'passed': True, 'run_id': str(run_id), 'downloads': result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--run-id', type=UUID, required=True)
    parser.add_argument('--base-url')
    args = parser.parse_args()
    with local_api_as_user(args.user, base_url=args.base_url) as api:
        sites = get_json(api, '/api/sites')
        matches = [s for s in sites if s['name'] == args.sitename and s.get('status') != 'archived']
        if len(matches) != 1:
            raise ApiTestFailure('Expected one accessible Site')
        with load_backend().pool.connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT p.site_id FROM core.processing_run r '
                        'JOIN core.project p ON p.id=r.project_id WHERE r.id=%s', (args.run_id,))
            binding = cur.fetchone()
        if not binding or str(binding['site_id']) != str(matches[0]['id']):
            raise ApiTestFailure('Run is not in the requested Site')
        report = verify_downloads(api, args.run_id)
        report['steps'] = api.steps
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
