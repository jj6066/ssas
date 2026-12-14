"""Verify lock membership against exported results and inspect recoveries by image."""
import argparse
import csv
import hashlib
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


def check_review(path, manifest, report, owners, observed):
    review=json.loads(path.read_text())
    for field in ('source_tracking_sha256','video_sha256'):
        assert review[field]==manifest[field],field
    members={k:v['observations'] for k,v in report['locked'].items()}
    assert hashlib.sha256(json.dumps(members,sort_keys=True).encode()).hexdigest()==review['baseline_locked_members_sha256']
    groups=[]
    for category in ('continuity','previously_unassigned','controls'):
        groups.extend(review[category])
    for skipped,kept in review['duplicate_pairs']:
        assert observed[skipped].frame==observed[kept].frame
        assert owners[skipped] is None and owners[kept] is not None
    for group in review['previously_unassigned']:
        assert report['recovered_unassigned'][str(owners[group[0]])]==group
    for check in review.get('retracking_checks',[]):
        matches=[group for group in groups if check[0] in group]
        assert len(matches)==1
        group=matches[0]
        group[:]=sorted(set(group+check),key=lambda i:observed[i].frame)
    details=dict(groups=len(groups),points=sum(map(len,groups)),duplicates=len(review['duplicate_pairs']),
                 frozen_ids=len(members),scope=review['scope'],fixture_sha256=digest(path))
    return groups,details


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--review',type=Path,help='Cache-specific groups, duplicates and locked membership')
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
    if 'retracking' in manifest:
        quality=json.loads((run/'quality.json').read_text())
        assert quality['retracking']==manifest['retracking']==report['retracking']
        assert quality['assigned']==sum(counts.values()) and quality['unassigned']==len(owners)-sum(counts.values())
        assert quality['status_counts']==manifest['quality_counts']
        assert {int(k):r['observations'] for k,r in quality['tracks'].items()}==counts
        for k,v in quality['tracks'].items():
            expected='locked' if int(k) in locked else report['unresolved'][k]['reason']
            assert v['status']==expected
            assert v['missing_frames']==v['last']-v['first']+1-v['observations']
        checks=[r for r in report['rounds'] if r.get('stage')=='retrack']
        assert len(checks)==quality['retracking']['checks'] and not checks[-1]['changes']
        assert Counter(c['action'] for r in checks for c in r['changes'])==quality['retracking']['actions']
    with (run/'tracks.csv').open() as handle:
        assert {int(r['vehicle_id']):int(r['observations']) for r in csv.DictReader(handle)}==counts
    with (run/'trajectories.csv').open() as handle:
        rows=list(csv.DictReader(handle))
        assert len(rows)==len(observed)-len(removed)
        assert {int(r['observation_id']) for r in rows}==observed.keys()-removed
        for row in rows:
            idx=int(row['observation_id'])
            assert row['position_kind']=='observed' and int(row['frame'])==observed[idx].frame
            assert (int(row['vehicle_id']) if row['vehicle_id'] else None)==owners[idx]
    assert len({(k,observed[i].frame) for i,k in owners.items() if k is not None})==sum(counts.values())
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
    details=None
    if args.review:
        groups,details=check_review(args.review,manifest,report,owners,observed)
        args.observations.extend(groups)
    for group in args.observations:
        key=owners[group[0]]
        assert key is not None and key not in reviewed and all(owners[i]==key for i in group), group
        reviewed[key]=group
    db.close()
    video=Path(manifest['video'])
    assert digest(video)==manifest['video_sha256']
    sheet(video,run/'recovery-review.jpg',samples)
    if args.review:
        gallery={key:[observed[i] for i in group] for key,group in reviewed.items()}
        sheet(video,run/'low-review.jpg',{k:[v[i] for i in np.linspace(0,len(v)-1,min(8,len(v)),dtype=int)]
                                          for k,v in gallery.items()})
        checks=json.loads(args.review.read_text()).get('retracking_checks',[])
        sheet(video,run/'retracking-review.jpg',{owners[group[0]]:[observed[i] for i in group] for group in checks})
    summary=dict(locked_by_round=manifest['passes']['locked_by_round'],locked=len(locked),
                 minimum_observations=minimum,removed_tracks=len(report['removed_short']),
                 removed_observations=len(removed),retained_tracks=len(counts),
                 unresolved=Counter(v['reason'] for v in report['unresolved'].values()),
                 checked_observation_groups=reviewed,tracking_sha256=digest(run/'tracking.sqlite3'),
                 scope='Crossing evidence, frozen IDs and sampled observations only. No full identity ground truth.')
    if details:
        summary['review']=details
    dump(run/'verification-summary.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
