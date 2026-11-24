#!/usr/bin/env python3
"""Offline saved YOLO detections -> installed OC-SORT. No inference or database access."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
from collections import Counter

import cv2
import numpy as np
import ultralytics
from ultralytics.engine.results import Boxes
from ultralytics.trackers.oc_sort import OCSORT
from ultralytics.utils import IterableSimpleNamespace, YAML


def read_labels(path, width, height):
    rows = []
    if path is None:
        return np.empty((0, 6), dtype=np.float32)
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        fields = list(map(float, line.split()))
        if len(fields) != 6:
            raise ValueError(f'{path}:{number}: expected class cx cy w h confidence (6 fields)')
        cls, x, y, w, h, score = fields
        if not np.isfinite(fields).all() or int(cls) != cls or cls < 0 or not 0 <= score <= 1:
            raise ValueError(f'{path}:{number}: invalid class/confidence/finite values')
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            raise ValueError(f'{path}:{number}: expected normalized YOLO box')
        rows.append([(x-w/2)*width, (y-h/2)*height,
                     (x+w/2)*width, (y+h/2)*height, score, cls])
    return np.asarray(rows, dtype=np.float32).reshape(-1, 6)


def replay(args):
    root = Path(__file__).resolve().parent
    output = args.output.resolve()
    if not output.is_relative_to(root) or output == root:
        raise ValueError('Output must be a NEW subdirectory of ./test/')
    if output.exists():
        raise ValueError('Output exists; use a new directory to preserve prior evidence')
    cap = cv2.VideoCapture(str(args.video))
    if not cap.isOpened():
        raise ValueError('Cannot open reference video')
    width, height = int(cap.get(3)), int(cap.get(4))
    fps, total = float(cap.get(cv2.CAP_PROP_FPS)), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    if min(width, height, fps, total) <= 0:
        raise ValueError('Invalid video metadata')
    files = {}
    for p in args.labels.glob('*.txt'):
        match = re.fullmatch(re.escape(args.prefix) + r'_(\d+)', p.stem)
        if match:
            frame = int(match[1])-args.label_offset
            if frame in files or not 0 <= frame < total:
                raise ValueError(f'Duplicate/out-of-video label frame: {p}')
            files[frame] = p
    if not files:
        raise ValueError('No labels match the explicit prefix and offset')
    end = total if args.end_frame is None else args.end_frame
    if not 0 < end <= total:
        raise ValueError('Invalid exclusive end frame')
    missing = [i for i in range(end) if i not in files]
    if missing and args.missing_labels != 'empty':
        raise ValueError(f'{len(missing)} labels missing; explicitly use --missing-labels empty if these mean no detections')
    config = YAML.load(args.tracker)
    if config.get('tracker_type') != 'ocsort':
        raise ValueError('This controlled baseline only supports ocsort')
    tracker = OCSORT(IterableSimpleNamespace(**config))
    output.mkdir(parents=True)
    (output/'tracker.yaml').write_bytes(args.tracker.read_bytes())
    history, events, classes = {}, [], Counter()
    detections = matched = 0
    labels_hash = hashlib.sha256()
    with (output/'observations.csv').open('w') as f, (output/'frames.csv').open('w') as ff:
        writer = csv.writer(f)
        writer.writerow(['frame0','label_frame','detection_index','class','confidence','x1','y1','x2','y2',
                         'ocsort_id','tracker_x1','tracker_y1','tracker_x2','tracker_y2','bbox_error_px'])
        frames = csv.writer(ff)
        frames.writerow(['frame0','media_seconds','detections','assigned','missing_label','new_ids','resumed_ids'])
        for frame in range(end):
            file = files.get(frame)
            labels_hash.update(f'{frame}\n'.encode())
            labels_hash.update(file.read_bytes() if file else b'<missing>')
            data = read_labels(file, width, height)
            tracks = tracker.update(Boxes(data, orig_shape=(height, width)))
            assigned = {}
            new_ids = resumed = 0
            for row in tracks:
                if len(row) != 8:
                    raise ValueError('Installed OC-SORT output layout changed')
                idx, tid = int(row[-1]), int(row[4])
                if not 0 <= idx < len(data) or idx in assigned:
                    raise ValueError('Invalid/duplicate tracker detection index')
                assigned[idx] = row
                det = data[idx]
                point = np.array([(det[0]+det[2])/2, det[3]])
                error = float(np.linalg.norm(row[:4]-det[:4]))
                previous = history.get(tid)
                event = dict(frame0=frame, detection_index=idx, track_id=tid,
                             bbox_error_px=error, bbox=[float(x) for x in det[:4]],
                             tracker_bbox=[float(x) for x in row[:4]])
                if previous:
                    gap = frame-previous['last_frame']
                    distance = float(np.linalg.norm(point-previous['point']))
                    event.update(gap_frames=gap, displacement_px=distance,
                                 displacement_box_heights=distance/max(float(det[3]-det[1]),1e-9),
                                 previous_frame0=previous['last_frame'],
                                 previous_bbox=previous['bbox'])
                    resumed += gap > 1
                    previous['resumptions'] += gap > 1
                    previous['max_gap'] = max(previous['max_gap'],gap)
                else:
                    new_ids += 1
                    previous = dict(first_frame=frame, count=0, resumptions=0, max_gap=0)
                    history[tid] = previous
                previous.update(last_frame=frame, point=point, bbox=event['bbox'], count=previous['count']+1)
                events.append(event)
            for idx, det in enumerate(data):
                row = assigned.get(idx)
                tail = (['']*6 if row is None else [int(row[4]), *row[:4],float(np.linalg.norm(row[:4]-det[:4]))])
                writer.writerow([frame,frame+args.label_offset,idx,int(det[5]),float(det[4]),*det[:4],*tail])
                classes[int(det[5])] += 1
            detections += len(data); matched += len(assigned)
            frames.writerow([frame,frame/fps,len(data),len(assigned),int(file is None),new_ids,resumed])
            if frame and frame % 2000 == 0:
                print(f'{frame}/{end} frames, {len(history)} IDs',flush=True)
    with (output/'tracks.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['ocsort_id','first_frame0','last_frame0','observations','resumptions','max_gap_frames'])
        for tid,h in history.items():
            w.writerow([tid,h['first_frame'],h['last_frame'],h['count'],h['resumptions'],h['max_gap']])
    rankings = {
        'bbox_error': sorted(events,key=lambda x:x['bbox_error_px'],reverse=True)[:args.top],
        'displacement': sorted((e for e in events if 'displacement_px' in e),key=lambda x:x['displacement_box_heights'],reverse=True)[:args.top],
    }
    (output/'ranked_events.json').write_text(json.dumps(rankings,indent=2))
    counts=np.array([h['count'] for h in history.values()])
    errors=np.array([e['bbox_error_px'] for e in events])
    summary=dict(video=str(args.video.resolve()),labels=str(args.labels.resolve()),prefix=args.prefix,
        label_offset=args.label_offset,frames=end,video_frames=total,fps=fps,width=width,height=height,
        tracker_config=config,ultralytics_version=ultralytics.__version__,
        tracker_source=str(sys.modules[OCSORT.__module__].__file__),
        tracker_source_sha256=hashlib.sha256(Path(sys.modules[OCSORT.__module__].__file__).read_bytes()).hexdigest(),
        labels_sha256=labels_hash.hexdigest(),missing_label_frames0=missing,detections=detections,
        assigned_detections=matched,unassigned_detections=detections-matched,ocsort_ids=len(history),
        observation_count_quantiles={} if not len(counts) else dict(zip(['min','p50','p90','max'],np.quantile(counts,[0,.5,.9,1]).tolist())),
        bbox_error_px_quantiles={} if not len(errors) else dict(zip(['p50','p90','p99','max'],np.quantile(errors,[.5,.9,.99,1]).tolist())),
        classes=dict(classes),limits=['No ground-truth ID switches measured. IDs are not vehicle counts.',
          'Saved detection confidence/class filters are upstream and cannot be recovered.',
          'Raw OC-SORT only: no road mask, StableIdPostprocessor, interpolation, verify or database.',
          'Frame gap is media time; network capture refresh intervals are not inferred.',
          'Reference video may already have YOLO overlays; labels drive tracking, not video pixels.'])
    (output/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False))
    if args.preview_radius is not None:
        make_previews(args.video,output,rankings,args.preview_radius,fps)
    print(json.dumps({k:summary[k] for k in ['frames','detections','assigned_detections','ocsort_ids','observation_count_quantiles','bbox_error_px_quantiles']},indent=2))


def make_previews(video,output,rankings,radius,fps):
    """Render per-detection correspondence around ranked events, without seeking labels by row order."""
    selected=sorted({e['frame0'] for entries in rankings.values() for e in entries})
    wanted={i for n in selected for i in range(max(0,n-radius),n+radius+1)}
    records={i:[] for i in wanted}
    with (output/'observations.csv').open() as f:
        for row in csv.DictReader(f):
            frame=int(row['frame0'])
            if frame in records:records[frame].append(row)
    cap=cv2.VideoCapture(str(video));directory=output/'previews';directory.mkdir()
    for center in selected:
        cap.set(cv2.CAP_PROP_POS_FRAMES,max(0,center-radius))
        writer=None
        for frame in range(max(0,center-radius),center+radius+1):
            ok,image=cap.read()
            if not ok:break
            for row in records[frame]:
                box=[int(round(float(row[k]))) for k in ['x1','y1','x2','y2']]
                cv2.rectangle(image,tuple(box[:2]),tuple(box[2:]),(0,255,255),1)
                if row['ocsort_id']:
                    t=[int(round(float(row[k]))) for k in ['tracker_x1','tracker_y1','tracker_x2','tracker_y2']]
                    cv2.rectangle(image,tuple(t[:2]),tuple(t[2:]),(0,255,0),2)
                    cv2.putText(image,'OC '+row['ocsort_id'],(t[0],max(18,t[1]-5)),cv2.FONT_HERSHEY_SIMPLEX,.6,(0,255,0),2)
            cv2.putText(image,f'frame0={frame} yellow=detection green=OC-SORT',(12,image.shape[0]-18),cv2.FONT_HERSHEY_SIMPLEX,.65,(255,255,255),2)
            if writer is None:
                writer=cv2.VideoWriter(str(directory/f'event-{center}.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),fps,(image.shape[1],image.shape[0]))
                if not writer.isOpened():raise ValueError('Preview encoder failed')
            writer.write(image)
            if frame==center:cv2.imwrite(str(directory/f'event-{center}.jpg'),image)
        if writer:writer.release()
    cap.release()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--labels',type=Path,required=True);p.add_argument('--prefix',required=True)
    p.add_argument('--video',type=Path,required=True);p.add_argument('--tracker',type=Path,required=True)
    p.add_argument('--label-offset',type=int,required=True,help='YOLO filename frame number minus zero-based video frame')
    p.add_argument('--missing-labels',choices=['error','empty'],default='error')
    p.add_argument('--output',type=Path,required=True);p.add_argument('--end-frame',type=int)
    p.add_argument('--top',type=int,required=True);p.add_argument('--preview-radius',type=int)
    a=p.parse_args()
    if a.top<=0 or (a.preview_radius is not None and a.preview_radius<0):p.error('Invalid ranking/preview range')
    replay(a)

if __name__=='__main__':main()
