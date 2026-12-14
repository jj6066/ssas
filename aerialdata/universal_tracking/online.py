"""Reliable fragments and hierarchical proposals; permanent IDs are deferred."""
from collections import defaultdict
import numpy as np
from .assignment import margins,components
from .common import Tracklet,anchor,iou


def prediction(track,frame):
    last=track.last;box=last.box.copy()
    if len(track.observations)>1:
        before=track.observations[-2]
        velocity=(anchor(last.box)-anchor(before.box))/(last.frame-before.frame)
        delta=velocity*(frame-last.frame)
        box+=np.tile(delta,2)
    return box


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
    pred=prediction(track,obs.frame)
    wh=np.maximum(pred[2:]-pred[:2],obs.box[2:]-obs.box[:2])
    if np.any(wh<=0):return np.inf
    distance=float(np.linalg.norm((anchor(obs.box)-anchor(pred))/wh))
    shape=float(np.mean(np.abs(np.log((obs.box[2:]-obs.box[:2])/(pred[2:]-pred[:2])))))
    if distance>c['max_normalized_displacement'] or shape>c['max_log_shape_change']:return np.inf
    gallery=np.stack(track.gallery)
    # Whole gallery average prevents one contaminated exemplar from dominating.
    similarity=float(np.mean(gallery@obs.feature))
    lost=obs.frame-track.last.frame>1
    if similarity<c['lost_similarity' if lost else 'active_similarity']:return np.inf
    # Keep the supplied appearance/motion/overlap/confidence score weights.
    score=.60*similarity+.24*np.exp(-.5*distance**2)+.11*iou(pred,obs.box)+.05*obs.confidence
    return float(1-score)


def clean_crop(obs,others,c):
    if obs.confidence<c['clean_confidence']:return False
    area=float(np.prod(obs.box[2:]-obs.box[:2]))
    for other in others:
        if other.index==obs.index or other.box[3]<=obs.box[3]:continue
        intersection=np.maximum(0,np.minimum(obs.box[2:],other.box[2:])-np.maximum(obs.box[:2],other.box[:2])).prod()
        if intersection/area>=c['max_foreground_overlap']:return False
    return True


def online(frames,c,mode):
    if mode not in {'ocsort','reid','hierarchical','mht','global'}:raise ValueError(mode)
    tracklets=[];live={};events=[];predictions=[];assignments={};next_provisional=1
    for frame,observations in enumerate(frames):
        if mode=='ocsort':
            for obs in observations:
                if obs.raw_id is None:continue
                key=obs.raw_id
                if key not in live or live[key].last.frame!=frame-1:
                    node=Tracklet(len(tracklets)+1,[],[],provisional_id=key)
                    tracklets.append(node);live[key]=node
                node=live[key];node.observations.append(obs);node.gallery.append(obs.feature)
                assignments[obs.index]=node.id
            continue
        live={key:t for key,t in live.items() if frame-t.last.frame<=c['max_lost_frames']}
        for key,node in live.items():
            predictions.append(dict(frame=frame,provisional_id=key,tracklet_id=node.id,
                bbox=prediction(node,frame).tolist(),position_kind='motion_prediction',is_observation=False))
        remaining={obs.index:obs for obs in observations};reserved=set();matched=set()
        pools=[list(live)] if mode=='reid' else [
            [key for key,t in live.items() if t.last.frame==frame-1],
            [key for key,t in live.items() if t.last.frame<frame-1]]
        for tier,keys in enumerate(pools):
            candidates=[obs for index,obs in remaining.items() if index not in reserved]
            if not keys or not candidates:continue
            costs=np.array([[association_cost(live[key],obs,c) for obs in candidates] for key in keys])
            _,evidence=margins(costs,c['unmatched_cost'])
            reliable={e['row']:e for e in evidence if e['row_margin']>=c['ambiguity_margin']
                and e['column_margin']>=c['ambiguity_margin']
                and (e['global_margin'] is None or e['global_margin']>=c['ambiguity_margin'])}
            if mode!='reid' and tier==0:
                # Stage 1 validates OC-SORT's active continuation. It does not
                # replace that tracker with independent per-target ReID loops.
                reliable={r:e for r,e in reliable.items() if candidates[e['col']].raw_id is not None
                          and candidates[e['col']].raw_id==live[keys[r]].last.raw_id}
            if mode!='reid':
                for rr,cc in components(costs):
                    ambiguous=[r for r in rr if r not in reliable]
                    competing=len(rr)>1 or any(np.isfinite(costs[r]).sum()>1 for r in rr)
                    if ambiguous and competing:
                        touched={candidates[col].index for col in cc}
                        reserved.update(touched)
                        for row in rr:live[keys[row]].competition=max(live[keys[row]].competition,1.)
                        events.append(dict(frame=frame,tier='active' if tier==0 else 'lost',
                            source_tracklets=[live[keys[r]].id for r in rr],
                            detections=sorted(touched),reason='insufficient_row_column_or_global_margin',
                            costs=[[None if not np.isfinite(costs[r,col]) else float(costs[r,col]) for col in cc] for r in rr],
                            confidence=[e for e in evidence if e['row'] in rr]))
            accepted=evidence if mode=='reid' else list(reliable.values())
            for e in accepted:
                obs=candidates[e['col']];key=keys[e['row']]
                # Reliable active matches are protected even inside a component;
                # all other component detections remain reserved from lost tracks.
                previous=live[key]
                gap=frame-previous.last.frame
                changed_raw=obs.raw_id!=previous.last.raw_id
                if gap!=1 or changed_raw:
                    node=Tracklet(len(tracklets)+1,[],[],origin='reidentified',provisional_id=key)
                    tracklets.append(node);live[key]=node
                else:node=previous
                node.observations.append(obs)
                certain=e['row'] in reliable and clean_crop(obs,observations,c)
                if not node.gallery:
                    node.gallery=[v.copy() for v in previous.gallery]
                if certain:
                    node.gallery.append(obs.feature.copy())
                    if len(node.gallery)>c['gallery_size']:del node.gallery[1]
                assignments[obs.index]=node.id;remaining.pop(obs.index);matched.add(key)
        # Uncertain detections stay explicitly unassigned this frame. Subsequent
        # clean detections may start another fragment; no permanent ID is guessed.
        for index,obs in remaining.items():
            if index in reserved or obs.raw_id is None or obs.confidence<c['birth_confidence'] or not clean_crop(obs,observations,c):continue
            node=Tracklet(len(tracklets)+1,[obs],[obs.feature.copy()],provisional_id=next_provisional)
            live[next_provisional]=node;next_provisional+=1
            tracklets.append(node);assignments[index]=node.id
    for event in events:
        for e in event['confidence']:
            for key,value in list(e.items()):
                if isinstance(value,float) and not np.isfinite(value):e[key]=None
    return tracklets,events,predictions,assignments
