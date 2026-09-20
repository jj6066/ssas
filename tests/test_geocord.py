import sqlite3
import tempfile
from pathlib import Path
import unittest

from geocord import (
    GeoConfig,
    RoadTransformation,
    prepare_case_database,
    refresh_carlist_geocoding,
)


class AerialDimensionTest(unittest.TestCase):
    def test_songshan13_dimensions_are_normalized_even(self) -> None:
        transformation = RoadTransformation.from_control_points(
            [(835, 190), (1230, 140), (1920, 880), (1120, 1030)],
            [
                (25.048875, 121.577624),
                (25.048875, 121.577895),
                (25.048193, 121.577895),
                (25.048193, 121.577624),
            ],
        )

        self.assertEqual(transformation.aerial_width, 912)
        self.assertEqual(transformation.aerial_height, 2520)
        self.assertEqual(transformation.aerial_bounds, (0, 911, 0, 2519))


class RefreshCarlistTest(unittest.TestCase):
    def test_refreshes_exact_nearest_and_unavailable_points(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            with sqlite3.connect(database) as connection:
                connection.execute(
                    "CREATE TABLE aerialdata ("
                    "x INTEGER, y INTEGER, lat REAL, lon REAL, "
                    "image_x INTEGER, image_y INTEGER)"
                )
                connection.execute(
                    "INSERT INTO aerialdata VALUES (20,30,25.0,121.0,10,10)"
                )
                connection.execute(
                    "CREATE TABLE carlist ("
                    "ct_x INTEGER,ct_y INTEGER,aer_x INTEGER,aer_y INTEGER,"
                    "lat_ct REAL,lon_ct REAL)"
                )
                connection.executemany(
                    "INSERT INTO carlist VALUES (?,?,?,?,?,?)",
                    [
                        (10, 10, 999, 999, 0.0, 0.0),
                        (12, 12, 999, 999, 0.0, 0.0),
                        (100, 100, 999, 999, 1.0, 1.0),
                    ],
                )

            result = refresh_carlist_geocoding(database, search_radius=5)

            self.assertEqual(
                result,
                {"rows": 3, "exact": 1, "nearest": 1, "unavailable": 1},
            )
            with sqlite3.connect(database) as connection:
                rows = connection.execute(
                    "SELECT aer_x,aer_y,lat_ct,lon_ct FROM carlist ORDER BY rowid"
                ).fetchall()
            self.assertEqual(
                rows,
                [(20, 30, 25.0, 121.0), (20, 30, 25.0, 121.0), (0, 0, 0.0, 0.0)],
            )


class PrepareCaseDatabaseTest(unittest.TestCase):
    def test_rerun_replaces_database_and_preserves_case_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            trans = root / "trans"
            trans.mkdir()
            template = trans / "template.db"
            with sqlite3.connect(template) as connection:
                connection.execute("CREATE TABLE carlist (id INTEGER)")
                connection.execute("INSERT INTO carlist VALUES (99)")
                connection.execute("CREATE TABLE classtype (id INTEGER)")
                connection.execute("INSERT INTO classtype VALUES (7)")

            config = GeoConfig(
                root_path=root,
                casename="case1",
                image_points=((0, 0), (1, 0), (0, 1), (1, 1)),
                geographic_points=((0, 0), (0, 1), (1, 0), (1, 1)),
            )
            self.assertTrue(prepare_case_database(config))
            (config.case_path / "sumo").mkdir()
            (config.case_path / "sumo" / "keep.txt").write_text("keep")
            with sqlite3.connect(config.database) as connection:
                connection.execute("INSERT INTO carlist VALUES (123)")

            self.assertFalse(
                prepare_case_database(config, replace_existing=True)
            )
            self.assertEqual(
                (config.case_path / "sumo" / "keep.txt").read_text(), "keep"
            )
            with sqlite3.connect(config.database) as connection:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM carlist").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    connection.execute("SELECT id FROM classtype").fetchall(),
                    [(7,)],
                )

    def test_existing_database_is_untouched_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            trans = root / "trans"
            trans.mkdir()
            with sqlite3.connect(trans / "template.db") as connection:
                connection.execute("CREATE TABLE aerialdata (id INTEGER)")

            config = GeoConfig(
                root_path=root,
                casename="case1",
                image_points=((0, 0), (1, 0), (0, 1), (1, 1)),
                geographic_points=((0, 0), (0, 1), (1, 0), (1, 1)),
            )
            self.assertTrue(prepare_case_database(config))
            with sqlite3.connect(config.database) as connection:
                connection.execute("INSERT INTO aerialdata VALUES (42)")

            self.assertFalse(prepare_case_database(config))
            with sqlite3.connect(config.database) as connection:
                self.assertEqual(
                    connection.execute("SELECT id FROM aerialdata").fetchall(),
                    [(42,)],
                )


if __name__ == "__main__":
    unittest.main()
