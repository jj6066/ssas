"""Offline high-camera tracker. Compare input scales on exactly the same frames."""
import argparse
import csv
from collections import Counter
from dataclasses import dataclass
import json
from itertools import combinations
from pathlib import Path
import subprocess

import cv2
import numpy as np

from high_camera_detect import read_frames
from high_camera_stationary import resolve_stationary
from road_tracking.assignment import optional_matrix, solve_matrix
from road_tracking.common import anchor, digest, dump, iou
from road_tracking.engine import filter_detections
from road_tracking.render import draw_id_label


DETECTOR_KEYS = ('model','device','candidate_floor','nms_iou','class_groups','comparison_size',
                 'zoom_long_side','zoom_padding_pixels')


@dataclass
class Detection:
    frame: int
    box: np.ndarray
    score: float
    cls: int
    group: int
    source: str
    identity: int | None = None


def nested(a, b, threshold):
    # A rider and a scooter-only box can have low IoU but share most of the smaller box.
    overlap = np.maximum(0, np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2])).prod()
    smaller = min((a[2:]-a[:2]).prod(), (b[2:]-b[:2]).prod())
    return overlap >= threshold * smaller


def observations(record, mode, mask, cfg):
    base = mode.removesuffix('_weak')
    sources = {'combined': ['native', 'zoom'], 'triple': ['native', 'zoom', 'small']}.get(base, [base])
    rows, tags = [], []
    for source in sources:
        for row in record[source]:
            small_object = int(row[5]) in cfg['zoom_classes']
            if (source == 'zoom' or (base == 'triple' and source == 'small')) and not small_object:
                continue
            weak = mode.endswith('_weak') and small_object
            if row[4] < cfg['candidate_floor' if weak else 'confidence']:
                continue
            rows.append(row)
            tags.append(source)
    raw = np.asarray(rows, float).reshape(-1, 6)
    keep, _, groups = filter_detections(raw, mask, cfg['class_groups'], cfg['nms_iou'])
    distinct = []
    for i in sorted(keep, key=lambda k: -raw[k, 4]):
        if int(raw[i, 5]) in cfg['zoom_classes'] and any(
            int(raw[j, 5]) == int(raw[i, 5]) and
            nested(raw[i, :4], raw[j, :4], cfg['nested_overlap']) for j in distinct
        ):
            continue
        distinct.append(i)
    return [Detection(record['frame'], raw[i, :4], float(raw[i, 4]), int(raw[i, 5]),
                      groups[int(raw[i, 5])], tags[i]) for i in distinct]


def cost(history, det, cfg):
    last = history[-1]
    if det.group != last.group:
        return np.inf
    dt = det.frame - last.frame
    before = last.box[2:] - last.box[:2]
    after = det.box[2:] - det.box[:2]
    # Some boxes exclude the rider. Stabilize the motion gate, retaining raw measurements.
    if det.cls in cfg["zoom_classes"]:
        for size in (before, after):
            size[1] = max(size[1], cfg["two_wheeler_height_per_width"] * size[0])
    change = np.max(np.abs(np.log(after / before)))
    if change > np.log(cfg['max_size_ratio']):
        return np.inf
    prediction = anchor(last.box)
    radius = cfg['initial_radius_heights'] * dt
    if len(history) > 1:
        recent = history[-(cfg['velocity_steps']+1):]
        velocity = [(anchor(b.box)-anchor(a.box))/(b.frame-a.frame)
                    for a, b in zip(recent, recent[1:])]
        prediction += dt * np.median(velocity, axis=0)
        radius = cfg['prediction_radius_heights'] * np.sqrt(dt)
    distance = np.linalg.norm(anchor(det.box) - prediction) / max(before[1], after[1])
    return distance / radius + cfg['shape_weight']*change + cfg['gap_penalty']*(dt-1)


def associate(frames, cfg):
    histories = []
    active = []
    for frame, detections in frames.items():
        active = [h for h in active if frame-h[-1].frame <= cfg['max_missing_frames']+1]
        fees = np.full((len(active), len(detections)), np.inf)
        for i, history in enumerate(active):
            for j, det in enumerate(detections):
                fees[i, j] = cost(history, det, cfg)
        # A normalized cost of one is the outside of the motion gate.
        matches = solve_matrix(optional_matrix(fees, 1.)).columns
        used = set()
        for i, (history, col) in enumerate(zip(active, matches)):
            if col < len(detections) and fees[i, col] < 1.:
                history.append(detections[col])
                used.add(col)
        for col, det in enumerate(detections):
            if col not in used and det.score >= cfg['confidence']:
                history = [det]
                histories.append(history)
                active.append(history)
    for identity, history in enumerate(histories, start=1):
        if len(history) < cfg['minimum_observations']:
            continue
        if (max(d.score for d in history) < cfg['birth_confidence'] and
                sum(d.score >= cfg['confidence'] for d in history) < cfg['minimum_support']):
            continue
        for det in history:
            det.identity = identity


def remove_duplicate_tracks(frames, cfg):
    """Resolve sustained cross-class duplicates, retaining the longer sequence."""
    lengths = Counter()
    shared = Counter()
    for rows in frames.values():
        assigned = [d for d in rows if d.identity is not None]
        lengths.update(d.identity for d in assigned)
        for a, b in combinations(assigned, 2):
            if a.group != b.group and iou(a.box, b.box) > cfg['nms_iou']:
                shared[tuple(sorted((a.identity, b.identity)))] += 1
    removed = {}
    for pair, count in shared.most_common():
        short, long = sorted(pair, key=lengths.get)
        if (short not in removed and long not in removed and lengths[short] < lengths[long]
                and count >= cfg['duplicate_min_frames']
                and count / lengths[short] >= cfg['duplicate_min_fraction']):
            removed[short] = dict(retained=long, overlap=count, observations=lengths[short])
    for rows in frames.values():
        for d in rows:
            if d.identity in removed:
                d.identity = None
    return removed


