"""Focused tests for scale fusion and low-score continuation, without video inference."""
import json
from pathlib import Path
import unittest

import numpy as np

from high_camera_detect import views
from run_high_camera import Detection, associate, observations, remove_duplicate_tracks


class HighCameraTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(Path(__file__).with_name('high_camera_trial.json').read_text())
        self.mask = np.ones((100, 100), np.uint8)

    def test_views(self):
        polygon = np.array([[20, 10], [80, 10], [95, 63], [0, 63]])
        spec = views(96, 65, polygon, 32, self.cfg)
        self.assertEqual(spec['native'][1], [96, 96])
        self.assertEqual(spec['zoom'][0], [0, 0, 96, 65])

    def test_nested_boxes_and_neighbors(self):
        record = dict(frame=0, native=[[20,20,35,60,.4,3]],
                      zoom=[[22,40,33,60,.3,3], [38,20,53,60,.3,3]])
        self.assertEqual(len(observations(record, 'combined', self.mask, self.cfg)), 2)

    def test_low_score_can_only_continue(self):
        def sequence(start):
            return {n: observations(dict(frame=n, native=[[20,20+n,35,60+n,
                    start if n == 0 else .06,3]]), 'native_weak', self.mask, self.cfg)
                    for n in range(8)}
        for score, expected in ((.06, None), (.35, 1)):
            frames = sequence(score)
            frames[3] = []
            associate(frames, self.cfg)
            self.assertEqual({d.identity for rows in frames.values() for d in rows}, {expected})
            self.assertEqual(frames[3], [])

    def test_no_short_track(self):
        frames = {n: [Detection(n,np.array([0,0,10,20]),.5,3,1,'native')] for n in range(4)}
        associate(frames, self.cfg)
        self.assertTrue(all(d.identity is None for rows in frames.values() for d in rows))

    def test_cross_class_duplicate(self):
        frames = {n: [Detection(n,np.array([0,0,10,20]),.5,3,1,'native',1)] for n in range(10)}
        for n in range(6):
            frames[n].append(Detection(n,np.array([0,0,10,20]),.5,2,0,'native',2))
        removed = remove_duplicate_tracks(frames, self.cfg)
        self.assertEqual(removed[2]['retained'], 1)
        self.assertIsNone(frames[0][1].identity)


if __name__ == '__main__':
    unittest.main()
