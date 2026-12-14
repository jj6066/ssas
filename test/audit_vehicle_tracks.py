#!/usr/bin/env python3
"""Audit saved detections; never infer physical identity or change assignments."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import subprocess

import cv2
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--vehicle-classes', type=int, nargs='+', required=True)
    parser.add_argument('--sheet-rows', type=int, required=True)
    args = parser.parse_args()
    if args.sheet_rows < 1:
        parser.error('sheet-rows must be positive')
    root = Path(__file__).resolve().parent
    output = args.output.resolve()
    if output.exists() or output.is_relative_to(root.parent):
        parser.error('output must be a new directory outside the source tree')
    source = json.loads((args.result / 'summary.json').read_text())
    if source['status'] != 'succeeded':
        raise ValueError('Source processing did not succeed')
    with (args.result / 'detections.csv').open() as handle:
        rows = list(csv.DictReader(handle))
    by_frame, by_track = defaultdict(list), defaultdict(list)
    for row in rows:
        for key in ('frame', 'class_id', 'raw_id', 'verified_id'):
            row[key] = int(row[key]) if row[key] else None
        for key in ('x1', 'y1', 'x2', 'y2'):
            row[key] = float(row[key])
        by_frame[row['frame']].append(row)
        if row['verified_id'] is not None:
            by_track[row['verified_id']].append(row)
    output.mkdir(parents=True)
    records, gaps, samples = [], [], defaultdict(list)
    crops = {}
    for tid, observations in sorted(by_track.items()):
        observations.sort(key=lambda r: r['frame'])
        frames = [r['frame'] for r in observations]
        assert len(frames) == len(set(frames)), 'Repeated ID within a frame'
        track_gaps = [(a, b) for a, b in zip(observations, observations[1:])
                      if b['frame'] > a['frame'] + 1]
        missing = sum(b['frame'] - a['frame'] - 1 for a, b in track_gaps)
        record = dict(verified_id=tid, observations=len(frames), first_frame=frames[0],
                      last_frame=frames[-1], missing_inside_span=missing,
                      gap_events=len(track_gaps), raw_ids=sorted({r['raw_id'] for r in observations}),
                      class_counts=dict(Counter(r['class_id'] for r in observations)))
        records.append(record)
        for a, b in track_gaps:
            gaps.append(dict(verified_id=tid, before_frame=a['frame'], after_frame=b['frame'],
                             missing_frames=b['frame']-a['frame']-1))
        selected = [observations[0], observations[len(observations)//2], observations[-1]]
        if track_gaps:
            selected.extend(max(track_gaps, key=lambda pair: pair[1]['frame']-pair[0]['frame']))
        for column, row in enumerate(selected):
            samples[row['frame']].append((tid, column, row))
    classes = []
    for cls in sorted({r['class_id'] for r in rows}):
        subset = [r for r in rows if r['class_id'] == cls]
        classes.append(dict(class_id=cls, detections=len(subset),
                            no_raw_id=sum(r['raw_id'] is None for r in subset),
                            no_verified_id=sum(r['verified_id'] is None for r in subset)))
    vehicles = [r for r in rows if r['class_id'] in args.vehicle_classes]
    report = dict(status='running', source=str(args.result.resolve()), video=source['video'],
                  source_detection_sha256=hashlib.sha256((args.result/'detections.csv').read_bytes()).hexdigest(),
                  vehicle_classes=args.vehicle_classes, class_counts=classes,
                  vehicle_detection_observations=len(vehicles),
                  vehicle_observations_without_raw_id=sum(r['raw_id'] is None for r in vehicles),
                  vehicle_observations_without_verified_id=sum(r['verified_id'] is None for r in vehicles),
                  verified_ids=len(records), tracks_with_gaps=sum(r['gap_events'] > 0 for r in records),
                  gap_events=len(gaps), missing_inside_track_spans=sum(r['missing_inside_span'] for r in records),
                  limitations=['Detection observations are not unique physical vehicles.',
                               'Undetected vehicles and identity switches need visual ground truth.',
                               'No-gap tracks can still switch identity; gaps may be real occlusions.',
                               'Crops are review evidence, not automatic identity validation.'])
    for name, data in [('tracks.json', records), ('gaps.json', gaps)]:
        (output/name).write_text(json.dumps(data, indent=2)+'\n')
    cap = cv2.VideoCapture(source['video'])
    width, height = source['width'], source['height']
    writer = cv2.VideoWriter(str(output/'review-mp4v.mp4'), cv2.VideoWriter_fourcc(*'mp4v'),
                             source['fps'], (width, height))
    if not cap.isOpened() or not writer.isOpened():
        raise RuntimeError('Cannot open video input/output')
    trail = np.zeros((height, width, 3), dtype=np.uint8)
    previous = {}
    for frame in range(source['processed_frames']):
        ok, original = cap.read()
        if not ok:
            raise RuntimeError(f'Cannot decode frame {frame}')
        for tid, column, row in samples[frame]:
            x1,y1 = max(0,int(row['x1'])),max(0,int(row['y1']))
            x2,y2 = min(width,int(np.ceil(row['x2']))),min(height,int(np.ceil(row['y2'])))
            crop = original[y1:y2,x1:x2]
            if not crop.size:
                raise ValueError('Empty crop')
            tile = np.zeros((150,240,3), dtype=np.uint8)
            scale = min(240/crop.shape[1],120/crop.shape[0])
            resized = cv2.resize(crop, (max(1,round(crop.shape[1]*scale)),max(1,round(crop.shape[0]*scale))))
            tile[30:30+resized.shape[0],:resized.shape[1]] = resized
            cv2.putText(tile,f'V{tid} OC{row["raw_id"]} f{frame}',(4,20),cv2.FONT_HERSHEY_SIMPLEX,.45,(255,255,255),1)
            crops[tid,column] = tile
        annotations = []
        for row in by_frame[frame]:
            tid = row['verified_id']
            if tid is None and row['class_id'] not in args.vehicle_classes:
                continue
            color = (0,255,255) if tid is None else (0,255,0)
            if tid is not None:
                point = (round((row['x1']+row['x2'])/2),round(row['y2']))
                if tid in previous and previous[tid][0] == frame-1:
                    cv2.line(trail,previous[tid][1],point,color,1)
                previous[tid] = (frame,point)
            annotations.append((row,color))
        image = cv2.addWeighted(original,1,trail,.65,0)
        for row,color in annotations:
            x,y = round(row['x1']),round(row['y1'])
            cv2.rectangle(image,(x,y),(round(row['x2']),round(row['y2'])),color,1)
            label = f'V{row["verified_id"]} OC{row["raw_id"]}' if row['verified_id'] is not None else f'UNASSIGNED OC{row["raw_id"]}'
            cv2.putText(image,label,(x,max(12,y-3)),cv2.FONT_HERSHEY_SIMPLEX,.35,color,1)
        cv2.putText(image,f'Frame {frame} | green: saved ID | yellow: no final ID | observed trails only',
                    (10,20),cv2.FONT_HERSHEY_SIMPLEX,.48,(255,255,255),1)
        writer.write(image)
    cap.release()
    writer.release()
    ordered = sorted(records,key=lambda r:(-r['missing_inside_span'],r['verified_id']))
    for start in range(0,len(ordered),args.sheet_rows):
        group = ordered[start:start+args.sheet_rows]
        sheet = np.zeros((len(group)*150,5*240,3),dtype=np.uint8)
        for index,record in enumerate(group):
            for col in range(5):
                tile = crops.get((record['verified_id'],col))
                if tile is not None:
                    sheet[index*150:(index+1)*150,col*240:(col+1)*240] = tile
        if not cv2.imwrite(str(output/f'tracks-{start//args.sheet_rows+1:03d}.jpg'),sheet):
            raise RuntimeError('Could not write sheet')
    subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(output/'review-mp4v.mp4'),
                    '-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(output/'review.mp4')],check=True)
    report.update(status='succeeded',decoded_frames=source['processed_frames'],
                  contact_sheet_order='descending missing frames; columns first/middle/last/largest-gap-before/after')
    (output/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
