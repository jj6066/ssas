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
from road_tracking.common import Observation,Tracklet
from road_tracking.configuration import validate
from road_tracking.core import forward_track, recover_local,foreground_overlap
from road_tracking.matching import association_cost
from road_tracking.motion import stable_model
from road_tracking.passes import Passes, prune_short
from road_tracking.measurements import redundant_measurements
from road_tracking.occlusion import recovery_candidate,replay
from road_tracking.recovery import frame_index
from road_tracking.render import draw_id_label
from road_tracking.retrack import quality_report, retrack
from road_tracking.engine import roi_mask, inside, filter_detections, track_video

CONFIG=json.loads((Path(__file__).parent/'road_tracking_trial.json').read_text())['tracking']


class PassageTests(unittest.TestCase):
    def test_minimum_after_linking_counts_observations_not_elapsed_frames(self):
        nodes=[Tracklet(i) for i in (1,2,3)]
        owners={0:1,1:1,2:1,10:2,11:2,12:2,13:3,14:3,17:3,19:3,30:3}
        identity={1:1,2:1,3:2}
        links={1:2}
        self.assertEqual(prune_short(nodes,owners,identity,links,6),{2:[13,14,17,19,30]})
        self.assertEqual(identity,{1:1,2:1})
        self.assertEqual(links,{1:2})
        self.assertEqual(len(owners),6)
        self.assertEqual([n.id for n in nodes],[1,2])

    def trial(self, reverse=False, crossing=True, swap=False):
        # Two physically separated cars. One is initially complete, the other
        # loses two observations. Exterior detections are witnesses only.
        frames=[[] for _ in range(24)]
        outside=[]
        parts=[[],[],[]]
        for f in range(24):
            y=8+4*(23-f if reverse else f)
            for lane,x in enumerate((30,80)):
                box=np.array([x-8,y-16,x+8,y],float)
                if f in (0,23):
                    if crossing or f==0:
                        outside.append((f,lane,*box,2))
                    continue
                if lane and f in (11,12):
                    continue
                o=observation(f,2*f+lane,feature=[0.,1.] if swap and f>=12 else [1.,0.])
                o.box=box
                frames[f].append(o)
                parts[lane+int(lane and f>12)].append(o)
        nodes=[Tracklet(i,r) for i,r in enumerate(parts,1)]
        db=SimpleNamespace(execute=lambda sql:outside)
        config=dict(tracking=CONFIG,class_groups=[[2]])
        tracker=Passes(frames,[[0,10],[100,10],[100,98],[0,98]],db,config)
        owners={o.index:n.id for n in nodes for o in n.observations}
        identity={n.id:n.id for n in nodes}
        report=tracker.run(nodes,owners,identity,{},[])
        return report,identity,owners

    def test_frozen_track_and_second_round_recovery_in_both_directions(self):
        for reverse in (True,False):
            report,identity,owners=self.trial(reverse=reverse)
            self.assertEqual([r['locked'] for r in report['rounds']],[[1],[2]])
            self.assertEqual(identity,{1:1,2:2,3:2})
            self.assertEqual(set(report['locked'][1]['observations']),set(range(2,46,2)))
            self.assertEqual(len(owners),42)
            self.assertEqual(report['locked'][2]['exit']['edge'],'far' if reverse else 'near')

    def test_ending_close_to_line_does_not_prove_exit(self):
        report,_,_=self.trial(crossing=False)
        self.assertFalse(report['locked'])
        self.assertEqual(report['unresolved'][1]['reason'],'unverified_crossing')

    def test_crossing_with_identity_change_is_not_locked(self):
        report,identity,_=self.trial(swap=True)
        self.assertFalse(report['locked'])
        self.assertEqual(report['unresolved'][1]['reason'],'appearance_change')
        self.assertNotEqual(identity[2],identity[3])


def observation(frame,index,offset=0,group=0,feature=None):
    box=np.array([frame+offset,20,frame+offset+20,60],float)
    return Observation(index,frame,frame/18,box,.9,2,group,None,
                       np.array([1.,0.] if feature is None else feature))


