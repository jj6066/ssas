#!/usr/bin/env python3
"""Follow one explicitly selected first detection, using OSNet + motion evidence.

Only reads saved detections/video. All results remain separate from OC-SORT IDs.
Occluded frames have no observed box; no trajectory points are interpolated.
"""
import argparse
from collections import deque
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess

import cv2
import numpy as np
import torch

from reid_audit import crop


def load_model(source, weights, device):
    spec=importlib.util.spec_from_file_location('isolated_osnet',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    state=torch.load(weights,map_location='cpu',weights_only=True)
    model=module.osnet_x1_0(num_classes=state['classifier.weight'].shape[0],pretrained=False)
    model.load_state_dict(state,strict=True)
    return model.eval().to(device)


def embed(model,images,device):
    # Official torchreid inference preprocessing: RGB, H256/W128, ImageNet norm.
    batch=np.stack([cv2.resize(cv2.cvtColor(im,cv2.COLOR_BGR2RGB),(128,256)).transpose(2,0,1) for im in images])
    x=torch.as_tensor(batch,dtype=torch.float32,device=device)/255.
    x=(x-x.new_tensor([.485,.456,.406])[None,:,None,None])/x.new_tensor([.229,.224,.225])[None,:,None,None]
    with torch.inference_mode():
        return torch.nn.functional.normalize(model(x),dim=1).cpu().numpy()


def color_descriptor(image, config):
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
    parts=np.array_split(hsv,config['color_bands'],axis=0)
    vectors=[]
    for part in parts:
        if not part.size:raise ValueError('Crop too small for color bands')
        hist=cv2.calcHist([part],[0,1],None,
                         [config['hue_bins'],config['saturation_bins']],[0,180,0,256])
        vectors.append(np.sqrt(hist.ravel()/max(float(hist.sum()),1.)))
    return np.concatenate(vectors)/np.sqrt(len(vectors))


def center(row):
    return np.array([(row['x1']+row['x2'])/2,(row['y1']+row['y2'])/2])


def select_candidate(candidates, features, seed, gallery, history, frame, fps, config, lost):
    """No raw tracker ID is used for association or as an identity guarantee."""
    if not candidates:return None,[], 'no_detection'
    last=history[-1]
    velocity=np.zeros(2)
    if len(history)>1:
        first=history[0]
        velocity=(center(last)-center(first))/(last['frame']-first['frame'])
    gap=frame-last['frame']
    if config.get('fixed_reference'):
        gap=min(gap,fps*config['prediction_horizon_seconds'])
    predicted=center(last)+velocity*gap
    # Continue the observed direction across gaps. Resetting to the last location
    # lets unrelated later arrivals inherit the selected identity.
    elapsed=(frame-last['frame'])/fps
    ranked=[]
    refs=np.stack(gallery)
    for row in candidates:
        v=features[row['feature_index']]
        seed_similarity=float(v@seed)
        appearance=seed_similarity if config.get('fixed_reference') else float(np.max(refs@v))
        height=max(1.,((row['y2']-row['y1'])+(last['y2']-last['y1']))/2)
        motion=float(np.linalg.norm(center(row)-predicted)/height)
        gate=config['motion_gate_heights']+min(elapsed,config['prediction_horizon_seconds'])*config['gap_growth_heights_per_second']
        threshold=config['reacquire_similarity'] if lost else config['minimum_similarity']
        allowed=appearance>=threshold and seed_similarity>=config['seed_floor'] and motion<=gate
        color_similarity=1.;shape_ratio=1.;local_distance=float(np.linalg.norm(center(row)-center(last))/max(1.,last['y2']-last['y1']))
        if config.get('fixed_reference'):
            color_similarity=row['seed_color_similarity']
            shape_ratio=row['seed_shape_ratio']
            allowed=allowed and color_similarity>=config['minimum_color_similarity'] and shape_ratio<=config['maximum_shape_ratio'] and local_distance<=config['maximum_search_heights']
        score=appearance-config['motion_weight']*motion
        ranked.append(dict(row=row,appearance=appearance,seed_similarity=seed_similarity,
                           motion=motion,color_similarity=color_similarity,shape_ratio=shape_ratio,local_distance=local_distance,score=score,allowed=bool(allowed)))
    ranked.sort(key=lambda r:r['score'],reverse=True)
    valid=[r for r in ranked if r['allowed']]
    if not valid:return None,ranked,'appearance_or_motion_rejected'
    best=valid[0]
    # Ineligible but plausible rivals are still useful ambiguity evidence.
    rivals=[r for r in ranked if r is not best and r['motion']<=config['motion_gate_heights']]
    if rivals and best['score']-rivals[0]['score']<config['minimum_margin']:
        return None,ranked,'ambiguous'
    return best,ranked,'candidate'


def follow(rows,features,seed_row,fps,config,frame_count):
    by_frame={}
    for row in rows:by_frame.setdefault(row['frame'],[]).append(row)
    seed=features[seed_row['feature_index']]
    gallery=deque([seed],maxlen=config['gallery_size'])
    history=deque([seed_row],maxlen=config['motion_history'])
    records={seed_row['frame']:dict(row=seed_row,state='seed',appearance=1.,seed_similarity=1.,motion=0.)}
    diagnostics=[];lost=False;pending=[]
    for frame in range(seed_row['frame']+1,frame_count):
        best,ranked,reason=select_candidate(by_frame.get(frame,[]),features,seed,gallery,history,frame,fps,config,lost)
        for rank,item in enumerate(ranked,1):
            diagnostics.append(dict(frame=frame,rank=rank,raw_id=item['row']['raw_id'],
                                    detection_index=item['row']['detection_index'],
                                    **{k:item[k] for k in ['appearance','seed_similarity','motion','color_similarity','shape_ratio','local_distance','score','allowed']}))
        if best is None:
            records[frame]=dict(row=None,state='lost',reason=reason)
            lost=True;pending=[];continue
        row=best['row']
        if lost:
            if pending:
                previous=pending[-1]['row']
                height=max(1.,(previous['y2']-previous['y1']+row['y2']-row['y1'])/2)
                if frame-previous['frame']!=1 or np.linalg.norm(center(row)-center(previous))/height>config['motion_gate_heights']:
                    pending=[]
            pending.append(best)
            records[frame]=dict(row=None,state='lost',reason='reacquisition_pending')
            if len(pending)<config['confirmation_frames']:continue
            # Motion restarts from confirmed reacquisition, never across occlusion.
            history.clear()
            for candidate in pending:
                r=candidate['row'];history.append(r)
                records[r['frame']]=dict(row=r,state='reacquired',**{k:candidate[k] for k in ['appearance','seed_similarity','motion']})
            pending=[];lost=False
        else:
            history.append(row)
            records[frame]=dict(row=row,state='tracked',**{k:best[k] for k in ['appearance','seed_similarity','motion']})
        # Immutable seed remains a separate gate. Only strong observed matches
        # can enter the appearance gallery; neither lost boxes nor predictions do.
        if not config.get('fixed_reference') and best['appearance']>=config['gallery_update_similarity'] and best['seed_similarity']>=config['gallery_seed_floor']:
            gallery.append(features[row['feature_index']])
    return records,diagnostics


def render(source,output,records,raw_id,seed_crop):
    cap=cv2.VideoCapture(source['video'])
    writer=cv2.VideoWriter(str(output/'target-intermediate.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),source['fps'],(source['width'],source['height']))
    if not writer.isOpened():raise RuntimeError('Video writer unavailable')
    trail=[];previous=None
    try:
        for frame in range(source['processed_frames']):
            ok,image=cap.read()
            if not ok:raise RuntimeError(f'Decode failure {frame}')
            record=records.get(frame,dict(row=None,state='before_seed'))
            r=record['row'];state=record['state']
            if r:
                point=tuple(np.rint(center(r)).astype(int))
                if previous is not None:trail.append((previous,point))
                previous=point
            else:previous=None
            for start,end in trail:cv2.line(image,start,end,(0,255,255),2)
            color=(0,255,0) if r else (0,180,255)
            cv2.rectangle(image,(0,0),(source['width'],55),(0,0,0),-1)
            label=f'TARGET seed OC{raw_id} | {state.upper()} | frame {frame} | {frame/source["fps"]:.1f}s'
            cv2.putText(image,label,(10,22),cv2.FONT_HERSHEY_SIMPLEX,.65,color,2)
            if r:
                a=(int(r['x1']),int(r['y1']));b=(int(r['x2']),int(r['y2']))
                cv2.rectangle(image,a,b,color,3)
                cv2.putText(image,f'TARGET / current OC{r["raw_id"]}',(a[0],max(75,a[1]-7)),cv2.FONT_HERSHEY_SIMPLEX,.6,color,2)
                cv2.putText(image,f'appearance {record["appearance"]:.3f} | seed {record["seed_similarity"]:.3f}',(10,46),cv2.FONT_HERSHEY_SIMPLEX,.55,color,1)
            else:
                cv2.putText(image,'No observed target box. No guessed trajectory.',(10,46),cv2.FONT_HERSHEY_SIMPLEX,.55,color,1)
            writer.write(image)
    finally:cap.release();writer.release()
    subprocess.run(['ffmpeg','-v','error','-nostdin','-n','-i',str(output/'target-intermediate.mp4'),'-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(output/'target.mp4')],check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--result',type=Path,required=True)
    p.add_argument('--raw-id',type=int,required=True)
    p.add_argument('--model-source',type=Path,required=True)
    p.add_argument('--weights',type=Path,required=True)
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--feature-cache',type=Path,help='Prior output with same video/detections/model')
    p.add_argument('--device',default='cuda:0')
    args=p.parse_args()
    output=args.output.resolve();root=Path(__file__).resolve().parent
    if not output.is_relative_to(root) or output==root or output.exists():p.error('Use a new output under test/')
    source=json.loads((args.result/'summary.json').read_text());config=json.loads(args.config.read_text())
    required={'prediction_horizon_seconds','motion_gate_heights','gap_growth_heights_per_second',
              'reacquire_similarity','minimum_similarity','seed_floor','motion_weight','minimum_margin',
              'gallery_size','motion_history','confirmation_frames','gallery_update_similarity','gallery_seed_floor'}
    if config.get('fixed_reference'):
        required.update({'fixed_reference','minimum_color_similarity','maximum_shape_ratio',
                         'maximum_search_heights','color_bands','hue_bins','saturation_bins'})
    if set(config)!=required or any(not isinstance(v,(int,float)) or not np.isfinite(v) or v<0 for v in config.values()):
        p.error('Configuration must explicitly supply all finite nonnegative parameters')
    for key in ['gallery_size','motion_history','confirmation_frames']:
        if not isinstance(config[key],int) or config[key]<2:p.error(f'{key} must be an integer >= 2')
    dbpath=(args.result/'tracks.sqlite3').resolve()
    with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        seed_row=db.execute('SELECT * FROM observation WHERE raw_id=? ORDER BY frame LIMIT 1',(args.raw_id,)).fetchone()
        if seed_row is None:p.error('Seed raw ID absent')
        seed_row=dict(seed_row)
        rows=[dict(r) for r in db.execute('SELECT * FROM observation WHERE class_id=? AND frame>=? ORDER BY frame,detection_index',(seed_row['class_id'],seed_row['frame']))]
    for i,r in enumerate(rows):r['feature_index']=i
    seed_row=next(r for r in rows if r['frame']==seed_row['frame'] and r['detection_index']==seed_row['detection_index'])
    identity=dict(database_sha256=hashlib.sha256(dbpath.read_bytes()).hexdigest(),
                  weights_sha256=hashlib.sha256(args.weights.read_bytes()).hexdigest(),
                  model_source_sha256=hashlib.sha256(args.model_source.read_bytes()).hexdigest(),
                  seed_frame=seed_row['frame'],class_id=seed_row['class_id'])
    output.mkdir(parents=True)
    report=dict(status='running',seed_raw_id=args.raw_id,seed=seed_row,configuration=config,
                identity=identity,model='OSNet x1.0 MSMT17',coordinates='pixels',time='media_seconds',
                limitation='Automatic appearance/motion hypotheses require visual identity QA; full occlusions contain no observed points.')
    try:
        cap=cv2.VideoCapture(source['video']);cap.set(cv2.CAP_PROP_POS_FRAMES,seed_row['frame']);ok,image=cap.read();cap.release()
        if not ok:raise RuntimeError('Cannot decode seed')
        seed_crop=crop(image,seed_row);cv2.imwrite(str(output/'seed.jpg'),seed_crop)
        if args.feature_cache:
            cached=json.loads((args.feature_cache/'summary.json').read_text())
            if cached['identity']!=identity:raise ValueError('Feature cache source mismatch')
            features=np.load(args.feature_cache/'features.npy',allow_pickle=False)
        else:
            model=load_model(args.model_source,args.weights,args.device)
            cap=cv2.VideoCapture(source['video']);features=[];by_frame={}
            for row in rows:by_frame.setdefault(row['frame'],[]).append(row)
            try:
                for frame in range(source['processed_frames']):
                    ok,image=cap.read()
                    if not ok:raise RuntimeError(f'Decode failure {frame}')
                    if frame in by_frame:features.extend(embed(model,[crop(image,r) for r in by_frame[frame]],args.device))
                    if frame%max(1,round(source['fps']))==0:print(f'OSNet features {frame}/{source["processed_frames"]}',flush=True)
            finally:cap.release()
            features=np.asarray(features)
        if len(features)!=len(rows) or not np.isfinite(features).all():raise ValueError('Feature alignment failure')
        if config.get('fixed_reference'):
            seed_color=color_descriptor(seed_crop,config)
            seed_aspect=(seed_row['x2']-seed_row['x1'])/(seed_row['y2']-seed_row['y1'])
            by_frame={}
            for row in rows:by_frame.setdefault(row['frame'],[]).append(row)
            cap=cv2.VideoCapture(source['video'])
            try:
                for frame in range(source['processed_frames']):
                    ok,image=cap.read()
                    if not ok:raise RuntimeError(f'Decode failure {frame}')
                    for row in by_frame.get(frame,[]):
                        descriptor=color_descriptor(crop(image,row),config)
                        row['seed_color_similarity']=float(descriptor@seed_color)
                        aspect=(row['x2']-row['x1'])/max(1.,row['y2']-row['y1'])
                        row['seed_shape_ratio']=max(aspect/seed_aspect,seed_aspect/aspect)
            finally:cap.release()
        np.save(output/'features.npy',features)
        records,diagnostics=follow(rows,features,seed_row,source['fps'],config,source['processed_frames'])
        with (output/'candidates.csv').open('w',newline='') as f:
            if diagnostics:
                w=csv.DictWriter(f,fieldnames=list(diagnostics[0]));w.writeheader();w.writerows(diagnostics)
        flattened=[]
        for frame,rec in sorted(records.items()):
            r=rec['row'] or {}
            flattened.append(dict(frame=frame,media_seconds=frame/source['fps'],state=rec['state'],
                current_raw_id=r.get('raw_id'),detection_index=r.get('detection_index'),
                **{k:r.get(k) for k in ['x1','y1','x2','y2']},
                **{k:rec.get(k) for k in ['appearance','seed_similarity','motion','reason']}))
        with (output/'target.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(flattened[0]));w.writeheader();w.writerows(flattened)
        render(source,output,records,args.raw_id,seed_crop)
        report.update(status='succeeded',identity_validation='requires_visual_review',observed_frames=sum(bool(r['row']) for r in records.values()),
                      lost_frames=sum(r['state']=='lost' for r in records.values()),
                      associated_raw_ids=sorted({r['row']['raw_id'] for r in records.values() if r['row'] and r['row']['raw_id'] is not None}))
        print(json.dumps({k:report[k] for k in ['status','observed_frames','lost_frames','associated_raw_ids']},indent=2))
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally:(output/'summary.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
