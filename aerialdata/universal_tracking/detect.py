"""One immutable YOLO26x + OC-SORT + OSNet cache for every ablation."""
import argparse
import json
from pathlib import Path
import sys
import time
import numpy as np
from .common import digest,dump,output_directory,iou


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('video','model','tracker','osnet_model','runtime_dir','onnx_site','output'):
        p.add_argument('--'+name.replace('_','-'),type=Path,required=True)
    p.add_argument('--device',required=True)
    p.add_argument('--confidence',type=float,required=True)
    p.add_argument('--nms-iou',type=float,required=True)
    p.add_argument('--class-groups',nargs='+',required=True)
    a=p.parse_args()
    for path in (a.video,a.model,a.tracker,a.osnet_model):
        if not path.is_file():p.error(f'Local input missing: {path}')
    if not 0<=a.confidence<=1 or not 0<=a.nms_iou<=1:p.error('Invalid detector thresholds')
    groups=[list(map(int,x.split(','))) for x in a.class_groups]
    lookup={c:g for g,cs in enumerate(groups) for c in cs}
    if len(lookup)!=sum(map(len,groups)):p.error('Class groups overlap')
    import cv2
    from ultralytics import YOLO
    from ultralytics.engine.results import Boxes
    from ultralytics.trackers.oc_sort import OCSORT
    from ultralytics.utils import YAML,IterableSimpleNamespace
    sys.path.append(str(a.onnx_site.resolve()))
    sys.path.insert(0,str(a.runtime_dir.resolve()))
    from onnx_models import AppearanceEncoder
    model=YOLO(str(a.model.resolve()))
    if model.model.yaml.get('scale')!='x':
        raise ValueError('Required YOLO26x scale x; do not substitute a smaller model')
    config=YAML.load(a.tracker)
    if config['tracker_type']!='ocsort':raise ValueError('Required OC-SORT')
    tracker=OCSORT(IterableSimpleNamespace(**config))
    encoder=AppearanceEncoder(path=a.osnet_model)
    cap=cv2.VideoCapture(str(a.video))
    width,height,count=[int(cap.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH,cv2.CAP_PROP_FRAME_HEIGHT,cv2.CAP_PROP_FRAME_COUNT)]
    fps=float(cap.get(cv2.CAP_PROP_FPS))
    if not cap.isOpened() or min(width,height,count,fps)<=0:raise ValueError('Invalid video')
    stride=int(model.model.stride.max().item())
    imgsz=(int(np.ceil(height/stride)*stride),int(np.ceil(width/stride)*stride))
    out=output_directory(a.output)
    meta=dict(status='running',video=str(a.video.resolve()),video_sha256=digest(a.video),
        extractor_sha256=digest(__file__),
        model=str(a.model.resolve()),model_sha256=digest(a.model),model_scale=model.model.yaml.get('scale'),
        osnet_sha256=digest(a.osnet_model),tracker=config,classes=groups,
        confidence=a.confidence,nms_iou=a.nms_iou,width=width,height=height,fps=fps,frames=count,
        time_basis='media_only_not_physical',imgsz=list(imgsz))
    rows=[];features=[];frames=[];raw_ids=[];filtered_boxes=[];counts=[];raw_count=0;suppressed=0
    raw_rows=[];raw_frames=[];raw_kept=[];raw_suppressor=[];source_indices=[]
    began=time.monotonic()
    try:
        for frame in range(count):
            ok,image=cap.read()
            if not ok:raise RuntimeError(f'Decode failed {frame}/{count}')
            raw=model.predict(image,device=a.device,conf=a.confidence,classes=list(lookup),imgsz=imgsz,verbose=False)[0].boxes.data.detach().cpu().numpy()
            raw_start=raw_count;raw_count+=len(raw);keep=[];suppressors={}
            for j in sorted(range(len(raw)),key=lambda j:(-float(raw[j,4]),j)):
                winner=next((k for k in keep if lookup[int(raw[j,5])]==lookup[int(raw[k,5])] and iou(raw[j,:4],raw[k,:4])>a.nms_iou),None)
                if winner is None:keep.append(j)
                else:suppressors[j]=winner
            keep.sort();suppressed+=len(raw)-len(keep)
            raw_rows.extend(raw);raw_frames.extend([frame]*len(raw))
            raw_kept.extend([j not in suppressors for j in range(len(raw))])
            raw_suppressor.extend([-1 if j not in suppressors else raw_start+suppressors[j] for j in range(len(raw))])
            boxes=raw[keep].copy()
            tracks=tracker.update(Boxes(boxes.copy(),orig_shape=(height,width)))
            assigned={};used=set()
            for track in tracks:
                j,tid=int(track[-1]),int(track[4])
                if j in assigned or tid in used or not 0<=j<len(boxes):raise AssertionError('Non-exclusive OC-SORT output')
                assigned[j]=track;used.add(tid)
            embeddings=encoder.encode(image,boxes)
            for j,box in enumerate(boxes):
                rows.append(box);features.append(embeddings[j]);frames.append(frame)
                source_indices.append(raw_start+keep[j])
                raw_ids.append(-1 if j not in assigned else int(assigned[j][4]))
                filtered_boxes.append([np.nan]*4 if j not in assigned else assigned[j][:4])
            counts.append(len(boxes))
            if (frame+1)%max(1,round(fps))==0:print(f'YOLO26x cache {frame+1}/{count}; {time.monotonic()-began:.1f}s',flush=True)
        np.savez_compressed(out/'detections.npz',boxes=np.asarray(rows,np.float32).reshape(-1,6),
            features=np.asarray(features,np.float32).reshape(-1,512),frames=np.asarray(frames,np.int32),
            raw_ids=np.asarray(raw_ids,np.int64),tracker_filtered_boxes=np.asarray(filtered_boxes,np.float32).reshape(-1,4),
            counts=np.asarray(counts,np.int32),raw_detection_indices=np.asarray(source_indices,np.int64))
        np.savez_compressed(out/'raw_detector_output.npz',boxes=np.asarray(raw_rows,np.float32).reshape(-1,6),
            frames=np.asarray(raw_frames,np.int32),kept=np.asarray(raw_kept,bool),suppressed_by=np.asarray(raw_suppressor,np.int64))
        meta.update(status='succeeded',detections=len(rows),raw_detections=raw_count,suppressed=suppressed,
                    cache_sha256=digest(out/'detections.npz'),raw_detector_sha256=digest(out/'raw_detector_output.npz'),elapsed_seconds=time.monotonic()-began)
    except BaseException as exc:
        meta.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally:
        cap.release();dump(out/'manifest.json',meta)
    print(json.dumps(meta,indent=2))


if __name__=='__main__':main()
