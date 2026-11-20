import httpx
import pytest

from api_client import ApiClient
from api_google_maps_reference import geographic_points, request_reference


def test_four_calibration_points_required():
    with pytest.raises(ValueError):
        geographic_points({'geographic_control_points': [[0,0]]})
    with pytest.raises(ValueError):
        geographic_points({'geographic_control_points': [[91,0]]*4})


def test_key_is_only_sent_to_official_google_origin():
    client = ApiClient('https://invalid.example')
    try:
        with pytest.raises(ValueError,match='official'):
            request_reference(client,key='private-fixture',points=[],size='640x640',scale=2)
    finally:
        client.close()


def test_disabled_api_is_reported_without_secret_or_retry():
    requests=[]
    def handler(request):
        requests.append(request)
        return httpx.Response(403,text='This API is not activated. private-fixture https://example.test/?key=private-fixture')
    client=ApiClient('https://maps.googleapis.com',transport=httpx.MockTransport(handler))
    try:
        content,report=request_reference(client,key='private-fixture',points=[(1,2)]*4,size='640x640',scale=2)
    finally:
        client.close()
    assert content is None
    assert report['reason']=='api_not_enabled_or_not_authorized'
    assert report['lane_count'] is None
    assert 'private-fixture' not in str(report)
    assert 'https://' not in report['diagnostic']
    assert len(requests)==1


def test_warning_image_is_not_accepted_as_reference():
    client=ApiClient('https://maps.googleapis.com',transport=httpx.MockTransport(
        lambda request:httpx.Response(200,headers={'X-Staticmap-API-Warning':'fixture warning'})))
    try:
        content,report=request_reference(client,key='private-fixture',points=[],size='640x640',scale=2)
    finally:
        client.close()
    assert content is None
    assert report['reason']=='google_map_warning'
    assert report['lane_count'] is None
