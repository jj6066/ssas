"""Review persistent IDs without confusing predictions with measured positions."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import cv2
import numpy as np
from .common import output_directory,dump,digest,anchor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--result',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    manifest=json.loads((a.result/'manifest.json').read_text())
    cache=Path(manifest['cache']);source=json.loads((cache/'manifest.json').read_text())
    if manifest['cache_sha256']!=digest(cache/'detections.npz'):raise ValueError('Cache mismatch')
    if digest(source['video'])!=source['video_sha256']:raise ValueError('Video changed')
    with np.load(cache/'detections.npz') as archive:data={k:archive[k] for k in archive.files}
    observations=json.loads((a.result/'observed.json').read_text());by_frame=defaultdict(list)
    for row in observations:by_frame[row['frame']].append(row)
    out=output_directory(a.output);cap=cv2.VideoCapture(source['video'])
    width,height=source['width'],source['height']
    writer=cv2.VideoWriter(str(out/'review-mp4v.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),source['fps'],(width,height))
    if not cap.isOpened() or not writer.isOpened():raise ValueError('Cannot open video stream')
    trail=np.zeros((height,width,3),np.uint8);previous={}
    for frame in range(source['frames']):
        ok,image=cap.read()
        if not ok:raise RuntimeError(f'Decode failed at frame {frame}')
        for row in by_frame[frame]:
            pid=row['persistent_vehicle_id'];point=tuple(np.round(anchor(row['bbox'])).astype(int))
            if pid in previous and previous[pid][0]==frame-1:cv2.line(trail,previous[pid][1],point,(0,255,0),1)
            previous[pid]=(frame,point)
        image=cv2.addWeighted(image,1,trail,.6,0)
        used={r['detection_index'] for r in by_frame[frame]}
        for index in np.flatnonzero(data['frames']==frame):
            if index not in used:
                b=np.round(data['boxes'][index,:4]).astype(int);cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),(0,255,255),1)
        for row in by_frame[frame]:
            b=np.round(row['bbox']).astype(int);cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),(0,255,0),2)
            cv2.putText(image,f'PV{row["persistent_vehicle_id"]} / OC{row["raw_tracker_id"]}',
                (int(b[0]),max(35,int(b[1])-3)),cv2.FONT_HERSHEY_SIMPLEX,.4,(0,255,0),1)
        cv2.putText(image,f'{manifest["mode"]} frame {frame}: observed only; yellow = unassigned',
            (10,22),cv2.FONT_HERSHEY_SIMPLEX,.5,(255,255,255),1)
        writer.write(image)
    cap.release();writer.release()
    subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(out/'review-mp4v.mp4'),'-c:v','libx264',
        '-pix_fmt','yuv420p','-movflags','+faststart',str(out/'review.mp4')],check=True)
    subprocess.run(['ffmpeg','-v','error','-i',str(out/'review.mp4'),'-f','null','-'],check=True)
    dump(out/'review.json',dict(status='succeeded',frames=source['frames'],source=str(a.result.resolve()),
        predictions_rendered=False,gap_interpolation_rendered=False))


if __name__=='__main__':main()
