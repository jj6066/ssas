"""Official TrackEval metrics plus explicitly defined event-level QA.

No annotation means null metrics, never inferred ground truth from tracker IDs.
"""
import argparse
from collections import defaultdict
import importlib
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
from scipy.optimize import linear_sum_assignment
from .common import digest,dump,iou,output_directory


class NumpyCompatibility:
    """Process-local aliases for an upstream NumPy-1-era TrackEval checkout."""
    def __getattr__(self,name):
        if name=='float':return float
        if name=='int':return int
        if name=='bool':return bool
        return getattr(np,name)


def official_metrics(gt,pred,frames,groups,trackeval_dir,threshold):
    sys.path.insert(0,str(Path(trackeval_dir).resolve()))
    classes=[]
    for module,name in [('hota','HOTA'),('identity','Identity'),('clear','CLEAR')]:
        loaded=importlib.import_module('trackeval.metrics.'+module)
        loaded.np=NumpyCompatibility()
        classes.append(getattr(loaded,name))
    gt_map={v:i for i,v in enumerate(sorted({r['vehicle_id'] for r in gt}))}
    pred_map={v:i for i,v in enumerate(sorted({r['persistent_vehicle_id'] for r in pred}))}
    group_for={c:g for g,cs in enumerate(groups) for c in cs}
    gframe=defaultdict(list);pframe=defaultdict(list)
    for row in gt:gframe[row['frame']].append(row)
    for row in pred:pframe[row['frame']].append(row)
    data=dict(num_gt_ids=len(gt_map),num_tracker_ids=len(pred_map),num_gt_dets=len(gt),
        num_tracker_dets=len(pred),num_timesteps=len(frames),gt_ids=[],tracker_ids=[],similarity_scores=[])
    matched={};gt_by_prediction={};identities=defaultdict(set)
    for frame in frames:
        grows,prows=gframe[frame],pframe[frame]
        if len({r['vehicle_id'] for r in grows})!=len(grows) or len({r['persistent_vehicle_id'] for r in prows})!=len(prows):
            raise ValueError('Repeated physical ID within a frame')
        similarities=np.array([[iou(g['bbox'],p['bbox']) if group_for[g['class_id']]==group_for[p['class_id']] else 0.
            for p in prows] for g in grows],float).reshape(len(grows),len(prows))
        data['gt_ids'].append(np.array([gt_map[r['vehicle_id']] for r in grows],int))
        data['tracker_ids'].append(np.array([pred_map[r['persistent_vehicle_id']] for r in prows],int))
        data['similarity_scores'].append(similarities)
        if len(grows) and len(prows):
            rr,cc=linear_sum_assignment(-similarities)
            for r,c in zip(rr,cc):
                if similarities[r,c]<threshold:continue
                g,p=grows[r],prows[c]
                matched[frame,g['vehicle_id']]=p['persistent_vehicle_id']
                gt_by_prediction[frame,p['persistent_vehicle_id']]=g['vehicle_id']
                identities[p['persistent_vehicle_id']].add(g['vehicle_id'])
    h=classes[0]().eval_sequence(data)
    identity=classes[1]({'THRESHOLD':threshold,'PRINT_CONFIG':False}).eval_sequence(data)
    clear=classes[2]({'THRESHOLD':threshold,'PRINT_CONFIG':False}).eval_sequence(data)
    return dict(IDF1=float(identity['IDF1']),HOTA=float(np.mean(h['HOTA'])),
        AssociationAccuracy=float(np.mean(h['AssA'])),IDSwitch=int(clear['IDSW']),Fragmentation=int(clear['Frag']),
        false_merge_rate=None if not identities else sum(len(v)>1 for v in identities.values())/len(identities),
        false_merge_definition='fraction of spatially matched predicted IDs matched to >1 annotated physical ID across the evaluated frames'),matched,gt_by_prediction


