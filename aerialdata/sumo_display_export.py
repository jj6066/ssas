#!/usr/bin/env python3
"""Independent, measured-trajectory SUMO display export after the analysis pipeline.

The existing aerial replay is the display contract. Only its background changes.
Network inputs must carry the independent export's calibration and checksum evidence.
No simulation, analysis recalculation or database mutation is performed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID
import xml.etree.ElementTree as ET
import zipfile

import cv2
import numpy as np
import psycopg
from psycopg.rows import dict_row

from aerial_replay import _worker_dsn
from full_analysis import load_pipeline_context
from geocord import estimate_homography
from physical_kinematics import VEHICLE_LENGTH_M_BY_CLASS
from rendersumonetvideo import read_network
from sumotrajectory import VEHICLE_TYPES
from sumo_depart_speed import DEPART_SPEED_NOTE, estimated_depart_speeds
from sumo_runtime import sumo_environment, validate_export_xml
from video_hls import publish_hls_video, _validate_published_playlist


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + '\n')


def write_xml(path: Path, root: ET.Element) -> None:
    ET.indent(root)
    path.write_bytes(ET.tostring(root, encoding='utf-8', xml_declaration=True))


def automatic_network_source(context, rows, output: Path, config_path: Path | None) -> Path:
    """Every new Run builds its own network; no existing Project export is required."""
    from automatic_sumo_network import generate_network
    network = output.parent / 'sumo-network'
    if network.exists():
        image = cv2.imread(str(context.aerialmap))
        if image is None:
            raise ValueError('Cannot read calibration canvas')
        manifest = validate_network_source(network, context, image.shape[1], image.shape[0])
        if manifest['context']['current_run_id'] != str(context.run_id):
            raise ValueError('Cached automatic network belongs to another Run')
        return network
    if config_path is None:
        raise ValueError('Automatic SUMO network requires the deployed road-render configuration')
    return generate_network(context, rows, network, config_path)


def validate_network_source(source: Path, context, width: int, height: int) -> dict:
    """Never borrow another Project's network or accept a stale calibration."""
    manifest = json.loads((source / 'network-export-manifest.json').read_text())
    origin = manifest['context']
    for key in ('project_id', 'calibration_id'):
        if str(origin[key]) != str(getattr(context, key)):
            raise ValueError(f'SUMO network {key} differs from the target Run')
    if (origin['aerial_grid_width'], origin['aerial_grid_height'], origin['grid_meters']) != (
        width, height, context.grid_meters
    ):
        raise ValueError('SUMO network calibration canvas differs from aerial replay')
    for name in ('net.xml', 'geometry-evidence.json'):
        expected = manifest.get('files', {}).get(name)
        if not expected or digest(source / name) != expected:
            raise ValueError(f'SUMO network evidence checksum mismatch: {name}')
    geometry = json.loads((source / 'geometry-evidence.json').read_text())
    points = context.calibration_config
    expected_matrix = estimate_homography(
        [points[key] for key in ('lt', 'rt', 'rb', 'lb')],
        [(0, 0), (width - 1, 0), (width - 1, height - 1), (0, height - 1)],
    )
    if not np.allclose(expected_matrix, geometry['calibration']['homography']):
        raise ValueError('SUMO network homography differs from the current calibration')
    return manifest


def network_canvas(network: Path, *, width: int, height: int, grid_meters: float, evidence_path: Path | None = None):
    """Use the SAME calibration canvas, never fit/center the road into a new viewport."""
    if grid_meters <= 0 or width < 2 or height < 2:
        raise ValueError('Invalid calibrated canvas')
    root = ET.parse(network).getroot()
    location = root.find('location')
    if location is None or 'netOffset' not in location.attrib:
        raise ValueError('SUMO network lacks an explicit coordinate offset')
    offset_x, offset_y = map(float, location.attrib['netOffset'].split(','))
    if not all(math.isfinite(value) for value in (offset_x, offset_y)):
        raise ValueError('Nonfinite network offset')
    for lane in root.findall('./edge/lane'):
        if 'width' not in lane.attrib or float(lane.attrib['width']) <= 0:
            raise ValueError('SUMO lane width must be explicit; no guessed width')
    geometry = read_network(network)
    from sumo_native_display import native_network_canvas
    image = native_network_canvas(network, width=width, height=height,
                                  grid_meters=grid_meters, offset=(offset_x, offset_y),
                                  evidence_path=evidence_path)
    return image, geometry, (offset_x, offset_y)


