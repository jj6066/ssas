"""Cache all person/motorcycle detections and OSNet embeddings for review."""
import argparse, json, time
from pathlib import Path
import cv2
import numpy as np
from onnx_models import Detector, AppearanceEncoder

p=argparse.ArgumentParser()
p.add_argument('--video',required=True)
p.add_argument('--output',required=True)
p.add_argument('--max-frames',type=int,default=0)
p.add_argument('--min-conf',type=float,default=.08)
p.add_argument('--roi',type=int,nargs=4,default=None,metavar=('X1','Y1','X2','Y2'))
a=p.parse_args()
d=Detector(); e=AppearanceEncoder(); cap=cv2.VideoCapture(a.video)
fps=cap.get(cv2.CAP_PROP_FPS)
width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH));height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
frames=[]; rows=[]; feats=[]; counts=[]; origins=[]; t0=time.time(); i=0

def nms(rows, origins, threshold=.65):
    if not len(rows):return rows,origins
    order=np.argsort(-rows[:,4]);keep=[]
    while len(order):
        j=order[0];keep.append(j);order=order[1:]
        if not len(order):break
        x1=np.maximum(rows[j,0],rows[order,0]);y1=np.maximum(rows[j,1],rows[order,1])
        x2=np.minimum(rows[j,2],rows[order,2]);y2=np.minimum(rows[j,3],rows[order,3])
        inter=np.maximum(0,x2-x1)*np.maximum(0,y2-y1)
        area=(rows[j,2]-rows[j,0])*(rows[j,3]-rows[j,1])
        other=(rows[order,2]-rows[order,0])*(rows[order,3]-rows[order,1])
        iou=inter/np.maximum(area+other-inter,1e-9)
        order=order[(iou<=threshold)|(rows[order,5]!=rows[j,5])]
    return rows[keep],origins[keep]

while True:
    ok, im=cap.read()
    if not ok or (a.max_frames and i>=a.max_frames):break
    r=d.detect(im,confidence=a.min_conf,classes=(0,3))
    origin=np.zeros(len(r),np.uint8)
    if a.roi:
        x1,y1,x2,y2=a.roi
        rr=d.detect(im[y1:y2,x1:x2],confidence=a.min_conf,classes=(0,3))
        rr[:,[0,2]]+=x1;rr[:,[1,3]]+=y1
        origin=np.concatenate([origin,np.ones(len(rr),np.uint8)])
        r=np.concatenate([r,rr])
        r,origin=nms(r,origin,.65)
    f=e.encode(im,r)
    frames.extend([i]*len(r));rows.extend(r);feats.extend(f);origins.extend(origin);counts.append(len(r));i+=1
    if i%50==0:print(f'frames={i} elapsed={time.time()-t0:.1f}s detections={len(rows)}',flush=True)
cap.release()
out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
np.savez_compressed(out,frame=np.array(frames,np.int32),detections=np.array(rows,np.float32),features=np.array(feats,np.float32),counts=np.array(counts,np.int32),offsets=np.r_[0,np.cumsum(counts)].astype(np.int32),origin=np.array(origins,np.uint8),roi=np.array(a.roi or [],np.int32),fps=np.float32(fps),width=np.int32(width),height=np.int32(height))
print(json.dumps({'frames':i,'detections':len(rows),'elapsed_seconds':round(time.time()-t0,2),'path':str(out)}),flush=True)
