import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.api_collection.export_candidates import FIELDS, OUTPUT, build_export, main
from src.api_collection.open_library import INTERIM, read_csv, write_csv


class TestExportCandidates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = self.root / INTERIM
        self.write("query_plan", [{"query_id": "q1", "query_type": "isbn",
                                  "query_title": "", "query_author": ""}])
        self.write("reading_query_map", [
            {"query_id": "q1", "reading_id": "c1:1"},
            {"query_id": "q1", "reading_id": "c2:1"},
            {"query_id": "q1", "reading_id": "c1:1"},
            {"query_id": "", "reading_id": "article:1"},
        ])
        self.write("open_library_authors", [{"author_key": "/authors/A", "name": "Author"}])
        self.write("open_library_candidate_authors", [
            {"candidate_id": "q1:1", "author_key": "/authors/A", "query_id": "q1"}])
        for prefix, status in (("open_library", "found"), ("google_books", "candidates_found")):
            self.write(f"{prefix}_queries", [
                {"query_id": "q1", "status": status, "candidate_count": "1"}])
            self.write(f"{prefix}_candidates", [
                {"query_id": "q1", "candidate_id": "q1:1", "title": "A Book",
                 "query_isbn13": "9780306406157"}])

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, rows):
        write_csv(self.base / f"{name}.csv", list(rows[0]), rows)

    def test_export_has_unique_source_ids_and_preserves_lineage(self):
        rows = build_export(self.root)
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["source_candidate_id"] for r in rows],
                         ["Open Library::q1:1", "Google Books::q1:1"])
        self.assertEqual(json.loads(rows[0]["mit_reading_ids_for_query_raw"]), ["c1:1", "c2:1"])
        lookup = json.loads(rows[0]["ol_author_lookup_raw"])
        self.assertEqual(lookup[0]["author"]["name"], "Author")
        self.assertEqual(lookup[0]["link"]["candidate_id"], "q1:1")
        self.assertEqual(rows[1]["ol_author_lookup_raw"], "")

    def test_export_rebuild_is_deterministic_and_offline(self):
        raw = self.root / "data/raw/sample.json"
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'{"original":true}')
        with patch("requests.sessions.Session.request",
                   side_effect=AssertionError("No network allowed")) as request:
            main(self.root)
            original = (self.root / OUTPUT).read_bytes()
            main(self.root)
            self.assertEqual(request.call_count, 0)
        self.assertEqual((self.root / OUTPUT).read_bytes(), original)
        self.assertEqual(raw.read_bytes(), b'{"original":true}')
        rows = read_csv(self.root / OUTPUT)
        self.assertEqual(list(rows[0]), FIELDS)
        self.assertEqual(len(rows), 2)

    def test_candidate_count_mismatch_fails_before_writing(self):
        self.write("google_books_queries", [
            {"query_id": "q1", "status": "candidates_found", "candidate_count": "2"}])
        with self.assertRaisesRegex(ValueError, "candidate count mismatch"):
            main(self.root)
        self.assertFalse((self.root / OUTPUT).exists())

    def test_incomplete_query_fails(self):
        self.write("google_books_queries", [
            {"query_id": "q1", "status": "partial_error", "candidate_count": "1"}])
        with self.assertRaisesRegex(ValueError, "incomplete query"):
            build_export(self.root)

    def test_missing_author_lookup_fails(self):
        self.write("open_library_candidate_authors", [
            {"candidate_id": "q1:1", "author_key": "/authors/UNKNOWN", "query_id": "q1"}])
        with self.assertRaisesRegex(ValueError, "Missing author lookup"):
            build_export(self.root)


if __name__ == "__main__":
    unittest.main()
