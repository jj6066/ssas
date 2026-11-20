#!/usr/bin/env python3
"""Replace existing road display media only; never run analysis or change its rows."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import cv2
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'aerialdata'))
from aerial_replay import load_tracks, render_aerial_replay
from geocord import estimate_homography
from road_network_preview import Canvas
from road_semantic_renderer import LocalSam3, read_config, render_video_road
from video_hls import publish_hls_video, _validate_published_playlist

TYPES = ('calibration_aerialmap', 'aerial_replay_video', 'aerial_replay_hls')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def child(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if root not in path.parents:
        raise ValueError('Artifact path escapes its configured root')
    return path


def fingerprint(connection):
    """Read-only row fingerprints include all numeric results and tracking fields."""
    tables = connection.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname IN ('analysis','tracking') ORDER BY schemaname,tablename").fetchall()
    tables += [{'schemaname':'core','tablename':name} for name in
               ('processing_run','run_stage','calibration_version','road_geometry','road_lane_geometry')]
    result = {}
    for table in tables:
        name = table['schemaname'] + '.' + table['tablename']
        row = connection.execute(sql.SQL('SELECT count(*) AS rows, COALESCE(sum(hashtextextended(to_jsonb(t)::text,0)::numeric),0)::text AS hash_sum FROM {} AS t').format(sql.Identifier(table['schemaname'],table['tablename']))).fetchone()
        result[name] = dict(row)
    return result


def verify_video(path, width, height, fps, frames):
    cap = cv2.VideoCapture(str(path))
    try:
        actual = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                  float(cap.get(cv2.CAP_PROP_FPS)),int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        if actual[:2] != (width,height) or abs(actual[2]-fps)>1e-6 or actual[3]!=frames:
            raise ValueError(f'Display video timing/canvas changed: {actual}')
        if not cap.read()[0]:
            raise ValueError('Display video cannot decode its first frame')
    finally:
        cap.release()
    return {'width':width,'height':height,'fps':fps,'frames':frames}


def verify_hls(playlist, fps, frames):
    segments=_validate_published_playlist(playlist)
    durations=[float(line.split(':',1)[1].split(',',1)[0])
               for line in playlist.read_text().splitlines() if line.startswith('#EXTINF:')]
    duration=sum(durations)
    if len(durations)!=len(segments) or abs(duration-frames/fps)>1/fps:
        raise ValueError('HLS duration changed from the source frame timing')
    return {'segments':len(segments),'duration_seconds':duration}


def publish_bundle(connection, replacements, artifacts, metadata, backup_root, *, extra_update=None):
    """Stage complete files, preserve IDs/URLs, transactionally update only artifacts."""
    token = uuid4().hex
    prepared = []
    installed = []
    backup_root.mkdir(parents=True, exist_ok=False)
    try:
        for index,(source,target) in enumerate(replacements):
            target = Path(target)
            target.parent.mkdir(parents=True,exist_ok=True)
            staged = target.with_name('.'+target.name+'.road-display-'+token)
            if source.is_dir():
                shutil.copytree(source,staged)
            else:
                shutil.copy2(source,staged)
            prepared.append((staged,target,backup_root/str(index)))
        with connection.transaction():
            for artifact in artifacts:
                row=connection.execute('SELECT checksum_sha256 FROM storage.artifact WHERE id=%s AND available FOR UPDATE',(artifact['id'],)).fetchone()
                if not row or row['checksum_sha256']!=artifact['checksum_sha256']:
                    raise RuntimeError('Artifact changed during display rendering')
            for staged,target,backup in prepared:
                if target.exists():
                    if target.is_dir(): shutil.copytree(target,backup)
                    else: shutil.copy2(target,backup)
                installed.append((target,backup))
                if target.is_dir():
                    # Complete HLS trees switch through a same-filesystem rename.
                    previous=target.with_name('.'+target.name+'.previous-'+token)
                    target.rename(previous)
                    try: staged.rename(target)
                    except BaseException:
                        previous.rename(target)
                        raise
                    shutil.rmtree(previous)
                else:
                    staged.replace(target)
            for artifact in artifacts:
                target=artifact['_path']
                connection.execute('UPDATE storage.artifact SET checksum_sha256=%s,size_bytes=%s,metadata=metadata || %s,updated_at=now() WHERE id=%s',
                    (digest(target),target.stat().st_size,Jsonb(metadata),artifact['id']))
            if extra_update is not None:
                extra_update(connection)
    except BaseException:
        for target,backup in reversed(installed):
            if target.is_dir(): shutil.rmtree(target)
            else: target.unlink(missing_ok=True)
            if backup.exists():
                if backup.is_dir(): shutil.copytree(backup,target)
                else: shutil.copy2(backup,target)
        raise
    finally:
        for staged,_,_ in prepared:
            if staged.is_dir(): shutil.rmtree(staged)
            else: staged.unlink(missing_ok=True)


def run(args):
    dsn=os.environ.get('SSAS_DATABASE_DSN') or os.environ.get('SSAS_WORKER_DATABASE_DSN')
    if not dsn:
        # Same normal-user runtime resolver as local HTTP tests; never print secrets.
        sys.path.insert(0,str(ROOT/'tests'))
        from api_test_runtime import running_api_environment
        dsn=running_api_environment()['SSAS_DATABASE_DSN']
    connection=psycopg.connect(dsn,row_factory=dict_row,autocommit=True)
    with connection:
        busy=connection.execute("SELECT (SELECT count(*) FROM core.analysis_job WHERE status IN ('queued','processing'))+(SELECT count(*) FROM core.calibration_job WHERE status IN ('queued','processing')) AS n").fetchone()['n']
        if busy: raise RuntimeError('Wait for existing analysis/calibration jobs before media replacement')
        settings={r['config_key']:r['value'] for r in connection.execute("SELECT config_key,config_value #>> '{}' AS value FROM public._systeminfo WHERE config_key IN ('root_path','trans_directory')")}
        root=Path(settings['root_path']).resolve()
        if args.refresh_manifests_from_report:
            if not args.apply:raise ValueError('Manifest media refresh requires --apply')
            refresh_media_manifests(connection,root,args.refresh_manifests_from_report)
            return
        artifacts=connection.execute('SELECT * FROM storage.artifact WHERE available AND artifact_type=ANY(%s) ORDER BY artifact_type,project_id,run_id',(list(TYPES),)).fetchall()
        if args.run_id:
            run_ids=set(args.run_id)
            calibrations={str(a['calibration_id']) for a in artifacts if str(a['run_id']) in run_ids}
            artifacts=[a for a in artifacts if str(a['run_id']) in run_ids or (a['artifact_type']=='calibration_aerialmap' and str(a['calibration_id']) in calibrations)]
        for artifact in artifacts:
            relative=artifact['relative_path'] or artifact['storage_key']
            if artifact['artifact_type']=='aerial_replay_hls':
                parts=Path(relative).parts
                if not parts or parts[0]!='hls': raise ValueError('HLS artifact has no managed hls prefix')
                artifact['_path']=child(args.hls_root,Path(*parts[1:]))
            else: artifact['_path']=child(root,relative)
            if not artifact['_path'].is_file():raise FileNotFoundError(artifact['_path'])
        maps={a['calibration_id']:a for a in artifacts if a['artifact_type']=='calibration_aerialmap'}
        videos=[a for a in artifacts if a['artifact_type']=='aerial_replay_video']
        print(json.dumps({'mode':'apply' if args.apply else 'plan','calibration_images':len(maps),'videos':len(videos),'projects':len({a['project_id'] for a in videos})}),flush=True)
        if not args.apply:return
        args.work_dir.mkdir(parents=True,exist_ok=False)
        report={'status':'running','before':fingerprint(connection),'completed':[]}
        report_path=args.work_dir/'verification.json'
        def save():report_path.write_text(json.dumps(report,default=str,ensure_ascii=False,indent=2))
        save()
        config=read_config(args.config)
        canvases={}
        for cid,artifact in maps.items():
            calibration=connection.execute('SELECT * FROM core.calibration_version WHERE id=%s',(cid,)).fetchone()
            image=cv2.imread(str(artifact['_path']))
            if image is None:raise ValueError('Cannot read existing calibrated map')
            height,width=image.shape[:2]
            points=[(calibration[k+'_image_x'],calibration[k+'_image_y']) for k in ('lt','rt','rb','lb')]
            canvases[cid]=Canvas.from_dict({'width':width,'height':height,'grid_meters':float(calibration['grid_meters']),
                'homography':estimate_homography(points,[(0,0),(width-1,0),(width-1,height-1),(0,height-1)])})
        backgrounds={}
        assignments={}
        segmenter=LocalSam3(Path(config['model_path']),device=config['device'])
        def background(cid,source):
            path=child(root,source['relative_path'])
            content_hash=digest(path)
            key=(str(cid),content_hash)
            if key not in backgrounds:
                dest=args.work_dir/'backgrounds'/str(len(backgrounds));dest.mkdir(parents=True)
                image,evidence=render_video_road(path,canvases[cid],config,segment=segmenter)
                if not cv2.imwrite(str(dest/'road.png'),image):raise RuntimeError('Cannot encode road image')
                evidence['source_checksum_sha256']=content_hash
                (dest/'road.png.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
                backgrounds[key]=(dest/'road.png',evidence)
                print(json.dumps({'background_ready':str(cid),'source_id':str(source['id'])}),flush=True)
            return backgrounds[key]
        try:
            for cid,artifact in maps.items():
                source_id=artifact['metadata'].get('source_artifact_id')
                if not source_id:raise ValueError('Calibration map has no authoritative source artifact')
                source=connection.execute('SELECT id,relative_path FROM storage.artifact WHERE id=%s AND available',(source_id,)).fetchone()
                assignments[artifact['id']]=background(cid,source)
            contexts={}
            for artifact in videos:
                row=connection.execute('''SELECT v.fps,v.frame_count,a.id,a.relative_path FROM core.processing_run r JOIN core.video_asset v ON v.project_id=r.project_id JOIN storage.artifact a ON a.id=v.artifact_id WHERE r.id=%s''',(artifact['run_id'],)).fetchone()
                contexts[artifact['run_id']]=row
                assignments[artifact['id']]=background(artifact['calibration_id'],row)
        finally: segmenter.close()
        for cid,artifact in maps.items():
            bg,evidence=assignments[artifact['id']]
            image=cv2.imread(str(bg));encoded=bg.parent/(str(artifact['id'])+artifact['_path'].suffix)
            if not cv2.imwrite(str(encoded),image,[cv2.IMWRITE_JPEG_QUALITY,95]):raise RuntimeError('Cannot encode calibration image')
            publish_bundle(connection,[(encoded,artifact['_path'])],[artifact],{'road_render':evidence,'display_style':'sumo_road'},args.work_dir/'backups'/str(artifact['id']))
            report['completed'].append({'calibration_artifact':str(artifact['id'])});save()
        cache={}
        for artifact in videos:
            run_id=artifact['run_id'];ctx=contexts[run_id];canvas=canvases[artifact['calibration_id']]
            bg,evidence=assignments[artifact['id']]
            tracks,rows,vehicles=load_tracks(dsn,None,run_id)
            track_hash=hashlib.sha256(json.dumps(tracks,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            key=(digest(bg),track_hash,float(ctx['fps']),int(ctx['frame_count']),canvas.grid_meters)
            directory=args.work_dir/'runs'/str(run_id);directory.mkdir(parents=True)
            playlist_artifacts=[a for a in artifacts if a['run_id']==run_id and a['artifact_type']=='aerial_replay_hls']
            if len(playlist_artifacts)!=1:raise ValueError('Expected exactly one existing HLS artifact per Run')
            hls=playlist_artifacts[0]
            print(json.dumps({'render_start':str(run_id),'frames':ctx['frame_count'],'cached':key in cache}),flush=True)
            if key not in cache:
                mp4=directory/'road.mp4'
                render_aerial_replay(bg,mp4,tracks,grid_meters=canvas.grid_meters,fps=float(ctx['fps']),frame_count=int(ctx['frame_count']))
                verification=verify_video(mp4,canvas.width,canvas.height,float(ctx['fps']),int(ctx['frame_count']))
                print(json.dumps({'encoding_hls':str(run_id)}),flush=True)
                playlist=directory/'hls'/'index.m3u8'
                publish_hls_video(mp4,playlist)
                verify_hls(playlist,float(ctx['fps']),int(ctx['frame_count']))
                cache[key]=(mp4,playlist,verification)
            mp4,playlist,verification=cache[key]
            # Existing run-relative background location used by the ordinary pipeline.
            run_root=artifact['_path'].parent.parent
            replacements=[(bg,run_root/'aerial-road.png'),(bg.with_suffix('.png.json'),run_root/'aerial-road.png.json'),
                          (mp4,artifact['_path']),(playlist.parent,hls['_path'].parent)]
            metadata={'display_style':'sumo_road','display_only':True,'background_checksum_sha256':digest(bg),
                      'render_input_sha256':track_hash,'fps':float(ctx['fps']),'frame_count':int(ctx['frame_count'])}
            publish_bundle(connection,replacements,[artifact,hls],metadata,args.work_dir/'backups'/str(run_id))
            verify_video(artifact['_path'],canvas.width,canvas.height,float(ctx['fps']),int(ctx['frame_count']))
            verify_hls(hls['_path'],float(ctx['fps']),int(ctx['frame_count']))
            report['completed'].append({'run_id':str(run_id),'observations':rows,'vehicles':vehicles,'verification':verification})
            save();print(json.dumps({'published':str(run_id),'observations':rows}),flush=True)
        report['after']=fingerprint(connection)
        report['calculation_data_unchanged']=report['before']==report['after']
        report['status']='complete' if report['calculation_data_unchanged'] else 'verification_failed'
        save()
        if not report['calculation_data_unchanged']:raise RuntimeError('Analysis/tracking/core fingerprints changed')
        refresh_media_manifests(connection,root,report_path)
        print(json.dumps({'status':'complete','media':len(artifacts),'calculation_data_unchanged':True,'report':str(report_path)}),flush=True)


def updated_media_manifest(document, media):
    result=copy.deepcopy(document)
    changed=0
    for entry in result['artifacts']:
        artifact=media.get(entry['artifact_id'])
        if artifact is None:continue
        replacement={'checksum':{'algorithm':'sha256','value':artifact['checksum_sha256']},
                     'size_bytes':artifact['size_bytes'],
                     'metadata':{**entry.get('metadata',{}),**artifact['metadata']}}
        if any(entry.get(k)!=v for k,v in replacement.items()):
            entry.update(replacement)
            changed+=1
    return result,changed


def refresh_media_manifests(connection,root,report_path):
    from validate_run_manifest import validate_manifest, load_json, DEFAULT_SCHEMA
    report=json.loads(report_path.read_text())
    if report.get('status')!='complete' or report.get('calculation_data_unchanged') is not True:
        raise ValueError('Media backfill must complete and preserve calculation data first')
    run_ids=[entry['run_id'] for entry in report['completed'] if 'run_id' in entry]
    image_ids=[entry['calibration_artifact'] for entry in report['completed'] if 'calibration_artifact' in entry]
    media={str(row['id']):row for row in connection.execute(
        "SELECT * FROM storage.artifact WHERE (run_id=ANY(%s::uuid[]) OR id=ANY(%s::uuid[])) AND artifact_type=ANY(%s) AND available",
        (run_ids,image_ids,list(TYPES)))}
    records=connection.execute('''SELECT m.id AS manifest_id,m.manifest AS document,
        m.checksum_sha256 AS document_checksum,a.* FROM storage.run_manifest m
        JOIN storage.artifact a ON a.id=m.artifact_id WHERE m.run_id=ANY(%s::uuid[])''',(run_ids,)).fetchall()
    completed=report.setdefault('manifest_media_updates',[])
    work=report_path.parent/'manifests';work.mkdir(exist_ok=True)
    for row in records:
        document,count=updated_media_manifest(row['document'],media)
        if not count:continue
        target=child(root,row['relative_path'] or row['storage_key'])
        if load_json(target)!=row['document'] or digest(target)!=row['document_checksum']:
            raise RuntimeError('Existing manifest file and database disagree')
        errors=validate_manifest(document,load_json(DEFAULT_SCHEMA))
        if errors:raise ValueError('Updated media manifest does not pass its schema: '+errors[0])
        staged=work/(str(row['manifest_id'])+'.json')
        staged.write_text(json.dumps(document,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
        checksum=digest(staged)
        row['_path']=target
        def update(c):
            updated=c.execute('''UPDATE storage.run_manifest SET manifest=%s,checksum_sha256=%s
                WHERE id=%s AND checksum_sha256=%s RETURNING id''',
                (Jsonb(document),checksum,row['manifest_id'],row['document_checksum'])).fetchone()
            if not updated:raise RuntimeError('Manifest changed during media metadata publication')
        publish_bundle(connection,[(staged,target)],[row],{},
                       report_path.parent/'backups'/'manifests'/str(row['manifest_id']),extra_update=update)
        completed.append({'run_id':str(row['run_id']),'media_entries':count})
        report_path.write_text(json.dumps(report,default=str,ensure_ascii=False,indent=2))
    print(json.dumps({'manifest_media_updated':len(completed),'analysis_fields_preserved':True}),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--hls-root',type=Path,required=True)
    parser.add_argument('--work-dir',type=Path,required=True)
    parser.add_argument('--run-id',action='append')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--refresh-manifests-from-report',type=Path)
    args=parser.parse_args()
    run(args)

if __name__=='__main__':main()
