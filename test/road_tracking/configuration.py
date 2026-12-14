"""Validate explicit input; no site-specific or tuning defaults."""
import math


def validate(config):
    for key in ('model','appearance_source','appearance_weights','device'):
        if not isinstance(config[key],str) or not config[key]:
            raise ValueError(f'Invalid {key}')
    for key in ('cpu_threads','appearance_batch_size'):
        if type(config[key]) is not int or config[key]<=0:
            raise ValueError(f'Invalid {key}')
    for key in ('confidence','nms_iou'):
        if not math.isfinite(config[key]) or not 0<=config[key]<=1:
            raise ValueError(f'Invalid {key}')
    if type(config['render']) is not bool:
        raise ValueError('render must be boolean')
    size=config['imgsz']
    if size is not None and (type(size) is not int or size<=0):
        raise ValueError('imgsz must be a positive integer or null for model default')
    groups=config['class_groups']
    if not groups or any(not g or any(type(v) is not int or v<0 for v in g) for g in groups):
        raise ValueError('Explicit nonempty class groups required')
    if len(set(sum(groups,[]))) != len(sum(groups,[])):
        raise ValueError('Class groups overlap')
    c=config['tracking']
    if 'passes' in c:
        settings=c['passes']
        for name in ('max_rounds','edge_window_frames','fit_window','minimum_clean_fit','join_max_frames'):
            if type(settings[name]) is not int or settings[name]<1:
                raise ValueError(f'Invalid {name}')
        if not 2<=settings['minimum_clean_fit']<=settings['fit_window'] or c['minimum_tracklet_observations']<2:
            raise ValueError('Iterative motion requires at least two observations')
        for name in ('edge_max_roi_distance','max_step','max_reverse','max_missing_fraction',
                     'minimum_step_similarity','minimum_progress','join_error','extension_error',
                     'join_min_similarity','extension_min_similarity','join_margin','join_max_cost',
                     'appearance_weight'):
            if not 0<settings[name]<=1:
                raise ValueError(f'Invalid {name}')
        if not 0<settings['edge_max_roi_distance']<.5 or not 0<settings['edge_max_error_boxes']<math.inf:
            raise ValueError('Invalid boundary tolerance')
        if 'retracking' in settings:
            repair=settings['retracking']
            for name in ('max_rounds','endpoint_frames'):
                if type(repair[name]) is not int or repair[name]<1:
                    raise ValueError(f'Invalid retracking {name}')
            for name in ('max_residual','min_similarity','max_split_similarity'):
                if type(repair[name]) not in (int,float) or not 0<repair[name]<=1:
                    raise ValueError(f'Invalid retracking {name}')
            if not (repair['max_residual']<settings['extension_error']
                    and repair['max_split_similarity']<repair['min_similarity']
                    and repair['endpoint_frames']<=settings['join_max_frames']):
                raise ValueError('Inconsistent retracking limits')
        if 'fragment_consensus' in settings:
            rule=settings['fragment_consensus']
            if type(rule['recover_unassigned']) is not bool:
                raise ValueError('recover_unassigned must be boolean')
            classes=rule['classes']
            if not classes or any(type(v) is not int or v not in sum(groups,[]) for v in classes):
                raise ValueError('Invalid consensus classes')
            for pair in rule['cross_class_pairs']:
                if (len(pair)!=2 or pair[0]==pair[1] or not set(classes).intersection(pair)
                        or any(type(v) is not int or v not in sum(groups,[]) for v in pair)):
                    raise ValueError('Invalid cross-class pair')
            frames=rule['cross_class_min_frames']
            if type(frames) is not int or not 2<=frames<=c['continuity_max_gap_frames']:
                raise ValueError('Cross-class recovery needs repeated overlap')
            for name in ('cross_class_min_iou','residual_quantile','max_residual',
                         'min_speed_ratio','min_median_similarity'):
                if type(rule[name]) not in (int,float) or not 0<rule[name]<=1:
                    raise ValueError(f'Invalid consensus {name}')
    probability=['birth_confidence','clean_confidence','active_similarity','lost_similarity',
                 'ambiguity_margin','unmatched_cost','max_foreground_overlap',
                 'offline_min_gallery_similarity','offline_unmatched_cost']
    positive=['max_normalized_displacement','max_log_shape_change',
              'offline_max_bidirectional_error_heights','offline_max_direction_degrees',
              'offline_max_velocity_change_heights_per_frame',
              'offline_max_acceleration_change_heights_per_frame2']
    integers=['max_lost_frames','gallery_size','minimum_tracklet_observations',
              'hypothesis_window_frames','offline_max_gap_frames','motion_history','continuity_max_gap_frames']
    probability.append('continuity_min_iou')
    positive.append('continuity_max_normalized_displacement')
    positive.extend(['recovery_max_error_boxes','duplicate_max_anchor_distance'])
    probability.append('duplicate_min_containment')
    integers.append('recovery_motion_window')
    for key in probability+positive+integers:
        v=c[key]
        if not isinstance(v,(int,float)) or not math.isfinite(v):
            raise ValueError(f'Invalid {key}')
        if key in probability and not 0<=v<=1:
            raise ValueError(f'Invalid {key}')
        if key in positive+integers and v<=0:
            raise ValueError(f'Invalid {key}')
        if key in integers and type(v) is not int:
            raise ValueError(f'Invalid {key}')
    if c['offline_min_gallery_similarity']>=1 or c['gallery_size']<2:
        raise ValueError('Invalid similarity or gallery size')
    required={'appearance','position','velocity','acceleration','direction','time','size','lane','bidirectional','competition'}
    w=c['offline_weights']
    if set(w)!=required or any(not math.isfinite(v) or v<0 for v in w.values()) or not math.isclose(sum(w.values()),1):
        raise ValueError('Offline weights must be nonnegative and sum to one')
    if sum(w.values())-w['lane']<=0:
        raise ValueError('Image tracking needs non-lane weights')
    if c['motion_history']<2:
        raise ValueError('motion_history must be at least two')
    w=c['continuity_weights']
    if set(w)!={'position','overlap','appearance'} or any(not math.isfinite(v) or v<0 for v in w.values()) or not math.isclose(sum(w.values()),1):
        raise ValueError('Continuity weights must be nonnegative and sum to one')
    w=c['recovery_weights']
    if set(w)!={'position','appearance','velocity'} or any(not math.isfinite(v) or v<0 for v in w.values()) or not math.isclose(sum(w.values()),1) or w['position']+w['appearance']<=0:
        raise ValueError('Recovery weights must be nonnegative and sum to one')
