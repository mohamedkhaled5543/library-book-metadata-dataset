import unittest
from pathlib import Path

from src.api_collection.prepare_queries import read_csv
from src.api_collection.manifest import verify_hash


class TestMITData(unittest.TestCase):

    def test_courses(self):
        readings = read_csv(Path("data/final/mit_reading_items.csv"))
        courses = set()
        for row in readings:
            courses.add(row["course_id"])

        self.assertTrue(10 <= len(courses) <= 15)

    def test_reading_counts(self):
        readings = read_csv(Path("data/final/mit_reading_items.csv"))
        manifest = read_csv(Path("data/MANIFEST.csv"))
        total = 0
        for row in manifest:
            total += int(row["row_count"])

        self.assertEqual(len(readings), total)

    def test_raw_hashes(self):
        manifest = read_csv(Path("data/MANIFEST.csv"))
        for row in manifest:
            actual = verify_hash(row["local_path"], row["sha256"])
            self.assertEqual(actual, row["sha256"].lower())


if __name__ == "__main__":
    unittest.main()
