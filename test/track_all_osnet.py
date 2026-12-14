"""Multi-target extension of the supplied OC12 appearance association.

Original programs are imported read-only. Output must be outside /var/www.
All thresholds below are copied from track_target.py, except birth confidence
which is an explicit argument. Multi-target extension: compatible class groups,
best-candidate one-to-one arbitration, automatic births, pending reservations.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import cv2
import numpy as np
from track_target import Motion, iou, measure


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Target:
    def __init__(self, tid, frame, index, boxes, features, group):
        self.tid, self.group = tid, group
        self.kf = Motion(boxes[index, :4])
        self.gallery = [features[index].copy()]
        self.gallery_frames = [frame]
        self.recent = features[index].copy()
        self.lost = 0
        self.expired = False
        self.pending_box = None
        self.pending_count = 0
        self.prediction = boxes[index, :4].copy()

    def rank(self, boxes, features, ids):
        self.prediction = self.kf.predict(self.lost)
        p = measure(self.prediction)
        ranked = []
        for j in ids:
            b, conf = boxes[j, :4], float(boxes[j, 4])
            z = measure(b)
            if conf < .10 or z[2] < 10 or z[3] < 20:
                continue
            ov = iou(self.prediction, b)
            delta = np.abs(z[:2]-p[:2])
            norm = np.maximum(p[2:],z[2:])*np.array([.70,.65])+8.
            distance = float(np.linalg.norm(delta/norm))
            shape_delta = float(np.mean(np.abs(np.log(np.maximum(z[2:],1)/np.maximum(p[2:],1)))))
            if distance > 2.7+min(self.lost,30)*.045 or shape_delta > .65+min(self.lost,10)*.02:
                continue
            noise = max(z[3],30.)*.04*(1.3-conf)
            center_S = self.kf.P[:2,:2]+np.eye(2)*(noise**2)
            center_S += np.diag((.08*np.maximum(z[2:],p[2:]))**2)
            center_delta = z[:2]-p[:2]
            mahalanobis = float(center_delta @ np.linalg.solve(center_S,center_delta))
            if mahalanobis > 16.:
                continue
            app = .75*float(np.max(np.stack(self.gallery)@features[j]))+.25*float(self.recent@features[j])
            if app < (.54 if self.lost==0 else (.70 if self.lost<10 else .76)):
                continue
            if app < .70 and (ov < .45 or shape_delta > .35):
                continue
            rank = .60*app+.24*np.exp(-.5*distance**2)+.11*ov+.05*conf
            if rank >= .53:
                ranked.append((float(rank),int(j),app,ov,shape_delta))
        ranked.sort(reverse=True)
        margin = ranked[0][0]-ranked[1][0] if len(ranked)>1 else None
        best = ranked[0] if ranked else None
        if best is not None and self.lost>0 and margin is not None and margin<.025:
            best = None
        return best, margin

    def miss(self, state='PREDICTED', reset=True):
        if reset:
            self.pending_box = None
            self.pending_count = 0
        self.lost += 1
        self.expired = self.lost > 50
        return dict(state='EXPIRED' if self.expired else state, detection_index=None,
                    bbox=None if self.expired else self.prediction.tolist(), gap_frames=self.lost,
                    appearance_similarity=None, association_score=None, gallery_updated=False)

    def accept(self, frame, best, boxes, features, ids):
        rank, selected, app, overlap, shape_delta = best
        det, feat = boxes[selected], features[selected]
        if self.lost >= 3:
            if self.pending_box is not None and iou(self.pending_box,det[:4])>=.25:
                self.pending_count += 1
            else:
                self.pending_count = 1
            self.pending_box = det[:4].copy()
            if self.pending_count < 3:
                return self.miss('TENTATIVE',reset=False)
        self.pending_box = None
        self.pending_count = 0
        prior_lost, self.lost = self.lost, 0
        self.kf.update(det[:4],float(det[4]))
        b = det[:4].copy()
        area = max(float(np.prod(b[2:]-b[:2])),1.)
        foreground_overlap = 0.
        for j in ids:
            if j==selected or boxes[j,3]<=b[3]+5:
                continue
            other = boxes[j,:4]
            lo,hi = np.maximum(b[:2],other[:2]),np.minimum(b[2:],other[2:])
            foreground_overlap = max(foreground_overlap,float(np.maximum(hi-lo,0).prod()/area))
        clean = (det[4]>=.30 and foreground_overlap<.25 and shape_delta<.35
                 and b[3]-b[1]>=45 and app>=.67 and prior_lost==0)
        updated = False
        if clean:
            self.recent = .92*self.recent+.08*feat
            self.recent /= max(np.linalg.norm(self.recent),1e-12)
            if frame-self.gallery_frames[-1]>=4:
                self.gallery.append(feat.copy())
                self.gallery_frames.append(frame)
                if len(self.gallery)>16:
                    del self.gallery[1]
                    del self.gallery_frames[1]
                updated = True
        return dict(state='REACQUIRED' if prior_lost else 'OBSERVED',detection_index=selected,
                    bbox=b.tolist(),gap_frames=prior_lost,appearance_similarity=float(app),
                    association_score=float(rank),gallery_updated=updated)


def arbitrate(proposals):
    """Only best candidates compete; close cross-track scores stay unassigned.

    The original .025 ambiguity margin is also applied across tracks. A tentative
    winner reserves its detection until confirmed, so it cannot start another ID.
    """
    contenders = defaultdict(list)
    for tid,(best,margin) in proposals.items():
        if best is not None:
            contenders[best[1]].append((best[0],tid))
    winners = set()
    for candidate, values in contenders.items():
        values.sort(reverse=True)
        if len(values)==1 or values[0][0]-values[1][0]>=.025:
            winners.add(values[0][1])
    return winners, set(contenders)


def build_cache(args, out):
    """Keep supplied multi-scale person/motorcycle cache; add other vehicles."""
    cached = np.load(args.cache)
    boxes0, feats0 = cached['detections'],cached['features']
    frames0 = cached['frame']
    original = json.loads((args.result/'summary.json').read_text())
    if Path(original['video']).resolve()!=args.video.resolve():
        raise ValueError('Saved detection source video differs')
    cap = cv2.VideoCapture(str(args.video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    width,height,total = (int(cap.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH,cv2.CAP_PROP_FRAME_HEIGHT,cv2.CAP_PROP_FRAME_COUNT))
    if (total!=len(cached['counts']) or total!=original['processed_frames'] or
            width!=int(cached['width']) or height!=int(cached['height']) or not np.isclose(fps,float(cached['fps']))):
        raise ValueError('Cache/video metadata mismatch')
    extra = defaultdict(list)
    present = set(boxes0[:,5].astype(int))
    wanted = {c for group in args.groups for c in group}
    with (args.result/'detections.csv').open() as handle:
        for row in csv.DictReader(handle):
            if int(row['class_id']) in wanted-present:
                extra[int(row['frame'])].append([float(row[k]) for k in ('x1','y1','x2','y2','confidence','class_id')])
    sys.path.insert(0,str(args.runtime_dir.resolve()))
    from onnx_models import AppearanceEncoder
    encoder = AppearanceEncoder(path=args.osnet_model)
    all_boxes,all_features,all_frames,origins,counts = [],[],[],[],[]
    began = time.monotonic()
    for frame in range(total):
        ok,image = cap.read()
        if not ok:
            raise RuntimeError(f'Video decode failed at {frame}')
        ids = np.flatnonzero((frames0==frame)&np.isin(boxes0[:,5],list(wanted)))
        additional = np.asarray(extra[frame],dtype=np.float32).reshape(-1,6)
        features = encoder.encode(image,additional)
        b = np.concatenate([boxes0[ids],additional])
        f = np.concatenate([feats0[ids],features])
        all_boxes.extend(b);all_features.extend(f);all_frames.extend([frame]*len(b))
        origins.extend(['reference_multiscale']*len(ids)+['saved_full_frame']*len(additional))
        counts.append(len(b))
        if (frame+1)%max(1,round(fps))==0:
            print(f'OSNet cache {frame+1}/{total}, {time.monotonic()-began:.1f}s',flush=True)
    cap.release()
    data = dict(detections=np.asarray(all_boxes,np.float32),features=np.asarray(all_features,np.float32),
                frame=np.asarray(all_frames,np.int32),counts=np.asarray(counts,np.int32),
                origin=np.asarray(origins),fps=np.float32(fps),width=np.int32(width),height=np.int32(height))
    if not np.isfinite(data['features']).all() or not np.allclose(np.linalg.norm(data['features'],axis=1),1,atol=1e-4):
        raise ValueError('Invalid OSNet features')
    np.savez_compressed(out/'all_detections_osnet.npz',**data)
    return data


def track(data, groups, birth_confidence, out):
    boxes,features = data['detections'],data['features']
    offsets = np.r_[0,np.cumsum(data['counts'])]
    targets, records, detections = [], [], []
    group_for = {c:i for i,g in enumerate(groups) for c in g}
    for frame in range(len(data['counts'])):
        ids = np.arange(offsets[frame],offsets[frame+1])
        group_ids = {g:np.asarray([j for j in ids if group_for[int(boxes[j,5])]==g and boxes[j,4]>=.10],dtype=int)
                     for g in range(len(groups))}
        active = [t for t in targets if not t.expired]
        proposals = {t.tid:t.rank(boxes,features,group_ids[t.group]) for t in active}
        winners,reserved = arbitrate(proposals)
        used = {}
        for target in active:
            best,margin = proposals[target.tid]
            row = target.accept(frame,best,boxes,features,group_ids[target.group]) if target.tid in winners else target.miss()
            row.update(frame=frame,time_s=frame/float(data['fps']),track_id=target.tid,group=target.group,
                       candidate_margin=margin,proposed_detection=None if best is None else best[1])
            records.append(row)
            if row['detection_index'] is not None:
                used[row['detection_index']] = target.tid
        for j in ids:
            z = measure(boxes[j,:4])
            if j not in reserved and j not in used and boxes[j,4]>=birth_confidence and z[2]>=10 and z[3]>=20:
                target = Target(len(targets)+1,frame,j,boxes,features,group_for[int(boxes[j,5])])
                targets.append(target); used[int(j)] = target.tid
                records.append(dict(frame=frame,time_s=frame/float(data['fps']),track_id=target.tid,group=target.group,
                    state='INITIALIZED',detection_index=int(j),bbox=boxes[j,:4].tolist(),gap_frames=0,
                    appearance_similarity=1.,association_score=None,gallery_updated=True,
                    candidate_margin=None,proposed_detection=int(j)))
        assert len(used.values())==len(set(used.values())), 'Repeated track assignment'
        for j in ids:
            detections.append(dict(frame=frame,detection_index=int(j),class_id=int(boxes[j,5]),
                track_id=used.get(int(j)),status='OBSERVED' if j in used else 'RESERVED' if j in reserved else 'UNASSIGNED'))
        if (frame+1)%max(1,round(float(data['fps'])))==0:
            print(f'Association {frame+1}/{len(data["counts"])} tracks={len(targets)}',flush=True)
    (out/'tracks.json').write_text(json.dumps(records,separators=(',',':')))
    with (out/'assignments.csv').open('w',newline='') as handle:
        w = csv.DictWriter(handle,fieldnames=list(detections[0]));w.writeheader();w.writerows(detections)
    return records,detections


def render(args,data,records,assignments,out):
    by_frame, track_rows = defaultdict(list),defaultdict(list)
    for row in records:
        if row['detection_index'] is not None:
            by_frame[row['frame']].append(row)
            track_rows[row['track_id']].append(row)
    unassigned = defaultdict(list)
    for row in assignments:
        if row['track_id'] is None:
            unassigned[row['frame']].append(row)
    cap = cv2.VideoCapture(str(args.video))
    width,height = int(data['width']),int(data['height'])
    writer = cv2.VideoWriter(str(out/'tracking-mp4v.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),float(data['fps']),(width,height))
    if not cap.isOpened() or not writer.isOpened():
        raise RuntimeError('Cannot open render stream')
    trail = np.zeros((height,width,3),np.uint8); previous = {}
    samples = defaultdict(list)
    for tid,rows in track_rows.items():
        for col,row in enumerate([rows[0],rows[len(rows)//2],rows[-1]]):
            samples[row['frame']].append((tid,col,row))
    tiles = {}
    for frame in range(len(data['counts'])):
        ok,original = cap.read()
        if not ok: raise RuntimeError(f'Render decode failed {frame}')
        for tid,col,row in samples[frame]:
            x1,y1,x2,y2 = np.round(row['bbox']).astype(int)
            crop = original[max(0,y1):min(height,y2),max(0,x1):min(width,x2)]
            tile = np.zeros((150,240,3),np.uint8)
            if crop.size:
                scale = min(240/crop.shape[1],120/crop.shape[0])
                resized = cv2.resize(crop,(max(1,round(crop.shape[1]*scale)),max(1,round(crop.shape[0]*scale))))
                tile[30:30+resized.shape[0],:resized.shape[1]] = resized
            cls = int(data['detections'][row['detection_index'],5])
            cv2.putText(tile,f'ID{tid} class{cls} f{frame}',(4,20),cv2.FONT_HERSHEY_SIMPLEX,.45,(255,255,255),1)
            tiles[tid,col] = tile
        for row in by_frame[frame]:
            tid = row['track_id']; b = row['bbox']; point = (round((b[0]+b[2])/2),round(b[3]))
            cls = int(data['detections'][row['detection_index'],5])
            color = (255,180,0) if cls==0 else (0,255,0)
            if tid in previous and previous[tid][0]==frame-1:
                cv2.line(trail,previous[tid][1],point,color,1)
            previous[tid] = (frame,point)
        image = cv2.addWeighted(original,1,trail,.6,0)
        for row in by_frame[frame]:
            b = np.round(row['bbox']).astype(int);j = row['detection_index'];cls = int(data['detections'][j,5])
            color = (255,180,0) if cls==0 else (0,255,0)
            cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),color,1)
            label = ('P' if cls==0 else 'V')+str(row['track_id'])
            cv2.putText(image,label,(int(b[0]),max(35,int(b[1])-3)),cv2.FONT_HERSHEY_SIMPLEX,.42,color,1)
        for row in unassigned[frame]:
            b = np.round(data['detections'][row['detection_index'],:4]).astype(int)
            cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),(0,255,255),1)
        cv2.putText(image,f'YOLO26 + supplied OSNet method | frame {frame} | P:person V:vehicle yellow:unassigned',
                    (8,20),cv2.FONT_HERSHEY_SIMPLEX,.47,(255,255,255),1)
        writer.write(image)
    cap.release();writer.release()
    tids = sorted(track_rows)
    for start in range(0,len(tids),args.sheet_rows):
        group = tids[start:start+args.sheet_rows]
        sheet = np.vstack([np.hstack([tiles[tid,col] for col in range(3)]) for tid in group])
        cv2.imwrite(str(out/f'tracks-{start//args.sheet_rows+1:03d}.jpg'),sheet)
    subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(out/'tracking-mp4v.mp4'),'-c:v','libx264',
                    '-pix_fmt','yuv420p','-movflags','+faststart',str(out/'tracking.mp4')],check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('video','cache','result','runtime-dir','osnet-model','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--class-groups',nargs='+',required=True,help='Disjoint comma-separated compatible COCO classes')
    p.add_argument('--birth-confidence',type=float,required=True)
    p.add_argument('--sheet-rows',type=int,required=True)
    args = p.parse_args()
    args.groups = [tuple(map(int,g.split(','))) for g in args.class_groups]
    flat = [c for g in args.groups for c in g]
    if len(flat)!=len(set(flat)) or not 0<=args.birth_confidence<=1 or args.sheet_rows<1:
        p.error('Invalid class groups, birth confidence or sheet rows')
    out = args.output.resolve()
    if out.exists() or out.is_relative_to(Path('/var/www')):
        p.error('Output must be new and outside /var/www')
    out.mkdir(parents=True)
    preserved = [Path(__file__).with_name(n) for n in ('tarj.py','track_target.py','target_reid.py')]
    report = dict(status='running',method='Supplied OC12 OSNet association extended to multiple targets',
        inputs={key:str(value) for key,value in vars(args).items() if isinstance(value,Path)},
        input_hashes={str(path):sha(path) for path in (args.video,args.cache,args.osnet_model,args.result/'detections.csv')},
        preserved_program_hashes={str(path):sha(path) for path in preserved},
        program_sha256=sha(__file__),groups=args.groups,birth_confidence=args.birth_confidence,
        changes_from_single_target=['Automatic births from unused high-confidence detections',
            'Class-compatible one-to-one best-candidate arbitration; cross-track margin uses original 0.025',
            'Tentative candidate reservations prevent duplicate births',
            'Person/motorcycle use existing multiscale cache; other vehicles use saved full-frame YOLO26 detections'],
        limitations=['No plate OCR; OSNet is the supplied person-ReID model, not a vehicle-trained model',
            'Person and motorcycle tracks remain separate, so IDs are not physical vehicle counts',
            'Original 10x20 size gate and 50-frame expiry retained; no guarantee of complete tracking',
            'No ground-truth identity metrics; no production API, database or services used'])
    began = time.monotonic()
    try:
        data = build_cache(args,out)
        records,assignments = track(data,args.groups,args.birth_confidence,out)
        render(args,data,records,assignments,out)
        observed = [r for r in records if r['detection_index'] is not None]
        assert len(observed)==sum(r['track_id'] is not None for r in assignments)
        assert len({(r['frame'],r['detection_index']) for r in observed})==len(observed)
        report.update(status='succeeded',frames=len(data['counts']),detections=len(assignments),
            assigned_observations=len(observed),track_count=len({r['track_id'] for r in records}),
            states=dict(Counter(r['state'] for r in records)),elapsed_seconds=time.monotonic()-began)
        assert all(sha(path)==expected for path,expected in report['preserved_program_hashes'].items())
        print(json.dumps(report,indent=2),flush=True)
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        (out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
