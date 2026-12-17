"""Manual HTTP smoke test for the standalone map2svg deployment."""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from api_client import ApiClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--payload-file', type=Path,
                        help='Generation settings JSON. Omit to use server defaults.')
    args = parser.parse_args()
    payload = json.loads(args.payload_file.read_text()) if args.payload_file else {}
    client = ApiClient(args.base_url, timeout=180)
    try:
        page = client.http.get('/')
        client.expect(page, 200)
        assert '路口交通工程示意圖' in page.text
        response = client.request('POST', '/api/intersection/generate?format=json', payload=payload)
        client.expect(response, 200)
        result = client.json(response)
        assert ET.fromstring(result['svg']).tag.endswith('svg')
        assert ET.fromstring(result['net_xml']).tag == 'net'
        assert result['roads']
        print(f"PASS homepage, SVG and SUMO XML, {len(result['roads'])} roads")
    finally:
        client.close()


if __name__ == '__main__':
    main()
