"""Prepare version-neutral Vissim inputs; no native compatibility claim or DB writes.

Reads one checksummed SUMO export from the same Run. Network conversion uses
installed netconvert; observations remain independent of simulation demand.
Native INPX creation and exact external-control replay require target SDK QA.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID
import xml.etree.ElementTree as ET
import zipfile

from physical_kinematics import VEHICLE_LENGTH_M_BY_CLASS

BUNDLES = {
    'simulation-inputs.zip': 'vissim_simulation_bundle',
    'replay-inputs.zip': 'vissim_replay_bundle',
}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def read_json(path):
    def invalid(value):
        raise ValueError(f'Nonfinite JSON value: {value}')
    return json.loads(path.read_text(), parse_constant=invalid)


def source_files(source, run_id):
    manifest = read_json(source / 'display-manifest.json')
    if manifest.get('run_id') != str(run_id) or manifest.get('variant') != 'sumo':
        raise ValueError('Source manifest belongs to a different Run or variant')
    for name in ('project_id', 'calibration_id'):
        UUID(manifest[name])
    names = ('net.xml', 'source-observations.json', 'routes.rou.xml',
             'demand-assignments.json', 'existing-traffic.json')
    for name in names:
        path = source / name
        if path.is_symlink() or digest(path) != manifest['files'].get(name):
            raise ValueError(f'Source checksum mismatch: {name}')
    return manifest, names


def observations(rows, *, height_m, offset, frame_count):
    samples, excluded, seen = [], [], set()
    last_time = -math.inf
    for row in rows:
        identity = {'vehicle_id': row['flag'], 'frameid': row['frameid']}
        if not isinstance(row['frameid'], int) or not 0 <= row['frameid'] < frame_count:
            raise ValueError('Observed frame lies outside source video')
        required = ('physical_time_seconds', 'center_x_m', 'center_y_m', 'safety_heading_rad')
        missing = [key for key in required if row.get(key) is None]
        if missing:
            excluded.append({**identity, 'reason': 'missing_' + ','.join(missing)})
            continue
        if any(not math.isfinite(row[key]) for key in required):
            raise ValueError('Nonfinite pose or time')
        t = row['physical_time_seconds']
        key = (row['flag'], t)
        if t < 0 or t < last_time or key in seen:
            raise ValueError('Unordered, negative or duplicate vehicle timestamp')
        seen.add(key)
        last_time = t
        length = VEHICLE_LENGTH_M_BY_CLASS.get(row['classid'])
        if length is None:
            excluded.append({**identity, 'reason': 'unsupported_vehicle_class'})
            continue
        # Match the source net.xml local coordinates, preserving its netOffset.
        x = row['center_x_m'] + offset[0]
        y = height_m - row['center_y_m'] + offset[1]
        heading = -row['safety_heading_rad']
        dx, dy = length / 2 * math.cos(heading), length / 2 * math.sin(heading)
        speed, acceleration = row.get('speed_mps'), row.get('acceleration_mps2')
        if any(v is not None and not math.isfinite(v) for v in (speed, acceleration)):
            raise ValueError('Nonfinite speed or acceleration')
        samples.append({**identity, 'classid': row['classid'], 'time_seconds': t,
                        'center_x_m': x, 'center_y_m': y, 'heading_rad': heading,
                        'front_x_m': x + dx, 'front_y_m': y + dy,
                        'rear_x_m': x - dx, 'rear_y_m': y - dy,
                        'length_m': length, 'speed_mps': speed,
                        'acceleration_mps2': acceleration})
    if not samples:
        raise ValueError('No valid measured poses; cannot prepare replay')
    return samples, excluded


def prepare(source: Path, output: Path, *, run_id: UUID, netconvert: str):
    source, output = source.resolve(), output.resolve()
    if output.exists():
        raise FileExistsError('Output exists; no overwrite of published or prior inputs')
    manifest, names = source_files(source, run_id)
    height, scale = manifest['height'], manifest['grid_meters']
    if not isinstance(height, int) or height < 2 or not math.isfinite(scale) or scale <= 0:
        raise ValueError('Invalid calibrated canvas')
    net = ET.parse(source / 'net.xml').getroot()
    location = net.find('location')
    if location is None:
        raise ValueError('Source network has no explicit coordinate location')
    offset = tuple(map(float, location.attrib['netOffset'].split(',')))
    if len(offset) != 2 or not all(map(math.isfinite, offset)):
        raise ValueError('Invalid source network offset')
    rows = read_json(source / 'source-observations.json')
    samples, excluded = observations(rows, height_m=(height - 1) * scale,
                                     offset=offset, frame_count=manifest['frame_count'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.vissim-inputs-', dir=output.parent) as tmp:
        staging = Path(tmp)
        for name in names:
            shutil.copy2(source / name, staging / name)
            if digest(staging / name) != manifest['files'][name]:
                raise ValueError('Source changed while copying')
        shutil.copy2(source / 'display-manifest.json', staging / 'source-manifest.json')
        # Disable automatic normalization; no case-specific coordinate shift.
        conversion = subprocess.run([netconvert, '--sumo-net-file', str(staging / 'net.xml'),
                                     '--opendrive-output', str(staging / 'network.xodr'),
                                     '--offset.disable-normalization', 'true'],
                                    capture_output=True, text=True, timeout=120)
        (staging / 'netconvert.log').write_text(conversion.stdout + conversion.stderr)
        if conversion.returncode:
            raise RuntimeError('OpenDRIVE conversion failed: ' + conversion.stderr.strip())
        xodr = ET.parse(staging / 'network.xodr').getroot()
        header = xodr.find('header')
        # PTV documents OpenDRIVE <= 1.4 for Vissim 2020. Do not relabel newer XML.
        if xodr.tag != 'OpenDRIVE' or header is None or (
            header.get('revMajor'), header.get('revMinor')
        ) != ('1', '4'):
            raise ValueError('Converter did not generate OpenDRIVE 1.4; no version relabeling')
        if not xodr.findall('road'):
            raise ValueError('Converted network has no roads')
        with (staging / 'observations.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(samples[0]))
            writer.writeheader()
            writer.writerows(samples)
        write_json(staging / 'excluded-observations.json', excluded)
        (staging / 'README.txt').write_text(
            'PREPARATION ONLY: native Vissim import and replay are not yet validated.\n'
            'network.xodr: OpenDRIVE 1.4 road input. Import in Vissim, inspect, save INPX.\n'
            'Vissim does not import demand/speed limits/signals from this road file.\n'
            'routes.rou.xml is SUMO demand evidence, NOT a Vissim route file.\n'
            'Its demand describes first-observed entries, not detector traffic counts.\n'
            'observations.csv preserves observed physical times (no interpolation or snapping).\n'
            'Empty speed/acceleration remains missing; excluded poses are listed separately.\n'
            'XY uses source net.xml coordinates; radians are CCW from +X. Lengths are\n'
            'existing SSAS class-based calculation lengths, not new per-car measurements.\n'
            'No vehicle width is inferred. Raw observations and source evidence are included.\n'
            'Need version-specific COM demand importer and external-control SDK adapter,\n'
            'plus Windows Vissim 2020-2024 testing before production publication.\n')
        report = {
            'run_id': str(run_id), 'project_id': manifest['project_id'],
            'calibration_id': manifest['calibration_id'],
            'status': 'prepared_not_native_validated', 'target_versions': list(range(2020, 2025)),
            'native_validation': {str(year): 'not_run' for year in range(2020, 2025)},
            'source_manifest_sha256': digest(source / 'display-manifest.json'),
            'coordinate_transform': {'height_m': (height - 1) * scale, 'net_offset': offset,
                                     'x': 'center_x_m + offset_x',
                                     'y': 'height_m - center_y_m + offset_y'},
            'time_origin_shift_seconds': 0, 'interpolation': 'none', 'lane_snapping': False,
            'source_observations': len(rows), 'exported_observations': len(samples),
            'excluded_observations': len(excluded),
            'vehicle_length_source': 'physical_kinematics.VEHICLE_LENGTH_M_BY_CLASS',
            'source_limitations': manifest.get('limitations', []),
            'files': {p.name: digest(p) for p in staging.iterdir() if p.is_file()},
        }
        write_json(staging / 'manifest.json', report)
        common = ('README.txt', 'manifest.json', 'source-manifest.json', 'net.xml', 'network.xodr')
        bundles = {
            'simulation-inputs.zip': common + ('routes.rou.xml', 'demand-assignments.json',
                                                'existing-traffic.json', 'netconvert.log'),
            'replay-inputs.zip': common + ('observations.csv', 'source-observations.json',
                                          'excluded-observations.json'),
        }
        for filename, members in bundles.items():
            with zipfile.ZipFile(staging / filename, 'w', zipfile.ZIP_DEFLATED) as archive:
                for name in members:
                    if name == 'manifest.json':
                        archive.writestr(name, json.dumps({**report, 'files': {
                            member: digest(staging / member) for member in members
                            if member != 'manifest.json'
                        }}, ensure_ascii=False, indent=2, allow_nan=False))
                    else:
                        archive.write(staging / name, name)
        report['bundles'] = {name: digest(staging / name) for name in BUNDLES}
        write_json(staging / 'manifest.json', report)
        staging.rename(output)
    return report


def verify_export(output, *, run_id, project_id, calibration_id, source):
    """Validate the complete set before registering any downloadable artifact."""
    report = read_json(output / 'manifest.json')
    for key, expected in (('run_id', run_id), ('project_id', project_id),
                          ('calibration_id', calibration_id)):
        if report.get(key) != str(expected):
            raise ValueError(f'VISSIM export has a different {key}')
    if report.get('status') != 'prepared_not_native_validated':
        raise ValueError('Unexpected VISSIM validation status')
    if report.get('native_validation') != {str(y): 'not_run' for y in range(2020, 2025)}:
        raise ValueError('VISSIM native validation must not be claimed without evidence')
    source_files(source, run_id)
    if digest(source / 'display-manifest.json') != report['source_manifest_sha256']:
        raise ValueError('VISSIM source manifest changed')
    def member_path(name):
        if Path(name).name != name or name in ('', '.', '..'):
            raise ValueError('Unsafe VISSIM manifest path')
        path = output / name
        if path.is_symlink():
            raise ValueError('Symlink in VISSIM export')
        return path
    if set(report.get('bundles', {})) != set(BUNDLES):
        raise ValueError('VISSIM export missing a required bundle')
    for name, expected in {**report['files'], **report['bundles']}.items():
        if digest(member_path(name)) != expected:
            raise ValueError(f'VISSIM checksum mismatch: {name}')
    for name in BUNDLES:
        with zipfile.ZipFile(output / name) as archive:
            listed = archive.namelist()
            if len(listed) != len(set(listed)):
                raise ValueError('Duplicate ZIP member')
            bundled = json.loads(archive.read('manifest.json'))
            for key in ('run_id', 'project_id', 'calibration_id', 'status', 'native_validation'):
                if bundled.get(key) != report[key]:
                    raise ValueError('ZIP manifest lineage or validation mismatch')
            if set(listed) != set(bundled['files']) | {'manifest.json'}:
                raise ValueError('ZIP member list mismatch')
            for member, expected in bundled['files'].items():
                member_path(member)
                if hashlib.sha256(archive.read(member)).hexdigest() != expected:
                    raise ValueError('ZIP content checksum mismatch')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True, type=UUID)
    parser.add_argument('--sumo-export', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--netconvert', default=shutil.which('netconvert'))
    args = parser.parse_args()
    if not args.netconvert:
        parser.error('netconvert must be installed or supplied explicitly')
    report = prepare(args.sumo_export, args.output, run_id=args.run_id, netconvert=args.netconvert)
    print(json.dumps({k: v for k, v in report.items() if k != 'files'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
