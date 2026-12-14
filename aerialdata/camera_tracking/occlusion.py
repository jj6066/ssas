"""Window-supported, bidirectional fragment recovery with explicit rejection evidence."""
import numpy as np
from .motion import paired_models,point,position
from .measurements import equivalent


def gallery_similarity(a,b):
    values=np.stack(a.gallery)@np.stack(b.gallery).T
    return float((values.max(axis=1).mean()+values.max(axis=0).mean())/2)


def recovery_candidate(a,b,c):
    ma,mb=paired_models(a,b,c['recovery_motion_window'])
    scale=np.maximum(ma['scale'],mb['scale'])
    forward=float(np.linalg.norm((position(ma,b.first.frame)-position(mb,b.first.frame))/scale))
    backward=float(np.linalg.norm((position(mb,a.last.frame)-position(ma,a.last.frame))/scale))
    similarity=gallery_similarity(a,b)
    shape=float(np.mean(np.abs(np.log(ma['scale']/mb['scale']))))
    record=dict(source=a.id,target=b.id,motion_anchor=ma['kind'],
                forward_error_boxes=forward,backward_error_boxes=backward,
                source_fit_residual=ma['residual'],target_fit_residual=mb['residual'],
                gallery_similarity=similarity,median_shape_change=shape)
    if max(forward,backward)>c['recovery_max_error_boxes']:
        return None,dict(record,status='rejected_bidirectional_motion')
    if shape>c['max_log_shape_change']:
        return None,dict(record,status='rejected_median_shape')
    gap=b.first.frame-a.last.frame
    if gap>c['continuity_max_gap_frames'] and similarity<c['offline_min_gallery_similarity']:
        return None,dict(record,status='rejected_gallery')
    speeds=max(np.linalg.norm(ma['velocity']),np.linalg.norm(mb['velocity']))
    velocity=0. if speeds==0 else min(1.,float(np.linalg.norm(ma['velocity']-mb['velocity'])/speeds))
    w=c['recovery_weights']
    cost=(w['position']*max(forward,backward)/c['recovery_max_error_boxes']
          +w['appearance']*(1-np.clip(similarity,0,1))+w['velocity']*velocity)
    record.update(cost=float(cost),status='candidate')
    return (ma,mb),record


def replay(a,b,index,c,models,owners,backward=False):
    reference=b if backward else a
    expected=(list(reversed(a.observations)) if backward else b.observations)[:c['hypothesis_window_frames']]
    gallery=np.stack(reference.gallery)
    for step,wanted in enumerate(expected):
        # Cross the gap using the opposite segment. Once visible again, use
        # the destination's supported motion instead of extrapolating stale
        # pre-occlusion velocity through its entire future (perspective drift).
        model=models[1 if backward else 0] if step==0 else models[0 if backward else 1]
        candidates=[]
        for other in index[wanted.frame]:
            if other.group!=wanted.group:continue
            if other.index!=wanted.index and owners.get(other.index) is None and equivalent(wanted,other,c):
                continue
            scale=np.maximum(model['scale'],other.box[2:]-other.box[:2])
            distance=float(np.linalg.norm((point(other.box,model['kind'])-position(model,other.frame))/scale))
            if distance>c['recovery_max_error_boxes']:continue
            app=float(np.mean(gallery@other.feature))
            w=c['recovery_weights']
            cost=(w['position']*distance/c['recovery_max_error_boxes']+w['appearance']*(1-np.clip(app,0,1)))/(w['position']+w['appearance'])
            candidates.append((float(cost),other.index))
        candidates.sort()
        if not candidates or candidates[0][1]!=wanted.index:
            return False,dict(frame=wanted.frame,reason='different_or_missing_best_candidate',expected=wanted.index,
                              best=None if not candidates else candidates[0][1])
        if len(candidates)>1 and candidates[1][0]-candidates[0][0]<c['ambiguity_margin']:
            return False,dict(frame=wanted.frame,reason='ambiguous_competitor',expected=wanted.index)
    return True,None