def fcd_row_problem(row):
    for key in ('physical_time_seconds', 'center_x_m', 'center_y_m', 'safety_heading_rad'):
        if row.get(key) is None or not math.isfinite(row[key]):
            return 'missing_or_nonfinite_' + key
    if row['physical_time_seconds'] < 0:
        return 'negative_physical_time'
    if row['classid'] not in VEHICLE_TYPES:
        return 'unsupported_vehicle_class'
    for key in ('speed_mps', 'acceleration_mps2'):
        if row[key] is not None and not math.isfinite(row[key]):
            return 'nonfinite_' + key
    return None


def export_observations(rows: list[dict], output: Path, *, height_m: float, offset):
    """FCD uses canonical front bumpers; display uses the original raw detection anchor."""
    root = ET.Element('fcd-export')
    tracks: dict[int, list[tuple[int, float, float]]] = {}
    last_time = None
    seen = set()
    excluded = []
    for row in rows:
        # Display all anchors selected by the existing aerial replay, including
        # samples that the physical solver could not qualify for an FCD pose.
        if row['bottom_center_x_m'] is not None and row['bottom_center_y_m'] is not None:
            if not all(math.isfinite(row[key]) for key in ('bottom_center_x_m', 'bottom_center_y_m')):
                raise ValueError('Nonfinite display anchor')
            tracks.setdefault(row['frameid'], []).append(
                (row['flag'], row['bottom_center_x_m'], row['bottom_center_y_m']))
        problem = fcd_row_problem(row)
        if problem:
            excluded.append({'flag': row['flag'], 'frameid': row['frameid'], 'reason': problem})
            continue
        values = [row[key] for key in ('physical_time_seconds', 'center_x_m',
                                      'center_y_m', 'safety_heading_rad')]
        if any(value is None or not math.isfinite(value) for value in values):
            raise ValueError('Incomplete physical time or canonical pose; no substitute')
        t, x, y, heading = values
        if t < 0 or (last_time is not None and t < last_time):
            raise ValueError('Physical timestamps must be ordered and nonnegative')
        if row['classid'] not in VEHICLE_TYPES:
            raise ValueError('Unsupported vehicle class; no substitute')
        identity = (t, row['flag'])
        if identity in seen:
            raise ValueError('Duplicate observed vehicle/timestamp')
        seen.add(identity)
        if t != last_time:
            step = ET.SubElement(root, 'timestep', time=repr(t))
            last_time = t
        half = VEHICLE_LENGTH_M_BY_CLASS[row['classid']] / 2
        attrs = dict(id=str(row['flag']), type=VEHICLE_TYPES[row['classid']],
                     x=repr(x + half * math.cos(heading) + offset[0]),
                     y=repr(height_m - (y + half * math.sin(heading)) + offset[1]),
                     angle=repr((90 + math.degrees(heading)) % 360))
        for field, attr in (('speed_mps', 'speed'), ('acceleration_mps2', 'acceleration')):
            if row[field] is not None:
                if not math.isfinite(row[field]):
                    raise ValueError(f'Nonfinite {field}')
                attrs[attr] = repr(row[field])
        ET.SubElement(step, 'vehicle', **attrs)
    if not seen or not tracks:
        raise ValueError('No measured observations available for SUMO export')
    for observations in tracks.values():
        observations.sort(key=lambda row: row[0])
    write_xml(output / 'observed.fcd.xml', root)
    write_json(output / 'source-observations.json', rows)
    write_json(output / 'fcd-exclusions.json', excluded)
    return tracks