class ConsensusTests(unittest.TestCase):
    def setUp(self):
        self.frames=[[] for _ in range(60)]
        self.cfg=CONFIG['passes']['fragment_consensus']
        self.nodes={}
        self.owners={}
        self.identity={}

    def fragment(self,key,start,end,x=50,cls=3,feature=None,speed=1):
        rows=[]
        for f in range(start,end):
            o=observation(f,key*100+f,group=int(cls==3),feature=feature)
            o.class_id=cls
            o.box=np.array([x-4,10+speed*f,x+4,20+speed*f],float)
            self.frames[f].append(o)
            self.owners[o.index]=key
            rows.append(o)
        self.nodes[key]=Tracklet(key,rows)
        self.identity[key]=key

    def tracker(self):
        return Passes(self.frames,[[0,0],[100,0],[100,100],[0,100]],
                      SimpleNamespace(execute=lambda sql:[]),dict(tracking=CONFIG,class_groups=[[2],[3]]))

    def match(self):
        tracker=self.tracker()
        links={}
        tracker.consensus({k:n.observations for k,n in self.nodes.items()},self.nodes,
                          self.owners,self.identity,links,[])
        return links

    def test_long_gap_no_fabricated_measurements_or_lock(self):
        self.fragment(1,0,10)
        self.fragment(2,40,50)
        before=self.owners.copy()
        report=self.tracker().run(list(self.nodes.values()),self.owners,self.identity,{},[])
        self.assertEqual(self.identity,{1:1,2:1})
        self.assertEqual(self.owners,before)
        self.assertFalse(report['locked'])

    def test_nearby_riders_and_ambiguous_continuations_stay_separate(self):
        self.fragment(1,0,10)
        self.fragment(2,40,50,x=51)
        self.fragment(3,40,50,x=49)
        self.assertFalse(self.match())

    def test_parallel_lane_wrong_appearance_or_reverse_motion_rejected(self):
        for params in [dict(x=65),dict(feature=[0.,1.]),dict(speed=-1)]:
            with self.subTest(params=params):
                self.fragment(1,0,10)
                self.fragment(2,40,50,**params)
                self.assertFalse(self.match())

    def test_class_flip_requires_repeated_near_identical_boxes(self):
        self.fragment(1,0,10)
        for start in (11,9):
            self.fragment(2,start,20,cls=2)
            self.assertFalse(self.match())
        self.fragment(2,8,20,cls=2,x=51)
        self.assertFalse(self.match())
        self.fragment(2,8,20,cls=2)
        self.assertEqual(self.match(),{1:2})
        self.assertEqual(len(self.owners),20)
        self.assertEqual(self.nodes[1].last.frame,7)
        self.assertEqual(self.nodes[2].first.class_id,2)

    def test_unused_motion_requires_confidence_movement_and_exclusivity(self):
        self.fragment(1,0,12)
        self.fragment(2,0,12,x=20,speed=0)
        self.fragment(3,0,12,x=70)
        self.fragment(4,0,12,x=52)
        for o in self.nodes[3].observations:
            o.confidence=.12
        owners={o.index:4 for o in self.nodes[4].observations}
        tracker=self.tracker()
        self.assertEqual(list(tracker.unassigned_paths(owners,self.cfg)),[])
        for row in self.frames[:12]:
            row.pop()
        self.assertEqual(list(tracker.unassigned_paths({},self.cfg)),[self.nodes[1].observations])

    def test_invalid_consensus_parameters(self):
        config=json.loads((Path(__file__).parent/'road_tracking_trial.json').read_text())
        for key,value in [('classes',[999]),('cross_class_min_frames',1),
                          ('min_speed_ratio',0),('max_residual',float('nan')),('recover_unassigned',1)]:
            trial=deepcopy(config)
            trial['tracking']['passes']['fragment_consensus'][key]=value
            with self.assertRaises(ValueError):
                validate(trial)


