#!/usr/bin/env python3
"""Video -> YOLO -> OC-SORT -> image-only verify, without calibration or DB service.

Use analysis Python with -s (exclude conflicting user-site Torch packages).
All positions/distances are pixels and times are video-media seconds, not a
physical clock. This experimental verifier is NOT the production metric verifier.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
import csv
import inspect
import json
import math
from pathlib import Path
import sqlite3
import shutil
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def suppress_overlaps(data, iou_threshold):
    """Explicit NMS for end-to-end YOLO output, before tracker association.

    Car/bus/truck use the existing verify motor_vehicle group. Motorcycle
    and each non-vehicle class remain separate (rider and bike are not duplicates).
    Return original detection indices and the winning index for each suppression.
    """
    import numpy as np
    sys.path.insert(0, str(ROOT/'aerialdata'))
    from verify import vehicle_group

    if len(data) == 0:
        return [], {}
    if data.shape[1] != 6 or not np.isfinite(data).all():
        raise ValueError('Invalid YOLO detection data')
    if np.any(data[:, 2:4] <= data[:, :2]):
        raise ValueError('YOLO returned a non-positive box')
    groups = [vehicle_group(int(row[5])) if vehicle_group(int(row[5])) != 'other'
              else ('class', int(row[5])) for row in data]
    order = sorted(range(len(data)), key=lambda i: (-float(data[i,4]), i))
    keep, suppressed = [], {}
    for i in order:
        box = data[i,:4]
        for j in keep:
            if groups[i] != groups[j]:
                continue
            other = data[j,:4]
            wh = np.maximum(0, np.minimum(box[2:],other[2:])-np.maximum(box[:2],other[:2]))
            intersection = float(wh.prod())
            union = float((box[2:]-box[:2]).prod()+(other[2:]-other[:2]).prod())-intersection
            iou = intersection/union
            if iou > iou_threshold:
                suppressed[i] = (j,iou)
                break
        else:
            keep.append(i)
    return sorted(keep), suppressed


def verify_pixels(db, fps, minimum_observations):
    import numpy as np
    sys.path.insert(0, str(ROOT / 'aerialdata'))
    from verify import (IMAGE_DIRECT_MAX_DISTANCE_HEIGHTS, Match, endpoint_velocity,
                        image_space_continuation, select_unambiguous_matches, vehicle_group)

    segments = []
    for (raw_id,) in db.execute('SELECT DISTINCT raw_id FROM observation WHERE raw_id IS NOT NULL ORDER BY raw_id').fetchall():
        rows = db.execute('SELECT frame,class_id,x1,y1,x2,y2,confidence FROM observation WHERE raw_id=? ORDER BY frame', (raw_id,)).fetchall()
        pieces = []
        for f, cls, x1, y1, x2, y2, conf in rows:
            # Existing verify image helpers read frame/class/box/anchor/area
            # fields. Ground-coordinate slots remain None, never fake metres.
            row = (f, cls, x1, y1, x2-x1, y2-y1, conf,
                   (x1+x2)/2, y2, None, None, None, None, (x2-x1)*(y2-y1))
            if pieces:
                before = pieces[-1][-1]
                gap = f-before[0]
                distance = math.hypot(row[7]-before[7], row[8]-before[8])
                mean_height = max(1., (row[5]+before[5])/2)
                split = gap > fps or distance/mean_height > IMAGE_DIRECT_MAX_DISTANCE_HEIGHTS
            else:
                split = True
            if split:
                pieces.append([])
            pieces[-1].append(row)
        for segment_id, values in enumerate(pieces):
            cls = Counter(row[1] for row in values).most_common(1)[0][0]
            segments.append(SimpleNamespace(
                raw_id=raw_id, segment_id=segment_id, class_id=cls,
                vehicle_group=vehicle_group(cls), count=len(values),
                first_frame=values[0][0], last_frame=values[-1][0],
                rows=[values[0], values[-1]],
                start_image=np.array(values[0][7:9]), end_image=np.array(values[-1][7:9]),
                start_image_velocity=endpoint_velocity(values, start=True, coordinate_indices=(7, 8)),
                end_image_velocity=endpoint_velocity(values, start=False, coordinate_indices=(7, 8))))
    starts = sorted((s.first_frame, i) for i, s in enumerate(segments))
    frames = [f for f, _ in starts]
    candidates = []
    for i, first in enumerate(segments):
        if first.count < 2 or first.vehicle_group == 'other':
            continue
        for _, j in starts[bisect_right(frames, first.last_frame):bisect_right(frames, first.last_frame+fps)]:
            second = segments[j]
            gap = second.first_frame-first.last_frame
            if second.count < 2 or first.vehicle_group != second.vehicle_group:
                continue
            if image_space_continuation(first, second, gap=gap, fps=fps):
                error = min(np.linalg.norm(second.start_image-first.end_image-first.end_image_velocity*gap),
                            np.linalg.norm(first.end_image-second.start_image+second.start_image_velocity*gap))
                height = max(1., (first.rows[-1][5]+second.rows[0][5])/2)
                candidates.append(Match(i, j, float(error/height)))
    matches = select_unambiguous_matches(candidates, segments)
    outgoing = {m.predecessor: m.successor for m in matches}
    incoming = {m.successor for m in matches}
    db.execute('CREATE TABLE identity(raw_id INTEGER, segment INTEGER, first_frame INTEGER, last_frame INTEGER, verified_id INTEGER, reason TEXT)')
    verified_id = 0
    for i in sorted((i for i in range(len(segments)) if i not in incoming), key=lambda i: (segments[i].first_frame, segments[i].raw_id)):
        chain = [i]
        while chain[-1] in outgoing:
            chain.append(outgoing[chain[-1]])
        reason = ('not_motor_vehicle' if segments[i].vehicle_group == 'other' else
                  'too_few_observations' if sum(segments[j].count for j in chain) < minimum_observations else '')
        if not reason:
            verified_id += 1
        for j in chain:
            s = segments[j]
            vid = None if reason else verified_id
            db.execute('INSERT INTO identity VALUES (?,?,?,?,?,?)', (s.raw_id, s.segment_id, s.first_frame, s.last_frame, vid, reason))
            if vid is not None:
                db.execute('UPDATE observation SET verified_id=? WHERE raw_id=? AND frame BETWEEN ? AND ?', (vid, s.raw_id, s.first_frame, s.last_frame))
    db.commit()
    return dict(segments=len(segments), candidate_links=len(candidates), merged_links=len(matches), verified_tracks=verified_id)


def export_results(db, output, fps):
    for name, query in [('detections', 'SELECT * FROM observation ORDER BY frame,detection_index'),
                        ('identity', 'SELECT * FROM identity ORDER BY raw_id,segment'),
                        ('trajectories', 'SELECT verified_id,raw_id,frame,media_seconds,(x1+x2)/2 AS bottom_center_x_px,y2 AS bottom_center_y_px FROM observation WHERE verified_id IS NOT NULL ORDER BY verified_id,frame')]:
        cur = db.execute(query)
        with (output / (name+'.csv')).open('w', newline='') as f:
            writer = csv.writer(f); writer.writerow([col[0] for col in cur.description]); writer.writerows(cur)
    with (output/'tracks.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['verified_id','raw_ids','observations','first_frame0','last_frame0','first_media_seconds','last_media_seconds','span_seconds','observed_path_px','observed_interval_seconds','gap_seconds','endpoint_displacement_px'])
        for (vid,) in db.execute('SELECT DISTINCT verified_id FROM observation WHERE verified_id IS NOT NULL ORDER BY verified_id').fetchall():
            rows = db.execute('SELECT frame,(x1+x2)/2,y2,raw_id FROM observation WHERE verified_id=? ORDER BY frame',(vid,)).fetchall()
            distance = seconds = 0.
            for a,b in zip(rows,rows[1:]):
                if b[0]-a[0] == 1:
                    distance += math.hypot(b[1]-a[1], b[2]-a[2]); seconds += 1/fps
            span = (rows[-1][0]-rows[0][0])/fps
            writer.writerow([vid,json.dumps(sorted({r[3] for r in rows})),len(rows),rows[0][0],rows[-1][0],rows[0][0]/fps,rows[-1][0]/fps,span,distance,seconds,max(0.,span-seconds),math.hypot(rows[-1][1]-rows[0][1],rows[-1][2]-rows[0][2])])


def render(db, video, output, fps, width, height, count, codec):
    import cv2
    cap = cv2.VideoCapture(str(video))
    intermediate = output/'verified-mp4v.mp4'
    writer = cv2.VideoWriter(str(intermediate), cv2.VideoWriter_fourcc(*codec), fps, (width,height))
    try:
        if not cap.isOpened() or not writer.isOpened():
            raise RuntimeError('Cannot open video reader/writer')
        for frame in range(count):
            ok, image = cap.read()
            if not ok:
                raise RuntimeError(f'Render decode failed at frame {frame}')
            for x1,y1,x2,y2,raw,vid in db.execute('SELECT x1,y1,x2,y2,raw_id,verified_id FROM observation WHERE frame=?',(frame,)):
                color = (0,255,0) if vid is not None else (0,180,255)
                a,b = (round(x1),round(y1)),(round(x2),round(y2))
                cv2.rectangle(image,a,b,color,2)
                label = f'ID {vid} / OC {raw}' if vid is not None else f'OC {raw}' if raw is not None else 'YOLO'
                cv2.putText(image,label,(a[0],max(15,a[1]-5)),cv2.FONT_HERSHEY_SIMPLEX,.5,color,1)
            writer.write(image)
    finally:
        cap.release(); writer.release()
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-n',
                    '-i',str(intermediate),'-map','0:v:0','-c:v','libx264',
                    '-pix_fmt','yuv420p','-movflags','+faststart',str(output/'verified.mp4')],check=True)


def run(args):
    import cv2
    import numpy as np
    import ultralytics
    from ultralytics import YOLO
    from ultralytics.engine.results import Boxes
    from ultralytics.trackers.oc_sort import OCSORT
    from ultralytics.utils import IterableSimpleNamespace, YAML
    sys.path.insert(0, str(ROOT/'aerialdata'))
    from verify import verify as production_verify

    video, model_path = args.video.resolve(), args.model.resolve()
    if not video.is_file() or not model_path.is_file():
        raise ValueError('Video and model must be existing local files (no automatic download)')
    if not args.no_video and not shutil.which('ffmpeg'):
        raise ValueError('ffmpeg is required for H.264 output; use --no-video to omit rendering')
    output = args.output.resolve() if args.output else ROOT/'test'/'results'/(video.stem+'-tarj')
    if not output.is_relative_to(ROOT/'test') or output == ROOT/'test' or output.exists():
        raise ValueError('Output must be a new subdirectory of ./test/; existing results are preserved')
    config = YAML.load(args.tracker)
    if config.get('tracker_type') != 'ocsort':
        raise ValueError('--tracker must specify OC-SORT')
    cap = cv2.VideoCapture(str(video))
    width,height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps,total = float(cap.get(cv2.CAP_PROP_FPS)),int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not cap.isOpened() or not math.isfinite(fps) or min(width,height,fps,total) <= 0:
        cap.release(); raise ValueError('Invalid video metadata')
    count = total if args.max_frames is None else min(total,args.max_frames)
    minimum = args.minimum_observations or inspect.signature(production_verify).parameters['minimum_observations'].default
    output.mkdir(parents=True)
    summary = dict(status='running',video=str(video),model=str(model_path),tracker=config,
                   ultralytics=ultralytics.__version__,fps=fps,width=width,height=height,
                   source_frames=total,requested_frames=count,minimum_observations=minimum,
                   coordinates='image_pixels',time_basis='frame0 / container_fps',
                   verify_mode='image_only_continuation_and_unambiguous_matching',
                   confidence=args.conf,iou=args.iou,classes=args.classes,device=args.device,
                   nms='explicit_before_ocsort; car/bus/truck grouped, other classes separate',
                   suppressed_detections=0,raw_detections=0,
                   limitations=['No calibration, metres, physical clock, km/h or database service.',
                       'No production metric gates, road ROI, StableIdPostprocessor or gap interpolation.',
                       'Pixel distances depend on perspective; IDs are not guaranteed physical identities.'])
    db = sqlite3.connect(output/'tracks.sqlite3')
    try:
        (output/'tracker.yaml').write_bytes(args.tracker.read_bytes())
        db.execute('CREATE TABLE observation(frame INTEGER,detection_index INTEGER,media_seconds REAL,class_id INTEGER,confidence REAL,x1 REAL,y1 REAL,x2 REAL,y2 REAL,raw_id INTEGER,tracker_x1 REAL,tracker_y1 REAL,tracker_x2 REAL,tracker_y2 REAL,verified_id INTEGER,PRIMARY KEY(frame,detection_index))')
        db.execute('CREATE TABLE nms_audit(frame INTEGER,detection_index INTEGER,class_id INTEGER,confidence REAL,x1 REAL,y1 REAL,x2 REAL,y2 REAL,kept INTEGER,suppressed_by INTEGER,iou REAL,PRIMARY KEY(frame,detection_index))')
        model = YOLO(str(model_path))
        summary['model_end2end'] = bool(getattr(model.model,'end2end',False))
        tracker = OCSORT(IterableSimpleNamespace(**config))
        stride = int(model.model.stride.max().item())
        size = (math.ceil(height/stride)*stride,math.ceil(width/stride)*stride)
        for frame in range(count):
            ok,image = cap.read()
            if not ok:
                raise RuntimeError(f'Unexpected decode failure at frame {frame}/{count}')
            result = model.predict(image,device=args.device,conf=args.conf,iou=args.iou,classes=args.classes,imgsz=size,verbose=False)[0]
            raw_data = result.boxes.data.detach().cpu().numpy()
            keep, suppressed = suppress_overlaps(raw_data,args.iou)
            summary['raw_detections'] += len(raw_data)
            summary['suppressed_detections'] += len(suppressed)
            for idx,det in enumerate(raw_data):
                winner,iou = suppressed.get(idx,(None,None))
                db.execute('INSERT INTO nms_audit VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                           (frame,idx,int(det[5]),float(det[4]),*map(float,det[:4]),int(idx not in suppressed),winner,iou))
            data = raw_data[keep].copy()
            tracks = tracker.update(Boxes(data.copy(),orig_shape=(height,width)))
            assigned, seen_ids = {}, set()
            for track in tracks:
                if len(track)!=8 or not np.isfinite(track).all():
                    raise RuntimeError('Unexpected OC-SORT output')
                idx,tid = int(track[-1]),int(track[4])
                if not 0 <= idx < len(data) or idx in assigned or tid in seen_ids:
                    raise RuntimeError('Invalid/duplicate OC-SORT assignment')
                assigned[idx]=track; seen_ids.add(tid)
            for idx,det in enumerate(data):
                track=assigned.get(idx)
                db.execute('INSERT INTO observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)',
                           (frame,keep[idx],frame/fps,int(det[5]),float(det[4]),*map(float,det[:4]),
                            *([None]*5 if track is None else [int(track[4]),*map(float,track[:4])])))
            # Commit every frame: interruption retains the processed evidence.
            db.commit()
            if frame == 0 or (frame+1) % max(1,round(fps)) == 0:
                print(f'YOLO + OC-SORT: {frame+1}/{count}',flush=True)
        cap.release()
        db.execute('CREATE INDEX raw_frames ON observation(raw_id,frame)')
        db.execute('CREATE INDEX verified_frames ON observation(verified_id,frame)')
        print('Image-only verify...',flush=True)
        summary['verify'] = verify_pixels(db,fps,minimum)
        export_results(db,output,fps)
        cur = db.execute('SELECT * FROM nms_audit ORDER BY frame,detection_index')
        with (output/'nms_audit.csv').open('w',newline='') as f:
            writer=csv.writer(f);writer.writerow([col[0] for col in cur.description]);writer.writerows(cur)
        if not args.no_video:
            print('Rendering verified.mp4...',flush=True)
            render(db,video,output,fps,width,height,count,args.codec)
        summary.update(status='succeeded',processed_frames=count,
                       detections=db.execute('SELECT count(*) FROM observation').fetchone()[0])
        print(json.dumps(summary['verify']),flush=True)
        print(f'Output: {output}',flush=True)
    except BaseException as exc:
        summary.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        cap.release(); db.close()
        (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video',type=Path)
    parser.add_argument('--model',type=Path,required=True,help='Existing local YOLO model')
    parser.add_argument('--tracker',type=Path,default=ROOT/'aerialdata'/'road_ocsort.yaml')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--device',default='0',help='Ultralytics device, e.g. 0 or cpu')
    parser.add_argument('--conf',type=float,default=.10)
    parser.add_argument('--iou',type=float,default=.45)
    parser.add_argument('--classes',type=int,nargs='+',help='Optional detector class filter; default all')
    parser.add_argument('--minimum-observations',type=int,help='Default: production verify minimum observations')
    parser.add_argument('--max-frames',type=int,help='Process first N frames for a smoke test')
    parser.add_argument('--codec',default='mp4v')
    parser.add_argument('--no-video',action='store_true')
    args=parser.parse_args()
    if not 0 <= args.conf <= 1 or not 0 <= args.iou <= 1 or len(args.codec)!=4:
        parser.error('Invalid confidence, IoU or codec')
    if any(v is not None and v<=0 for v in [args.max_frames,args.minimum_observations]):
        parser.error('Frame/observation limits must be positive')
    run(args)


if __name__ == '__main__':
    main()
