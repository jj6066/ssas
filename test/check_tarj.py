"""Focused checks for the isolated pixel verifier. Run with analysis Python -s."""
import csv
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tarj import export_results, verify_pixels, suppress_overlaps


class NmsTests(unittest.TestCase):
    def test_same_class_and_motor_vehicle_duplicates(self):
        import numpy as np
        data=np.array([[0,0,10,10,.9,2],[0,0,10,10,.8,2],[0,0,10,10,.7,7]],dtype=float)
        keep,suppressed=suppress_overlaps(data,.45)
        self.assertEqual(keep,[0])
        self.assertEqual(suppressed,{1:(0,1.),2:(0,1.)})

    def test_rider_and_motorcycle_and_separate_cars_preserved(self):
        import numpy as np
        data=np.array([[0,0,10,10,.9,0],[0,0,10,10,.8,3],[20,0,30,10,.7,2],[30,0,40,10,.6,2]],dtype=float)
        self.assertEqual(suppress_overlaps(data,.45),([0,1,2,3],{}))

    def test_empty_and_exact_threshold(self):
        import numpy as np
        self.assertEqual(suppress_overlaps(np.empty((0,6)),.45),([],{}))
        data=np.array([[0,0,10,10,.9,2],[0,0,10,10,.8,2]],dtype=float)
        self.assertEqual(suppress_overlaps(data,1.),([0,1],{}))


class PixelVerifyTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE observation(frame INTEGER,detection_index INTEGER,media_seconds REAL,class_id INTEGER,confidence REAL,x1 REAL,y1 REAL,x2 REAL,y2 REAL,raw_id INTEGER,verified_id INTEGER)')

    def tearDown(self):
        self.db.close()

    def add(self, raw, frames, offset=0):
        for frame in frames:
            x=frame+offset
            self.db.execute('INSERT INTO observation VALUES (?,?,?,?,?,?,?,?,?,?,NULL)',
                            (frame,raw,frame/20,2,.9,x,0,x+10,20,raw))

    def test_links_continuation_preserving_raw_ids(self):
        self.add(1,range(6)); self.add(2,range(6,12))
        result=verify_pixels(self.db,20,6)
        self.assertEqual(result['verified_tracks'],1)
        self.assertEqual(result['merged_links'],1)
        self.assertEqual(self.db.execute('SELECT count(DISTINCT raw_id),count(DISTINCT verified_id) FROM observation').fetchone(),(2,1))

    def test_teleport_splits_without_metric_conversion(self):
        self.add(1,range(6)); self.add(1,range(6,12),offset=200)
        result=verify_pixels(self.db,20,6)
        self.assertEqual(result['segments'],2)
        self.assertEqual(result['verified_tracks'],2)

    def test_short_track_retained_but_rejected(self):
        self.add(1,range(2))
        self.assertEqual(verify_pixels(self.db,20,6)['verified_tracks'],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM observation').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT reason FROM identity').fetchone()[0],'too_few_observations')

    def test_gap_not_added_to_observed_distance_or_time(self):
        self.add(1,range(6)); self.add(2,range(8,14))
        self.assertEqual(verify_pixels(self.db,20,6)['verified_tracks'],1)
        with tempfile.TemporaryDirectory() as directory:
            export_results(self.db,Path(directory),20)
            with (Path(directory)/'tracks.csv').open() as f:
                row=next(csv.DictReader(f))
            self.assertAlmostEqual(float(row['span_seconds']),.65)
            self.assertAlmostEqual(float(row['observed_interval_seconds']),.5)
            self.assertAlmostEqual(float(row['gap_seconds']),.15)
            self.assertAlmostEqual(float(row['observed_path_px']),10)

    def test_ambiguous_links_are_not_forced(self):
        self.add(1,range(6)); self.add(2,range(6,12)); self.add(3,range(6,12))
        result=verify_pixels(self.db,20,6)
        self.assertEqual(result['merged_links'],0)
        self.assertEqual(result['verified_tracks'],3)


if __name__=='__main__':
    unittest.main()