class RetrackingTests(unittest.TestCase):
    def setUp(self):
        self.frames=[[] for _ in range(30)]
        self.nodes=[]
        self.owners={}
        self.identity={}
        self.links={}

    def add(self,vehicle,frames,x,feature=(1.,0.)):
        rows=[]
        fragment=len(self.nodes)+1
        for f in frames:
            o=observation(f,100*f+len(self.frames[f]),feature=feature)
            o.box=np.array([x-3,10+f,x+3,20+f],float)
            self.frames[f].append(o)
            rows.append(o)
            if vehicle is not None:
                self.owners[o.index]=fragment
        if vehicle is not None:
            self.nodes.append(Tracklet(fragment,rows))
            if vehicle in self.identity.values():
                self.links[max(i for i,v in self.identity.items() if v==vehicle)]=fragment
            self.identity[fragment]=vehicle
        return rows

    def execute(self,locked=None,cap=None):
        config=deepcopy(CONFIG)
        if cap:
            config['passes']['retracking']['max_rounds']=cap
        ps=Passes(self.frames,[[0,0],[100,0],[100,100],[0,100]],
                  SimpleNamespace(execute=lambda sql:[]),dict(tracking=config,class_groups=[[2]]))
        ps.locked=locked or {}
        report=dict(locked=ps.locked,rounds=[],stop='no_more_matches')
        retrack(ps,self.nodes,self.owners,self.identity,self.links,[],report,1)
        self.quality=quality_report(ps,report,self.owners,self.identity)
        self.actual={i:self.identity[k] for i,k in self.owners.items()}
        return report

    def test_wrong_observation_is_released_then_reused_in_next_round(self):
        red=self.add(1,range(16),25)
        self.add(2,range(10),45)
        misplaced=red[10]
        misplaced.box+=np.array([20,0,20,0])
        correct=self.add(None,[10],25)[0]
        result=self.execute()
        self.assertEqual(self.actual[correct.index],1)
        self.assertEqual(self.actual[misplaced.index],2)
        self.assertEqual(result['retracking']['actions'],{'replace':1,'endpoint':1})
        self.assertEqual(result['stop'],'no_more_matches')
        self.assertEqual(len(result['rounds']),3)
        self.assertFalse(result['rounds'][-1]['changes'])
        self.assertEqual(self.quality['assigned'],27)

    def test_crossed_tails_reconnect_across_existing_links_and_inside_node(self):
        a=self.add(1,range(20),25)
        b=self.add(2,range(10),65,(0.,1.))
        c=self.add(2,range(10,20),25)
        for o in a[10:]:
            o.box+=np.array([40,0,40,0])
            o.feature=np.array([0.,1.])
        result=self.execute()
        self.assertEqual(result['retracking']['actions'],{'split':2})
        self.assertTrue(all(self.actual[o.index]==1 for o in a[:10]+c))
        self.assertTrue(all(self.actual[o.index]==2 for o in b+a[10:]))
        self.assertEqual(len(self.links),2)

    def test_bad_tail_without_match_is_separated_and_never_deleted(self):
        a=self.add(1,range(10),25)
        b=self.add(1,range(10,20),65,(0.,1.))
        self.execute()
        self.assertNotEqual(self.actual[a[-1].index],self.actual[b[0].index])
        self.assertEqual(len(self.actual),20)
        self.assertFalse(self.links)

    def test_appearance_change_alone_and_occlusion_alone_do_not_split(self):
        self.add(1,range(10),25)
        self.add(1,range(10,20),45)
        self.add(2,range(10),75)
        self.add(2,range(10,20),75,(0.,1.))
        self.assertFalse(self.execute()['retracking']['actions'])
        self.assertEqual(set(self.actual.values()),{1,2})

    def test_equally_good_gap_boxes_and_locked_assignments_stay_unchanged(self):
        self.add(1,range(9),25)
        self.add(1,range(10,20),25)
        self.add(None,[9],24)
        self.add(None,[9],26)
        frozen=self.add(2,range(10),75)
        self.add(None,[10],75)
        initial=dict(self.owners)
        self.execute(locked={2:dict(observations=[o.index for o in frozen])})
        self.assertEqual(initial,self.owners)
        self.assertEqual(self.quality['tracks'][1]['missing_frames'],1)

    def test_cap_still_validates_last_changes(self):
        self.add(1,range(9),25)
        self.add(None,[9],25)
        self.add(1,range(10,20),25)
        result=self.execute(cap=1)
        self.assertEqual(result['stop'],'round_limit')
        self.assertEqual(self.quality['tracks'][1]['missing_frames'],0)
        self.assertEqual(len(result['rounds']),2)


