"""Verify lock membership against exported results and inspect recoveries by image."""
import argparse
import csv
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3

import cv2
import numpy as np

from road_tracking.common import digest, dump
from road_tracking.engine import load_frames
from road_tracking.render import draw_id_label


def sheet(video, path, samples):
    if not samples:
        return
    width, height = 208, 162
    image = np.zeros((len(samples)*height, max(map(len,samples.values()))*width, 3),np.uint8)
    selected = defaultdict(list)
    for row,(vid, observations) in enumerate(samples.items()):
        for col,o in enumerate(observations):
            selected[o.frame].append((row,col,vid,o))
    cap = cv2.VideoCapture(str(video))
    try:
        for f in range(max(selected)+1):
            if not cap.grab():
                raise RuntimeError(f'Cannot reach frame {f}')
            if f not in selected:
                continue
            ok,source = cap.retrieve()
            if not ok:
                raise RuntimeError(f'Cannot decode frame {f}')
            for row,col,vid,o in selected[f]:
                x,y,r,b = np.rint(o.box).astype(int)
                crop = source[y:b,x:r]
                scale = min((width-4)/crop.shape[1], (height-38)/crop.shape[0])
                thumb = cv2.resize(crop,None,fx=scale,fy=scale)
                tile = image[row*height:(row+1)*height,col*width:(col+1)*width]
                left = (width-thumb.shape[1])//2
                tile[36:36+thumb.shape[0],left:left+thumb.shape[1]] = thumb
                draw_id_label(tile,vid,2,32)
                cv2.putText(tile,f'f {f}',(111,24),0,.56,(255,255,255),1,cv2.LINE_AA)
    finally:
        cap.release()
    if not cv2.imwrite(str(path),image):
        raise RuntimeError('Cannot write contact sheet')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--observations',type=int,nargs='+',action='append',default=[],
                        help='Sampled observations for one vehicle. Repeat for distinct vehicles.')
    args=parser.parse_args()
    run=args.run.resolve()
    if not run.is_relative_to(Path(__file__).resolve().parent):
        parser.error('Use the experimental directory under test/')
    manifest=json.loads((run/'manifest.json').read_text())
    report=json.loads((run/'passes.json').read_text())
    assert manifest['status']=='succeeded'
    db=sqlite3.connect((run/'tracking.sqlite3').as_uri()+'?mode=ro',uri=True)
    owners=dict(db.execute('SELECT id,vehicle_id FROM observation'))
    frames=load_frames(db,manifest['processed_frames'],manifest['fps'])
    observed={o.index:o for row in frames for o in row}
    locked=set()
    for item in report['rounds']:
        assert locked.isdisjoint(item['locked'])
        locked.update(item['locked'])
    assert locked==set(map(int,report['locked']))
    pending=set(map(int,report['unresolved']))
    assert not pending&locked and pending|locked==set(owners.values())-{None}
    minimum=manifest['config']['tracking']['minimum_tracklet_observations']
    removed={i for indices in report['removed_short'].values() for i in indices}
    assert all(owners[i] is None for i in removed)
    assert all(len(indices)<minimum for indices in report['removed_short'].values())
    counts=Counter(k for k in owners.values() if k is not None)
    assert all(count>=minimum for count in counts.values())
    with (run/'tracks.csv').open() as handle:
        assert {int(r['vehicle_id']):int(r['observations']) for r in csv.DictReader(handle)}==counts
    with (run/'trajectories.csv').open() as handle:
        assert {int(r['observation_id']) for r in csv.DictReader(handle)}==observed.keys()-removed
    samples={}
    for key in sorted(locked):
        record=report['locked'][str(key)]
        rows=[o for o in observed.values() if owners[o.index]==key]
        assert [o.index for o in rows]==record['observations']
        assert len(set(o.frame for o in rows))==len(rows)
        assert record['entry']['frame']<rows[0].frame<=rows[-1].frame<record['exit']['frame']
        assert record['entry']['edge']!=record['exit']['edge']
        for edge in [record['entry'],record['exit']]:
            assert db.execute('SELECT filter_reason FROM detection WHERE frame=? AND det_index=?',
                              (edge['frame'],edge['det_index'])).fetchone()==('outside_roi',)
        if record['round']>1:
            gaps=np.diff([o.frame for o in rows])
            i=int(gaps.argmax())
            samples[key]=[rows[j] for j in (0, i//2, i, i+1, (i+len(rows))//2, -1)]
    reviewed={}
    for group in args.observations:
        key=owners[group[0]]
        assert key is not None and key not in reviewed and all(owners[i]==key for i in group), group
        reviewed[key]=group
    db.close()
    video=Path(manifest['video'])
    assert digest(video)==manifest['video_sha256']
    sheet(video,run/'recovery-review.jpg',samples)
    summary=dict(locked_by_round=manifest['passes']['locked_by_round'],locked=len(locked),
                 minimum_observations=minimum,removed_tracks=len(report['removed_short']),
                 removed_observations=len(removed),retained_tracks=len(counts),
                 unresolved=Counter(v['reason'] for v in report['unresolved'].values()),
                 checked_observation_groups=reviewed,tracking_sha256=digest(run/'tracking.sqlite3'),
                 scope='Crossing evidence, frozen IDs and sampled observations only. No full identity ground truth.')
    dump(run/'verification-summary.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
