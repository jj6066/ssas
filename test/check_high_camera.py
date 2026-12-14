"""Focused tests for scale fusion and low-score continuation, without video inference."""
import json
from pathlib import Path
import unittest

import numpy as np

from high_camera import frame_range
from high_camera_detect import views
from high_camera_stationary import resolve_stationary
from run_high_camera import Detection, associate, observations, remove_duplicate_tracks


class HighCameraTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(Path(__file__).with_name('high_camera_trial.json').read_text())
        self.mask = np.ones((100, 100), np.uint8)

    def test_case_media_time(self):
        self.assertEqual(frame_range(20, 84032, 0, 180), (0, 3600))
        self.assertEqual(frame_range(3.75, 13443, 0, 180), (0, 675))
        self.assertEqual(frame_range(20, 500, 10, 180), (200, 300))
        self.assertEqual(frame_range(20, 500, 0, None), (0, 500))

    def test_case_invalid_time(self):
        for fps, start, length in [(0, 0, 10), (20, 0, 0), (20, -1, 5),
                                    (20, 26, 5), (20, 0, '180')]:
            with self.subTest(fps=fps, start=start, length=length), self.assertRaises(ValueError):
                frame_range(fps, 500, start, length)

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

    def fixed_fragments(self, score):
        # Three short observations of one location with long gaps at 10 fps.
        frames = {n: [] for n in range(86)}
        for identity, start in enumerate((0,40,80), start=1):
            for n in range(start, start+6):
                x = 25 + n % 2
                box = np.array([x,20,x+20,50])
                frames[n].append(Detection(n,box,score,2,0,'native',identity))
        return frames

    def resolve(self, frames, change=None):
        images = ((n, np.full((100,100,3), 200 if n == change else 0, np.uint8)) for n in frames)
        return resolve_stationary(frames, images, 10, self.cfg)

    def test_sporadic_low_score_background(self):
        frames = self.fixed_fragments(.17)
        report = self.resolve(frames)
        self.assertEqual(report[0]['members'], [1,2,3])
        self.assertIsNone(report[0]['retained'])
        self.assertTrue(all(d.identity is None for rows in frames.values() for d in rows))

    def test_parked_has_one_id_and_no_interpolation(self):
        frames = self.fixed_fragments(.8)
        self.resolve(frames)
        self.assertEqual({d.identity for rows in frames.values() for d in rows}, {1})
        self.assertEqual(sum(map(len, frames.values())), 18)
        self.assertEqual(frames[30], [])

    def test_vehicle_replaced_during_gap(self):
        frames = self.fixed_fragments(.8)
        self.resolve(frames, change=20)
        self.assertEqual([frames[n][0].identity for n in (0,40,80)], [1,2,2])

    def test_stationary_then_moves_keeps_id(self):
        frames = self.fixed_fragments(.17)
        for n in range(85,96):
            x = 25 + (n-85)*4
            frames[n] = [Detection(n,np.array([x,20,x+20,50]),.17,2,0,'native',3)]
        self.resolve(frames)
        self.assertTrue(all(frames[n][0].identity == 3 for n in range(80,96)))

    def test_adjacent_and_simultaneous_objects_stay_distinct(self):
        frames = self.fixed_fragments(.8)
        for n in range(40,46):
            frames[n].append(Detection(n,np.array([44,20,64,50]),.8,2,0,'native',4))
        self.resolve(frames)
        self.assertEqual([d.identity for d in frames[40]], [1,4])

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
