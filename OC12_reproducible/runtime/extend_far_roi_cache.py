"""Add a fixed far-road detection crop without rerunning existing observations.

No target ID or hand-marked target trajectory is used. Old, retained
embeddings are copied exactly. Only retained detections from the new crop
receive freshly computed embeddings. Artificial crop-border truncations
are discarded; real image borders are exempt.
"""
import argparse
import json
import time
from pathlib import Path
import cv2
import numpy as np
from onnx_models import Detector, AppearanceEncoder


def keep_inside_artificial_edges(boxes, roi, image_width, image_height, margin=3.0):
    x1, y1, x2, y2 = roi
    keep = np.ones(len(boxes), dtype=bool)
    if x1 > 0:
        keep &= boxes[:, 0] > x1 + margin
    if y1 > 0:
        keep &= boxes[:, 1] > y1 + margin
    if x2 < image_width:
        keep &= boxes[:, 2] < x2 - margin
    if y2 < image_height:
        keep &= boxes[:, 3] < y2 - margin
    return keep


def class_nms_indices(rows, threshold=0.65):
    order = np.argsort(-rows[:, 4], kind='stable')
    keep = []
    while len(order):
        j = int(order[0])
        keep.append(j)
        order = order[1:]
        if not len(order):
            break
        left = np.maximum(rows[j, :2], rows[order, :2])
        right = np.minimum(rows[j, 2:4], rows[order, 2:4])
        inter = np.maximum(right - left, 0).prod(axis=1)
        area = (rows[j, 2] - rows[j, 0]) * (rows[j, 3] - rows[j, 1])
        other = (rows[order, 2] - rows[order, 0]) * (rows[order, 3] - rows[order, 1])
        iou = inter / np.maximum(area + other - inter, 1e-9)
        order = order[(iou <= threshold) | (rows[order, 5] != rows[j, 5])]
    return np.asarray(keep, dtype=np.int64)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--video', required=True)
    p.add_argument('--input-cache', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--far-roi', type=int, nargs=4, default=[700, 100, 1130, 340])
    p.add_argument('--border-margin', type=float, default=3.0)
    p.add_argument('--min-conf', type=float, default=0.08)
    p.add_argument('--nms-iou', type=float, default=0.65)
    a = p.parse_args()

    with np.load(a.input_cache) as z:
        old = {k: z[k] for k in z.files}
    detector = Detector()
    encoder = AppearanceEncoder()
    cap = cv2.VideoCapture(a.video)
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    road_roi = old['roi'].tolist()
    far_roi = a.far_roi
    frames, rows, features, origins, counts = [], [], [], [], []
    rejected_old, rejected_far, newly_encoded = 0, 0, 0
    start_time = time.time()
    frame_index = 0

    while True:
        ok, image = cap.read()
        if not ok:
            break
        first, last = old['offsets'][frame_index:frame_index + 2]
        old_rows = old['detections'][first:last]
        old_features = old['features'][first:last]
        old_origins = old['origin'][first:last]
        keep_old = (old_origins != 1) | keep_inside_artificial_edges(
            old_rows, road_roi, width, height, a.border_margin
        )
        rejected_old += int((~keep_old).sum())
        old_rows, old_features, old_origins = (
            old_rows[keep_old], old_features[keep_old], old_origins[keep_old]
        )

        x1, y1, x2, y2 = far_roi
        far_rows = detector.detect(
            image[y1:y2, x1:x2], confidence=a.min_conf, classes=(0, 3)
        )
        far_rows[:, [0, 2]] += x1
        far_rows[:, [1, 3]] += y1
        keep_far = keep_inside_artificial_edges(
            far_rows, far_roi, width, height, a.border_margin
        )
        rejected_far += int((~keep_far).sum())
        far_rows = far_rows[keep_far]

        old_count = len(old_rows)
        merged = np.concatenate([old_rows, far_rows])
        kept = class_nms_indices(merged, a.nms_iou)
        merged = merged[kept]
        is_far = kept >= old_count
        merged_features = np.zeros((len(merged), 512), np.float32)
        merged_origins = np.full(len(merged), 2, np.uint8)
        merged_features[~is_far] = old_features[kept[~is_far]]
        merged_origins[~is_far] = old_origins[kept[~is_far]]
        if is_far.any():
            merged_features[is_far] = encoder.encode(image, merged[is_far])
        newly_encoded += int(is_far.sum())
        frames.extend([frame_index] * len(merged))
        rows.extend(merged)
        features.extend(merged_features)
        origins.extend(merged_origins)
        counts.append(len(merged))
        frame_index += 1
        if frame_index % 50 == 0:
            print(json.dumps({
                'frames': frame_index,
                'elapsed_seconds': round(time.time() - start_time, 1),
                'detections': len(rows),
                'new_far_embeddings': newly_encoded,
            }), flush=True)

    cap.release()
    if frame_index != len(old['counts']):
        raise RuntimeError(f'Frame count mismatch: new={frame_index}, old={len(old["counts"])}')
    output = Path(a.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + '_writing.npz')
    np.savez_compressed(
        temporary,
        frame=np.asarray(frames, np.int32),
        detections=np.asarray(rows, np.float32),
        features=np.asarray(features, np.float32),
        counts=np.asarray(counts, np.int32),
        offsets=np.r_[0, np.cumsum(counts)].astype(np.int32),
        origin=np.asarray(origins, np.uint8),
        roi=np.asarray(road_roi, np.int32),
        far_roi=np.asarray(far_roi, np.int32),
        fps=np.float32(fps),
        width=np.int32(width),
        height=np.int32(height),
    )
    temporary.replace(output)
    manifest = {
        'video': Path(a.video).name,
        'input_cache': Path(a.input_cache).name,
        'output_cache': output.name,
        'frames': frame_index, 'fps': fps, 'width': width, 'height': height,
        'detector': 'YOLOv10n ONNX 640',
        'appearance': 'OSNet x0.25 MSMT17 community ONNX export',
        'origin_codes': {'0': 'full frame', '1': 'road ROI', '2': 'far-road ROI'},
        'road_roi': road_roi, 'far_roi': far_roi,
        'artificial_border_margin_px': a.border_margin,
        'detector_min_confidence': a.min_conf, 'classes': [0, 3],
        'merge_nms_iou': a.nms_iou,
        'old_roi_border_rejections': rejected_old,
        'far_roi_border_rejections': rejected_far,
        'newly_encoded_far_detections': newly_encoded,
        'retained_old_embeddings': len(rows) - newly_encoded,
        'total_detections': len(rows),
        'elapsed_seconds': round(time.time() - start_time, 2),
        'seeded_target': False,
        'note': 'Old full-frame/road detections and embeddings reused, with artificial crop-border rejection; new fixed far ROI added. No target trajectory used.'
    }
    output.with_suffix('.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest), flush=True)


if __name__ == '__main__':
    main()
