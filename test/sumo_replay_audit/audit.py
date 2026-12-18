"""Read-only source capture and isolated native SUMO replay measurements.

No policy verdicts, API jobs, source writes, or safety metric calculations.
All case identifiers, engine controls and interpolation choices are CLI inputs.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'backend')]
from api_test_runtime import running_api_environment
from ssas_api.sumo.common import RUN, directory, signature, file_hash, source_file
import psycopg
from psycopg import sql
from psycopg.rows import dict_row


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False) + '\n')


def database_signatures(db, rid):
    result = {}
    for schema, table in [('tracking','carlist'),('analysis','ttc_analysis_run'),
                          ('analysis','fhwa_ttc_sample'),('analysis','conflict_event'),
                          ('analysis','conflict_participant'),('analysis','pet_analysis_run'),
                          ('analysis','conflict_pet_result'),('simulation','experiment')]:
        query = sql.SQL('''SELECT count(*) AS rows,encode(sha256(convert_to(
          coalesce(string_agg(payload,E'\\n' ORDER BY payload),''),'UTF8')),'hex') AS sha256
          FROM (SELECT row_to_json(t)::text AS payload FROM {}.{} t WHERE run_id=%s) q''').format(
              sql.Identifier(schema),sql.Identifier(table))
        result[schema+'.'+table] = db.execute(query,(rid,)).fetchone()
    return result


def capture(args, out):
    with psycopg.connect(running_api_environment()['SSAS_DATABASE_DSN'], row_factory=dict_row) as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        run = db.execute(RUN + ' WHERE r.id=%s', (args.run_id,)).fetchone()
        root, base = directory(db, run)
        experiment = db.execute('SELECT * FROM simulation.experiment WHERE simulation_id=%s AND run_id=%s',
                                (args.simulation_id, args.run_id)).fetchone()
        if not experiment:
            raise ValueError('Experiment does not belong to requested Run')
        artifact = db.execute('SELECT * FROM storage.artifact WHERE id=%s',
                              (experiment['source']['artifact_id'],)).fetchone()
        bundle = source_file(db, run, artifact)
        with ZipFile(bundle) as z:
            for name in ('net.xml', 'routes.rou.xml', 'flows.rou.xml', 'display-manifest.json'):
                (out / name).write_bytes(z.read(name))
        artifact_rows = db.execute('SELECT artifact_type,relative_path FROM storage.artifact WHERE run_id=%s AND available',
                                   (args.run_id,)).fetchall()
        protected = {str(bundle): file_hash(bundle)}
        metric_summaries = {}
        for a in artifact_rows:
            if a['artifact_type'] not in ('safety_analysis_input', 'safety_analysis_result'):
                continue
            p = root / a['relative_path']
            protected[str(p)] = file_hash(p)
            if p.name == 'summary.json' and p.parent.name in ('ttc', 'pet'):
                metric_summaries[p.parent.name] = json.loads(p.read_text())
        observations = db.execute('''SELECT flag,frameid,classid,physical_time_seconds,
          center_x_m,center_y_m,safety_heading_rad,speed_mps FROM tracking.carlist
          WHERE run_id=%s AND flag=ANY(%s) ORDER BY flag,physical_time_seconds,frameid''',
                                  (args.run_id, args.vehicle_ids)).fetchall()
        if set(r['flag'] for r in observations) != set(args.vehicle_ids):
            raise ValueError('Requested vehicle missing')
        details = db.execute('SELECT vehicle_id,detail FROM simulation.vehicle WHERE simulation_id=%s AND vehicle_id=ANY(%s)',
                             (args.simulation_id, args.vehicle_ids)).fetchall()
        # Copy only the selected vehicles from the existing free simulation FCD.
        old = defaultdict(list)
        fcd = next(root / a['relative_path'] for a in artifact_rows if a['artifact_type'] == 'simulation_fcd'
                   and args.simulation_id in a['relative_path'])
        mapping = {d['detail']['sumo_vehicle_id']: str(d['vehicle_id']) for d in details}
        for _, step in ET.iterparse(fcd):
            if step.tag != 'timestep':
                continue
            for v in step:
                if v.get('id') in mapping:
                    old[mapping[v.get('id')]].append(dict(time_s=float(step.get('time')), **v.attrib))
            step.clear()
        before = {'observations': signature(db, args.run_id), 'files': protected,
                  'database': database_signatures(db,args.run_id)}
        source = dict(run=run, experiment={k: experiment[k] for k in
                      ('simulation_id', 'parameters', 'policy', 'source', 'runtime')},
                      observations=observations, free_simulation=details,
                      free_fcd=dict(old), metric_summaries=metric_summaries, protected_before=before)
        write(out / 'source.json', source)
        return source


def protection(args, source):
    with psycopg.connect(running_api_environment()['SSAS_DATABASE_DSN'], row_factory=dict_row) as db:
        db.execute('SET TRANSACTION READ ONLY')
        after = dict(observations=signature(db, args.run_id),database=database_signatures(db,args.run_id),
                     files={p: file_hash(Path(p)) for p in source['protected_before']['files']})
    return dict(before=source['protected_before'], after=after,
                source_changed=after != source['protected_before'])


def interpolate(rows, times, t):
    i = bisect_left(times, t)
    if i < len(rows) and times[i] == t:
        return rows[i]
    if i == 0 or i == len(rows):
        return None
    a, b = rows[i-1], rows[i]
    if b['frameid'] != a['frameid'] + 1:
        return None  # never bridge a missing observation frame
    f = (t-times[i-1]) / (times[i]-times[i-1])
    result = dict(a, physical_time_seconds=t)
    for k in ('center_x_m', 'center_y_m', 'speed_mps'):
        result[k] = None if a[k] is None or b[k] is None else a[k] + f*(b[k]-a[k])
    result['safety_heading_rad'] = a['safety_heading_rad'] + f*math.remainder(
        b['safety_heading_rad']-a['safety_heading_rad'], math.tau)
    return result


def stats(values):
    if not values:
        return dict(n=0, rmse=None, maximum=None, mean=None)
    return dict(n=len(values), rmse=math.sqrt(statistics.fmean(v*v for v in values)),
                maximum=max(values), mean=statistics.fmean(values))


def replay(args, out, source, suffix):
    sys.path.insert(0, str(Path(args.sumo_home) / 'tools'))
    import libsumo as traci
    net = ET.parse(out / 'net.xml')
    offset = tuple(map(float, net.find('location').get('netOffset').split(',')))
    h = (source['run']['calibration']['aerial_grid_height'] - 1) * source['run']['calibration']['grid_meters']
    demand = ET.parse(out / 'routes.rou.xml')
    routes = {r.get('id'): r.get('edges').split() for r in demand.findall('route')}
    vehicles = {v.get('id'): v.attrib for v in demand.findall('vehicle')}
    grouped = defaultdict(list)
    for row in source['observations']:
        grouped[str(row['flag'])].append(row)
    times = {v: [r['physical_time_seconds'] for r in rows] for v,rows in grouped.items()}
    dimensions = source['metric_summaries']['ttc']['parameters']['vehicle_dimensions_by_class']
    start = math.floor(min(t[0] for t in times.values()) / args.step_s)
    end = math.ceil(max(t[-1] for t in times.values()) / args.step_s)
    outputs, unexpected, absent = defaultdict(list), [], []
    type_tree = ET.Element('routes')
    for v in demand.findall('vType'):
        type_tree.append(v)
    ET.ElementTree(type_tree).write(out / 'types.xml', encoding='utf-8')
    commands = [args.sumo_binary, '--net-file', str(out / 'net.xml'), '--begin', str(start*args.step_s),
                '--route-files', str(out / 'types.xml'),
                '--step-length', str(args.step_s), '--seed', str(source['experiment']['parameters']['seed']),
                '--no-step-log', '--collision.action', 'none', '--time-to-teleport', '-1',
                '--precision', str(sys.float_info.dig), '--fcd-output', str(out / f'replay-{suffix}.fcd.xml'),
                '--error-log', str(out / f'replay-{suffix}.log'), '--xml-validation', 'never']
    traci.start(commands)
    version = traci.getVersion()
    native_type = {}
    try:
        for rid, edges in routes.items():
            traci.route.add(rid, edges)
        # Load original vTypes unchanged first to measure SUMO's missing-width default.
        for v in demand.findall('vType'):
            name = v.get('id')
            native_type[name] = dict(length_m=traci.vehicletype.getLength(name),
                                     width_m=traci.vehicletype.getWidth(name))
        active = set()
        for tick in range(start, end + 1):
            t = tick * args.step_s
            state_time = traci.simulation.getTime()
            expected = {v: interpolate(rows, times[v], t) for v,rows in grouped.items()}
            expected = {v:p for v,p in expected.items() if p is not None}
            for v in active - expected.keys():
                traci.vehicle.remove(v)
            for v,p in expected.items():
                dims = dimensions[str(p['classid'])]
                if v not in active:
                    traci.vehicle.add(v, vehicles[v]['route'], typeID=vehicles[v]['type'], depart='now')
                    traci.vehicle.setLength(v, dims['length_m'])
                    traci.vehicle.setWidth(v, dims['width_m'])
                    traci.vehicle.setSpeedMode(v, args.speed_mode)
                    traci.vehicle.setLaneChangeMode(v, args.lane_change_mode)
                # Null speed remains unknown in the audit. SUMO cannot represent null:
                # release scalar speed control, record its output, and exclude it from metrics.
                traci.vehicle.setSpeed(v, p['speed_mps'] if p['speed_mps'] is not None else -1)
                angle = p['safety_heading_rad']
                front_x = p['center_x_m'] + dims['length_m']/2*math.cos(angle)
                front_y = p['center_y_m'] + dims['length_m']/2*math.sin(angle)
                traci.vehicle.moveToXY(v, '', -1, front_x+offset[0], h-front_y+offset[1],
                                      angle=(90+math.degrees(angle)) % 360, keepRoute=args.keep_route)
            traci.simulationStep()
            # FCD labels the state with the step's BEGIN time. The clock getter
            # after simulationStep is already one tick ahead. Keep both explicitly.
            actual_t = state_time
            clock_after_step = traci.simulation.getTime()
            actual = set(traci.vehicle.getIDList())
            for v in actual - expected.keys():
                unexpected.append(dict(time_s=actual_t, vehicle_id=v))
            for v in expected.keys() - actual:
                absent.append(dict(time_s=actual_t, vehicle_id=v))
            for v in actual & expected.keys():
                p = expected[v]
                x,y = traci.vehicle.getPosition(v)
                angle = math.remainder(math.radians(traci.vehicle.getAngle(v)-90), math.tau)
                length, width = traci.vehicle.getLength(v), traci.vehicle.getWidth(v)
                outputs[v].append(dict(time_s=actual_t, clock_after_step_s=clock_after_step,
                    requested_time_s=t, vehicle_id=v,
                    x_m=x-offset[0]-length/2*math.cos(angle),
                    y_m=h-y+offset[1]-length/2*math.sin(angle), heading_rad=angle,
                    length_m=length, width_m=width, speed_mps=traci.vehicle.getSpeed(v),
                    source_speed_mps=p['speed_mps'], lane_id=traci.vehicle.getLaneID(v),
                    requested_x_m=p['center_x_m'], requested_y_m=p['center_y_m'],
                    requested_heading_rad=p['safety_heading_rad']))
            active = actual
    finally:
        traci.close()
    write(out / f'replay-{suffix}.json', outputs)
    # Independently read the native FCD file to check time labels and front pose.
    lookup = {(v,p['time_s']):p for v,pts in outputs.items() for p in pts}
    fcd_position_errors, fcd_heading_errors, seen = [], [], set()
    for _, step in ET.iterparse(out / f'replay-{suffix}.fcd.xml'):
        if step.tag != 'timestep':
            continue
        for obj in step:
            key = (obj.get('id'), float(step.get('time')))
            rec = lookup[key]
            seen.add(key)
            angle = math.remainder(math.radians(float(obj.get('angle'))-90),math.tau)
            x = float(obj.get('x'))-offset[0]-rec['length_m']/2*math.cos(angle)
            y = h-float(obj.get('y'))+offset[1]-rec['length_m']/2*math.sin(angle)
            fcd_position_errors.append(math.hypot(x-rec['x_m'],y-rec['y_m']))
            fcd_heading_errors.append(abs(math.remainder(angle-rec['heading_rad'],math.tau)))
        step.clear()
    summary = dict(version=version, engine_command=commands, original_type_dimensions=native_type,
                   missing_engine_samples=absent, extra_engine_samples=unexpected, vehicles={},
                   fcd_crosscheck=dict(samples=len(seen),unmatched=len(lookup.keys()-seen),
                       position_m=stats(fcd_position_errors),heading_rad=stats(fcd_heading_errors)))
    for v,rows in grouped.items():
        pts=outputs[v]
        ts=[p['time_s'] for p in pts]
        dims=dimensions[str(rows[0]['classid'])]
        paired=[]
        for r in rows:
            t=r['physical_time_seconds']
            i=bisect_left(ts,t)
            if not i or i==len(ts):
                paired.append(dict(frameid=r['frameid'],time_s=t,reason='outside_engine_tick_coverage'))
                continue
            a,b=pts[i-1],pts[i]
            f=(t-a['time_s'])/(b['time_s']-a['time_s'])
            x=a['x_m']+f*(b['x_m']-a['x_m']); y=a['y_m']+f*(b['y_m']-a['y_m'])
            angle=a['heading_rad']+f*math.remainder(b['heading_rad']-a['heading_rad'],math.tau)
            paired.append(dict(frameid=r['frameid'],time_s=t,engine_before_s=a['time_s'],engine_after_s=b['time_s'],
                x_m=x,y_m=y,position_error_m=math.hypot(x-r['center_x_m'],y-r['center_y_m']),
                heading_error_rad=abs(math.remainder(angle-r['safety_heading_rad'],math.tau))))
        write(out / f'paired-{v}-{suffix}.json',paired)
        summary['vehicles'][v]=dict(observation_samples=len(rows),engine_samples=len(pts),
            source_first_s=times[v][0],source_last_s=times[v][-1],engine_first_s=ts[0],engine_last_s=ts[-1],
            entry_time_delta_s=ts[0]-times[v][0],exit_time_delta_s=ts[-1]-times[v][-1],
            source_null_speed_count=sum(r['speed_mps'] is None for r in rows),
            unpaired_original_samples=sum('reason' in p for p in paired),
            same_time_position_m=stats([p['position_error_m'] for p in paired if 'position_error_m' in p]),
            same_time_heading_rad=stats([p['heading_error_rad'] for p in paired if 'heading_error_rad' in p]),
            commanded_position_m=stats([math.hypot(p['x_m']-p['requested_x_m'],p['y_m']-p['requested_y_m']) for p in pts]),
            commanded_heading_rad=stats([abs(math.remainder(p['heading_rad']-p['requested_heading_rad'],math.tau)) for p in pts]),
            length_error_m=stats([abs(p['length_m']-dims['length_m']) for p in pts]),
            width_error_m=stats([abs(p['width_m']-dims['width_m']) for p in pts]),
            valid_speed_error_mps=stats([abs(p['speed_mps']-p['source_speed_mps']) for p in pts if p['source_speed_mps'] is not None]),
            engine_time_error_s=stats([abs(p['time_s']-p['requested_time_s']) for p in pts]))
    write(out / f'summary-{suffix}.json',summary)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-id',required=True)
    p.add_argument('--simulation-id',required=True)
    p.add_argument('--vehicle-ids',required=True,type=int,nargs='+')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--sumo-home',required=True)
    p.add_argument('--sumo-binary',required=True)
    p.add_argument('--step-s',type=float,required=True)
    p.add_argument('--speed-mode',type=int,required=True)
    p.add_argument('--lane-change-mode',type=int,required=True)
    p.add_argument('--keep-route',type=int,required=True)
    p.add_argument('--interpolation',choices=['linear-consecutive-frames'],required=True)
    args=p.parse_args()
    out=args.output.resolve()
    if not out.is_relative_to(ROOT/'test'):
        raise ValueError('Output must be in test/')
    out.mkdir(parents=True,exist_ok=True)
    write(out/'arguments.json',vars(args))
    source=capture(args,out)
    try:
        a=replay(args,out,source,'a')
        b=replay(args,out,source,'b')
        write(out/'repeatability.json',dict(first=file_hash(out/'replay-a.json'),second=file_hash(out/'replay-b.json'),
               bytes_equal=(out/'replay-a.json').read_bytes()==(out/'replay-b.json').read_bytes()))
        print(json.dumps(a,ensure_ascii=False,indent=2))
    finally:
        write(out/'source-protection.json',protection(args,source))


if __name__=='__main__':
    main()
