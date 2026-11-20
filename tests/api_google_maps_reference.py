#!/usr/bin/env python3
"""Explicit, one-request Google satellite-reference capability check.

This is not collected by pytest. Coordinates come from a supplied calibration JSON;
it does not infer lane counts or write SSAS data. The key is loaded through the
existing backend config helper and never printed or saved in the report.
"""
from __future__ import annotations
import argparse
import json
import math
import re
from pathlib import Path
import sys
from time import perf_counter

import cv2
import httpx
import numpy as np

from api_client import ApiClient


def geographic_points(value: dict) -> list[tuple[float, float]]:
    points = value.get('geographic_control_points')
    if not isinstance(points, list) or len(points) != 4:
        raise ValueError('calibration JSON requires four geographic_control_points in LT,RT,RB,LB order')
    result = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError('each geographic point must be [latitude,longitude]')
        lat, lon = map(float, point)
        if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError('invalid latitude/longitude')
        result.append((lat, lon))
    return result


def request_reference(client: ApiClient, *, key: str, points: list, size: str, scale: int):
    if client.base_url != 'https://maps.googleapis.com':
        raise ValueError('Google key may only be sent to the official HTTPS Maps API origin')
    started = perf_counter()
    # ApiClient.request is SSAS-/api/-only, so use its owned HTTP transport for
    # the vendor path. Do not put this key-bearing query in the SSAS step log.
    response = client.http.get('/maps/api/staticmap', params={
        'key': key, 'maptype': 'satellite', 'size': size, 'scale': scale,
        'visible': '|'.join(f'{lat},{lon}' for lat, lon in points),
    }, headers={'Accept': 'image/png'})
    report = {'status': response.status_code, 'elapsed_seconds': round(perf_counter()-started, 6),
              'reference_only': True, 'lane_count': None}
    if response.status_code != 200:
        # Print only known diagnostic categories, not a key-bearing URL/body.
        safe_body = response.text.replace(key, '[REDACTED]')
        safe_body = re.sub(r'https?://[^\s<>]+', '[URL]', safe_body)
        safe_body = re.sub(r'<[^>]+>', ' ', safe_body)
        safe_body = ' '.join(safe_body.split())
        report['diagnostic'] = safe_body[:500]
        body = safe_body.lower()
        if 'not authorized' in body or 'not enabled' in body or 'not activated' in body or 'has not been used' in body:
            report['reason'] = 'api_not_enabled_or_not_authorized'
        elif 'referer' in body or 'referrer' in body:
            report['reason'] = 'key_referrer_restriction'
        elif 'billing' in body:
            report['reason'] = 'billing_not_enabled'
        elif 'invalid' in body and 'key' in body:
            report['reason'] = 'invalid_api_key'
        else:
            report['reason'] = 'google_request_rejected'
        return None, report
    if response.headers.get('X-Staticmap-API-Warning'):
        report['reason'] = 'google_map_warning'
        return None, report
    if not response.headers.get('Content-Type','').lower().startswith('image/'):
        report['reason'] = 'response_is_not_an_image'
        return None, report
    image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        report['reason'] = 'image_decode_failed'
        return None, report
    report.update({'width': image.shape[1], 'height': image.shape[0],
                   'reason': 'image_received_not_semantically_verified'})
    # Preserve the returned image bytes, including attribution. This API can
    # return an error image even with HTTP 200; receipt is not lane verification.
    return response.content, report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--calibration-json',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--size',required=True,help='API viewport width x height')
    parser.add_argument('--scale',type=int,choices=(1,2),required=True)
    parser.add_argument('--timeout',type=float,required=True)
    args=parser.parse_args(argv)
    client=None
    try:
        if args.output.exists():
            raise FileExistsError('output already exists')
        if not math.isfinite(args.timeout) or args.timeout<=0:
            raise ValueError('timeout must be positive')
        width,height=map(int,args.size.split('x'))
        if not (1<=width<=640 and 1<=height<=640):
            raise ValueError('size must use standard API dimensions in 1..640')
        points=geographic_points(json.loads(args.calibration_json.read_text()))
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
        from ssas_api.config import _google_maps_key
        key=_google_maps_key()
        if not key:
            raise ValueError('existing Google Maps key is not configured')
        client=ApiClient(args.base_url,timeout=args.timeout)
        content,report=request_reference(client,key=key,points=points,size=args.size,scale=args.scale)
        if content is not None:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            with args.output.open('xb') as stream:
                stream.write(content)
        print(json.dumps(report,ensure_ascii=False))
        return 0 if content is not None else 1
    except httpx.HTTPError as exc:
        print(json.dumps({'status':None,'error':type(exc).__name__,'retried':False}))
        return 2
    except (OSError,ValueError,TypeError,KeyError):
        # Exceptions from config/paths may contain secrets. Emit a setup category.
        print(json.dumps({'status':None,'error':'invalid_or_unavailable_test_inputs','retried':False}))
        return 2
    finally:
        if client is not None:client.close()


if __name__=='__main__':
    raise SystemExit(main())
