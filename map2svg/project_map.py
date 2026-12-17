"""One offline render per request. No web server, credentials or remote fallback."""
import json
import math
import sys

from map2svg import Point, Polygon, build_network, fetch_osm, numeric, render_svg, settings


def render(data):
    params = dict(lat=data['latitude'], lon=data['longitude'], radius_m=data['minimum_radius_m'])
    cfg = settings(params)
    warnings = ['道路與車道線由本地 OpenStreetMap 和 SUMO 推估，缺漏標線未經實測。'
                '僅顯示地面道路，橋梁、隧道及高架道路可能缺漏。']
    cfg.update(radius_m=params['radius_m'])
    if data['corners'] is None:
        warnings.append('此地點尚無可用的共用校正，未繪製觀測區。')
    else:
        cfg = observation_settings(params, cfg, data['corners'], warnings)
    cfg.update(title=data['site_name'] if 'site_name' in data else data['project_name'],
               calibration_source='地點共用校正地理點' if 'site_name' in data else '專案校正地理點',
               observation_warnings=warnings)
    network = build_network(fetch_osm(cfg['bbox']), cfg)
    svg = render_svg(network, cfg)
    return dict(svg=svg, warnings=network['warnings'])


def observation_settings(params, cfg, corners, warnings):
    points = []
    for corner in corners:
        lon = numeric(corner[0], '校正經度', -180, 180)
        lat = numeric(corner[1], '校正緯度', -90, 90)
        points.append(Point(cfg['project'](lon, lat)))
    if len(points) != 4 or any(not math.isfinite(v) for p in points for v in p.coords[0]):
        raise ValueError('校正地理點不完整或無法投影。')
    area = Polygon(points)
    if (len(set(p.coords[0] for p in points)) != 4 or not area.is_valid
            or len(area.convex_hull.exterior.coords) != len(points) + 1
            or not area.equals(area.convex_hull)):
        raise ValueError('校正四角重合、交叉或無法形成有效觀測區。')
    extent = max(abs(v) for v in area.bounds)
    radius = max(params['radius_m'], math.floor(extent) + 1)
    warnings.append('藍框為校正四角所界定的觀測區，與圖資可能存在位置偏差。')
    # Keep the projection origin, horizontal extent and zoom. Shift the
    # query and viewport together, never the calibrated outline alone.
    center_y = (area.bounds[1] + area.bounds[3]) / 2
    try:
        cfg = settings(dict(params, radius_m=radius), center_y_m=center_y)
    except ValueError as exc:
        raise ValueError('觀測區超出本地產圖範圍，請核對地點經緯度與校正四角。') from exc
    if radius > params['radius_m']:
        warnings.append(f'為涵蓋完整觀測區，地圖已向四周擴大至 {radius} 公尺。')
    cfg.update(observation=points, radius_m=radius)
    return cfg


if __name__ == '__main__':
    try:
        result = render(json.load(sys.stdin))
    except ValueError as exc:
        result = dict(error=str(exc))
    except TimeoutError:
        result = dict(timeout=True)
    except LookupError:
        result = dict(error='此地點範圍缺少可繪製的本地 OSM 地面路網。')
    print(json.dumps(result, ensure_ascii=False))
