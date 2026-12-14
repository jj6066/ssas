"""Offline invariants, including real-detection bidirectional recovery."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np
import cv2
from road_tracking.common import Observation
from road_tracking.core import forward_track, recover_local
from road_tracking.engine import roi_mask, inside, filter_detections, track_video

CONFIG=json.loads((Path(__file__).parent/'universal_tracking_trial.approved.json').read_text())


def observation(frame,index,offset=0,group=0,feature=None):
    box=np.array([frame+offset,20,frame+offset+20,60],float)
    return Observation(index,frame,frame/18,box,.9,2,group,None,
                       np.array([1.,0.] if feature is None else feature))


class TrackingTests(unittest.TestCase):
    def test_clear_track_never_replays(self):
        frames=[[observation(f,f)] for f in range(30)]
        nodes,events,assignments,pending=forward_track(frames,CONFIG)
        with patch('road_tracking.core.replay_connection',side_effect=AssertionError('Unneeded replay')):
            ids,links,audit=recover_local(nodes,frames,pending,CONFIG)
        self.assertEqual((len(nodes),len(ids),len(assignments)),(1,1,30))
        self.assertFalse(events or pending or links or audit)

    def test_short_miss_does_not_invent_occlusion_or_points(self):
        frames=[[observation(f,f)] if f!=8 else [] for f in range(20)]
        nodes,events,assignments,pending=forward_track(frames,CONFIG)
        self.assertEqual(len(nodes),1)
        self.assertEqual(len(assignments),19)
        self.assertFalse(pending)
        self.assertNotIn(8,[o.frame for o in nodes[0].observations])

    def test_occlusion_triggers_frozen_gallery_and_bidirectional_recovery(self):
        frames=[]
        for f in range(20):
            rows=[]
            if f<7 or f>=10:
                rows.append(observation(f,f))
            if 7<=f<10:
                blocker=observation(f,100+f,group=1,feature=[0.,1.])
                blocker.box=np.array([0,20,80,80],float)
                rows.append(blocker)
            frames.append(rows)
        nodes,events,assignments,pending=forward_track(frames,CONFIG)
        first=nodes[0]
        self.assertEqual(first.last.frame,6)
        self.assertEqual(pending[first.id],'suspected_foreground_occlusion')
        self.assertTrue(all(np.array_equal(v,[1.,0.]) for v in first.gallery))
        ids,links,audit=recover_local(nodes,frames,pending,CONFIG)
        target=next(n for n in nodes if n.first.frame==10)
        self.assertEqual(links[first.id],target.id)
        self.assertEqual(ids[first.id],ids[target.id])
        accepted=[r for r in audit if r['status']=='accepted']
        self.assertTrue(accepted[0]['forward_confirmed'] and accepted[0]['backward_confirmed'])

    def test_ambiguous_twins_are_not_forced(self):
        frames=[[observation(f,f)] for f in range(7)]
        frames.append([observation(7,70,offset=-1),observation(7,71,offset=1)])
        nodes,events,assignments,pending=forward_track(frames,CONFIG)
        self.assertIn(1,pending)
        self.assertEqual(nodes[0].last.frame,6)
        self.assertNotEqual(assignments.get(70),1)
        self.assertNotEqual(assignments.get(71),1)

    def test_different_appearance_does_not_recover(self):
        frames=[[observation(f,f)] if f<7 else [] for f in range(10)]
        frames.extend([[observation(f,f,feature=[0.,1.])] for f in range(10,20)])
        nodes,_,_,_=forward_track(frames,CONFIG)
        ids,links,audit=recover_local(nodes,frames,{1:'suspected_foreground_occlusion'},CONFIG)
        self.assertFalse(links)
        self.assertEqual(len(set(ids.values())),2)

    def test_frame_identity_exclusivity(self):
        frames=[[observation(f,2*f),observation(f,2*f+1,offset=100,feature=[0.,1.])] for f in range(25)]
        nodes,_,assignment,pending=forward_track(frames,CONFIG)
        ids,_,_=recover_local(nodes,frames,pending,CONFIG)
        for rows in frames:
            values=[ids[assignment[o.index]] for o in rows]
            self.assertEqual(len(values),len(set(values)))

    def test_roi_uses_bottom_center_and_boundary(self):
        polygon,mask=roi_mask(100,100,[10,10],[80,10],[10,80],[80,80])
        self.assertTrue(inside([0,0,20,10],mask))
        self.assertFalse(inside([20,20,40,90],mask))
        self.assertTrue(inside([0,0,20,80],mask))
        self.assertEqual(polygon.tolist(),[[10,10],[80,10],[80,80],[10,80]])

    def test_invalid_roi_rejected(self):
        for points in [([10,10],[80,80],[10,80],[80,10]),
                       ([10,10],[10,10],[10,10],[10,10])]:
            with self.assertRaises(ValueError):
                roi_mask(100,100,*points)

    def test_nms_preserves_source_and_audits_roi(self):
        _,mask=roi_mask(100,100,[10,10],[80,10],[10,80],[80,80])
        raw=np.array([[20,20,40,60,.9,2],[20,20,40,60,.8,7],[20,20,40,90,.9,2],
                      [20,20,40,60,.9,3]],float)
        keep,reasons,_=filter_detections(raw,mask,[[2,5,7],[3]],.45)
        self.assertEqual(keep,[0,3])
        self.assertEqual(reasons[1],('suppressed',0))
        self.assertEqual(reasons[2],('outside_roi',None))

    def test_empty_video_detections(self):
        nodes,events,assignments,pending=forward_track([[],[],[]],CONFIG)
        self.assertEqual(recover_local(nodes,[[],[],[]],pending,CONFIG),({},{},[]))

    def test_high_mode_explicitly_rejected(self):
        with self.assertRaisesRegex(ValueError,'Only low'):
            track_video('missing',[],[],[],[],mode='high',config={},output_dir='unused',max_seconds=180)

    def test_entry_export_and_interruption_evidence(self):
        root=Path(__file__).parent/'results'
        root.mkdir(exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='road-engine-synthetic-',dir=root))
        video=folder/'source.avi'
        writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),18,(100,100))
        self.assertTrue(writer.isOpened())
        for _ in range(12):
            writer.write(np.zeros((100,100,3),np.uint8))
        writer.release()
        config=json.loads((Path(__file__).parent/'minsheng_road_engine.proposed.json').read_text())
        config['render']=False
        class Detector:
            predictor=SimpleNamespace(args=SimpleNamespace(imgsz=640))
            frame=0
            def predict(self,image,**kwargs):
                import torch
                f=self.frame; self.frame+=1
                return [SimpleNamespace(boxes=SimpleNamespace(data=torch.tensor([[20+f,20,40+f,60,.9,2]])))]
        class Encoder:
            def __init__(self,*args): pass
            def encode(self,image,boxes):
                value=np.zeros((len(boxes),512),np.float32);value[:,0]=1
                return value
        args=(video,[10,10],[90,10],[10,90],[90,90])
        with patch('road_tracking.backends.load_detector',return_value=Detector()),patch('road_tracking.backends.AppearanceEncoder',Encoder):
            result=track_video(*args,mode='low',config=config,output_dir=folder/'complete',max_seconds=.5)
        manifest=json.loads(Path(result['manifest']).read_text())
        self.assertEqual(manifest['processed_frames'],9)
        self.assertEqual(manifest['identities'],1)
        self.assertEqual(manifest['observations'],9)
        self.assertEqual(len(Path(result['trajectories']).read_text().splitlines()),10)
        with self.assertRaises(FileExistsError):
            track_video(*args,mode='low',config=config,output_dir=folder/'complete',max_seconds=.5)
        with patch('road_tracking.backends.load_detector',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaisesRegex(RuntimeError,'synthetic failure'):
                track_video(*args,mode='low',config=config,output_dir=folder/'failed',max_seconds=.5)
        failed=json.loads((folder/'failed/manifest.json').read_text())
        self.assertEqual(failed['status'],'failed')
        self.assertIn('synthetic failure',failed['error'])


if __name__=='__main__':
    unittest.main()
