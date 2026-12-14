"""Synthetic regression fixtures, not real-video accuracy acceptance."""
import itertools
import json
from pathlib import Path
import unittest
import tempfile
import numpy as np
from aerialdata.universal_tracking.assignment import best_and_second,k_best,optional_matrix,margins
from aerialdata.universal_tracking.common import Observation,Tracklet,load_config
from aerialdata.universal_tracking.online import online
from aerialdata.universal_tracking.offline import edge_evidence,global_association,local_hypotheses
from aerialdata.universal_tracking.associate import physical_configuration
from aerialdata.universal_tracking.ssas_snapshot import snapshot
from aerialdata.universal_tracking.storage import save_tracklets,load_tracklets,save_identities


ROOT=Path(__file__).resolve().parents[1]


def config():
    # Explicit synthetic fixture values only; never authorize real video.
    return load_config(ROOT/'test/universal_tracking_trial.proposed.json',require_approved=False)


def obs(index,frame,x,raw=1,feature=(1.,0.),group=0):
    vector=np.zeros(512,np.float32);vector[:len(feature)]=feature;vector/=np.linalg.norm(vector)
    return Observation(index,frame,float(frame),np.array([x,0.,x+20.,20.]),1.,2,group,raw,vector)


def node(tid,start,x,velocity=1.):
    rows=[obs(tid*100+i,start+i,x+velocity*i,raw=tid) for i in range(6)]
    return Tracklet(tid,rows,[r.feature for r in rows],provisional_id=tid)


class AssignmentTests(unittest.TestCase):
    def test_exact_best_second_and_k_best_against_enumeration(self):
        costs=np.array([[.11,.24,.18],[.33,.12,.29],[.14,.31,.17]])
        matrix=optional_matrix(costs,.4)
        exact=[]
        for cols in itertools.permutations(range(matrix.shape[1]),matrix.shape[0]):
            value=sum(matrix[i,c] for i,c in enumerate(cols))
            if np.isfinite(value):exact.append(float(value))
        exact.sort();solutions=k_best(costs,.4,8)
        self.assertEqual(len({s.columns for s in solutions}),len(solutions))
        np.testing.assert_allclose([s.cost for s in solutions],exact[:8])
        best,second=best_and_second(costs,.4)
        self.assertAlmostEqual(best.cost,exact[0]);self.assertAlmostEqual(second.cost,exact[1])

    def test_unmatched_is_a_real_option(self):
        best,second=best_and_second(np.array([[.8,np.inf]]),.4)
        self.assertEqual(best.columns,(2,));self.assertAlmostEqual(best.cost,.4)

    def test_global_competition_not_just_row_gap(self):
        _,evidence=margins(np.array([[.1,.3],[.1,.3]]),.5)
        self.assertTrue(any(e['global_margin']==0 for e in evidence))

    def test_dummy_permutations_not_hypotheses(self):
        result=k_best(np.full((3,2),np.inf),.4,4)
        self.assertEqual(len(result),1)


class OnlineTests(unittest.TestCase):
    def test_lost_target_cannot_steal_reliable_active_detection(self):
        frames=[[obs(0,0,0,1,(.8,.6)),obs(1,0,25,2)],
                [obs(2,1,0,1,(.8,.6))],[obs(3,2,0,1)]]
        nodes,events,predictions,assigned=online(frames,config(),'hierarchical')
        self.assertEqual(assigned[0],assigned[3])
        self.assertNotEqual(assigned[1],assigned[3])

    def test_ambiguous_pair_does_not_update_gallery_or_force_birth(self):
        frames=[[obs(0,0,0,1),obs(1,0,20,2)],[obs(2,1,10,1)]]
        nodes,events,_,assigned=online(frames,config(),'hierarchical')
        self.assertNotIn(2,assigned);self.assertTrue(events)
        self.assertEqual([len(n.gallery) for n in nodes],[1,1])

    def test_raw_id_switch_spatial_jump_splits_fragment(self):
        nodes,_,_,assigned=online([[obs(0,0,0)],[obs(1,1,1000)]],config(),'hierarchical')
        self.assertNotEqual(assigned[0],assigned[1])
        self.assertEqual(nodes[0].first.raw_id,nodes[1].first.raw_id)

    def test_no_detection_is_assigned_twice(self):
        frames=[[obs(0,0,0),obs(1,0,100,2)],[obs(2,1,1),obs(3,1,101,2)]]
        nodes,_,_,assigned=online(frames,config(),'hierarchical')
        values=[o.index for n in nodes for o in n.observations]
        self.assertEqual(len(values),len(set(values)));self.assertEqual(len(values),len(assigned))


