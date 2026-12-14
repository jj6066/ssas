"""Focused checks for reference parity and multi-target exclusivity."""
import argparse
import tempfile
from pathlib import Path
import numpy as np
from track_target import run, iou
from track_all_osnet import Target, arbitrate, track


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--cache',type=Path,required=True)
    p.add_argument('--seed-frame',type=int,required=True)
    p.add_argument('--seed-box',nargs=4,type=float,required=True)
    a = p.parse_args()
    data = np.load(a.cache)
    reference = run(data,'appearance',seed_frame=a.seed_frame,seed_box=a.seed_box)
    boxes,features = data['detections'],data['features']
    initial = reference[a.seed_frame]['detection_index']
    target = Target(1,a.seed_frame,initial,boxes,features,0)
    offsets = np.r_[0,np.cumsum(data['counts'])]
    for frame in range(a.seed_frame+1,len(data['counts'])):
        if target.expired:
            assert reference[frame]['state']=='EXPIRED'
            continue
        ids = np.arange(offsets[frame],offsets[frame+1])
        ids = ids[(boxes[ids,5]==0)&(boxes[ids,4]>=.10)]
        best,margin = target.rank(boxes,features,ids)
        row = target.miss() if best is None else target.accept(frame,best,boxes,features,ids)
        expected = reference[frame]
        assert row['state']==expected['state'], (frame,row,expected)
        assert row['detection_index']==expected['detection_index'], frame
        assert row['gallery_updated']==expected['appearance_gallery_updated'],frame
        assert row['gap_frames']==expected['gap_frames'],frame
        if row['bbox'] is not None:
            assert np.allclose(row['bbox'],expected['bbox'],atol=.00051),frame
    print('PASS: full reference single-target states, assignments, boxes and gallery updates')
    # Same detection cannot be accepted by two tracks.
    winners,reserved = arbitrate({1:((.9,4,.9,.8,0),None),2:((.8,4,.8,.8,0),None)})
    assert winners=={1} and reserved=={4}
    print('PASS: one detection, one winning track')
    winners,reserved = arbitrate({1:((.9,4,.9,.8,0),None),2:((.9,4,.9,.8,0),None)})
    assert not winners and reserved=={4}
    print('PASS: ambiguous cross-track match reserved without arbitrary ID choice')
    # Short disappearance needs the original three consecutive confirmations.
    b = np.array([[0,0,50,100,.9,2]],np.float32)
    f = np.array([[1.,0.]],np.float32)
    t = Target(1,0,0,b,f,0)
    for _ in range(3): t.miss()
    states = []
    for frame in range(4,7):
        best,margin = t.rank(b,f,np.array([0]))
        assert best is not None
        states.append(t.accept(frame,best,b,f,np.array([0]))['state'])
    assert states==['TENTATIVE','TENTATIVE','REACQUIRED'],states
    print('PASS: multi-frame reacquisition confirmation')
    t = Target(1,0,0,b,f,0)
    for _ in range(51): t.miss()
    assert t.expired
    print('PASS: original lost expiry retained')
    data2 = dict(detections=np.vstack([b,b]),features=np.vstack([f,f]),counts=np.array([1,1]),fps=10.)
    with tempfile.TemporaryDirectory(prefix='ssas-osnet-test-') as tmp:
        records,assignments = track(data2,[(2,)],.25,Path(tmp))
        assert [r['track_id'] for r in assignments]==[1,1]
        assert [r['state'] for r in records]==['INITIALIZED','OBSERVED']
    print('PASS: automatic birth followed by appearance association')


if __name__=='__main__':main()