def export_demand(rows, geometry, output: Path, *, height_m: float, offset, speeds=None):
    """Export first-observed single-edge demand; never claim simulated motion is measured."""
    if speeds is None:
        speeds = estimated_depart_speeds(rows)
    first = {}
    samples_by_vehicle = {}
    for row in rows:
        first.setdefault(row['flag'], row)
        samples_by_vehicle.setdefault(row['flag'], []).append(row)
    intervals = np.diff(sorted({row['physical_time_seconds'] for row in rows}))
    if not len(intervals) or np.any(intervals <= 0):
        raise ValueError('Observed physical interval is required for flow demand')
    observation_interval = float(np.median(intervals))
    routes, flows = ET.Element('routes'), ET.Element('routes')
    for root in (routes, flows):
        for cls in sorted({row['classid'] for row in rows}):
            ET.SubElement(root, 'vType', id=VEHICLE_TYPES[cls], vClass=VEHICLE_TYPES[cls],
                          length=str(VEHICLE_LENGTH_M_BY_CLASS[cls]))
        for edge_id in sorted({lane.edge_id for lane in geometry.lanes}):
            ET.SubElement(root, 'route', id='route_' + edge_id, edges=edge_id)
    assignments = []
    for vehicle, row in first.items():
        heading = row['safety_heading_rad']
        half = VEHICLE_LENGTH_M_BY_CLASS[row['classid']] / 2
        point = np.array([row['center_x_m'] + half * math.cos(heading) + offset[0],
                          height_m - row['center_y_m'] - half * math.sin(heading) + offset[1]])
        motion = np.array([math.cos(heading), -math.sin(heading)])
        samples = samples_by_vehicle[vehicle]
        displacement = np.array([samples[-1]['center_x_m']-row['center_x_m'],
                                 row['center_y_m']-samples[-1]['center_y_m']])
        if np.linalg.norm(displacement) > 0:
            motion = displacement / np.linalg.norm(displacement)
        candidates = []
        for lane in geometry.lanes:
            distance_along = 0.0
            for start, end in zip(lane.shape, lane.shape[1:]):
                start, end = np.asarray(start), np.asarray(end)
                delta = end - start
                length = float(np.linalg.norm(delta))
                if length == 0:
                    continue
                fraction = float(np.clip(np.dot(point - start, delta) / length**2, 0, 1))
                candidates.append((bool(np.dot(delta, motion) <= 0),
                                   float(np.linalg.norm(point - start - fraction * delta)),
                                   lane.lane_id, lane.edge_id, distance_along + fraction * length))
                distance_along += length
        if not candidates:
            raise ValueError(f'No usable network lane for vehicle {vehicle}')
        opposed, distance, lane_id, edge_id, position = min(candidates)
        assignments.append({'vehicle_id':vehicle, 'lane_id':lane_id, 'distance_m':distance,
                            'direction_compatible':not opposed,
                            'semantics':'simulation demand assignment only; measured coordinates unchanged'})
        attrs = dict(type=VEHICLE_TYPES[row['classid']], route='route_' + edge_id,
                     departLane=lane_id.rsplit('_', 1)[-1], departPos=repr(position),
                     departSpeed=repr(speeds[vehicle]))
        ET.SubElement(routes, 'vehicle', id=str(vehicle),
                      depart=repr(row['physical_time_seconds']), **attrs)
        ET.SubElement(flows, 'flow', id='flow_' + str(vehicle),
                      begin=repr(row['physical_time_seconds']),
                      end=repr(row['physical_time_seconds'] + observation_interval), number='1', **attrs)
    write_xml(output / 'routes.rou.xml', routes)
    write_xml(output / 'flows.rou.xml', flows)
    write_json(output / 'demand-assignments.json', assignments)
    for demand, name in (('routes.rou.xml', 'simulation.sumocfg'), ('flows.rou.xml', 'flows.sumocfg')):
        config = ET.Element('configuration')
        inputs = ET.SubElement(config, 'input')
        ET.SubElement(inputs, 'net-file', value='net.xml')
        ET.SubElement(inputs, 'route-files', value=demand)
        write_xml(output / name, config)


