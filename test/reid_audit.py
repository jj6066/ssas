#!/usr/bin/env python3
"""Read-only appearance audit of explicit target detections from tarj output.

Uses a local classifier embedding, NOT a trained person/vehicle Re-ID model.
Scores are similarity rankings, not identity probabilities or automatic decisions.
No threshold, target update, ID merge or database mutation is performed.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

import cv2
import numpy as np
from ultralytics import YOLO


def crop(image, row):
    height, width = image.shape[:2]
    x1,y1 = np.floor([row['x1'],row['y1']]).astype(int)
    x2,y2 = np.ceil([row['x2'],row['y2']]).astype(int)
    x1,y1,x2,y2 = max(0,x1),max(0,y1),min(width,x2),min(height,y2)
    if x2<=x1 or y2<=y1:
        raise ValueError('Empty target crop')
    return image[y1:y2,x1:x2].copy()


def normalized_embeddings(model, images, device):
    # YOLO's public embed uses the penultimate spatial layer, not class logits.
    tensors = model.embed(images, device=device, verbose=False)
    matrix = np.stack([t.detach().cpu().numpy() for t in tensors])
    norms = np.linalg.norm(matrix,axis=1,keepdims=True)
    if not np.isfinite(matrix).all() or np.any(norms==0):
        raise ValueError('Invalid appearance embedding')
    return matrix/norms


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--result',type=Path,required=True)
    p.add_argument('--model',type=Path,required=True)
    p.add_argument('--raw-id',type=int,required=True)
    p.add_argument('--reference-frames',type=int,nargs='+',required=True,
                   help='Explicit trusted seed frames; never automatically update the target')
    p.add_argument('--candidate-frames',type=int,nargs='+',required=True)
    p.add_argument('--compare-ids',type=int,nargs='*',default=[])
    p.add_argument('--classes',type=int,nargs='+',required=True)
    p.add_argument('--device',default='0')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    root=Path(__file__).resolve().parent
    output=args.output.resolve()
    if not output.is_relative_to(root) or output==root or output.exists():
        p.error('--output must be a new subdirectory of test/')
    if not args.model.is_file():p.error('Local model is required; no download')
    source=json.loads((args.result/'summary.json').read_text())
    path=(args.result/'tracks.sqlite3').resolve()
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    cap=cv2.VideoCapture(source['video'])
    if not cap.isOpened():raise RuntimeError('Cannot open source video')
    model=YOLO(str(args.model.resolve()))
    if model.task!='classify':raise ValueError('Use a classification feature model')
    output.mkdir(parents=True)
    report=dict(status='running',source=str(args.result.resolve()),raw_id=args.raw_id,
                reference_frames=args.reference_frames,candidate_frames=args.candidate_frames,
                model=str(args.model.resolve()),model_sha256=hashlib.sha256(args.model.read_bytes()).hexdigest(),
                method='cosine similarity, maximum across explicitly selected reference embeddings',
                warning='Generic classifier features; not validated Re-ID, no identity decisions.',frames=[])
    def read(frame):
        if not 0<=frame<source['processed_frames']:raise ValueError('Frame outside processed result')
        cap.set(cv2.CAP_PROP_POS_FRAMES,frame)
        ok,image=cap.read()
        if not ok:raise RuntimeError(f'Cannot decode frame {frame}')
        return image
    try:
        references=[]
        for frame in args.reference_frames:
            rows=db.execute('SELECT * FROM observation WHERE frame=? AND raw_id=?',(frame,args.raw_id)).fetchall()
            if len(rows)!=1:raise ValueError(f'Target must have exactly one detection at reference frame {frame}')
            image=crop(read(frame),rows[0]);references.append(image)
            cv2.imwrite(str(output/f'reference-{frame}.jpg'),image)
        ref=normalized_embeddings(model,references,args.device)
        # Repeating a seed image must reproduce its embedding.
        check=normalized_embeddings(model,references,args.device)
        assert np.allclose(ref,check,atol=1e-5)
        report['reference_repeat_max_error']=float(np.max(np.abs(ref-check)))
        scores=[]
        for frame in args.candidate_frames:
            image=read(frame)
            rows=[dict(r) for r in db.execute('SELECT * FROM observation WHERE frame=? ORDER BY detection_index',(frame,))
                  if r['class_id'] in args.classes]
            if not rows:
                report['frames'].append(dict(frame=frame,candidates=0));continue
            vectors=normalized_embeddings(model,[crop(image,r) for r in rows],args.device)
            similarity=np.max(vectors@ref.T,axis=1)
            order=np.argsort(-similarity,kind='stable')
            ranked=[]
            for rank,index in enumerate(order,1):
                row=rows[int(index)]
                record=dict(frame=frame,media_seconds=frame/source['fps'],rank=rank,
                            raw_id=row['raw_id'],verified_id=row['verified_id'],class_id=row['class_id'],
                            detection_index=row['detection_index'],cosine=float(similarity[index]),
                            x1=row['x1'],y1=row['y1'],x2=row['x2'],y2=row['y2'])
                scores.append(record);ranked.append(record)
            report['frames'].append(dict(frame=frame,candidates=len(rows),best=ranked[0],
                tracked_ids=[r for r in ranked if r['raw_id'] in [args.raw_id,*args.compare_ids]]))
            # Label all candidates: rankings are evidence for human selection,
            # not replacement tracker IDs or accepted continuations.
            for r in reversed(ranked):
                color=(0,0,255) if r['raw_id']==args.raw_id else (255,255,0) if r['raw_id'] in args.compare_ids else (0,255,0)
                x,y=int(r['x1']),int(r['y1'])
                cv2.rectangle(image,(x,y),(int(r['x2']),int(r['y2'])),color,2)
                cv2.putText(image,f'#{r["rank"]} OC{r["raw_id"]} {r["cosine"]:.3f}',
                            (x,max(20,y-5)),cv2.FONT_HERSHEY_SIMPLEX,.45,color,1)
            cv2.imwrite(str(output/f'candidates-{frame}.jpg'),image)
        with (output/'similarities.csv').open('w',newline='') as f:
            if scores:
                writer=csv.DictWriter(f,fieldnames=list(scores[0]));writer.writeheader();writer.writerows(scores)
        report['status']='succeeded'
        print(json.dumps(report,ensure_ascii=False,indent=2))
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        cap.release();db.close()
        (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':main()
