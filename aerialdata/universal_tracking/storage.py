"""Immutable cache references and separate observed/predicted/reidentified stores."""
import json
from pathlib import Path
import cv2
import numpy as np
from .common import Observation,Tracklet,anchor,digest,dump


def load_observations(cache,geometry=None):
    cache=Path(cache)
    manifest=json.loads((cache/'manifest.json').read_text())
    if manifest['status']!='succeeded' or manifest['model_scale']!='x':raise ValueError('Need completed YOLO26x cache')
    if digest(cache/'detections.npz')!=manifest['cache_sha256']:raise ValueError('Cache changed')
    with np.load(cache/'detections.npz') as archive:data={key:archive[key] for key in archive.files}
    if len(data['counts'])!=manifest['frames'] or sum(data['counts'])!=len(data['boxes']):raise ValueError('Invalid frame counts')
    if not np.isfinite(data['features']).all() or not np.allclose(np.linalg.norm(data['features'],axis=1),1,atol=1e-4):raise ValueError('Invalid appearance embeddings')
    if not np.isfinite(data['boxes']).all() or np.any(data['boxes'][:,2:4]<=data['boxes'][:,:2]):raise ValueError('Invalid detector boxes')
    lookup={c:g for g,cs in enumerate(manifest['classes']) for c in cs}
    times=np.arange(manifest['frames'])/manifest['fps'];snapshot=None
    if geometry is not None:
        snapshot=json.loads(Path(geometry).read_text())
        if snapshot['status']!='complete' or snapshot['video_sha256']!=manifest['video_sha256'] or snapshot['coordinate_system']!='ssas_aerial_metres':raise ValueError('Geometry provenance mismatch')
        times=np.asarray(snapshot['physical_times_seconds'],float)
        if len(times)!=manifest['frames'] or not np.isfinite(times).all() or np.any(np.diff(times)<=0):raise ValueError('Need complete monotonic physical times')
        H=np.asarray(snapshot['image_to_road_homography'],float)
        if H.shape!=(3,3) or not np.isfinite(H).all() or np.linalg.matrix_rank(H)!=3:raise ValueError('Invalid homography')
        polygon=np.asarray(snapshot['image_polygon'],np.float32)
    frames=[[] for _ in range(manifest['frames'])];all_obs={}
    for i,(box,feature,frame,raw_id) in enumerate(zip(data['boxes'],data['features'],data['frames'],data['raw_ids'])):
        frame=int(frame)
        if not 0<=frame<len(frames):raise ValueError('Frame outside source')
        road=None;lane=None
        if snapshot is not None and cv2.pointPolygonTest(polygon,tuple(map(float,anchor(box))),False)>=0:
            projected=H@np.r_[anchor(box),1.]
            if projected[2]!=0 and np.isfinite(projected).all():
                road=projected[:2]/projected[2]
                matches=[l['key'] for l in snapshot['lanes'] if cv2.pointPolygonTest(np.asarray(l['polygon'],np.float32),tuple(map(float,road)),False)>=0]
                lane=matches[0] if len(matches)==1 else None
        obs=Observation(i,frame,float(times[frame]),box[:4].astype(float),float(box[4]),int(box[5]),
            lookup[int(box[5])],None if raw_id<0 else int(raw_id),feature,road,lane)
        frames[frame].append(obs);all_obs[i]=obs
    if any(len(frame)!=count for frame,count in zip(frames,data['counts'])):raise ValueError('Per-frame count mismatch')
    return frames,all_obs,manifest,snapshot


def save_tracklets(out,nodes,events,predictions,assignments,manifest):
    out=Path(out);gallery=[];offsets=[0];records=[]
    for node in nodes:
        gallery.extend(node.gallery);offsets.append(len(gallery))
        records.append(dict(id=node.id,observations=[o.index for o in node.observations],
            origin=node.origin,provisional_id=node.provisional_id,competition=node.competition))
    np.savez_compressed(out/'galleries.npz',features=np.asarray(gallery,np.float32).reshape(-1,512),offsets=np.asarray(offsets))
    dump(out/'tracklets.json',records);dump(out/'ambiguities.json',events)
    with (out/'predictions.jsonl').open('w') as handle:
        for record in predictions:handle.write(json.dumps(record,allow_nan=False)+'\n')
    dump(out/'observation_assignments.json',{str(i):tid for i,tid in assignments.items()})
    dump(out/'manifest.json',manifest)


def load_tracklets(path,observations):
    path=Path(path)
    with np.load(path/'galleries.npz') as archive:
        features,offsets=archive['features'],archive['offsets']
    records=json.loads((path/'tracklets.json').read_text());nodes=[];used=set()
    for i,r in enumerate(records):
        rows=[observations[j] for j in r['observations']]
        if not rows or any(b.frame<=a.frame for a,b in zip(rows,rows[1:])):raise ValueError('Tracklet time order invalid')
        if any(o.index in used for o in rows):raise ValueError('Shared detection across tracklets')
        used.update(o.index for o in rows)
        nodes.append(Tracklet(r['id'],rows,list(features[offsets[i]:offsets[i+1]]),r['origin'],r['provisional_id'],r['competition']))
    return nodes


def save_identities(out,nodes,persistent,successors,manifest):
    by_id={n.id:n for n in nodes};rows=[];seen=set();reidentified=[]
    for node in nodes:
        for obs in node.observations:
            key=(persistent[node.id],obs.frame)
            if key in seen:raise AssertionError('Persistent vehicle at incompatible simultaneous observations')
            seen.add(key)
            rows.append(dict(detection_index=obs.index,frame=obs.frame,time=obs.time,bbox=obs.box.tolist(),
                class_id=obs.class_id,raw_tracker_id=obs.raw_id,tracklet_id=node.id,
                persistent_vehicle_id=persistent[node.id],position_kind='observed',
                road_anchor=None if obs.road is None else obs.road.tolist(),lane=obs.lane))
    for before,after in successors.items():
        reidentified.append(dict(before_tracklet=before,after_tracklet=after,persistent_vehicle_id=persistent[before],
            last_observed_frame=by_id[before].last.frame,first_reidentified_frame=by_id[after].first.frame))
    dump(Path(out)/'observed.json',sorted(rows,key=lambda r:(r['frame'],r['detection_index'])))
    dump(Path(out)/'reidentifications.json',reidentified)
    # Deliberately empty: synthetic positions are never fed back into measured
    # tracklets, identity metrics, or SSAS safety kinematics.
    dump(Path(out)/'interpolated.json',[])
    dump(Path(out)/'identities.json',{str(k):v for k,v in persistent.items()})
    dump(Path(out)/'manifest.json',manifest)
