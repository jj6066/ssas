"""Read complete OSM road ways from an atomically published local SQLite index."""
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

from shapely.geometry import LineString, box

SCHEMA_VERSION = '1'


def query_roads(database, bbox):
    """bbox is south, west, north, east. No network fallback or mutable cache."""
    if not database:
        raise RuntimeError('尚未設定本地 OSM 資料庫，請設定 MAP2SVG_OSM_DB 或 --osm-db。')
    if len(bbox) != 4 or not all(math.isfinite(v) for v in bbox):
        raise ValueError('OSM 查詢範圍無效')
    south, west, north, east = bbox
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError('OSM 查詢範圍無效')
    path = Path(database).expanduser().resolve()
    if not path.is_file():
        raise RuntimeError('本地 OSM 資料庫不存在，請先下載並匯入資料。')
    window = box(west, south, east, north)
    nodes, ways = {}, []
    try:
        # One connection per query also picks up an atomic data refresh immediately.
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
            metadata = dict(connection.execute('SELECT key, value FROM metadata WHERE key IN (?, ?)', ('schema_version', 'complete')))
            if metadata.get('schema_version') != SCHEMA_VERSION or metadata.get('complete') != 'true':
                raise RuntimeError('本地 OSM 資料庫未完成匯入或版本不相容。')
            rows = connection.execute('''
                SELECT w.payload FROM way_bounds b JOIN ways w ON w.id=b.id
                WHERE b.west <= ? AND b.east >= ? AND b.south <= ? AND b.north >= ?
                ORDER BY w.id
            ''', (east, west, north, south))
            for (payload,) in rows:
                item = json.loads(payload)
                way = item['way']
                line = LineString([(p['lon'], p['lat']) for p in way['geometry']])
                if not line.intersects(window):
                    continue
                ways.append(way)
                for node in item['nodes']:
                    nodes[node['id']] = node
    except (sqlite3.Error, ValueError, KeyError) as exc:
        raise RuntimeError('本地 OSM 資料庫讀取失敗，請檢查或重新匯入資料。') from exc
    return list(nodes.values()) + ways


def query_features(database,bbox):
    s,w,n,e=bbox
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        return [json.loads(row[0]) for row in db.execute('SELECT f.payload FROM bounds b JOIN features f ON f.id=b.id WHERE b.west<=? AND b.east>=? AND b.south<=? AND b.north>=?',(e,w,n,s))]
