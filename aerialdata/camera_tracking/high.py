"""Multi-scale high-camera association and stationary fragment resolution."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations, batched

import cv2
import numpy as np

from .assignment import optional_matrix, solve_matrix
from .common import anchor, filter_detections, iou


def views(width, height, polygon, stride, cfg):
    pad = cfg['zoom_padding_pixels']
    x, y = np.maximum(polygon.min(axis=0) - pad, 0).tolist()
    right, bottom = np.minimum(polygon.max(axis=0) + pad + 1, [width, height]).tolist()
    full = [0, 0, width, height]
    native = [((d + stride - 1) // stride) * stride for d in (height, width)]
    return dict(small=(full, cfg['comparison_size']), native=(full, native),
                zoom=([x, y, right, bottom], cfg['zoom_long_side']))


def detect_batch(model, images, view, cfg):
    (x, y, right, bottom), size = view
    crops = [image[y:bottom, x:right] for image in images]
    results = model.predict(crops, imgsz=size, device=cfg['device'],
                           classes=sum(cfg['class_groups'], []), conf=cfg['candidate_floor'],
                           iou=cfg['nms_iou'], verbose=False, save=False)
    batch = []
    for result in results:
        rows = result.boxes.data.cpu().numpy().copy()
        rows[:, :4] += [x, y, x, y]
        batch.append(rows.tolist())
    return batch


@dataclass
class Detection:
    frame: int
    box: np.ndarray
    confidence: float
    class_id: int
    group: int
    source: str
    identity: int | None = None


def nested(a, b, threshold):
    # A rider and a scooter-only box can have low IoU but share most of the smaller box.
    overlap = np.maximum(0, np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2])).prod()
    smaller = min((a[2:]-a[:2]).prod(), (b[2:]-b[:2]).prod())
    return overlap >= threshold * smaller


def observations(record, mode, contains, cfg):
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
    keep, _, groups = filter_detections(raw, contains, cfg['class_groups'], cfg['nms_iou'])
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
    if det.class_id in cfg["zoom_classes"]:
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
            if col not in used and det.confidence >= cfg['confidence']:
                history = [det]
                histories.append(history)
                active.append(history)
    for identity, history in enumerate(histories, start=1):
        if len(history) < cfg['minimum_observations']:
            continue
        if (max(d.confidence for d in history) < cfg['birth_confidence'] and
                sum(d.confidence >= cfg['confidence'] for d in history) < cfg['minimum_support']):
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


def stationary_groups(frames, limits):
    histories = defaultdict(list)
    for rows in frames.values():
        for det in rows:
            if det.identity is not None:
                histories[det.identity].append(det)
    groups = []
    for history in histories.values():
        # Use the entire track, including any approach or departure, not just a stop.
        points = np.array([anchor(d.box) for d in history])
        low, high = points.min(axis=0), points.max(axis=0)
        box = np.median([d.box for d in history], axis=0)
        max_span = (box[2:] - box[:2]) * limits['max_span_boxes']
        if np.any(high - low > max_span):
            continue
        first = history[0]
        candidates = []
        for group in groups:
            if group['kind'] != first.group or group['parts'][-1][-1].frame >= first.frame:
                continue
            # Limit the cumulative extent so successive small steps cannot drift along a lane.
            span = np.maximum(high, group['high']) - np.minimum(low, group['low'])
            if np.any(span > np.minimum(max_span, group['max_span'])):
                continue
            if iou(box, group['box']) >= limits['min_box_iou']:
                candidates.append(group)
        if len(candidates) == 1:
            group = candidates[0]
            group['low'] = np.minimum(low, group['low'])
            group['high'] = np.maximum(high, group['high'])
            group['max_span'] = np.minimum(max_span, group['max_span'])
            group['parts'].append(history)
        else:
            groups.append(dict(kind=first.group, parts=[history], box=box,
                               low=low, high=high, max_span=max_span))
    return [g['parts'] for g in groups if len(g['parts']) > 1]


def gap_changes(groups, images, limits):
    """Check intervening source frames for departures, replacements or occlusion."""
    starts = defaultdict(list)
    for parts in groups:
        for left, right in zip(parts, parts[1:]):
            # Compare the same image region before, throughout and after each gap.
            rect = np.rint(np.median([d.box for d in left], axis=0)).astype(int)
            starts[left[-1].frame].append((right[0].identity, right[0].frame, rect))
    changed = set()
    active = {}
    for frame, image in images:
        for identity, end, rect in starts.pop(frame, []):
            x, y, r, b = rect
            patch = image[y:b, x:r]
            if not patch.size:
                changed.add(identity)
                continue
            active[identity] = end, rect, patch.copy()
        for identity, (end, rect, reference) in list(active.items()):
            x, y, r, b = rect
            difference = cv2.absdiff(reference, image[y:b, x:r]).mean()
            if difference > limits['max_mean_pixel_change']:
                changed.add(identity)
                del active[identity]
            elif frame == end:
                del active[identity]
        if not starts and not active:
            break
    if starts or active:
        raise ValueError('Source frames do not cover stationary gaps')
    return changed


def resolve_stationary(frames, images, fps, cfg):
    limits = cfg['stationary']
    groups = stationary_groups(frames, limits)
    if not groups:
        return []
    changed = gap_changes(groups, images, limits)
    decisions = []
    for parts in groups:
        segments = []
        for part in parts:
            if not segments or part[0].identity in changed:
                segments.append([])
            segments[-1].append(part)
        for segment in segments:
            if len(segment) < 2:
                continue
            members = [part[0].identity for part in segment]
            observations = [det for part in segment for det in part]
            start, end = observations[0].frame, observations[-1].frame
            span = end - start + 1
            scores = [det.confidence for det in observations]
            coverage = len(observations) / span
            background = (len(segment) >= limits['min_background_fragments']
                          and span >= fps * limits['min_background_seconds']
                          and coverage <= limits['max_background_coverage']
                          and np.median(scores) < cfg['birth_confidence']
                          and max(scores) < limits['protect_score'])
            retained = None if background else members[0]
            decisions.append(dict(members=members, retained=retained, start=start, end=end,
                                  observations=len(observations), coverage=coverage,
                                  median_score=float(np.median(scores)), max_score=max(scores),
                                  median_box=np.median([d.box for d in observations], axis=0).tolist()))
            for det in observations:
                det.identity = retained
    return decisions


def track_high(model, images, fps, region, cfg, video):
    from contextlib import closing
    from . import read_video

    stride = int(model.model.stride.max())
    frames = {}
    for batch in batched(images, cfg['batch']):
        # A batch can straddle a camera registration boundary.
        polygon = np.vstack([region.raw_polygon(batch[0][0]), region.raw_polygon(batch[-1][0])])
        spec = views(region.width, region.height, polygon, stride, cfg)
        pixels = [image for _, image in batch]
        predictions = {name: detect_batch(model, pixels, view, cfg) for name, view in spec.items()}
        for i, (frame, _) in enumerate(batch):
            record = {name: rows[i] for name, rows in predictions.items()}
            record['frame'] = frame
            frames[frame] = observations(record, cfg['mode'], lambda row: region.contains(frame, row), cfg)
        if batch[0][0] % max(1, round(fps)) < len(batch):
            print(f"High camera detection {len(frames)} frames", flush=True)
    if not frames:
        raise RuntimeError("No frames for high camera tracking")
    associate(frames, cfg)
    remove_duplicate_tracks(frames, cfg)
    with closing(read_video(video, len(frames))) as replay:
        resolve_stationary(frames, replay, fps, cfg)
    return list(frames.values()), {name: size for name, (_, size) in spec.items()}
