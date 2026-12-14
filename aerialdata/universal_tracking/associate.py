"""Second independent computation: later evidence -> persistent identity path cover."""
import argparse
import json
from pathlib import Path
import time
import math
from .common import digest,dump,output_directory
from .offline import global_association,local_hypotheses
from .storage import load_observations,load_tracklets,save_identities


def physical_configuration(c,snapshot):
    if snapshot is None:return False
    for key in ['physical_max_speed_mps','physical_max_acceleration_mps2','physical_position_uncertainty_m']:
        if c[key] is None or not math.isfinite(c[key]) or c[key]<=0:raise ValueError(f'Physical execution requires explicit {key}')
    if c['allowed_lane_transitions'] is None or not c['class_dimensions_m']:
        raise ValueError('Physical mode needs lane transitions and authoritative class dimensions')
    for dimensions in c['class_dimensions_m'].values():
        if len(dimensions)!=2 or any(not math.isfinite(v) or v<=0 for v in dimensions):
            raise ValueError('Physical class dimensions require positive finite length and width')
    return True


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tracklets',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    previous=json.loads((a.tracklets/'manifest.json').read_text());c=previous['config'];mode=previous['mode']
    if previous['status']!='succeeded' or c['status']!='approved_offline_trial':raise ValueError('Unapproved or unfinished input')
    frames,observations,source,snapshot=load_observations(previous['cache'],previous['geometry'])
    if source['cache_sha256']!=previous['cache_sha256']:raise ValueError('Detection source changed between stages')
    if previous['geometry'] is not None and digest(previous['geometry'])!=previous['geometry_sha256']:raise ValueError('Geometry changed')
    physical=physical_configuration(c,snapshot)
    nodes=load_tracklets(a.tracklets,observations)
    events=json.loads((a.tracklets/'ambiguities.json').read_text())
    began=time.perf_counter();hypotheses=[];edges=[];rejected=[];successors={}
    if mode in ('mht','global'):
        supported,hypotheses=local_hypotheses(nodes,events,c,physical,observations=list(observations.values()))
        persistent,successors,edges,rejected=global_association(nodes,c,physical,
            allowed=supported if mode=='mht' else None,supported=supported,observations=list(observations.values()))
    else:
        # Ablation identity uses its online provisional labels, with no claimed
        # offline optimization. Raw OC-SORT uses its preserved raw tracker IDs.
        persistent={n.id:n.provisional_id for n in nodes}
    out=output_directory(a.output)
    manifest=dict(status='succeeded',mode=mode,tracklets_source=str(a.tracklets.resolve()),
        cache=previous['cache'],cache_sha256=previous['cache_sha256'],video_sha256=previous['video_sha256'],
        frames=previous['frames'],config_sha256=previous['config_sha256'],physical_constraints_applied=physical,
        geometry_sha256=previous['geometry_sha256'],
        processing_seconds=time.perf_counter()-began,online_processing_seconds=previous['processing_seconds'],
        links=len(successors),identity_count=len(set(persistent.values())),
        metric_validation='requires_independent_ground_truth',
        missing_physical_constraints=[] if physical else ['homography','physical_time','lane_geometry','physical_dimensions','physical_reachability'],
        source_observation_coordinates='raw_bottom_center_anchor_not_canonical_safety_pose')
    save_identities(out,nodes,persistent,successors,manifest)
    dump(out/'local_hypotheses.json',hypotheses);dump(out/'graph_edges.json',edges);dump(out/'rejected_links.json',rejected)
    print(f'{mode}: {len(set(persistent.values()))} identities, {len(successors)} offline links; {out}')


if __name__=='__main__':main()
