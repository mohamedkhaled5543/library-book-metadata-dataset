import json
import unittest
from pathlib import Path

from src.api_collection.prepare_queries import read_csv
from src.api_collection.manifest import verify_hash

OUT = Path("data/interim/api_collection")


class TestOpenLibraryData(unittest.TestCase):

    def test_raw_hashes(self):
        manifest = read_csv(Path("data/raw/open_library/MANIFEST.csv"))
        self.assertTrue(len(manifest) > 0)
        for row in manifest:
            actual = verify_hash(row["file"], row["sha256"])
            self.assertEqual(actual, row["sha256"].lower())

    def test_candidates(self):
        books = read_csv(OUT / "open_library_candidates.csv")
        summary = json.loads((OUT / "open_library_summary.json").read_text())
        ids = set()
        for book in books:
            ids.add(book["candidate_id"])
            self.assertTrue(Path(book["primary_raw_file"]).is_file())

        self.assertEqual(len(books), summary["candidates"])
        self.assertEqual(len(books), len(ids))

    def test_author_cache(self):
        links = read_csv(OUT / "open_library_candidate_authors.csv")
        summary = json.loads((OUT / "open_library_summary.json").read_text())

        authors = set()
        for row in links:
            authors.add(row["author_key"])
            self.assertTrue(Path(row["author_raw_file"]).is_file())

        saved = len(links) - len(authors)
        self.assertEqual(len(links), summary["author_references"])
        self.assertEqual(len(authors), summary["unique_authors"])
        self.assertEqual(saved, summary["requests_saved_by_author_cache"])


if __name__ == "__main__":
    unittest.main()