def event_metrics(gt,matched,reverse):
    output={}
    for name,key in [('occlusion','occlusion_events'),('competition','competition_events')]:
        events=gt.get(key)
        if events is None:
            output[name+'_rate']=None;output[name+'_evaluated_events']=0;continue
        numerator=denominator=0
        for event in events:
            identity=event['vehicle_id'];before=event['before_frame'];after=event['after_frame']
            prior=matched.get((before,identity))
            if prior is None:continue
            denominator+=1
            if name=='occlusion':numerator+=matched.get((after,identity))==prior
            else:
                actual=reverse.get((after,prior))
                numerator+=actual is not None and actual!=identity
        output[name+'_rate']=numerator/denominator if denominator else None
        output[name+'_evaluated_events']=denominator
    return dict(occlusion_recovery_rate=output['occlusion_rate'],occlusion_events=output['occlusion_evaluated_events'],
        competition_wrong_pairing_rate=output['competition_rate'],competition_events=output['competition_evaluated_events'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runs',type=Path,nargs='+',required=True)
    p.add_argument('--ground-truth',type=Path)
    p.add_argument('--trackeval-dir',type=Path)
    p.add_argument('--iou-threshold',type=float)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.iou_threshold is not None and not 0<a.iou_threshold<=1:p.error('Invalid IoU threshold')
    if a.ground_truth is not None and a.iou_threshold is None:p.error('Ground truth requires an explicit evaluation IoU')
    manifests=[json.loads((r/'manifest.json').read_text()) for r in a.runs]
    if any(m['status']!='succeeded' for m in manifests):raise ValueError('Unfinished ablation')
    if len({m['cache_sha256'] for m in manifests})!=1:raise ValueError('Ablations must use identical detections')
    if len({m['config_sha256'] for m in manifests})!=1:raise ValueError('Ablations must use the same approved configuration')
    if len({m['geometry_sha256'] for m in manifests})!=1:raise ValueError('Geometry differs between ablations')
    expected={'ocsort','reid','hierarchical','mht','global'}
    if len(manifests)!=len(expected) or {m['mode'] for m in manifests}!=expected:raise ValueError('Provide exactly the five requested ablations')
    gt=None if a.ground_truth is None else json.loads(a.ground_truth.read_text())
    if gt is not None:
        if gt['video_sha256']!=manifests[0]['video_sha256']:raise ValueError('Ground truth source mismatch')
        if not gt.get('annotation_provenance'):raise ValueError('Need independent annotation provenance')
        frames=sorted(set(gt['annotated_frames']))
        if not frames or any(not 0<=f<manifests[0]['frames'] for f in frames):raise ValueError('Invalid annotated frame coverage')
        if a.trackeval_dir is None:p.error('Ground truth evaluation requires official TrackEval')
        if any(r['frame'] not in frames for r in gt['observations']):raise ValueError('GT observation outside annotated coverage')
    results=[]
    for path,m in zip(a.runs,manifests):
        result=dict(mode=m['mode'],cache_sha256=m['cache_sha256'],
            processing_seconds=m['processing_seconds']+m['online_processing_seconds'],
            metrics={key:None for key in ['IDSwitch','IDF1','HOTA','AssociationAccuracy','Fragmentation',
                'false_merge_rate','occlusion_recovery_rate','competition_wrong_pairing_rate']})
        if gt is None:result['validation_status']='blocked_missing_independent_ground_truth'
        else:
            rows=json.loads((path/'observed.json').read_text())
            pred=[r for r in rows if r['frame'] in frames and r['position_kind']=='observed']
            source=json.loads((Path(m['cache'])/'manifest.json').read_text())
            metrics,matched,reverse=official_metrics(gt['observations'],pred,frames,source['classes'],a.trackeval_dir,a.iou_threshold)
            result['metrics'].update(metrics);result['metrics'].update(event_metrics(gt,matched,reverse))
            result.update(validation_status='evaluated_complete' if len(frames)==m['frames'] else 'evaluated_partial_annotation_only',annotated_frames=len(frames))
        results.append(result)
    out=output_directory(a.output)
    report=dict(results=results,ground_truth_sha256=None if gt is None else digest(a.ground_truth),
        threshold=a.iou_threshold,trackeval_commit=None if a.trackeval_dir is None else subprocess.check_output(['git','-C',str(a.trackeval_dir),'rev-parse','HEAD'],text=True).strip(),
        limitations=['No ground truth is generated from tracker output','No physical accuracy claim without calibrated validation',
            'False-merge and event rates use documented per-frame IoU matching; only HOTA/IDF1/CLEAR are standard TrackEval metrics'])
    dump(out/'comparison.json',report)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
