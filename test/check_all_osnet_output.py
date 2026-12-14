"""Validate a finished run and review baseline-derived frames without modifying it."""
import argparse
from collections import Counter,defaultdict
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import cv2
import numpy as np
from track_target import iou


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--result',type=Path,required=True)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--baseline-id',type=int,required=True)
    p.add_argument('--review-class',type=int,help='Explicit class for visual correspondence; may differ from baseline')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    out=a.output.resolve()
    if out.exists() or out.is_relative_to(Path('/var/www')):
        p.error('Output must be new and outside /var/www')
    summary=json.loads((a.result/'summary.json').read_text())
    assert summary['status']=='succeeded'
    with np.load(a.result/'all_detections_osnet.npz') as archive:
        data={key:archive[key] for key in archive.files}
    rows=json.loads((a.result/'tracks.json').read_text())
    assigned=[r for r in rows if r['detection_index'] is not None]
    assert len(assigned)==summary['assigned_observations']
    assert len({(r['frame'],r['track_id']) for r in rows})==len(rows)
    assert len({(r['frame'],r['detection_index']) for r in assigned})==len(assigned)
    assert np.isfinite(data['features']).all()
    assert np.allclose(np.linalg.norm(data['features'],axis=1),1,atol=1e-4)
    by_track=defaultdict(list)
    for r in assigned:
        j=r['detection_index']
        assert data['frame'][j]==r['frame']
        assert int(data['detections'][j,5]) in summary['groups'][r['group']]
        assert np.allclose(r['bbox'],data['detections'][j,:4])
        by_track[r['track_id']].append(r)
    for path,expected in summary['preserved_program_hashes'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==expected
    assert hashlib.sha256(Path(__file__).with_name('track_all_osnet.py').read_bytes()).hexdigest()==summary['program_sha256']
    subprocess.run(['ffmpeg','-v','error','-i',str(a.result/'tracking.mp4'),'-f','null','-'],check=True)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-select_streams','v:0',
        '-show_entries','stream=codec_name,pix_fmt,nb_read_frames,duration','-of','json',str(a.result/'tracking.mp4')],text=True))
    assert int(probe['streams'][0]['nb_read_frames'])==summary['frames']
    assert probe['streams'][0]['codec_name']=='h264'
    baseline=list(csv.DictReader((a.baseline/'detections.csv').open()))
    baseline=[r for r in baseline if r['verified_id']==str(a.baseline_id)]
    assert baseline
    selected=[baseline[0],baseline[len(baseline)//2],baseline[-1]]
    seed=selected[0];frame=int(seed['frame'])
    seed_box=np.array([float(seed[k]) for k in ('x1','y1','x2','y2')])
    review_class=int(seed['class_id']) if a.review_class is None else a.review_class
    candidates=[r for r in assigned if r['frame']==frame and int(data['detections'][r['detection_index'],5])==review_class]
    candidate=max(candidates,key=lambda r:iou(seed_box,r['bbox'])) if candidates else None
    overlap=0. if candidate is None else iou(seed_box,candidate['bbox'])
    # No overlap means no mapping. Never substitute an unrelated same-class ID.
    review_id=candidate['track_id'] if overlap>0 else None
    review_label=('P' if review_class==0 else 'V')+str(review_id)
    cap=cv2.VideoCapture(summary['inputs']['video'])
    panels=[];review=[]
    for old in selected:
        frame=int(old['frame'])
        cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,image=cap.read();assert ok
        b=[round(float(old[k])) for k in ('x1','y1','x2','y2')]
        cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),(0,165,255),2)
        new=next((r for r in rows if r['frame']==frame and r['track_id']==review_id),None)
        if new is not None and new['detection_index'] is not None:
            b=np.round(new['bbox']).astype(int)
            cv2.rectangle(image,tuple(b[:2]),tuple(b[2:]),(0,255,0),3)
        label=f'Frame {frame}: orange old V{a.baseline_id}; green OSNet {review_label}: '+(new['state'] if new else 'NO OBSERVATION')
        cv2.putText(image,label,(12,30),cv2.FONT_HERSHEY_SIMPLEX,.62,(255,255,255),2)
        panels.append(image)
        review.append(dict(frame=frame,old_raw_id=int(old['raw_id']),new_track_id=review_id,
                           new_state=None if new is None else new['state']))
    cap.release()
    out.mkdir(parents=True)
    assert cv2.imwrite(str(out/'baseline-event-review.jpg'),np.vstack(panels))
    minimum=json.loads((a.baseline/'summary.json').read_text())['minimum_observations']
    result=dict(status='passed',video=probe,frames=summary['frames'],
        track_counts_by_group=dict(Counter(v[0]['group'] for v in by_track.values())),
        tracks_below_baseline_minimum_observations=sum(len(v)<minimum for v in by_track.values()),
        baseline_minimum_observations=minimum,
        tracks_with_internal_gaps=sum(any(b['frame']>a['frame']+1 for a,b in zip(v,v[1:])) for v in by_track.values()),
        preserved_program_hashes_match=True,initial_review_match_iou=overlap,review_class=review_class,
        review_frames=review,review_note='Explicit review class; positive initial IoU only. Cross-class correspondence is visual, not a merged vehicle identity.')
    (out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