class OfflineTests(unittest.TestCase):
    def test_storage_roundtrip_and_separate_identity_records(self):
        nodes=[node(1,0,0),node(2,8,8)]
        observations={o.index:o for n in nodes for o in n.observations}
        with tempfile.TemporaryDirectory(prefix='ssas-tracking-fixture-') as directory:
            out=Path(directory)
            save_tracklets(out,nodes,[],[],{o.index:n.id for n in nodes for o in n.observations},{'fixture':True})
            restored=load_tracklets(out,observations)
            persistent,links,_,_=global_association(restored,config())
            save_identities(out,restored,persistent,links,{'fixture':True})
            records=json.loads((out/'observed.json').read_text())
            self.assertEqual(len(records),12)
            self.assertEqual({r['raw_tracker_id'] for r in records},{1,2})
            self.assertEqual(len({r['persistent_vehicle_id'] for r in records}),1)
            self.assertEqual(json.loads((out/'interpolated.json').read_text()),[])
            self.assertEqual(len(json.loads((out/'reidentifications.json').read_text())),1)

    def test_good_gap_has_one_predecessor_and_successor(self):
        a=node(1,0,0);b=node(2,8,8);d=node(3,16,16)
        persistent,links,_,_=global_association([a,b,d],config())
        self.assertEqual(links,{1:2,2:3})
        self.assertEqual(len(set(persistent.values())),1)

    def test_ambiguous_alternative_does_not_become_confident_after_rejection(self):
        a=node(1,0,0);b=node(2,8,8);d=node(3,8,8)
        persistent,links,_,rejected=global_association([a,b,d],config())
        self.assertFalse(links);self.assertTrue(rejected)
        self.assertEqual(len(set(persistent.values())),3)

    def test_temporal_overlap_never_links(self):
        self.assertIsNone(edge_evidence(node(1,0,0),node(2,3,3),config()))

    def test_backward_or_opposite_motion_rejects_appearance_lookalike(self):
        self.assertIsNone(edge_evidence(node(1,0,0),node(2,8,8,-1),config()))

    def test_physical_reachability_rejects_impossible_jump(self):
        c=config();c.update(physical_max_speed_mps=10.,physical_max_acceleration_mps2=4.,
            physical_position_uncertainty_m=1.,allowed_lane_transitions=[],class_dimensions_m={'2':[4.,2.]})
        a=node(1,0,0);b=node(2,8,8)
        for n in [a,b]:
            for o in n.observations:o.road=np.array([o.box[0],0.]);o.lane='fixture_lane'
        self.assertIsNotNone(edge_evidence(a,b,c,True))
        for o in b.observations:o.road+=np.array([1000.,0.])
        self.assertIsNone(edge_evidence(a,b,c,True))

    def test_unconfigured_physics_cannot_silently_run(self):
        with self.assertRaises(ValueError):physical_configuration(config(),{'status':'complete'})

    def test_local_hypotheses_stay_ambiguous_for_equal_candidates(self):
        a=node(1,0,0);b=node(2,8,8);d=node(3,8,8)
        supported,reports=local_hypotheses([a,b,d],[dict(frame=6,source_tracklets=[1])],config())
        self.assertFalse(supported);self.assertEqual(reports[0]['status'],'unresolved')
        self.assertGreater(len(reports[0]['hypotheses']),1)

    def test_pending_config_not_an_execution_approval(self):
        with self.assertRaises(ValueError):load_config(ROOT/'test/universal_tracking_trial.proposed.json')

    def test_ssas_probe_enters_read_only_transaction(self):
        class EmptyConnection:
            def __init__(self):self.queries=[]
            def execute(self,sql,*params):self.queries.append(sql);return self
            def fetchall(self):return []
        connection=EmptyConnection();result=snapshot(connection,'fixture_checksum')
        self.assertEqual(connection.queries[0],'SET TRANSACTION READ ONLY')
        self.assertEqual(result['status'],'unavailable')


if __name__=='__main__':unittest.main()
