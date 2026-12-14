"""Offline handling of repeated, spatially fixed detections in a fixed camera."""
from collections import defaultdict

import cv2
import numpy as np

from road_tracking.common import anchor, iou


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
            scores = [det.score for det in observations]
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
