"""Read-only SSAS calibration/time/lane snapshot tied to exact video checksum.

No API, schema, worker, production configuration or existing result is changed.
Credentials are read privately from an explicit environment file or service.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import numpy as np
import psycopg
from psycopg.rows import dict_row
from .common import digest,dump,output_directory


def connection_settings(env_file=None,service=None):
    env=dict(os.environ)
    if env_file is not None:
        from dotenv import dotenv_values
        env.update({k:v for k,v in dotenv_values(env_file).items() if v is not None})
    if service is not None:
        pid=int(subprocess.check_output(['systemctl','show',service,'-p','MainPID','--value'],text=True).strip())
        entries=(Path('/proc')/str(pid)/'environ').read_bytes().split(b'\0')
        for entry in entries:
            key,separator,value=entry.partition(b'=')
            if separator and key in {b'SSAS_DATABASE_DSN',b'SSAS_WORKER_DATABASE_DSN',b'SSAS_LOCAL_POSTGRES_PASSWORD'}:
                env[key.decode()]=value.decode()
    dsn=env.get('SSAS_DATABASE_DSN') or env.get('SSAS_WORKER_DATABASE_DSN')
    if not dsn:raise ValueError('Missing database configuration; no credentials are printed')
    return dsn,env.get('SSAS_LOCAL_POSTGRES_PASSWORD')


def snapshot(connection,video_sha,run_id=None):
    connection.execute('SET TRANSACTION READ ONLY')
    config=connection.execute("SELECT config_key,config_value FROM public._systeminfo WHERE config_key IN ('root_path','trans_directory')").fetchall()
    matches=connection.execute('''SELECT r.id AS run_id,r.calibration_id,v.id AS video_id,
        v.width,v.height,v.frame_count,v.checksum_sha256
        FROM core.video_asset v JOIN core.processing_run r ON r.project_id=v.project_id
        WHERE v.checksum_sha256=%s ORDER BY r.started_at DESC NULLS LAST''',(video_sha,)).fetchall()
    if run_id is not None:matches=[r for r in matches if str(r['run_id'])==run_id]
    base=dict(video_sha256=video_sha,system_paths={r['config_key']:r['config_value'] for r in config})
    if not matches:return dict(base,status='unavailable',reason='No SSAS processing run for this exact video checksum')
    if len(matches)!=1:return dict(base,status='ambiguous',reason='Specify an exact run ID',candidate_runs=[str(r['run_id']) for r in matches])
    match=matches[0]
    cal=connection.execute('SELECT * FROM core.calibration_version WHERE id=%s',(match['calibration_id'],)).fetchone()
    basis=connection.execute("SELECT * FROM core.video_time_basis WHERE video_asset_id=%s AND status='confirmed'",(match['video_id'],)).fetchone()
    lanes=connection.execute('''SELECT lane_key,direction_key,ST_AsGeoJSON(polygon)::jsonb AS polygon,
        ST_AsGeoJSON(centerline)::jsonb AS centerline FROM core.road_lane_geometry
        WHERE calibration_id=%s ORDER BY sort_order,lane_key''',(match['calibration_id'],)).fetchall()
    if cal is None or basis is None or not lanes:
        return dict(base,status='incomplete',reason='Need calibration, confirmed physical time and lane geometry',run_id=str(match['run_id']))
    if basis['video_checksum_sha256']!=video_sha:raise ValueError('Time basis belongs to a different video')
    count=int(basis['decoded_frame_count'])
    if match['frame_count'] is not None and count!=int(match['frame_count']):raise ValueError('SSAS frame-count inconsistency')
    if basis['mapping_kind']=='linear_interval':times=np.arange(count)*float(basis['seconds_per_frame'])
    else:
        anchors=connection.execute('SELECT frame_number,physical_timestamp FROM core.video_time_anchor WHERE time_basis_id=%s ORDER BY frame_number',(basis['id'],)).fetchall()
        if len(anchors)<2 or anchors[0]['frame_number']!=0 or anchors[-1]['frame_number']!=count-1:
            return dict(base,status='incomplete',reason='Physical anchors do not cover the complete video')
        times=np.interp(np.arange(count),[r['frame_number'] for r in anchors],
                        [(r['physical_timestamp']-anchors[0]['physical_timestamp']).total_seconds() for r in anchors])
    if np.any(np.diff(times)<=0):raise ValueError('Non-increasing physical time')
    from aerialdata.geocord import estimate_homography
    points=[(float(cal[f'{key}_image_x']),float(cal[f'{key}_image_y'])) for key in ('lt','rt','rb','lb')]
    grid=float(cal['grid_meters']);width=int(cal['aerial_grid_width']);height=int(cal['aerial_grid_height'])
    if min(grid,width,height)<=0:raise ValueError('Invalid aerial geometry units')
    # This is SSAS lane geometry's aerial metre system, not east/north metres.
    H=estimate_homography(points,[(0,0),((width-1)*grid,0),((width-1)*grid,(height-1)*grid),(0,(height-1)*grid)])
    usable=[]
    for lane in lanes:
        if lane['polygon'] is None:continue
        usable.append(dict(key=lane['lane_key'],direction=lane['direction_key'],
            polygon=lane['polygon']['coordinates'][0],
            centerline=None if lane['centerline'] is None else lane['centerline']['coordinates']))
    if not usable:return dict(base,status='incomplete',reason='No usable lane polygons')
    return dict(base,status='complete',run_id=str(match['run_id']),calibration_id=str(match['calibration_id']),
        time_basis_id=str(basis['id']),coordinate_system='ssas_aerial_metres',image_to_road_homography=H,
        image_to_ground_homography=cal['homography_matrix'],image_polygon=points,
        width=match['width'],height=match['height'],physical_times_seconds=times.tolist(),lanes=usable,
        observed_anchor='raw_detection_bottom_center',canonical_safety_pose_modified=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',type=Path,required=True)
    p.add_argument('--run-id')
    p.add_argument('--env-file',type=Path)
    p.add_argument('--service')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();dsn,password=connection_settings(a.env_file,a.service)
    try:
        with psycopg.connect(dsn,row_factory=dict_row,**({'password':password} if password else {})) as connection:
            result=snapshot(connection,digest(a.video),a.run_id)
    except psycopg.Error as exc:
        raise RuntimeError(f'Read-only snapshot failed ({type(exc).__name__}); connection details omitted') from None
    out=output_directory(a.output);dump(out/'geometry.json',result)
    print(json.dumps({k:v for k,v in result.items() if k in {'status','reason','run_id','candidate_runs'}},ensure_ascii=False))


if __name__=='__main__':main()
