"""Manual read-only HTTP verification of a specified calibration image."""
import argparse
import hashlib
import io
import json
from pathlib import Path
from uuid import UUID

from PIL import Image
from api_client import ApiTestFailure
from api_test_runtime import load_backend, local_api_as_user


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--sitename', required=True)
    parser.add_argument('--artifact-id', type=UUID, required=True)
    parser.add_argument('--expected-image', type=Path, required=True)
    parser.add_argument('--base-url')
    args = parser.parse_args()
    expected = args.expected_image.read_bytes()
    checksum = hashlib.sha256(expected).hexdigest()
    with local_api_as_user(args.user, base_url=args.base_url) as api:
        with load_backend().pool.connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT a.checksum_sha256,a.size_bytes,a.metadata,s.name '
                        'FROM storage.artifact a JOIN core.site s ON s.id=a.site_id '
                        'WHERE a.id=%s AND a.available '
                        "AND a.artifact_type='calibration_aerialmap'", (args.artifact_id,))
            row = cur.fetchone()
        if not row or row['name'] != args.sitename:
            raise ApiTestFailure('Calibration artifact does not belong to the requested Site')
        response = api.request('GET', f'/api/artifacts/{args.artifact_id}/content')
        api.expect(response, 200)
        if response.content != expected:
            raise ApiTestFailure('HTTP image differs from the explicitly supplied image')
        revised = api.request('GET', f'/api/artifacts/{args.artifact_id}/content?revision={checksum}')
        api.expect(revised, 200)
        if revised.content != expected:
            raise ApiTestFailure('Revision URL does not return the current calibration image')
        if row['checksum_sha256'] != checksum or row['size_bytes'] != len(expected):
            raise ApiTestFailure('Artifact checksum/size does not match the image')
        if row['metadata'].get('road_render') or row['metadata'].get('display_style') == 'sumo_road':
            raise ApiTestFailure('Calibration image still carries semantic-render metadata')
        with Image.open(io.BytesIO(response.content)) as image:
            size = image.size
            image.verify()
        print(json.dumps({'passed': True, 'sha256': checksum, 'size': size,
                          'steps': api.steps}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