def build_export(context, rows, traffic, source: Path, output: Path, playlist: Path, *, speeds=None) -> dict:
    if output.exists() or playlist.parent.exists():
        raise FileExistsError('SUMO output already exists; refusing to overwrite published media')
    if speeds is None:
        speeds = estimated_depart_speeds(rows)
    sumo, sumo_env = sumo_environment()
    aerial = cv2.imread(str(context.aerialmap))
    if aerial is None:
        raise ValueError('Cannot read original aerial canvas')
    height, width = aerial.shape[:2]
    if width % 2 or height % 2:
        raise ValueError('HLS requires the existing aerial canvas to have even dimensions')
    source_manifest = validate_network_source(source, context, width, height)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.sumo-export-', dir=output.parent) as directory:
        staging = Path(directory)
        for name in ('net.xml', 'geometry-evidence.json'):
            shutil.copy2(source / name, staging / name)
        shutil.copy2(source / 'network-export-manifest.json', staging / 'network-source-manifest.json')
        for name in ('source-image.png', 'road-mask.png', 'marking-mask.png', 'nodes.nod.xml', 'edges.edg.xml'):
            expected = source_manifest.get('files', {}).get(name)
            if expected:
                if digest(source / name) != expected:
                    raise ValueError(f'Network evidence checksum mismatch: {name}')
                shutil.copy2(source / name, staging / name)
        canvas, geometry, offset = network_canvas(staging / 'net.xml', width=width,
                                                height=height, grid_meters=context.grid_meters,
                                                evidence_path=staging / 'native-render.json')
        if not cv2.imwrite(str(staging / 'network.png'), canvas):
            raise RuntimeError('Failed to save SUMO network canvas')
        tracks = export_observations(rows, staging, height_m=(height - 1) * context.grid_meters,
                                     offset=offset)
        if any(frame < 0 or frame >= context.frame_count for frame in tracks):
            raise ValueError('Observation frames fall outside source video')
        fcd_rows = [row for row in rows if fcd_row_problem(row) is None]
        export_demand(fcd_rows, geometry, staging, height_m=(height - 1) * context.grid_meters,
                      offset=offset, speeds=speeds)
        validate_export_xml(staging, sumo_env)
        for name in ('simulation.sumocfg', 'flows.sumocfg'):
            completed = subprocess.run([
                sumo, '-c', str(staging / name), '--end', '0',
                '--xml-validation', 'always', '--no-step-log', 'true',
            ], capture_output=True, text=True, env=sumo_env)
            if completed.returncode:
                raise ValueError(f'SUMO rejected {name}: {completed.stderr.strip()}')
        write_json(staging / 'existing-traffic.json', traffic)
        from sumo_native_display import render_emoji_replay
        render_emoji_replay(
            staging / 'network.png', staging / 'sumo-replay.mp4', rows,
            grid_meters=context.grid_meters, fps=context.fps, frame_count=context.frame_count,
            car_icon=context.case_root.parent / 'car.png',
            motorcycle_icon=context.case_root.parent / 'motorcycle.png',
        )
        hls = staging / 'hls' / 'index.m3u8'
        publish_hls_video(staging / 'sumo-replay.mp4', hls)
        _validate_published_playlist(hls)
        probe = json.loads(subprocess.check_output([
            'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_frames',
            '-show_entries', 'stream=width,height,r_frame_rate,nb_read_frames',
            '-of', 'json', str(hls),
        ], text=True))['streams'][0]
        from fractions import Fraction
        if (int(probe['width']), int(probe['height']), int(probe['nb_read_frames'])) != (
            width, height, context.frame_count
        ) or not math.isclose(float(Fraction(probe['r_frame_rate'])), context.fps):
            raise ValueError('Encoded HLS dimensions/frame count/FPS differ from aerial replay')
        result = {
            'run_id': str(context.run_id), 'project_id': str(context.project_id),
            'calibration_id': str(context.calibration_id), 'variant': 'sumo',
            'paired_variant': 'aerial', 'fps': context.fps, 'frame_count': context.frame_count,
            'width': width, 'height': height, 'grid_meters': context.grid_meters,
            'coordinate_source': 'tracking.carlist.bottom_center_x_m/bottom_center_y_m',
            'fcd_coordinate_source': 'canonical pose converted to SUMO front bumper',
            'renderer': 'native SUMO GUI standard scheme, mapped to calibrated canvas',
            'vehicle_style': 'existing car/motorcycle emoji; red ID, white text and border',
            'network_source_run_id': source_manifest['context']['current_run_id'],
            'observations': len(rows), 'vehicles': len({r['flag'] for r in rows}),
            'fcd_observations': len(fcd_rows), 'fcd_excluded_observations': len(rows)-len(fcd_rows),
            'hls_verification': probe,
            'limitations': source_manifest.get('limitations', []) + [
                'HLS replays measured anchors, not SUMO-simulated movement.',
                'FCD omits unqualified physical poses with explicit fcd-exclusions.json; HLS retains their measured anchors.',
                DEPART_SPEED_NOTE,
                'Routes/flows describe first-observed single-edge demand, not detector counts.',
                'Road image is rendered by native SUMO GUI standard scheme; edit handles are not included.',
            ],
            'files': {p.relative_to(staging).as_posix(): digest(p)
                      for p in staging.rglob('*') if p.is_file()},
        }
        write_json(staging / 'display-manifest.json', result)
        with zipfile.ZipFile(staging / 'sumo-export.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(staging.iterdir()):
                if path.is_file() and path.suffix not in ('.mp4', '.zip'):
                    archive.write(path, path.name)
        result['bundle_sha256'] = digest(staging / 'sumo-export.zip')
        write_json(staging / 'display-manifest.json', result)
        # All generation and validation completes before either target becomes visible.
        playlist.parent.parent.mkdir(parents=True, exist_ok=True)
        # Data and nginx HLS roots may be on different filesystems. Stage beside
        # the HLS destination before an atomic rename; no existing paths are replaced.
        with tempfile.TemporaryDirectory(prefix='.sumo-hls-', dir=playlist.parent.parent) as hls_temp:
            staged_hls = Path(hls_temp) / 'ready'
            shutil.copytree(staging / 'hls', staged_hls)
            _validate_published_playlist(staged_hls / 'index.m3u8')
            shutil.rmtree(staging / 'hls')
            staged_hls.rename(playlist.parent)
            try:
                staging.rename(output)
            except BaseException:
                shutil.rmtree(playlist.parent)
                raise
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', type=UUID, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--playlist', type=Path, required=True)
    parser.add_argument('--network-export', type=Path,
                        help='Optional explicit verified network; default builds from this video automatically')
    parser.add_argument('--road-render-config', type=Path,
                        help='Automatic recognition config; otherwise SSAS_ROAD_RENDER_CONFIG')
    args = parser.parse_args(argv)
    # Fail before model inference or network generation when runtime data is absent.
    sumo_environment()
    from sumo_native_display import native_runtime
    native_runtime()
    dsn, password = _worker_dsn()
    with psycopg.connect(dsn, row_factory=dict_row, **({'password': password} if password else {})) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        context = load_pipeline_context(conn, args.run_id, analysis_root=Path(__file__).parent)
        rows = conn.execute('''SELECT flag,frameid,classid,physical_time_seconds,
            bottom_center_x_m,bottom_center_y_m,center_x_m,center_y_m,safety_heading_rad,
            speed_mps,acceleration_mps2 FROM tracking.carlist
            WHERE run_id=%s AND flag>=0 AND classid IS NOT NULL
            ORDER BY physical_time_seconds,flag''', (args.run_id,)).fetchall()
        traffic = {}
        from psycopg import sql
        for table in ('traffic_analysis_run', 'vehicle_operation_summary',
                      'traffic_interval_summary', 'traffic_line_crossing'):
            if table in ('traffic_interval_summary', 'traffic_line_crossing'):
                query = sql.SQL('SELECT t.* FROM analysis.{} t JOIN analysis.traffic_analysis_run r '
                                'ON r.id=t.traffic_analysis_run_id WHERE r.run_id=%s').format(sql.Identifier(table))
            else:
                query = sql.SQL('SELECT * FROM analysis.{} WHERE run_id=%s').format(sql.Identifier(table))
            traffic[table] = conn.execute(query, (args.run_id,)).fetchall()
    speeds = estimated_depart_speeds(rows)
    configured = args.road_render_config or os.environ.get('SSAS_ROAD_RENDER_CONFIG')
    source = args.network_export or automatic_network_source(
        context, rows, args.output.resolve(), Path(configured) if configured else None)
    result = build_export(context, rows, traffic, source, args.output.resolve(), args.playlist.resolve(), speeds=speeds)
    print(json.dumps({key: value for key, value in result.items() if key != 'files'}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
