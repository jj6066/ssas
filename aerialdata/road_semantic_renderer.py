#!/usr/bin/env python3
"""Local semantic road rendering in the existing Calibration coordinate system.

No human-review state, lane-count guess, vehicle snapping, SUMO simulation, or DB
write. Unavailable inputs/detections fail explicitly. Model and prompts must be
supplied by deployment configuration; inference never downloads model files.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from road_network_preview import Canvas, temporal_background
from rendersumonetvideo import BACKGROUND_COLOR, ROAD_COLOR, ROAD_EDGE_COLOR, LANE_MARKING_COLOR


ROLES = frozenset({'road', 'markings', 'islands', 'occluders'})


def project_mask(mask: np.ndarray, canvas: Canvas) -> np.ndarray:
    if mask.ndim != 2 or mask.dtype != np.bool_:
        raise ValueError('Semantic masks must be two-dimensional boolean arrays')
    return cv2.warpPerspective(mask.astype(np.uint8), canvas.homography,
                              (canvas.width, canvas.height), flags=cv2.INTER_NEAREST,
                              borderMode=cv2.BORDER_CONSTANT).astype(bool)


def refine_masks(source: np.ndarray, masks: dict[str, np.ndarray], *, mask_shape=None,
                 surface_occluders=None) -> dict[str, np.ndarray]:
    """Use semantics to select paint, and source contrast to retain its true width.

    Only the flat surface colour is interpolated beneath detected occluders.
    Markings are never filled or extended.
    """
    result = {role: mask.copy() for role, mask in masks.items()}
    occluded = masks['occluders']
    fill = np.zeros_like(occluded) if surface_occluders is None else surface_occluders
    radius = 1
    if mask_shape is not None:
        # Account for one prediction cell of boundary uncertainty; derive this
        # from the actual model output resolution, never a case-specific width.
        ry, rx = [math.ceil(size / cells) for size, cells in zip(source.shape[:2], mask_shape)]
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rx + 1, 2 * ry + 1))
        occluded = cv2.dilate(occluded.astype(np.uint8), kernel).astype(bool)
        fill = cv2.dilate(fill.astype(np.uint8), kernel).astype(bool)
        result['occluders'] = occluded
        radius = max(ry, rx)
    if fill.any() and not fill.all():
        for role in ('road', 'islands'):
            surface = cv2.inpaint(masks[role].astype(np.uint8) * 255,
                                 fill.astype(np.uint8) * 255, radius, cv2.INPAINT_NS)
            result[role][fill] = surface[fill] > np.iinfo(np.uint8).max / 2
    visible_road = result['road'] & ~result['islands'] & ~occluded
    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    scale = math.ceil(math.sqrt(min(gray.shape))) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (scale, scale))
    contrast = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    if visible_road.any():
        cutoff, _ = cv2.threshold(contrast[visible_road], 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        result['markings'] &= contrast > cutoff
    else:
        result['markings'][:] = False
    return result


def render_masks(masks: dict[str, np.ndarray], canvas: Canvas) -> np.ndarray:
    """Draw observed semantic regions without moving or extending their geometry."""
    if set(masks) != ROLES:
        raise ValueError('All semantic roles must be supplied explicitly')
    shapes = {mask.shape for mask in masks.values()}
    if len(shapes) != 1:
        raise ValueError('Semantic mask dimensions disagree')
    projected = {role: project_mask(mask, canvas) for role, mask in masks.items()}
    road = projected['road'] & ~projected['islands']
    if not road.any():
        raise ValueError('No road detected within the calibrated observation area')
    markings = projected['markings'] & road & ~projected['occluders']
    if not markings.any():
        raise ValueError('No road markings detected; refusing to invent lane lines')
    image = np.full((canvas.height, canvas.width, 3), BACKGROUND_COLOR, np.uint8)
    image[road] = ROAD_COLOR
    contours, _ = cv2.findContours(road.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(image, contours, -1, ROAD_EDGE_COLOR, 1, cv2.LINE_AA)
    image[markings] = LANE_MARKING_COLOR
    return image


class LocalSam3:
    def __init__(self, model_path: Path, *, device: str):
        if not model_path.is_dir():
            raise FileNotFoundError('Configured local road-segmentation model is missing')
        import torch
        from transformers import Sam3Model, Sam3Processor
        if not device.startswith('cuda') or not torch.cuda.is_available():
            raise RuntimeError('Configured road-segmentation CUDA device is unavailable')
        self.device = device
        self.processor = Sam3Processor.from_pretrained(str(model_path), local_files_only=True)
        self.model = Sam3Model.from_pretrained(
            str(model_path), local_files_only=True, dtype=torch.bfloat16,
        ).to(device).eval()
        self.model_path = model_path.resolve()

    def close(self) -> None:
        import gc
        import torch
        del self.model
        del self.processor
        gc.collect()
        with torch.cuda.device(self.device):
            torch.cuda.empty_cache()

    def __call__(self, image: np.ndarray, prompt: str) -> tuple[np.ndarray, list[float]]:
        import torch
        from PIL import Image
        pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        inputs = self.processor(images=pil, text=prompt, return_tensors='pt').to(self.device)
        with torch.inference_mode(), torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            outputs = self.model(**inputs)
        self.mask_shape = tuple(outputs.pred_masks.shape[-2:])
        # Use the model library's documented post-processing; do not introduce
        # case-specific score/mask thresholds to obtain a preferred lane count.
        result = self.processor.post_process_instance_segmentation(
            outputs, target_sizes=[image.shape[:2]],
        )[0]
        masks = result['masks'].detach().cpu().numpy()
        union = masks.any(axis=0) if len(masks) else np.zeros(image.shape[:2], dtype=bool)
        return union, result['scores'].float().detach().cpu().tolist()


def read_config(path: Path) -> dict:
    config = json.loads(path.read_text())
    if not isinstance(config, dict):
        raise ValueError('Road rendering configuration must be an object')
    if not isinstance(config.get('model_path'), str) or not config['model_path'].strip():
        raise ValueError('An explicit local model_path is required')
    if not isinstance(config.get('device'), str) or not config['device'].startswith('cuda'):
        raise ValueError('An explicit CUDA device is required')
    prompts = config.get('prompts')
    if not isinstance(prompts, dict) or set(prompts) != ROLES:
        raise ValueError('Configure road, markings, islands and occluders prompts')
    for role, entries in prompts.items():
        if not isinstance(entries, list) or not entries or any(not isinstance(p,str) or not p.strip() for p in entries):
            raise ValueError(f'Configure nonempty text prompts for {role}')
    fill_prompts = config.get('surface_fill_prompts', [])
    if not isinstance(fill_prompts, list) or any(p not in prompts['occluders'] for p in fill_prompts):
        raise ValueError('surface_fill_prompts must select configured occluder prompts')
    if 'sample_count' in config:
        count = config['sample_count']
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError('sample_count must be a positive integer')
    model_path = Path(config['model_path']).expanduser()
    config['model_path'] = str((path.parent / model_path).resolve() if not model_path.is_absolute() else model_path.resolve())
    return config


def render_video_road(video: Path, canvas: Canvas, config: dict, *, segment: Callable | None = None):
    capture = cv2.VideoCapture(str(video))
    try:
        if not capture.isOpened():
            raise RuntimeError('Cannot open source video')
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        capture.release()
    if frame_count < 1:
        raise ValueError('Source video has no frames')
    # Logarithmic coverage derived from actual video metadata, not fixed frame IDs.
    sample_count = config.get('sample_count', min(frame_count, math.ceil(math.log2(frame_count+1)) | 1))
    source, metadata = temporal_background(video, canvas, sample_count=sample_count, project_to_canvas=False)
    owns_segmenter = segment is None
    if owns_segmenter:
        segment = LocalSam3(Path(config['model_path']), device=config['device'])
    masks = {}
    surface_occluders = np.zeros(source.shape[:2], dtype=bool)
    evidence = {}
    mask_shape = None
    try:
        for role in sorted(ROLES):
            merged = np.zeros(source.shape[:2], dtype=bool)
            evidence[role] = []
            for prompt in config['prompts'][role]:
                mask, scores = segment(source, prompt)
                if mask.dtype != np.bool_ or mask.shape != source.shape[:2]:
                    raise ValueError('Segmentation output does not match source pixels')
                merged |= mask
                if role == 'occluders' and prompt in config.get('surface_fill_prompts', []):
                    surface_occluders |= mask
                evidence[role].append({'prompt': prompt, 'scores': scores, 'pixels': int(mask.sum())})
            masks[role] = merged
        mask_shape = getattr(segment, 'mask_shape', None)
    finally:
        if owns_segmenter:
            segment.close()
    masks = refine_masks(source, masks, mask_shape=mask_shape, surface_occluders=surface_occluders)
    image = render_masks(masks, canvas)
    return image, {'source': metadata, 'calibration': canvas.as_dict(),
                   'segmentation': evidence, 'model_path': config['model_path'],
                   'model_mask_shape': mask_shape,
                   'surface_fill_prompts': config.get('surface_fill_prompts', []),
                   'coordinate_system': 'calibration_x_right_y_down',
                   'lane_count': None, 'map_verification': 'not_performed',
                   'refinement': 'source_paint_contrast_and_interpolated_surface_under_occluders',
                   'rendering_only': True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video', type=Path, required=True)
    parser.add_argument('--calibration-json', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    evidence_path = args.output.with_suffix(args.output.suffix+'.json')
    if args.output.exists() or evidence_path.exists():
        parser.error('Output already exists')
    try:
        canvas = Canvas.from_dict(json.loads(args.calibration_json.read_text()))
        config = read_config(args.config)
        image, evidence = render_video_road(args.video, canvas, config)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Encode both outputs before publishing either one. A failed encoder or
        # JSON write leaves no apparently usable image for a resumed worker.
        with tempfile.TemporaryDirectory(prefix='.road-render-', dir=args.output.parent) as work:
            staged_image = Path(work) / args.output.name
            staged_evidence = Path(work) / evidence_path.name
            if not cv2.imwrite(str(staged_image), image):
                raise RuntimeError('Cannot write road image')
            staged_evidence.write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
            staged_image.replace(args.output)
            try:
                staged_evidence.replace(evidence_path)
            except OSError:
                args.output.unlink()
                raise
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, cv2.error) as error:
        parser.exit(2, f'Road rendering failed: {type(error).__name__}: {error}\n')
    print(json.dumps({'output': str(args.output), 'map_verification': 'not_performed', 'lane_count': None}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
