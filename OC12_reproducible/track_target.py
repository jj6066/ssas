"""Reproducible, seeded single-target association experiment.

This is NOT BoT-SORT. Both modes use identical YOLOv10n detections. The
appearance mode additionally uses OSNet embeddings, a clean sample gallery,
and an explicit lost state. No evaluation anchors are loaded by this script.
Only the target rectangle at frame 9 is manually initialized.
"""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path
import numpy as np


def iou(a, b):
    a, b = np.asarray(a), np.asarray(b)
    lo, hi = np.maximum(a[:2], b[:2]), np.minimum(a[2:], b[2:])
    inter = np.maximum(hi - lo, 0).prod()
    aa = np.maximum(a[2:] - a[:2], 0).prod()
    ab = np.maximum(b[2:] - b[:2], 0).prod()
    return float(inter / max(aa + ab - inter, 1e-9))


def measure(box):
    box = np.asarray(box, float)
    return np.r_[(box[:2] + box[2:]) / 2, box[2:] - box[:2]]


def unmeasure(z):
    wh = np.maximum(z[2:4], 2)
    return np.r_[z[:2] - wh / 2, z[:2] + wh / 2]


class Motion:
    def __init__(self, box):
        self.x = np.r_[measure(box), np.zeros(4)]
        self.F = np.eye(8)
        self.F[:4, 4:] = np.eye(4)
        self.P = np.diag([8., 8., 8., 8., 100., 100., 25., 25.])

    def predict(self, lost=0):
        if lost > 2:
            self.x[4:] *= .94
        scale = max(self.x[3], 30.)
        q = np.array([.03, .03, .015, .015, .012, .012, .006, .006]) * scale
        self.x = self.F @ self.x
        self.x[2:4] = np.maximum(self.x[2:4], 10.)
        self.P = self.F @ self.P @ self.F.T + np.diag(q*q)
        return unmeasure(self.x)

    def update(self, box, confidence):
        z = measure(box)
        scale = max(z[3], 30.)
        noise = scale * .04 * (1.3 - confidence)
        R = np.diag([noise**2]*4)
        S = self.P[:4, :4] + R
        K = np.linalg.solve(S, self.P[:4, :]).T
        self.x += K @ (z - self.x[:4])
        self.P = self.P - K @ self.P[:4, :]


def make_record(frame, state, box=None, det=None, app=None, score=None,
                margin=None, det_idx=None, gallery_update=False, gap=0):
    return dict(frame=int(frame), time_s=round(frame / 10., 3), state=state,
                bbox=None if box is None else [round(float(v), 3) for v in box],
                detection_confidence=None if det is None else round(float(det[4]), 5),
                appearance_similarity=None if app is None else round(float(app), 5),
                association_score=None if score is None else round(float(score), 5),
                candidate_margin=None if margin is None else round(float(margin), 5),
                detection_index=None if det_idx is None else int(det_idx),
                appearance_gallery_updated=bool(gallery_update), gap_frames=int(gap))


