import json
import unittest
from pathlib import Path

from src.api_collection.prepare_queries import read_csv
from src.api_collection.manifest import verify_hash

OUT = Path("data/interim/api_collection")


class TestGoogleBooksData(unittest.TestCase):

    def test_raw_hashes(self):
        manifest = read_csv(Path("data/raw/google_books/MANIFEST.csv"))
        self.assertTrue(len(manifest) > 0)
        for row in manifest:
            actual = verify_hash(row["file"], row["sha256"])
            self.assertEqual(actual, row["sha256"].lower())

    def test_candidates(self):
        books = read_csv(OUT / "google_books_candidates.csv")
        summary = json.loads((OUT / "google_books_summary.json").read_text())
        ids = set()
        for book in books:
            ids.add(book["candidate_id"])
            self.assertTrue(Path(book["raw_file"]).is_file())

        self.assertEqual(len(books), summary["candidates"])
        self.assertEqual(len(books), len(ids))

    def test_pagination_counts(self):
        books = read_csv(OUT / "google_books_candidates.csv")
        duplicates = read_csv(Path("data/rejected/google_books_pagination_duplicates.csv"))
        summary = json.loads((OUT / "google_books_summary.json").read_text())

        self.assertEqual(len(duplicates), summary["pagination_duplicates"])
        self.assertEqual(len(books) + len(duplicates), summary["raw_items"])
        self.assertGreaterEqual(summary["pages"], summary["queries"])


if __name__ == "__main__":
    unittest.main()
