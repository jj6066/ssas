"""Build an observation-window SUMO road section from this video's own evidence.

This is an estimated longitudinal road model, not inferred traffic signals or
unobserved intersection connectivity. No case names, lane counts, preset widths,
selected frames, or recognition thresholds are used.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from scipy.stats import siegelslopes

from geocord import estimate_homography
from road_network_preview import Canvas, temporal_background
from road_semantic_renderer import LocalSam3, ROLES, refine_masks, project_mask, read_config
from replaytrajectory import TYPE_PROPERTIES
from sumotrajectory import VEHICLE_TYPES


def checksum(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def intervals(mask):
    changes = np.diff(np.r_[False, mask, False].astype(int))
    return list(zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)))


def observed_road_support(rows, canvas):
    """Observed vehicle inscribed footprints supply evidence under traffic occlusion."""
    support = np.zeros((canvas.height, canvas.width), np.uint8)
    for class_id, vehicle_type in VEHICLE_TYPES.items():
        points = np.asarray([[row['center_x_m'], row['center_y_m']] for row in rows
                             if row['classid'] == class_id and row.get('center_x_m') is not None
                             and row.get('center_y_m') is not None], dtype=float)
        if not points.size:
            continue
        points = points[np.isfinite(points).all(axis=1)]
        if not len(points):
            continue
        pixels = np.rint(points / canvas.grid_meters).astype(int)
        pixels = pixels[(pixels[:, 0] >= 0) & (pixels[:, 0] < canvas.width)
                        & (pixels[:, 1] >= 0) & (pixels[:, 1] < canvas.height)]
        anchors = np.zeros_like(support)
        anchors[pixels[:, 1], pixels[:, 0]] = 1
        _, length, width = TYPE_PROPERTIES[vehicle_type]
        radius = int(math.floor(min(length, width) / (2 * canvas.grid_meters)))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
        support |= cv2.dilate(anchors, kernel)
    return support.astype(bool)


def infer_lanes(road, paint, rows, canvas):
    """Measure curb profiles and longitudinal paint support in each observed direction.

    The calibration convention defines longitudinal travel along Y. Direction
    footprints choose the appropriate road ribbon; they never move observations.
    Otsu selects paint within the usable interior of each road ribbon.
    """
    grid = canvas.grid_meters
    groups = {}
    source_count = len(rows)
    rows = [row for row in rows if row['classid'] in VEHICLE_TYPES and all(
        row.get(key) is not None and math.isfinite(row[key])
        for key in ('center_x_m', 'center_y_m', 'safety_heading_rad'))]
    by_vehicle = {}
    for row in rows:
        by_vehicle.setdefault(row['flag'], []).append(row)
    for samples in by_vehicle.values():
        samples.sort(key=lambda row: row['frameid'])
        if len({row['frameid'] for row in samples}) > 1:
            slope = siegelslopes([row['center_y_m'] for row in samples],
                                [row['frameid'] for row in samples]).slope
        else:
            slope = 0.
        if slope == 0:
            slope = float(np.median([math.sin(row['safety_heading_rad']) for row in samples]))
        direction = 'down' if slope >= 0 else 'up'
        groups.setdefault(direction, []).extend(samples)
    if not groups or not road.any():
        raise ValueError('No observed vehicles or visible road for automatic SUMO network')
    axes = {}
    for direction, samples in groups.items():
        xy = np.array([[r['center_x_m'] / grid, r['center_y_m'] / grid] for r in samples])
        if np.ptp(xy[:, 1]) <= 0:
            raise ValueError('Insufficient longitudinal observation span')
        axes[direction] = np.polyfit(xy[:, 1], xy[:, 0], 1)
    profiles = {direction: [] for direction in groups}
    for y in range(canvas.height):
        spans = intervals(road[y])
        if not spans:
            continue
        selected = {}
        for direction, axis in axes.items():
            target = float(np.polyval(axis, y))
            selected[direction] = min(spans, key=lambda span: max(span[0]-target, 0, target-span[1]))
        for direction, (left, right) in selected.items():
            # If both directions share undivided pavement, their measured centre
            # axes define the directional split, explicitly recorded as inferred.
            for other, span in selected.items():
                if other != direction and span == (left, right):
                    own_x, other_x = np.polyval(axes[direction], y), np.polyval(axes[other], y)
                    split = (own_x + other_x) / 2
                    if own_x < other_x:
                        right = min(right, split)
                    else:
                        left = max(left, split)
            if right > left:
                profiles[direction].append((y, float(left), float(right - 1)))
    # Both directions describe one calibrated longitudinal section. Independent
    # fits to differently occluded sides can falsely cross; regularize them to
    # their joint measured orientation and keep directional ribbons disjoint.
    fitted_slopes = []
    for observations in profiles.values():
        if len(observations) >= 2:
            profile = np.asarray(observations)
            fitted_slopes.extend(siegelslopes(profile[:, column], profile[:, 0]).slope
                                 for column in (1, 2))
    if not fitted_slopes:
        raise ValueError('Insufficient longitudinal road support')
    common_slope = float(np.median(fitted_slopes))
    limits = {}
    for direction, observations in profiles.items():
        if len(observations) < 2:
            raise ValueError(f'No longitudinal road support for {direction}')
        profile = np.asarray(observations)
        limits[direction] = [float(np.median(profile[:, column]-common_slope*profile[:, 0]))
                             for column in (1, 2)]
    ordered = sorted(limits, key=lambda direction: sum(limits[direction]))
    for left_direction, right_direction in zip(ordered, ordered[1:]):
        left, right = limits[left_direction], limits[right_direction]
        if left[1] > right[0]:
            split = (sum(left)/2 + sum(right)/2)/2
            left[1], right[0] = split, split
    models, evidence = {}, {}
    # A motorcycle should not by itself justify splitting a mixed road into
    # narrow strips. Count each observed vehicle width once, independent of
    # traffic volume, track duration and classes sharing the same dimensions.
    vehicle_widths = {TYPE_PROPERTIES[VEHICLE_TYPES[r['classid']]][2] for r in rows}
    minimum_width = min(vehicle_widths)
    separator_clearance = float(np.median(sorted(vehicle_widths)))
    for direction, observations in profiles.items():
        if len(observations) < 2:
            raise ValueError(f'No longitudinal road support for {direction}')
        profile = np.asarray(observations)
        measured_profile = profile.copy()
        # Semantic cells and occlusion edges are not road curvature. Fit the
        # longitudinal section robustly and retain raw profiles for QA. The
        # repeated-median estimator has no case-selected residual threshold.
        for column, intercept in zip((1, 2), limits[direction]):
            profile[:, column] = common_slope * profile[:, 0] + intercept
        widths = profile[:, 2] - profile[:, 1]
        bins = int(round(float(np.median(widths))))
        if bins < 2 or np.median(widths) * grid < minimum_width:
            raise ValueError(f'Road evidence too narrow for observed vehicles: {direction}')
        fractions = np.linspace(0, 1, bins)
        aligned_paint = np.zeros((len(profile), bins), np.uint8)
        for row_index, (y, left, right) in enumerate(profile):
            x = np.rint(left + fractions * (right-left)).astype(int)
            aligned_paint[row_index] = paint[int(y), np.clip(x, 0, canvas.width-1)]
        # A lane separator is longitudinal paint, not every bright arrow,
        # transverse stop line or road-text pixel. Weight connected evidence by
        # measured longitudinal elongation; no hand-selected length threshold.
        count, labels, stats, _ = cv2.connectedComponentsWithStats(aligned_paint)
        weights = np.zeros(count)
        for label in range(1, count):
            component_width = stats[label, cv2.CC_STAT_WIDTH]
            component_height = stats[label, cv2.CC_STAT_HEIGHT]
            if component_height > component_width:
                # Each painted pixel already contributes once. Soften the extra
                # length factor so separate dashes can compete with solid paint.
                weights[label] = math.sqrt(component_height) / component_width
        supports = weights[labels].sum(axis=0) / len(profile)
        physical_width = float(np.median(widths) * grid / math.sqrt(1+common_slope**2))
        # Exclude curb and divider paint before it can set the Otsu threshold.
        clearance = np.minimum(fractions, 1 - fractions) * physical_width
        supports[clearance < separator_clearance] = 0
        intensity = np.rint(supports / supports.max() * 255).astype(np.uint8) if supports.max() else np.zeros(bins, np.uint8)
        cutoff, binary = cv2.threshold(intensity, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        candidates = []
        for start, end in intervals(binary.reshape(-1) != 0):
            if start == 0 or end == bins:
                continue  # curb paint is already represented by the road boundary
            position = float(np.average(fractions[start:end], weights=supports[start:end]))
            candidates.append((float(supports[start:end].sum()), position))
        # Accept strongest measured separators first; reject paint that would
        # split off an impossible sliver using the existing vehicle-width model.
        bounds = [0., 1.]
        for support, position in sorted(candidates, reverse=True):
            if min(abs(position-existing) for existing in bounds) * physical_width >= separator_clearance:
                bounds.append(position)
        bounds.sort()
        lanes = []
        pairs = list(zip(bounds, bounds[1:]))
        if direction == 'up':
            pairs.reverse()
        for index, (lo, hi) in enumerate(pairs):
            centre_x = profile[:, 1] + (lo+hi)/2 * widths
            points = np.column_stack((centre_x, profile[:, 0])).astype(np.float32)
            # One calibration pixel is the evidence precision, not a site-tuned tolerance.
            simplified = cv2.approxPolyDP(points.reshape(-1, 1, 2), 1, False).reshape(-1, 2)
            shape = [(float(x*grid), float((canvas.height-1-y)*grid)) for x, y in simplified]
            if direction == 'up':
                shape.reverse()
            if len(shape) < 2:
                raise ValueError('Automatic lane shape has no length')
            lanes.append({'index': index, 'width': (hi-lo)*physical_width, 'shape': shape})
        models[direction] = lanes
        evidence[direction] = {'curb_profiles_pixels': measured_profile.tolist(),
                               'regularized_profiles_pixels': profile.tolist(),
                               'joint_longitudinal_slope':common_slope,
                               'separator_clearance_m': separator_clearance,
                               'paint_support': supports.tolist(), 'otsu_cutoff': float(cutoff),
                               'boundary_fractions': bounds, 'observed_direction_axis': axes[direction].tolist(),
                               'source_observations': source_count,
                               'observations_without_usable_pose': source_count-len(rows)}
    return models, evidence


def compile_network(models, speed_cap: float, staged: Path):
    nodes, edges = ET.Element('nodes'), ET.Element('edges')
    for direction, lanes in models.items():
        start = np.mean([lane['shape'][0] for lane in lanes], axis=0)
        end = np.mean([lane['shape'][-1] for lane in lanes], axis=0)
        for suffix, point in (('from', start), ('to', end)):
            ET.SubElement(nodes, 'node', id=direction+'_'+suffix, x=str(point[0]), y=str(point[1]), type='dead_end')
        edge = ET.SubElement(edges, 'edge', id=direction, **{'from': direction+'_from', 'to': direction+'_to'},
                             speed=str(speed_cap), numLanes=str(len(lanes)), spreadType='center')
        for lane in lanes:
            ET.SubElement(edge, 'lane', index=str(lane['index']), width=str(lane['width']),
                          shape=' '.join(f'{x},{y}' for x,y in lane['shape']))
    for name, root in (('nodes.nod.xml', nodes), ('edges.edg.xml', edges)):
        ET.indent(root)
        ET.ElementTree(root).write(staged/name, encoding='utf-8', xml_declaration=True)
    built = subprocess.run(['netconvert', '-n', str(staged/'nodes.nod.xml'), '-e', str(staged/'edges.edg.xml'),
                            '-o', str(staged/'net.xml'), '--offset.disable-normalization', 'true',
                            '--no-turnarounds', 'true'], capture_output=True, text=True)
    if built.returncode:
        raise ValueError('Automatic netconvert failed: '+built.stderr)


def generate_network(context, rows, output: Path, config_path: Path, *, segment=None):
    """Produce a provenance-bound net.xml; all inputs belong to the requested Run."""
    if output.exists():
        raise FileExistsError(f'Automatic network output already exists: {output}')
    background = cv2.imread(str(context.aerialmap))
    if background is None:
        raise ValueError('Cannot read calibrated canvas')
    height, width = background.shape[:2]
    points = context.calibration_config
    matrix = estimate_homography([points[key] for key in ('lt', 'rt', 'rb', 'lb')],
                                 [(0,0),(width-1,0),(width-1,height-1),(0,height-1)])
    canvas = Canvas(width, height, context.grid_meters, np.asarray(matrix))
    config = read_config(config_path)
    sample_count = config.get('sample_count', min(context.frame_count, math.ceil(math.log2(context.frame_count+1)) | 1))
    source, metadata = temporal_background(context.source_video, canvas, sample_count=sample_count,
                                          project_to_canvas=False)
    owned = segment is None
    if owned:
        segment = LocalSam3(Path(config['model_path']), device=config['device'])
    masks, detections = {}, {}
    fill = np.zeros(source.shape[:2], bool)
    try:
        for role in sorted(ROLES):
            masks[role] = np.zeros(source.shape[:2], bool)
            detections[role] = []
            for prompt in config['prompts'][role]:
                mask, scores = segment(source, prompt)
                if mask.shape != source.shape[:2] or mask.dtype != np.bool_:
                    raise ValueError('Recognition mask differs from source video dimensions')
                masks[role] |= mask
                if role == 'occluders' and prompt in config.get('surface_fill_prompts', []):
                    fill |= mask
                detections[role].append({'prompt': prompt, 'scores': scores, 'pixels': int(mask.sum())})
        mask_shape = getattr(segment, 'mask_shape', None)
    finally:
        if owned:
            segment.close()
    masks = refine_masks(source, masks, mask_shape=mask_shape, surface_occluders=fill)
    semantic_road = project_mask(masks['road'] & ~masks['islands'], canvas)
    observed_support = observed_road_support(rows, canvas)
    road = semantic_road | observed_support
    # Faint paint may be absent from the semantic markings mask. Use observed
    # source contrast within semantic road, excluding detected occluders; no
    # paint is interpolated. This is independent of the old display renderer.
    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    size = math.ceil(math.sqrt(min(gray.shape))) | 1
    contrast = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT,
                               cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    visible = masks['road'] & ~masks['islands'] & ~masks['occluders']
    if not visible.any():
        raise ValueError('No visible road evidence')
    threshold, _ = cv2.threshold(contrast[visible], 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    paint = project_mask((contrast > threshold) & visible, canvas) & road
    models, evidence = infer_lanes(road, paint, rows, canvas)
    speeds = [r['speed_mps'] for r in rows if r.get('speed_mps') is not None and r['speed_mps'] > 0]
    if not speeds:
        raise ValueError('No observed positive speed for SUMO network speed cap')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.automatic-network-', dir=output.parent) as directory:
        staged = Path(directory)
        compile_network(models, max(speeds), staged)
        for name, image in [('source-image.png',source),('road-mask.png',road.astype(np.uint8)*255),
                            ('semantic-road-mask.png',semantic_road.astype(np.uint8)*255),
                            ('observed-road-support.png',observed_support.astype(np.uint8)*255),
                            ('marking-mask.png',paint.astype(np.uint8)*255)]:
            if not cv2.imwrite(str(staged/name),image):
                raise RuntimeError('Cannot save recognition evidence')
        geometry = {'calibration': canvas.as_dict(), 'source':metadata, 'segmentation': detections,
                    'lane_models':models, 'recognition': evidence, 'model_mask_shape':mask_shape,
                    'configuration_sha256':checksum(config_path),
                    'source_paint_otsu_cutoff':float(threshold),
                    'observed_footprint_pixels':int(observed_support.sum()),
                    'method':'video semantics plus observed inscribed vehicle footprints, robust straight road ribbons and clearance-filtered longitudinal paint support'}
        (staged/'geometry-evidence.json').write_text(json.dumps(geometry,ensure_ascii=False,indent=2))
        manifest = {'context': {'project_id':str(context.project_id),'calibration_id':str(context.calibration_id),
                                'current_run_id':str(context.run_id),'aerial_grid_width':width,
                                'aerial_grid_height':height,'grid_meters':context.grid_meters},
                    'status':'automatic_estimated_observation_window',
                    'limitations':['Image-estimated longitudinal observation window; no inferred signal plans or intersection links.',
                                   'Occluded curbs and undivided directional separation are estimated from current-video evidence.',
                                   'Unmarked roadway is represented as a measured drivable ribbon, not a verified lane count.'],
                    'files':{path.name:checksum(path) for path in staged.iterdir() if path.is_file()}}
        (staged/'network-export-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        staged.rename(output)
    return output