def audit(frames, review, polygon):
    rows = []
    for name, samples in review['points'].items():
        for frame, x, y in samples:
            hits = [d for d in frames[frame] if d.cls == review['class_id']
                    and d.box[0] <= x <= d.box[2] and d.box[1] <= y <= d.box[3]]
            rows.append(dict(name=name, frame=frame, x=x, y=y, hits=len(hits),
                             inside=cv2.pointPolygonTest(polygon, (x,y), False) >= 0,
                             ids=[d.identity for d in hits if d.identity is not None]))
    inside = [r for r in rows if r['inside']]
    return dict(points=len(rows), detected=sum(r['hits'] > 0 for r in rows),
                inside_points=len(inside), inside_hits=sum(r['hits'] > 0 for r in inside),
                inside_assigned=sum(bool(r['ids']) for r in inside),
                multiple=sum(r['hits'] > 1 for r in rows),
                assigned=sum(bool(r['ids']) for r in rows), samples=rows)


def render(run, frames, path):
    args = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'rawvideo', '-pix_fmt',
            'bgr24', '-s', f"{run['width']}x{run['height']}", '-r', str(run['fps']),
            '-i', '-', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags',
            '+faststart', str(path)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as process:
        for n, image in read_frames(run['video'], run['start'], run['count']):
            cv2.polylines(image, [np.int32(run['polygon'])], True, (0, 220, 255), 2)
            cv2.putText(image, f'Frame {n}', (20, 80), cv2.FONT_HERSHEY_SIMPLEX,
                        1, (255, 255, 255), 2)
            for d in frames[n]:
                if d.identity is None:
                    continue
                x, y, right, bottom = np.rint(d.box).astype(int)
                cv2.rectangle(image, (x,y), (right,bottom), (0,240,0), 2)
                draw_id_label(image, d.identity, x, y)
            process.stdin.write(image.tobytes())
    if process.returncode:
        raise RuntimeError('Preview encoding failed')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--review', type=Path)
    modes = ('small','native','zoom','combined','native_weak','combined_weak','triple_weak')
    parser.add_argument('--render', choices=modes)
    parser.add_argument('--only', choices=modes, help='Replay a single mode for long videos')
    args = parser.parse_args(argv)
    if args.only:
        if args.render and args.render != args.only:
            parser.error('Rendered mode must match --only')
        modes = (args.only,)
    out = args.run.resolve()
    if Path(__file__).resolve().parent not in out.parents:
        parser.error('Use a detection run under test/')
    run = json.loads((out/'run.json').read_text())
    cfg = json.loads(args.config.read_text())
    for key in DETECTOR_KEYS:
        if cfg[key] != run['config'][key]:
            parser.error(f'Detector parameter {key} changed. Collect fresh detections.')
    if not cfg['candidate_floor'] <= cfg['confidence'] <= cfg['birth_confidence']:
        parser.error('Invalid confidence thresholds')
    mask = np.zeros((run['height'], run['width']), np.uint8)
    cv2.fillPoly(mask, [np.int32(run['polygon'])], 1)
    review = json.loads(args.review.read_text()) if args.review else None
    if review and review['video_sha256'] != run['video_sha256']:
        parser.error('Review points belong to another video')
    def load_frames(mode):
        frames = {}
        with (out/'detections.jsonl').open() as log:
            for frame, line in enumerate(log, start=run['start']):
                record = json.loads(line)
                if record['frame'] != frame:
                    raise ValueError(f'Missing or out-of-order frame {frame}')
                frames[frame] = observations(record, mode, mask, cfg)
        if len(frames) != run['count']:
            raise ValueError('Incorrect cache length')
        return frames

    if ('stationary' in cfg or args.render) and digest(run['video']) != run['video_sha256']:
        raise ValueError('Source video changed')
    summary = {}
    with (out/'tracks.csv').open('w') as handle, (out/'assigned.csv').open('w') as assigned:
        writer = csv.writer(handle)
        retained_writer = csv.writer(assigned)
        header = 'mode frame id class score source x1 y1 x2 y2 bottom_x bottom_y'.split()
        writer.writerow(header)
        retained_writer.writerow(header)
        for mode in modes:
            frames = load_frames(mode)
            associate(frames, cfg)
            removed = remove_duplicate_tracks(frames, cfg)
            stationary = []
            if 'stationary' in cfg:
                images = read_frames(run['video'], run['start'], run['count'])
                try:
                    stationary = resolve_stationary(frames, images, run['fps'], cfg)
                finally:
                    images.close()
            counts = Counter()
            for frame, rows in frames.items():
                for d in rows:
                    row = [mode, frame, d.identity, d.cls, d.score, d.source, *d.box, *anchor(d.box)]
                    writer.writerow(row)
                    if d.identity is not None:
                        retained_writer.writerow(row)
                        counts[d.identity] += 1
            summary[mode] = dict(tracks=len(counts), assigned_boxes=sum(counts.values()),
                                 removed_duplicates=removed, stationary=stationary)
            if review:
                summary[mode]['review'] = audit(frames, review, np.int32(run['polygon']))
                print(mode, {k:v for k,v in summary[mode]['review'].items() if k!='samples'})
            if mode == args.render:
                render(run, frames, out/f'{mode}.mp4')
    dump(out/'summary.json', summary)
    dump(out/'tracking-config.json', cfg)


if __name__ == '__main__':
    main()