class TrackingTests(unittest.TestCase):
    def test_id_labels_do_not_hide_adjacent_riders(self):
        image=np.zeros((200,400,3),np.uint8)
        occupied=[]
        for key,x,y in [(1,180,100),(2,179,109),(3,160,115)]:
            draw_id_label(image,key,x,y,occupied=occupied)
            a,b,r,s=occupied[-1]
            self.assertTrue(all(a>u or r<l or b>v or s<t for l,t,u,v in occupied[:-1]))
            self.assertEqual(image[b,a].tolist(),[255,255,255])
            self.assertEqual(image[b+2,a+2].tolist(),[0,0,255])

    def test_occlusion_recovery_ignores_truncated_bottom_motion(self):
        a=Tracklet(1,[observation(f,f) for f in range(10)],[np.array([1.,0.])])
        b=Tracklet(2,[observation(f,f) for f in range(14,26)],[np.array([1.,0.])])
        for o in a.observations:
            if o.frame>=5:o.box[3]-=(o.frame-4)*3
        frames=[[] for _ in range(26)]
        for o in a.observations+b.observations:frames[o.frame].append(o)
        ids,links,audit=recover_local([a,b],frames,{1:'suspected_foreground_occlusion'},CONFIG)
        self.assertEqual(links,{1:2})
        self.assertEqual(ids[1],ids[2])
        self.assertEqual(audit[0]['motion_anchor'],'top')

    def test_recovery_does_not_ignore_a_duplicate_owned_by_another_track(self):
        a=Tracklet(1,[observation(f,f) for f in range(7)],[np.array([1.,0.])])
        b=Tracklet(2,[observation(f,f) for f in range(10,20)],[np.array([1.,0.])])
        duplicate=observation(10,100);duplicate.box[1]-=20
        index=frame_index([a,b]);index[10].append(duplicate)
        models,_=recovery_candidate(a,b,CONFIG)
        self.assertIsNotNone(models)
        self.assertTrue(replay(a,b,index,CONFIG,models,{o.index:n.id for n in [a,b] for o in n.observations})[0])
        owners={o.index:n.id for n in [a,b] for o in n.observations};owners[100]=3
        self.assertFalse(replay(a,b,index,CONFIG,models,owners)[0])

    def test_partial_body_uses_stable_landmark_not_truncated_bottom(self):
        rows=[observation(f,f) for f in range(10)]
        for f,o in enumerate(rows):
            o.box[3]-=0 if f<5 else (f-4)*3
        self.assertEqual(stable_model(rows)['kind'],'top')

    def test_nested_low_confidence_motorcycle_duplicate_is_not_competitor(self):
        full=observation(0,1);full.box=np.array([0,0,20,60],float)
        partial=observation(0,2);partial.box=np.array([1,30,19,60],float);partial.confidence=.15
        self.assertEqual(redundant_measurements([full,partial],CONFIG),{2:1})

    def test_nested_confident_vehicles_and_offset_feet_are_preserved(self):
        full=observation(0,1);full.box=np.array([0,0,20,60],float)
        partial=observation(0,2);partial.box=np.array([1,30,19,60],float)
        self.assertFalse(redundant_measurements([full,partial],CONFIG))
        partial.confidence=.15;partial.box=np.array([1,20,19,45],float)
        self.assertFalse(redundant_measurements([full,partial],CONFIG))

    def test_identical_appearance_cannot_authorize_position_teleport(self):
        nodes,_,_,_=forward_track([[observation(f,f)] for f in range(7)],CONFIG)
        far=observation(7,7,offset=30)
        self.assertTrue(np.isinf(association_cost(nodes[0],far,CONFIG)))

    def test_low_reid_similarity_does_not_break_visible_motion(self):
        frames=[]
        for f in range(24):
            feature=[1.,0.] if f<8 else [.65,np.sqrt(1-.65**2)]
            frames.append([observation(f,f,feature=feature)])
        nodes,events,assignment,pending=forward_track(frames,CONFIG)
        self.assertEqual(len(nodes),1)
        self.assertEqual(len(assignment),24)
        self.assertFalse(pending)
        self.assertTrue(all(np.array_equal(v,[1.,0.]) for v in nodes[0].gallery))

    def test_no_self_occlusion_even_when_candidate_fails_shape_gate(self):
        nodes,_,_,_=forward_track([[observation(f,f)] for f in range(7)],CONFIG)
        candidate=observation(7,7,feature=[0.,1.])
        candidate.box=np.array([0,0,100,100],float)
        self.assertFalse(foreground_overlap(nodes[0],7,[candidate],{},CONFIG))
        self.assertTrue(foreground_overlap(nodes[0],7,[candidate],{7:2},CONFIG))

    def test_ambiguous_measurements_hold_identity_then_resume(self):
        frames=[[observation(f,f)] for f in range(7)]
        frames.append([observation(7,70,offset=-1),observation(7,71,offset=1)])
        frames.extend([[observation(f,f)] for f in range(8,20)])
        nodes,events,assignment,pending=forward_track(frames,CONFIG)
        self.assertEqual(len(nodes),1)
        self.assertEqual(assignment[8],assignment[6])
        self.assertNotIn(70,assignment)
        self.assertNotIn(71,assignment)
        self.assertFalse(pending)
        self.assertIn('ambiguity_resolved_forward',[e['reason'] for e in events])

    def test_approaching_vehicles_do_not_share_identity(self):
        frames=[]
        for f in range(18):
            first=observation(f,2*f)
            second=observation(f,2*f+1,feature=[0.,1.])
            first.box+=np.array([2*f,0,2*f,0])
            second.box=np.array([100-3*f,20,120-3*f,60],float)
            frames.append([first,second])
        nodes,events,assignment,pending=forward_track(frames,CONFIG)
        # No accepted observation may be attached to the other trajectory.
        for n in nodes:
            self.assertEqual(len({o.index%2 for o in n.observations}),1)

    def test_clear_track_never_replays(self):
        frames=[[observation(f,f)] for f in range(30)]
        nodes,events,assignments,pending=forward_track(frames,CONFIG)
        with patch('road_tracking.core.replay',side_effect=AssertionError('Unneeded replay')):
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
        config=json.loads((Path(__file__).parent/'road_tracking_trial.json').read_text())
        config['render']=False
        config['device']='cpu'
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
