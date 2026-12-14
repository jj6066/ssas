"""Stable entry point: video + manually marked ROI -> audited identities.

Media timestamps are container time, not calibrated physical time. This version
does not publish safety poses, estimate metres, OCR plates, or modify SSAS data.
"""
from collections import Counter
import csv
import json
import math
import os
from pathlib import Path
import sqlite3
import time
import cv2
import numpy as np
from .common import Observation, digest, dump, iou
from .core import forward_track, recover_local
from .passes import refine


def roi_mask(width, height, lt, rt, lb, rb):
    polygon = np.array([lt, rt, rb, lb], dtype=float)
    if polygon.shape != (4,2) or not np.isfinite(polygon).all():
        raise ValueError('Four finite pixel points are required')
    if np.any(polygon < 0) or np.any(polygon[:,0] >= width) or np.any(polygon[:,1] >= height):
        raise ValueError('ROI points must lie inside the video image')
    points = np.round(polygon).astype(np.int32)
    if not cv2.isContourConvex(points) or cv2.contourArea(points) <= 0:
        raise ValueError('ROI must be a nondegenerate convex quadrilateral: lt,rt,rb,lb')
    mask = np.zeros((height,width), np.uint8)
    cv2.fillPoly(mask, [points], 1)
    return points, mask


def inside(box, mask):
    x,y = round(float((box[0]+box[2])/2)), round(float(box[3]))
    return 0 <= y < mask.shape[0] and 0 <= x < mask.shape[1] and bool(mask[y,x])


def filter_detections(raw, mask, groups, nms_iou):
    """Keep original detection indices; audit exclusions and suppression."""
    lookup = {c:g for g,values in enumerate(groups) for c in values}
    if len(lookup) != sum(map(len,groups)):
        raise ValueError('Class groups overlap')
    keep, reasons = [], {}
    for i in sorted(range(len(raw)), key=lambda j:(-float(raw[j,4]),j)):
        row = raw[i]
        if not np.isfinite(row).all() or np.any(row[2:4] <= row[:2]):
            reasons[i] = ('invalid_box', None)
        elif int(row[5]) not in lookup:
            reasons[i] = ('excluded_class', None)
        elif not inside(row, mask):
            reasons[i] = ('outside_roi', None)
        else:
            winner = next((k for k in keep if lookup[int(raw[k,5])] == lookup[int(row[5])]
                           and iou(raw[k,:4],row[:4]) > nms_iou), None)
            if winner is None:
                keep.append(i)
                reasons[i] = ('kept', None)
            else:
                reasons[i] = ('suppressed', winner)
    return sorted(keep), reasons, lookup


def validate_config(config):
    from .configuration import validate
    validate(config)


