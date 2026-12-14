"""Reliable fragments and hierarchical proposals; permanent IDs are deferred."""
from collections import defaultdict
import numpy as np
from .assignment import margins,components
from .common import Tracklet,anchor,iou
from .motion import stable_model,point,position


def prediction(track,frame,config):
    last=track.last;box=last.box.copy()
    model=stable_model(track.observations[-config['motion_history']:])
    box+=np.tile(position(model,frame)-point(last.box,model['kind']),2)
    return box


def geometry_evidence(track,obs,c):
    pred=prediction(track,obs.frame,c)
    wh=np.maximum(pred[2:]-pred[:2],obs.box[2:]-obs.box[:2])
    if np.any(wh<=0):return None
    model=stable_model(track.observations[-c['motion_history']:])
    return dict(distance=float(np.linalg.norm((point(obs.box,model['kind'])-position(model,obs.frame))/wh)),
                shape=float(np.mean(np.abs(np.log((obs.box[2:]-obs.box[:2])/(pred[2:]-pred[:2]))))),
                overlap=iou(pred,obs.box),same_group=track.last.group==obs.group,motion_anchor=model['kind'])


def plausible_continuation(track,obs,c):
    """Independent of ReID: don't label a spatially plausible self-crop an occluder."""
    g=geometry_evidence(track,obs,c)
    return g is not None and g['same_group'] and g['distance']<=c['continuity_max_normalized_displacement'] and g['overlap']>=c['continuity_min_iou'] and g['shape']<=c['max_log_shape_change']


def association_cost(track,obs,c):
    if track.last.group!=obs.group:return np.inf
    if obs.road is not None and track.last.road is not None and c['physical_max_speed_mps'] is not None:
        dt=obs.time-track.last.time
        if dt<=0 or np.linalg.norm(obs.road-track.last.road)/dt>c['physical_max_speed_mps']:return np.inf
        if len(track.observations)>1 and track.observations[-2].road is not None:
            before=track.observations[-2]
            previous_velocity=(track.last.road-before.road)/(track.last.time-before.time)
            velocity=(obs.road-track.last.road)/dt
            if np.linalg.norm(velocity-previous_velocity)/dt>c['physical_max_acceleration_mps2']:return np.inf
    pred=prediction(track,obs.frame,c)
    wh=np.maximum(pred[2:]-pred[:2],obs.box[2:]-obs.box[:2])
    if np.any(wh<=0):return np.inf
    distance=geometry_evidence(track,obs,c)['distance']
    shape=float(np.mean(np.abs(np.log((obs.box[2:]-obs.box[:2])/(pred[2:]-pred[:2])))))
    if distance>c['max_normalized_displacement'] or shape>c['max_log_shape_change']:return np.inf
    gallery=np.stack(track.gallery)
    # Whole gallery average prevents one contaminated exemplar from dominating.
    similarity=float(np.mean(gallery@obs.feature))
    continuity_cost=np.inf
    if obs.frame-track.last.frame<=c['continuity_max_gap_frames'] and plausible_continuation(track,obs,c):
        # Immediate, spatially continuous observations do not need to resemble
        # an old person-ReID crop. Appearance still helps compare competitors.
        weights=c['continuity_weights']
        continuity_cost=float(weights['position']*(1-np.exp(-.5*(distance/c['continuity_max_normalized_displacement'])**2))
                     +weights['overlap']*(1-iou(pred,obs.box))
                     +weights['appearance']*(1-np.clip(similarity,0,1)))
    # A high appearance score cannot authorize a position jump. Larger gaps
    # and discontinuities require the separate future-supported recovery path.
    return continuity_cost


def clean_crop(obs,others,c):
    if obs.confidence<c['clean_confidence']:return False
    area=float(np.prod(obs.box[2:]-obs.box[:2]))
    for other in others:
        if other.index==obs.index or other.box[3]<=obs.box[3]:continue
        intersection=np.maximum(0,np.minimum(obs.box[2:],other.box[2:])-np.maximum(obs.box[:2],other.box[:2])).prod()
        if intersection/area>=c['max_foreground_overlap']:return False
    return True