def run(data, mode, seed_frame=9, seed_box=(346, 422, 505, 692), blackout=None):
    frame_ids, boxes, features = data['frame'], data['detections'], data['features']
    count = len(data['counts'])
    offsets = np.r_[0, np.cumsum(data['counts'])]
    records = [make_record(i, 'NOT_INITIALIZED') for i in range(seed_frame)]
    ids = np.arange(offsets[seed_frame], offsets[seed_frame+1])
    ids = ids[boxes[ids, 5] == 0]
    initial = max(ids, key=lambda i: iou(boxes[i, :4], seed_box))
    if iou(boxes[initial, :4], seed_box) < .4:
        raise ValueError('Seed does not overlap a person detection enough.')
    kf = Motion(boxes[initial, :4])
    gallery = [features[initial].copy()]
    gallery_frames = [seed_frame]
    recent = features[initial].copy()
    last = boxes[initial, :4].copy()
    lost = 0
    expired = False
    pending_box = None
    pending_count = 0
    records.append(make_record(seed_frame, 'INITIALIZED', last, boxes[initial],
                               app=1., det_idx=initial, gallery_update=True))
    for frame in range(seed_frame + 1, count):
        if expired:
            records.append(make_record(frame, 'EXPIRED'))
            continue
        prediction = kf.predict(lost)
        p = measure(prediction)
        ids = np.arange(offsets[frame], offsets[frame+1])
        ids = ids[(boxes[ids, 5] == 0) & (boxes[ids, 4] >= .10)]
        if blackout is not None and blackout[0] <= frame <= blackout[1]:
            ids = np.array([], dtype=int)
        ranked = []
        for j in ids:
            b, conf = boxes[j, :4], float(boxes[j, 4])
            z = measure(b)
            if z[2] < 10 or z[3] < 20:
                continue
            ov = iou(prediction, b)
            delta = np.abs(z[:2] - p[:2])
            norm = np.maximum(p[2:], z[2:]) * np.array([.70, .65]) + 8.
            distance = float(np.linalg.norm(delta / norm))
            shape_delta = float(np.mean(np.abs(np.log(np.maximum(z[2:], 1)/np.maximum(p[2:], 1)))))
            if mode == 'motion':
                if ov < .15:
                    continue
                rank = ov
                app = None
            else:
                if distance > 2.7 + min(lost, 30) * .045 or shape_delta > .65 + min(lost, 10)*.02:
                    continue
                # Scale-aware Kalman position gate. Tiny distant detections
                # must not jump several object widths to a nearby rider.
                noise = max(z[3],30.)*.04*(1.3-conf)
                center_S = kf.P[:2,:2] + np.eye(2)*(noise**2)
                center_S += np.diag((.08*np.maximum(z[2:],p[2:]))**2)
                center_delta = z[:2]-p[:2]
                mahalanobis = float(center_delta @ np.linalg.solve(center_S,center_delta))
                if mahalanobis > 16.:
                    continue
                gsim = float(np.max(np.stack(gallery) @ features[j]))
                rsim = float(recent @ features[j])
                app = .75 * gsim + .25 * rsim
                if app < (.54 if lost == 0 else (.70 if lost < 10 else .76)):
                    continue
                # Weak appearance can support strong short-term continuity,
                # but cannot justify a spatial jump or a sudden scale change.
                if app < .70 and (ov < .45 or shape_delta > .35):
                    continue
                motion_score = np.exp(-.5 * distance**2)
                rank = .60*app + .24*motion_score + .11*ov + .05*conf
                if rank < .53:
                    continue
            ranked.append((rank, int(j), app, ov, shape_delta))
        ranked.sort(reverse=True)
        best = ranked[0] if ranked else None
        margin = best[0] - ranked[1][0] if len(ranked) > 1 else None
        # Do not resolve two equally plausible candidates by an arbitrary ID.
        if mode == 'appearance' and best is not None and lost > 0 and margin is not None and margin < .025:
            best = None
        if best is None:
            pending_box = None
            pending_count = 0
            lost += 1
            if lost > 50:
                expired = True
                records.append(make_record(frame, 'EXPIRED', gap=lost))
            else:
                records.append(make_record(frame, 'PREDICTED', prediction, gap=lost))
            continue
        rank, selected, app, overlap, shape_delta = best
        det, feat = boxes[selected], features[selected]
        if mode == 'appearance' and lost >= 3:
            if pending_box is not None and iou(pending_box,det[:4]) >= .25:
                pending_count += 1
            else:
                pending_count = 1
            pending_box = det[:4].copy()
            if pending_count < 3:
                lost += 1
                if lost > 50:
                    expired=True
                    records.append(make_record(frame,'EXPIRED',gap=lost))
                else:
                    records.append(make_record(frame,'TENTATIVE',prediction,gap=lost))
                continue
        pending_box = None
        pending_count = 0
        prior_lost = lost
        lost = 0
        kf.update(det[:4], float(det[4]))
        b = det[:4].copy()
        area = max(float(np.prod(b[2:] - b[:2])), 1.)
        foreground_overlap = 0.
        for j in ids:
            if j == selected or boxes[j, 3] <= b[3] + 5:
                continue
            other = boxes[j, :4]
            lo, hi = np.maximum(b[:2], other[:2]), np.minimum(b[2:], other[2:])
            foreground_overlap = max(foreground_overlap, float(np.maximum(hi-lo, 0).prod()/area))
        clean = (det[4] >= .30 and foreground_overlap < .25 and shape_delta < .35
                 and (b[3]-b[1]) >= 45
                 and (app is None or app >= .67) and prior_lost == 0)
        updated = False
        if mode == 'appearance' and clean:
            recent = .92*recent + .08*feat
            recent /= max(np.linalg.norm(recent), 1e-12)
            if frame - gallery_frames[-1] >= 4:
                gallery.append(feat.copy())
                gallery_frames.append(frame)
                if len(gallery) > 16:
                    del gallery[1]
                    del gallery_frames[1]
                updated = True
        state = 'REACQUIRED' if prior_lost else 'OBSERVED'
        records.append(make_record(frame, state, b, det, app, rank, margin,
                                   selected, updated, prior_lost))
        last = b
    return records


def write_csv(path, rows):
    fields = ['frame', 'time_s', 'state', 'x1', 'y1', 'x2', 'y2',
              'detection_confidence', 'appearance_similarity', 'association_score',
              'candidate_margin', 'detection_index', 'appearance_gallery_updated', 'gap_frames']
    with open(path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            out = dict(row)
            box = out.pop('bbox') or [None]*4
            out.update(zip(['x1','y1','x2','y2'], box))
            writer.writerow(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cache', default='runtime/detections_osnet_merged.npz')
    parser.add_argument('--output', default='outputs')
    parser.add_argument('--blackout', nargs=2, type=int)
    args = parser.parse_args()
    data = np.load(args.cache)
    out = Path(args.output); out.mkdir(parents=True, exist_ok=True)
    suffix = '' if args.blackout is None else '_controlled_gap'
    all_rows = {}
    for mode in ['motion', 'appearance']:
        rows = run(data, mode, blackout=args.blackout)
        all_rows[mode] = rows
        write_csv(out / f'{mode}{suffix}.csv', rows)
        (out/f'{mode}{suffix}.json').write_text(json.dumps(rows, indent=2))
        counts = {s: sum(r['state']==s for r in rows) for s in sorted(set(r['state'] for r in rows))}
        print(mode, counts)
        print('reacquired', [(r['frame'],r['gap_frames']) for r in rows if r['state']=='REACQUIRED'])
        print('last_observed', max((r['frame'] for r in rows if r['detection_index'] is not None), default=None))


if __name__ == '__main__':
    main()