def extract(video, count, fps, mask, config, db, progress):
    from .backends import AppearanceEncoder, load_detector
    import torch
    torch.set_num_threads(config['cpu_threads'])
    model = load_detector(config)
    appearance_device = ('cuda:'+config['device'] if config['device'].isdigit()
                         else config['device'])
    encoder = AppearanceEncoder(config['appearance_source'], config['appearance_weights'],
                                appearance_device, config['appearance_batch_size'])
    cap = cv2.VideoCapture(str(video))
    began = time.monotonic()
    try:
        for frame in range(count):
            ok, image = cap.read()
            if not ok:
                raise RuntimeError(f'Decode failed at {frame}/{count}')
            options = dict(device=config['device'], conf=config['confidence'],
                           iou=config['nms_iou'], classes=sum(config['class_groups'],[]),
                           verbose=False, save=False)
            if config['imgsz'] is not None:
                options['imgsz'] = config['imgsz']
            prediction = model.predict(image, **options)[0]
            if frame == 0:
                db.execute('INSERT INTO metadata VALUES (?,?)',
                           ('effective_imgsz',json.dumps(model.predictor.args.imgsz)))
            raw = prediction.boxes.data.detach().cpu().numpy()
            keep, reasons, groups = filter_detections(raw,mask,config['class_groups'],config['nms_iou'])
            features = encoder.encode(image,raw[keep])
            for i,row in enumerate(raw):
                reason,suppressor = reasons[i]
                db.execute('INSERT INTO detection VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                           (frame,i,*map(float,row[:5]),int(row[5]),reason,suppressor,None))
            for position,i in enumerate(keep):
                row = raw[i]
                db.execute('INSERT INTO observation(frame,det_index,class_group,feature) VALUES (?,?,?,?)',
                           (frame,i,groups[int(row[5])],features[position].astype(np.float32).tobytes()))
            db.execute('INSERT INTO processed_frame VALUES (?)',(frame,))
            db.commit()
            if frame == 0 or (frame+1) % max(1,round(fps)) == 0:
                elapsed = time.monotonic()-began
                progress(frame+1, count, elapsed)
    finally:
        cap.release()


def load_frames(db, count, fps):
    frames = [[] for _ in range(count)]
    for row in db.execute('''SELECT o.id,o.frame,d.x1,d.y1,d.x2,d.y2,d.confidence,d.class_id,
                                   o.class_group,o.feature
                            FROM observation o JOIN detection d
                            ON d.frame=o.frame AND d.det_index=o.det_index ORDER BY o.frame,o.id'''):
        index,frame,x1,y1,x2,y2,confidence,cls,group,blob = row
        frames[frame].append(Observation(index,frame,frame/fps,np.array([x1,y1,x2,y2]),
                            confidence,cls,group,None,np.frombuffer(blob,dtype=np.float32).copy()))
    return frames


def export(db, out, fps, nodes, identity, links, events):
    for node in nodes:
        for obs in node.observations:
            db.execute('UPDATE observation SET fragment_id=?,vehicle_id=? WHERE id=?',
                       (node.id,identity[node.id],obs.index))
    db.execute('CREATE UNIQUE INDEX exclusive_frame_identity ON observation(frame,vehicle_id) WHERE vehicle_id IS NOT NULL')
    db.commit()
    queries = {
        'trajectories.csv': '''SELECT o.vehicle_id,o.fragment_id,o.frame,o.frame/? AS media_seconds,
            o.id AS observation_id,d.det_index,d.class_id,d.confidence,d.x1,d.y1,d.x2,d.y2,
            (d.x1+d.x2)/2 AS bottom_center_x_px,d.y2 AS bottom_center_y_px,
            'observed' AS position_kind FROM observation o JOIN detection d
            ON d.frame=o.frame AND d.det_index=o.det_index ORDER BY o.frame,o.id''',
        'tracks.csv': '''SELECT vehicle_id,COUNT(*) AS observations,MIN(frame) AS first_frame,
            MAX(frame) AS last_frame,COUNT(DISTINCT fragment_id) AS fragments FROM observation
            WHERE vehicle_id IS NOT NULL GROUP BY vehicle_id''',
    }
    for name,query in queries.items():
        cursor = db.execute(query, (fps,) if '?' in query else ())
        with (out/name).open('w',newline='') as handle:
            writer=csv.writer(handle)
            columns=[c[0] for c in cursor.description]
            writer.writerow(columns)
            if 'observation_id' in columns and (out/'passes.json').exists():
                removed=json.loads((out/'passes.json').read_text()).get('removed_short',{})
                excluded={i for rows in removed.values() for i in rows}
                idx=columns.index('observation_id')
                writer.writerows(row for row in cursor if row[idx] not in excluded)
            else:
                writer.writerows(cursor)
    gaps=[]
    source_reasons={e['source']:e['reason'] for e in events if e['recovery_trigger']}
    for node in nodes:
        for a,b in zip(node.observations,node.observations[1:]):
            if b.frame-a.frame>1:
                gaps.append(dict(vehicle_id=identity[node.id],first_frame=a.frame+1,
                                 last_frame=b.frame-1,reason='missed_detection',position_kind='unobserved'))
    by_id={n.id:n for n in nodes}
    for source,target in links.items():
        if by_id[target].first.frame > by_id[source].last.frame+1:
            gaps.append(dict(vehicle_id=identity[source],first_frame=by_id[source].last.frame+1,
                             last_frame=by_id[target].first.frame-1,reason=source_reasons[source],
                             position_kind='unobserved'))
    dump(out/'gaps.json',gaps)
    dump(out/'identity.json',{'fragment_to_vehicle':identity,'successors':links})
    return gaps


def track_video(videoname, lt, rt, lb, rb, *, mode, config, output_dir, max_seconds):
    """Process [0, max_seconds) in container time, at every source frame.

    Returns schema_version/status, manifest, trajectories, SQLite, and preview
    paths. config is an explicit dict; no application state or hidden site defaults.
    Existing outputs are never overwritten. Recovery operates only on triggered
    fragments, and final identities may differ from online fragment IDs.
    """
    if mode != 'low':
        raise ValueError('Only low-camera mode is implemented')
    validate_config(config)
    video, out = Path(videoname).resolve(), Path(output_dir).resolve()
    if not video.is_file() or not math.isfinite(max_seconds) or max_seconds<=0:
        raise ValueError('Existing video and positive duration required')
    if out.exists():
        raise FileExistsError('Use a new output directory; previous evidence is preserved')
    for key in ('model','appearance_source','appearance_weights'):
        if not Path(config[key]).is_file():
            raise ValueError(f'Missing local input: {key}')
    cap=cv2.VideoCapture(str(video))
    width,height,total=[int(cap.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH,cv2.CAP_PROP_FRAME_HEIGHT,cv2.CAP_PROP_FRAME_COUNT)]
    fps=float(cap.get(cv2.CAP_PROP_FPS))
    valid=cap.isOpened() and math.isfinite(fps) and min(width,height,total,fps)>0
    cap.release()
    if not valid:
        raise ValueError('Invalid video metadata')
    polygon,mask=roi_mask(width,height,lt,rt,lb,rb)
    count=min(total,math.ceil(max_seconds*fps))
    out.mkdir(parents=True)
    # Framework caches/configuration also stay with this run's output.
    (out/'runtime').mkdir()
    os.environ['YOLO_CONFIG_DIR']=str(out/'runtime')
    manifest=dict(schema_version=1,status='running',video=str(video),video_sha256=digest(video),
                  mode=mode,config=config,polygon=polygon.tolist(),fps=fps,width=width,height=height,
                  source_frames=total,requested_frames=count,requested_seconds=max_seconds,
                  time_basis='container_media_time_not_calibrated_physical_time',
                  coordinates='image_pixels',roi_anchor='rounded_raw_bottom_center',
                  model_sha256=digest(config['model']),appearance_sha256=digest(config['appearance_weights']),
                  code_sha256={p.name:digest(p) for p in Path(__file__).parent.glob('*.py')},
                  limitations=['No plate OCR; generic person OSNet has no vehicle-accuracy validation.',
                               'No ground-truth identity metrics; counts do not establish accuracy.',
                               'No ground metres, safety poses, physical speed, or gap interpolation.',
                               'Occlusion is a foreground-overlap hypothesis, not verified truth.',
                               'High-camera mode is not implemented.'])
    dump(out/'manifest.json',manifest)
    db=sqlite3.connect(out/'tracking.sqlite3')
    began=time.monotonic()
    try:
        db.executescript('''CREATE TABLE detection(frame INTEGER,det_index INTEGER,x1 REAL,y1 REAL,
            x2 REAL,y2 REAL,confidence REAL,class_id INTEGER,filter_reason TEXT,suppressed_by INTEGER,
            reserved TEXT,PRIMARY KEY(frame,det_index));
            CREATE TABLE observation(id INTEGER PRIMARY KEY,frame INTEGER,det_index INTEGER,
                class_group INTEGER,feature BLOB,fragment_id INTEGER,vehicle_id INTEGER,
                UNIQUE(frame,det_index));
            CREATE TABLE processed_frame(frame INTEGER PRIMARY KEY);''')
        db.execute('CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT)')
        def progress(done,total,elapsed):
            manifest.update(processed_frames=done,detection_seconds=elapsed)
            dump(out/'manifest.json',manifest)
            print(f'detect {done}/{total}, elapsed {elapsed:.1f}s, estimated remaining {elapsed/done*(total-done):.1f}s',flush=True)
        extract(video,count,fps,mask,config,db,progress)
        manifest['effective_imgsz']=json.loads(db.execute("SELECT value FROM metadata WHERE key='effective_imgsz'").fetchone()[0])
        manifest['detection_seconds']=time.monotonic()-began
        frames=load_frames(db,count,fps)
        started=time.monotonic()
        association_audit=[]
        nodes,events,assignments,pending=forward_track(frames,config['tracking'],association_audit)
        manifest['forward_seconds']=time.monotonic()-started
        print(f'forward: {len(nodes)} fragments, {len(pending)} recovery sources',flush=True)
        started=time.monotonic()
        identity,links,audit=recover_local(nodes,frames,pending,config['tracking'])
        refine(frames,polygon,db,config,out,manifest,nodes,assignments,identity,links,events)
        manifest['recovery_seconds']=time.monotonic()-started
        dump(out/'events.json',events)
        dump(out/'association-audit.json',association_audit)
        dump(out/'recovery.json',audit)
        gaps=export(db,out,fps,nodes,identity,links,events)
        manifest.update(fragments=len(nodes),identities=len(set(identity.values())),
                        recovery_sources=len(pending),recovery_links=len(links),
                        recovery_status=dict(Counter(r['status'] for r in audit)),
                        observations=sum(map(len,frames)),assigned_observations=len(assignments),
                        unassigned_observations=sum(map(len,frames))-len(assignments),
                        gaps=len(gaps),processed_frames=count)
        if config['render']:
            from .render import render
            render(video,out,db,count,fps,width,height,polygon)
        manifest.update(status='succeeded',elapsed_seconds=time.monotonic()-began)
    except BaseException as exc:
        manifest.update(status='failed',error=f'{type(exc).__name__}: {exc}',elapsed_seconds=time.monotonic()-began)
        raise
    finally:
        db.close()
        dump(out/'manifest.json',manifest)
    return dict(schema_version=1,status='succeeded',manifest=str(out/'manifest.json'),
                trajectories=str(out/'trajectories.csv'),database=str(out/'tracking.sqlite3'),
                preview=str(out/'preview.mp4') if config['render'] else None)
