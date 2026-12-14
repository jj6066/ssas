"""Future-supported local hypotheses and globally optimized optional path cover."""
from collections import defaultdict
import math
import numpy as np
from .assignment import k_best,margins,components
from .common import anchor,iou


def frame_index(nodes,observations=None):
    result=defaultdict(list)
    rows=observations if observations is not None else [o for n in nodes for o in n.observations]
    for obs in rows:result[obs.frame].append(obs)
    return result


def replay_connection(a,b,index,c,backward=False):
    """Frozen-gallery local forward or reverse tracking over actual detections.

    Hypothetical positions may cross an unseen gap; only actual endpoint
    tracklet observations are tested or returned. No gallery mutation occurs.
    """
    reference=b if backward else a
    expected=list(reversed(a.observations)) if backward else b.observations
    expected=expected[:c['hypothesis_window_frames']]
    last=reference.first if backward else reference.last
    _,velocity,_=endpoints(reference,False,not backward)
    gallery=np.stack(reference.gallery)
    for wanted in expected:
        delta=wanted.frame-last.frame
        predicted=anchor(last.box)+velocity*delta
        predicted_box=last.box+np.tile(velocity*delta,2)
        candidates=[]
        for other in index[wanted.frame]:
            if other.group!=last.group:continue
            wh=np.maximum(last.box[2:]-last.box[:2],other.box[2:]-other.box[:2])
            distance=float(np.linalg.norm((anchor(other.box)-predicted)/wh))
            shape=float(np.mean(np.abs(np.log((other.box[2:]-other.box[:2])/(last.box[2:]-last.box[:2])))))
            app=float(np.mean(gallery@other.feature))
            if distance>c['max_normalized_displacement'] or shape>c['max_log_shape_change'] or app<c['lost_similarity' if abs(delta)>1 else 'active_similarity']:continue
            score=.60*app+.24*np.exp(-.5*distance**2)+.11*iou(predicted_box,other.box)+.05*other.confidence
            candidates.append((float(1-score),other.index,other))
        candidates.sort(key=lambda x:(x[0],x[1]))
        if not candidates or candidates[0][1]!=wanted.index or candidates[0][0]>=c['unmatched_cost']:return False
        if len(candidates)>1 and candidates[1][0]-candidates[0][0]<c['ambiguity_margin']:return False
        velocity=(anchor(wanted.box)-anchor(last.box))/delta
        last=wanted
    return True


def endpoints(node,physical,end):
    rows=node.observations[-3:] if end else node.observations[:3]
    times=np.array([o.time if physical else o.frame for o in rows],float)
    points=np.array([o.road if physical else anchor(o.box) for o in rows],float)
    velocity=np.zeros(2);acceleration=np.zeros(2)
    if len(rows)>1:
        velocities=np.diff(points,axis=0)/np.diff(times)[:,None]
        velocity=velocities[-1] if end else velocities[0]
        if len(rows)>2:acceleration=(velocities[1]-velocities[0])/((times[-1]-times[0])/2)
    return (points[-1] if end else points[0]),velocity,acceleration


def edge_evidence(a,b,c,physical=False,*,future=True):
    if a.id==b.id or a.last.frame>=b.first.frame or a.last.group!=b.first.group:return None
    gap=b.first.frame-a.last.frame
    if gap>c['offline_max_gap_frames']:return None
    if physical and any(o.road is None or o.lane is None for o in [a.last,b.first]):return None
    if physical and any(o.road is None for o in a.observations[-3:]+b.observations[:3]):return None
    dt=b.first.time-a.last.time if physical else gap
    if dt<=0:return None
    pa,va,aa=endpoints(a,physical,True)
    pb,vb,ab=endpoints(b,physical,False)
    scale=1. if physical else max(a.last.box[3]-a.last.box[1],b.first.box[3]-b.first.box[1])
    if scale<=0:return None
    forward=float(np.linalg.norm(pb-(pa+va*dt)))
    backward=float(np.linalg.norm(pa-(pb-vb*dt)))
    forward_limit=(c['physical_position_uncertainty_m']+.5*c['physical_max_acceleration_mps2']*dt**2) if physical else c['offline_max_bidirectional_error_heights']*scale
    if max(forward,backward)>forward_limit:return None
    speed_delta=float(np.linalg.norm(vb-va));accel_delta=float(np.linalg.norm(ab-aa))
    velocity_limit=c['physical_max_acceleration_mps2']*dt if physical else c['offline_max_velocity_change_heights_per_frame']*scale
    acceleration_limit=c['physical_max_acceleration_mps2'] if physical else c['offline_max_acceleration_change_heights_per_frame2']*scale
    if speed_delta>velocity_limit or accel_delta>acceleration_limit:return None
    if physical:
        speed_limit=c['physical_max_speed_mps']
        if max(np.linalg.norm(va),np.linalg.norm(vb),np.linalg.norm(pb-pa)/dt)>speed_limit:return None
        if np.linalg.norm(pb-pa)>min(speed_limit*dt,np.linalg.norm(va)*dt+.5*c['physical_max_acceleration_mps2']*dt**2)+c['physical_position_uncertainty_m']:return None
    norms=np.linalg.norm(va)*np.linalg.norm(vb)
    angle=0. if norms==0 else math.degrees(math.acos(float(np.clip(va@vb/norms,-1,1))))
    if angle>c['offline_max_direction_degrees']:return None
    ga=np.stack(a.gallery)
    # Initial hypotheses see the first future crop; rescoring uses the full
    # future gallery and both endpoint velocities, never a single max exemplar.
    gb=np.stack(b.gallery if future else [b.first.feature])
    similarities=ga@gb.T
    similarity=float((similarities.max(axis=1).mean()+similarities.max(axis=0).mean())/2)
    if similarity<c['offline_min_gallery_similarity']:return None
    shape=float(np.mean(np.abs(np.log((a.last.box[2:]-a.last.box[:2])/(b.first.box[2:]-b.first.box[:2])))))
    if shape>c['max_log_shape_change']:return None
    lane=0.;size=shape/c['max_log_shape_change']
    if physical:
        transitions={tuple(pair) for pair in c['allowed_lane_transitions']}
        if a.last.lane!=b.first.lane:
            if (a.last.lane,b.first.lane) not in transitions:return None
            lane=1.
        dims=c['class_dimensions_m']
        da=np.asarray(dims[str(a.last.class_id)],float);db=np.asarray(dims[str(b.first.class_id)],float)
        size=float(np.mean(np.abs(da-db)/np.maximum(da,db)))
    terms=dict(appearance=(1-similarity)/(1-c['offline_min_gallery_similarity']),
        position=float(np.linalg.norm(pb-pa))/max(float(np.linalg.norm(pb-pa))+forward_limit,1e-12),
        velocity=speed_delta/max(velocity_limit,1e-12),acceleration=accel_delta/max(acceleration_limit,1e-12),
        direction=angle/c['offline_max_direction_degrees'],time=gap/c['offline_max_gap_frames'],
        size=size,lane=lane,bidirectional=max(forward,backward)/forward_limit,
        competition=max(a.competition,b.competition))
    weights=dict(c['offline_weights'])
    if not physical:weights.pop('lane')
    total=sum(weights.values())
    cost=sum(terms[k]*v for k,v in weights.items())/total
    return dict(source=a.id,target=b.id,cost=float(cost),terms=terms,
        forward_error=forward,backward_error=backward,coordinate_mode='road_metres' if physical else 'image_pixels',
        physical_constraints_applied=physical,whole_gallery_similarity=similarity)

