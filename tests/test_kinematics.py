import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from kinematics import (
    QUALITY_ACCELERATION_OUTLIER,
    QUALITY_EDGE_DERIVATIVE,
    QUALITY_SHORT_TRACK,
    SOURCE_TRACK_INTERPOLATED,
    calculate_kinematics,
)


def make_database(path: Path, positions: list[float], *, confidence=None) -> None:
    confidence = confidence or [0.8] * len(positions)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE carlist1 ("
            "id INTEGER,flag INTEGER,aer_x REAL,aer_y REAL,confidence REAL)"
        )
        connection.execute(
            "CREATE TABLE carlist1_sources ("
            "id INTEGER,flag INTEGER,synthetic INTEGER,PRIMARY KEY(id,flag))"
        )
        connection.execute(
            "CREATE TABLE carlist1_meta (key TEXT PRIMARY KEY,value TEXT)"
        )
        connection.executemany(
            "INSERT INTO carlist1 VALUES (?,?,?,?,?)",
            [
                (frame, 10, x, 100.0, confidence[frame])
                for frame, x in enumerate(positions)
            ],
        )
        connection.executemany(
            "INSERT INTO carlist1_sources VALUES (?,?,0)",
            [(frame, 10) for frame in range(len(positions))],
        )
        connection.executemany(
            "INSERT INTO carlist1_meta VALUES (?,?)",
            [("fps", json.dumps(4.0)), ("grid_meters", json.dumps(0.03))],
        )


class KinematicsTest(unittest.TestCase):
    def test_constant_velocity_and_edge_nulls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            make_database(database, [10.0 * frame for frame in range(9)])
            result = calculate_kinematics(database, window_frames=5)

            self.assertEqual(result["vehicles"], 1)
            with sqlite3.connect(database) as connection:
                center = connection.execute(
                    "SELECT speed_mps,acceleration_mps2,speed_valid "
                    "FROM current_kinematics_samples WHERE flag=10 AND id=4"
                ).fetchone()
                edge = connection.execute(
                    "SELECT speed_mps,acceleration_mps2,quality_flags "
                    "FROM current_kinematics_samples WHERE flag=10 AND id=0"
                ).fetchone()
                source_count = connection.execute(
                    "SELECT COUNT(*) FROM carlist1"
                ).fetchone()[0]
            self.assertAlmostEqual(center[0], 1.2, places=9)
            self.assertAlmostEqual(center[1], 0.0, places=9)
            self.assertEqual(center[2], 1)
            self.assertIsNone(edge[0])
            self.assertIsNone(edge[1])
            self.assertTrue(edge[2] & QUALITY_EDGE_DERIVATIVE)
            self.assertEqual(source_count, 9)

    def test_quadratic_position_has_constant_acceleration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            make_database(database, [float(frame * frame) for frame in range(9)])
            calculate_kinematics(database, window_frames=7)
            with sqlite3.connect(database) as connection:
                acceleration = connection.execute(
                    "SELECT ax_mps2,ay_mps2,acceleration_mps2 "
                    "FROM current_kinematics_samples WHERE flag=10 AND id=4"
                ).fetchone()
            self.assertAlmostEqual(acceleration[0], 0.96, places=9)
            self.assertAlmostEqual(acceleration[1], 0.0, places=9)
            self.assertAlmostEqual(acceleration[2], 0.96, places=9)

    def test_track_summary_contains_acceleration_outlier(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            make_database(database, [float(frame * frame) for frame in range(9)])
            calculate_kinematics(
                database, window_frames=7, maximum_acceleration_mps2=0.5
            )
            with sqlite3.connect(database) as connection:
                flags, quality = connection.execute(
                    "SELECT quality_flags,quality_score "
                    "FROM current_kinematics_tracks WHERE flag=10"
                ).fetchone()
            self.assertTrue(flags & QUALITY_ACCELERATION_OUTLIER)
            self.assertLess(quality, 1.0)

    def test_six_point_track_uses_five_point_fallback_and_versions_runs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            make_database(
                database,
                [10.0 * frame for frame in range(6)],
                confidence=[0.8, 0.8, 0.0, 0.8, 0.8, 0.8],
            )
            first = calculate_kinematics(database, window_frames=7)
            second = calculate_kinematics(database, window_frames=7)
            self.assertEqual((first["run_id"], second["run_id"]), (1, 2))
            with sqlite3.connect(database) as connection:
                track = connection.execute(
                    "SELECT acceleration_usable,acceleration_points,quality_flags "
                    "FROM current_kinematics_tracks WHERE flag=10"
                ).fetchone()
                interpolated = connection.execute(
                    "SELECT source_kind FROM current_kinematics_samples "
                    "WHERE flag=10 AND id=2"
                ).fetchone()[0]
                runs = connection.execute(
                    "SELECT COUNT(*) FROM kinematics_runs"
                ).fetchone()[0]
            self.assertEqual(track[0], 1)
            self.assertEqual(track[1], 2)
            self.assertTrue(track[2] & QUALITY_SHORT_TRACK)
            self.assertEqual(interpolated, SOURCE_TRACK_INTERPOLATED)
            self.assertEqual(runs, 2)


if __name__ == "__main__":
    unittest.main()
