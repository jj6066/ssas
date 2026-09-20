import sqlite3
import tempfile
from pathlib import Path
import unittest

from drawaerial import read_aerial_tracks


class DrawAerialTableTest(unittest.TestCase):
    def test_reads_selected_table(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "case.db"
            with sqlite3.connect(database) as connection:
                connection.execute(
                    "CREATE TABLE carlist1 "
                    "(id INTEGER,flag INTEGER,aer_x INTEGER,aer_y INTEGER)"
                )
                connection.executemany(
                    "INSERT INTO carlist1 VALUES (?,?,?,?)",
                    [(0, 1, 10, 20), (1, 1, 11, 21)],
                )

            tracks, rows, ids = read_aerial_tracks(
                database, table="carlist1", anchor="bottom-center"
            )

            self.assertEqual(tracks, {0: [(1, 10, 20)], 1: [(1, 11, 21)]})
            self.assertEqual(rows, 2)
            self.assertEqual(ids, 1)

    def test_rejects_unsafe_table_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "不安全"):
            read_aerial_tracks(
                Path("missing.db"),
                table="carlist1; DROP TABLE carlist",
                anchor="bottom-center",
            )


if __name__ == "__main__":
    unittest.main()
