"""Manually verify both display variants through authorized frontend-style GETs."""
from __future__ import annotations

import argparse
import hashlib
import json
from urllib.parse import urljoin
from uuid import UUID

from api_client import ApiClient

from api_client import ApiTestFailure
from api_project_analysis_report import get_json, resolve_project
from api_test_runtime import local_api_as_user


def verify_variants(api, run_id: str) -> dict:
    artifacts = get_json(api, f'/api/runs/{run_id}/artifacts')
    by_type = {}
    for artifact in artifacts:
        by_type.setdefault(artifact['artifact_type'], []).append(artifact)
    required = ('aerial_replay_hls', 'sumo_replay_hls', 'sumo_network_image',
                'sumo_export_bundle', 'sumo_display_manifest')
    missing = [name for name in required if not by_type.get(name)]
    if missing:
        raise ApiTestFailure('Missing display artifacts: ' + ', '.join(missing))
    aerial, sumo = (by_type[name][-1] for name in required[:2])
    if not aerial.get('stream_path') or not sumo.get('stream_path'):
        raise ApiTestFailure('Both variants must expose a stream_path')
    if aerial['stream_path'] == sumo['stream_path']:
        raise ApiTestFailure('Variants must not share a playlist URL')
    for kind in required[2:]:
        artifact = by_type[kind][-1]
        if not artifact.get('content_url'):
            raise ApiTestFailure(f'{kind} lacks a content_url')
        response = api.request('GET', artifact['content_url'])
        api.expect(response, 200)
        if hashlib.sha256(response.content).hexdigest() != artifact['checksum_sha256']:
            raise ApiTestFailure(f'{kind} checksum mismatch')
        if kind == 'sumo_display_manifest':
            manifest = api.json(response)
            if manifest['run_id'] != str(run_id) or manifest['variant'] != 'sumo':
                raise ApiTestFailure('Display manifest is bound to the wrong Run or variant')
    return {'run_id': str(run_id), 'aerial_stream_path': aerial['stream_path'],
            'sumo_stream_path': sumo['stream_path'], 'passed': True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--projectname')
    target.add_argument('--run-id', type=UUID, help='Exact Run, including calibration/reference Projects')
    parser.add_argument('--base-url')
    parser.add_argument('--stream-base-url', help='Explicit nginx origin for live HLS transport checks')
    args = parser.parse_args(argv)
    report = {'passed': False, 'mode': 'read_only_local_http'}
    try:
        with local_api_as_user(args.user, base_url=args.base_url) as api:
            if args.run_id:
                sites = get_json(api, '/api/sites')
                matches = [site for site in sites if site.get('name') == args.sitename
                           and site.get('status') != 'archived']
                if len(matches) != 1:
                    raise ApiTestFailure('Expected one accessible Site with the exact name')
                # Reference Projects are omitted by project-videos. Resolve only
                # the supplied Run's Site binding; all actual content reads remain HTTP.
                from api_test_runtime import load_backend
                with load_backend().pool.connection() as connection, connection.cursor() as cursor:
                    cursor.execute('SELECT p.id,p.site_id FROM core.processing_run r '
                                   'JOIN core.project p ON p.id=r.project_id WHERE r.id=%s',
                                   (args.run_id,))
                    binding = cursor.fetchone()
                if not binding or str(binding['site_id']) != str(matches[0]['id']):
                    raise ApiTestFailure('Run does not belong to the requested Site')
                project_id, run_id = str(binding['id']), str(args.run_id)
            else:
                _, project_id = resolve_project(api, args.sitename, args.projectname)
                project = get_json(api, f'/api/projects/{project_id}/calibration')
                run_id = project.get('current_run_id')
            if not run_id:
                raise ApiTestFailure('Project has no current Run')
            report.update({'project_id': project_id, 'run_id': str(run_id)})
            report.update(verify_variants(api, run_id))
            report['steps'] = api.steps
        if args.stream_base_url:
            stream_client = ApiClient(args.stream_base_url)
            try:
                streams = []
                for key in ('aerial_stream_path', 'sumo_stream_path'):
                    response = stream_client.http.get(report[key])
                    stream_client.expect(response, 200)
                    lines = response.text.splitlines()
                    if '#EXT-X-ENDLIST' not in lines:
                        raise ApiTestFailure(f'{key}: incomplete VOD playlist')
                    segments = [line for line in lines if line and not line.startswith('#')]
                    if not segments:
                        raise ApiTestFailure(f'{key}: empty playlist')
                    for name in (segments[0], segments[-1]):
                        if '/' in name or name in ('.', '..'):
                            raise ApiTestFailure('Unexpected segment path')
                        segment = stream_client.http.get(urljoin(report[key], name))
                        stream_client.expect(segment, 200)
                        if not segment.content:
                            raise ApiTestFailure('Empty HLS segment')
                    streams.append({'variant': key, 'segments': len(segments),
                                    'playlist_http': 200, 'first_and_last_segment_http': 200})
                report['nginx_streams'] = streams
            finally:
                stream_client.close()
    except ApiTestFailure as exc:
        report['passed'] = False
        report['error'] = str(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
