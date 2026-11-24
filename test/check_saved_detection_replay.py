"""Runnable checks for offline parsing and track-to-detection correspondence."""
import tempfile
import unittest
from pathlib import Path
import numpy as np
from replay_saved_detections import read_labels, OCSORT, Boxes, IterableSimpleNamespace, YAML

class ReplayChecks(unittest.TestCase):
    def test_confidence_and_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'labels.txt';p.write_text('2 0.5 0.5 0.2 0.4 0.83\n')
            np.testing.assert_allclose(read_labels(p,100,200),[[40,60,60,140,.83,2]])
    def test_missing_is_empty_not_previous_frame(self):
        self.assertEqual(read_labels(None,100,200).shape,(0,6))
    def test_missing_confidence_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'labels.txt';p.write_text('2 0.5 0.5 0.2 0.4\n')
            with self.assertRaises(ValueError):read_labels(p,100,200)
    def test_detection_index_survives_reordering(self):
        cfg=YAML.load(Path(__file__).resolve().parents[1]/'aerialdata/road_ocsort.yaml')
        t=OCSORT(IterableSimpleNamespace(**cfg))
        d=np.array([[10,10,30,30,.9,2],[80,10,100,30,.9,2]],dtype=np.float32)
        first=t.update(Boxes(d,orig_shape=(120,120)))
        second=t.update(Boxes(d[::-1].copy(),orig_shape=(120,120)))
        ids0={int(row[-1]):int(row[4]) for row in first}
        ids1={int(row[-1]):int(row[4]) for row in second}
        self.assertEqual(ids0[0],ids1[1]);self.assertEqual(ids0[1],ids1[0])
    def test_empty_frames_advance_tracker(self):
        cfg=YAML.load(Path(__file__).resolve().parents[1]/'aerialdata/road_ocsort.yaml')
        t=OCSORT(IterableSimpleNamespace(**cfg))
        t.update(Boxes(np.empty((0,6),dtype=np.float32),orig_shape=(120,120)))
        t.update(Boxes(np.empty((0,6),dtype=np.float32),orig_shape=(120,120)))
        self.assertEqual(t.frame_id,2)

if __name__=='__main__':unittest.main()
