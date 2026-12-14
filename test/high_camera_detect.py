"""Collect independent full-frame and magnified observations for offline comparison."""
import argparse
import json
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


def detect(model, image, view, cfg):
    (x, y, right, bottom), size = view
    result = model.predict(image[y:bottom, x:right], imgsz=size, device=cfg['device'],
                           classes=sum(cfg['class_groups'], []), conf=cfg['candidate_floor'],
                           iou=cfg['nms_iou'], verbose=False, save=False)[0]
    rows = result.boxes.data.cpu().numpy().copy()
    rows[:, :4] += [x, y, x, y]
    return rows.tolist()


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('video', 'roi', 'config', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--count', type=int, required=True)
    a = parser.parse_args()
    root = Path(__file__).resolve().parent
    out = a.output.resolve()
    if root not in out.parents or a.start < 0 or a.count <= 0:
        parser.error('Use a new directory under test/ and a valid frame interval')
    cfg = json.loads(a.config.read_text())
    roi = json.loads(a.roi.read_text())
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
    out.mkdir(parents=True, exist_ok=False)
    model = load_detector(cfg)
    spec = views(width, height, polygon, int(model.model.stride.max()), cfg)
    elapsed = dict.fromkeys(spec, 0.)
    with (out/'detections.jsonl').open('x') as log:
        for frame, image in read_frames(a.video, a.start, a.count):
            record = {'frame': frame}
            for name, view in spec.items():
                if frame == a.start:
                    detect(model, image, view, cfg)  # untimed warmup per size
                start = perf_counter()
                record[name] = detect(model, image, view, cfg)
                elapsed[name] += perf_counter() - start
            print(json.dumps(record), file=log)
    run = dict(video=str(a.video.resolve()), video_sha256=digest(a.video),
               model_sha256=digest(cfg['model']), config=cfg, roi=str(a.roi.resolve()),
               polygon=polygon.tolist(), width=width, height=height, fps=fps,
               start=a.start, count=a.count, views=spec, inference_seconds=elapsed)
    dump(out/'run.json', run)
    print(elapsed)


if __name__ == '__main__':
    main()
