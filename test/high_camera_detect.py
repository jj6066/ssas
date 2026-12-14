"""Collect independent full-frame and magnified observations for offline comparison."""
import argparse
import json
from itertools import batched
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from road_tracking.backends import load_detector
from road_tracking.common import digest, dump
from road_tracking.engine import roi_mask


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


def read_frames(video, start, count):
    cap = cv2.VideoCapture(str(video))
    try:
        if not cap.isOpened() or (start and not cap.set(cv2.CAP_PROP_POS_FRAMES, start)):
            raise ValueError(f'Cannot read {video} from frame {start}')
        for frame in range(start, start + count):
            ok, image = cap.read()
            if not ok:
                raise ValueError(f'Cannot decode frame {frame}')
            yield frame, image
    finally:
        cap.release()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('video', 'roi', 'config', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--count', type=int, required=True)
    parser.add_argument('--batch', type=int, default=1)
    parser.add_argument('--resume', action='store_true', help='Continue an interrupted collection')
    a = parser.parse_args(argv)
    if a.batch <= 0:
        parser.error('Batch size must be positive')
    root = Path(__file__).resolve().parent
    out = a.output.resolve()
    if root not in out.parents or a.start < 0 or a.count <= 0:
        parser.error('Use a new directory under test/ and a valid frame interval')
    cfg = json.loads(a.config.read_text())
    roi = json.loads(a.roi.read_text())
    video_sha = digest(a.video)
    if roi.get('video_sha256', video_sha) != video_sha:
        parser.error('ROI belongs to a different video')
    cap = cv2.VideoCapture(str(a.video))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    # Some case files specify the outer image edge, e.g. x == width.
    points = np.array([roi[k] for k in ('lt', 'rt', 'lb', 'rb')], float)
    if (points > [width, height]).any() or fps <= 0:
        parser.error('Check ROI and video metadata')
    polygon, _ = roi_mask(width, height, *np.minimum(points, [width-1, height-1]))
    model = load_detector(cfg)
    out.mkdir(parents=True, exist_ok=a.resume)
    spec = views(width, height, polygon, int(model.model.stride.max()), cfg)
    source = dict(video=str(a.video.resolve()), video_sha256=video_sha, batch=a.batch,
                  model_sha256=digest(cfg['model']), config=cfg, roi=str(a.roi.resolve()),
                  polygon=polygon.tolist(), width=width, height=height, fps=fps,
                  start=a.start, count=a.count, views=spec)
    source_path = out/'input.json'
    cache = out/'detections.jsonl'
    first = a.start
    if a.resume:
        if (out/'run.json').exists() or json.loads(source_path.read_text()) != json.loads(json.dumps(source)):
            parser.error('Resume requires an incomplete run with identical source and settings')
        with cache.open() as previous:
            for line in previous:
                row = json.loads(line)
                if not line.endswith('\n') or row['frame'] != first or not spec.keys() <= row.keys():
                    parser.error('Invalid or non-contiguous cache')
                first += 1
        if first > a.start + a.count:
            parser.error('Cache longer than requested interval')
    else:
        dump(source_path, source)
    elapsed = dict.fromkeys(spec, 0.)
    completed = first - a.start
    print(f'偵測進度 {completed}/{a.count} 幀', flush=True)
    with cache.open('a' if a.resume else 'x') as log:
        for chunk in batched(read_frames(a.video, first, a.start+a.count-first), a.batch):
            records = [{'frame': frame} for frame, _ in chunk]
            images = [image for _, image in chunk]
            for name, view in spec.items():
                if chunk[0][0] == first:
                    detect_batch(model, images, view, cfg)  # untimed warmup per size
                start = perf_counter()
                batch = detect_batch(model, images, view, cfg)
                elapsed[name] += perf_counter() - start
                for record, values in zip(records, batch, strict=True):
                    record[name] = values
            for record in records:
                print(json.dumps(record), file=log)
            log.flush()
            done = completed + len(chunk)
            if 100 * done // a.count > 100 * completed // a.count:
                print(f'偵測進度 {done}/{a.count} 幀 ({done / a.count:.0%})', flush=True)
            completed = done
    run = dict(source, inference_seconds=elapsed, timed_from_frame=first)
    dump(out/'run.json', run)
    print(elapsed)


if __name__ == '__main__':
    main()
