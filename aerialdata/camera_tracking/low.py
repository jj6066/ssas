"""Iterative low-camera association using real observations and OSNet features."""
from collections import defaultdict
import hashlib
from pathlib import Path

import numpy as np

from .common import Observation, filter_detections
from .configuration import validate
from .core import forward_track, recover_local
from .passes import refine


def associate(frames, region, outside, cfg):
    nodes, events, owners, pending = forward_track(frames, cfg["tracking"])
    identity, links, _ = recover_local(nodes, frames, pending, cfg["tracking"])
    quality = refine(frames, region, outside, cfg, nodes, owners, identity, links, events)
    for rows in frames:
        for obs in rows:
            if obs.index in owners:
                obs.identity = identity[owners[obs.index]]
            # Release embeddings before rendering and publication.
            obs.feature = None
    print(f"Low camera association {quality}", flush=True)
    return frames


def track_low(model, images, fps, region, cfg):
    import torch
    from .appearance import AppearanceEncoder

    validate(cfg)
    torch.set_num_threads(cfg["cpu_threads"])
    device = cfg["device"]
    weights = Path(__file__).with_name(cfg["appearance_weights"])
    if hashlib.sha256(weights.read_bytes()).hexdigest() != cfg["appearance_sha256"]:
        raise ValueError("OSNet weights do not match the low camera configuration")
    encoder = AppearanceEncoder(weights, "cuda:" + device if device.isdigit() else device,
                                cfg["appearance_batch_size"])
    options = dict(device=device, conf=cfg["confidence"], iou=cfg["nms_iou"],
                   classes=sum(cfg["class_groups"], []), verbose=False, save=False)
    if cfg["imgsz"] is not None:
        options["imgsz"] = cfg["imgsz"]
    frames = []
    outside = defaultdict(list)
    index = 0
    for frame, image in images:
        prediction = model.predict(image, **options)[0]
        raw = prediction.boxes.data.detach().cpu().numpy()
        keep, reasons, groups = filter_detections(
            raw, lambda row: region.contains(frame, row), cfg["class_groups"], cfg["nms_iou"]
        )
        # Outside detections can confirm a gate crossing, never become samples.
        for i, (reason, _) in reasons.items():
            if reason == "outside_roi":
                outside[frame, groups[int(raw[i, 5])]].append((i, raw[i, :4].astype(float)))
        rows = []
        for i, feature in zip(keep, encoder.encode(image, raw[keep]), strict=True):
            row = raw[i]
            cls = int(row[5])
            index += 1
            rows.append(Observation(index, frame, frame / fps, row[:4].astype(float),
                                    float(row[4]), cls, groups[cls], None, feature))
        frames.append(rows)
        if frame % max(1, round(fps)) == 0:
            print(f"Low camera detection {frame + 1} frames", flush=True)
    return associate(frames, region, outside, cfg), model.predictor.args.imgsz
