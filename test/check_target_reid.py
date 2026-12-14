"""Synthetic identity association regressions; no model/GPU needed."""
import json
from pathlib import Path
import unittest
import numpy as np
from target_reid import follow,select_candidate

CFG=json.loads(Path(__file__).with_name('target_reid_experiment.json').read_text())
def row(frame,x,index,raw=12):
 return dict(frame=frame,x1=x,y1=0,x2=x+10,y2=10,feature_index=index,raw_id=raw,detection_index=index)

class AssociationTests(unittest.TestCase):
 def test_same_raw_id_is_not_identity(self):
  seed=row(0,0,0)
  records,_=follow([seed,row(1,0,1)],np.array([[1.,0.],[0.,1.]]),seed,10,CFG,2)
  self.assertEqual(records[1]['state'],'lost')
 def test_occlusion_reacquires_changed_raw_id_after_confirmation(self):
  seed=row(0,0,0)
  rows=[seed,row(2,0,1,77),row(3,0,2,77),row(4,0,3,77)]
  records,_=follow(rows,np.array([[1.,0.]]*4),seed,10,CFG,5)
  self.assertIsNone(records[1]['row'])
  self.assertTrue(all(records[f]['state']=='reacquired' for f in [2,3,4]))
  self.assertEqual(records[4]['row']['raw_id'],77)
 def test_single_reappearance_is_not_confirmed(self):
  seed=row(0,0,0)
  records,_=follow([seed,row(2,0,1,77)],np.array([[1.,0.]]*2),seed,10,CFG,3)
  self.assertIsNone(records[2]['row'])
 def test_long_gap_does_not_return_to_old_position(self):
  best,_,_=select_candidate([row(100,1,0)],np.array([[1.,0.]]),np.array([1.,0.]),[np.array([1.,0.])],[row(0,0,0),row(1,1,0)],100,10,CFG,True)
  self.assertIsNone(best)
 def test_ambiguous_candidates_remain_lost(self):
  seed=row(0,0,0)
  best,_,reason=select_candidate([row(1,0,0),row(1,0,1,16)],np.array([[1.,0.]]*2),np.array([1.,0.]),[np.array([1.,0.])],[seed],1,10,CFG,False)
  self.assertIsNone(best)
  self.assertEqual(reason,'ambiguous')

class FixedReferenceTests(unittest.TestCase):
 def setUp(self):
  self.cfg=json.loads(Path(__file__).with_name('target_reid_fixed.json').read_text())
 def candidate(self,frame,x,index,vector_color=1.):
  r=row(frame,x,index,77);r.update(seed_color_similarity=vector_color,seed_shape_ratio=1.)
  return r
 def test_far_lookalike_rejected(self):
  seed=self.candidate(0,0,0)
  records,_=follow([seed,self.candidate(1,100,1)],np.array([[1.,0.]]*2),seed,10,self.cfg,2)
  self.assertIsNone(records[1]['row'])
 def test_wrong_color_rejected(self):
  seed=self.candidate(0,0,0)
  records,_=follow([seed,self.candidate(1,0,1,0.)],np.array([[1.,0.]]*2),seed,10,self.cfg,2)
  self.assertIsNone(records[1]['row'])
 def test_long_absence_retains_reference_and_confirms_return(self):
  seed=self.candidate(0,0,0)
  rows=[seed]+[self.candidate(f,0,i+1) for i,f in enumerate([100,101,102])]
  records,_=follow(rows,np.array([[1.,0.]]*4),seed,10,self.cfg,103)
  self.assertIsNone(records[99]['row'])
  self.assertEqual(records[102]['state'],'reacquired')
 def test_gallery_cannot_replace_seed(self):
  seed=self.candidate(0,0,0)
  other=self.candidate(1,0,1)
  features=np.array([[1.,0.],[0.,1.]])
  best,_,_=select_candidate([other],features,features[0],[features[1]],[seed],1,10,self.cfg,False)
  self.assertIsNone(best)
 def test_changed_shape_rejected(self):
  seed=self.candidate(0,0,0);other=self.candidate(1,0,1)
  other['seed_shape_ratio']=self.cfg['maximum_shape_ratio']+1
  records,_=follow([seed,other],np.array([[1.,0.]]*2),seed,10,self.cfg,2)
  self.assertIsNone(records[1]['row'])
if __name__=='__main__':unittest.main()
