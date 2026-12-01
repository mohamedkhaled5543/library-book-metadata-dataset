import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.api_collection.manifest_audit import (
    AuditError, ROOT, INTERIM, COMMON, collect_mit, collect_api, verify_inventory,
    validate_outputs, auxiliary_inventory, no_credentials, relative_file, utc_timestamp, checked_hash,
)
from src.api_collection.open_library import sha, write_csv


def csv_file(path, rows):
    write_csv(path, list(rows[0]), rows)


def json_file(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


class TestManifestAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def create_raw(self, file, source, kind, payload, rows, status="200", cacheable="yes"):
        path = self.root / file
        json_file(path, payload)
        return {"file": file, "source_url": "https://example.org/data", "retrieved_at_utc": "2026-11-29T00:00:00+00:00",
                 "sha256": sha(path.read_bytes()), "rows": rows, "notes": "test fixture",
                 "request_kind": kind, "http_status": status, "cacheable": cacheable}

    def test_mit_original_manifest_actual(self):
        records = collect_mit(ROOT)
        self.assertTrue(10 <= len(records) <= 15)
        self.assertTrue(all(r["source"] == "MIT" for r in records))

    def test_sha_mismatch_fails(self):
        path = self.root / "sample"
        path.write_bytes(b"before")
        declared = sha(path.read_bytes())
        path.write_bytes(b"after")
        with self.assertRaises(AuditError):
            checked_hash(path, declared)

    def test_reject_key_in_manifest_url(self):
        with self.assertRaises(AuditError):
            no_credentials("https://example.org/?q=book&key=secret")

    def test_reject_path_traversal(self):
        with self.assertRaises(AuditError):
            relative_file(self.root, "data/raw/../../outside")
        with self.assertRaises(AuditError):
            relative_file(self.root, "C:/outside.json")

    def test_utc_timestamp_only(self):
        self.assertEqual(utc_timestamp("2026-11-29T01:23:00Z"), "2026-11-29T01:23:00Z")
        with self.assertRaises(AuditError):
            utc_timestamp("2026-11-29T01:23:00+02:00")

    def test_api_row_counts_and_error_snapshot(self):
        ol_base = self.root / "data/raw/open_library"
        a = self.create_raw("data/raw/open_library/search/response.json", "Open Library", "search",
                            {"docs": [{"key":"x"}, {"key":"y"}]}, 2)
        b = self.create_raw("data/raw/open_library/isbn/error.json", "Open Library", "isbn",
                            {"error":"not found"}, 0, "404")
        csv_file(ol_base / "MANIFEST.csv", [a, b])
        records = collect_api(self.root, "Open Library")
        self.assertEqual(len(records), 2)
        self.assertEqual(sum(r["rows"] for r in records), 2)
        self.assertEqual(records[1]["http_status"], "404")

    def test_google_rows_must_match_actual_json(self):
        b = self.create_raw("data/raw/google_books/volumes/response.json", "Google Books", "volumes_search",
                            {"totalItems": 449, "items": [{"id":"a"}]}, 449)
        csv_file(self.root / "data/raw/google_books/MANIFEST.csv", [b])
        with self.assertRaises(AuditError):
            collect_api(self.root, "Google Books")

    def test_untracked_file_fails_inventory(self):
        raw = self.root / "data/raw/mit_pages/extra.html"
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b"extra")
        with self.assertRaises(AuditError):
            verify_inventory(self.root, [])

    def test_duplicate_paths_fail_inventory(self):
        with self.assertRaises(AuditError):
            verify_inventory(self.root, [{"file": "foo"}, {"file": "foo"}])

    def test_auxiliary_robots_original_hash_preserved(self):
        d = self.root / "data/raw/robots"
        d.mkdir(parents=True)
        path = d / "mit.edu.txt"
        path.write_bytes(b"User-Agent: *\n")
        original = sha(b"User-Agent: *\r\n")
        csv_file(d / "ROBOTS_LOG.csv", [{"host": "mit.edu", "sha256": original}])
        results = auxiliary_inventory(self.root)
        r = next(x for x in results if x["file"].endswith(".txt"))
        self.assertEqual(r["status"], "line_endings_differ")
        self.assertEqual(r["declared_sha256"], original)
        self.assertNotEqual(r["declared_sha256"], r["observed_sha256"])
        self.assertEqual(path.read_bytes(), b"User-Agent: *\n")

    def fixture_outputs(self):
        """Synthetic isolated fixtures: never included in the real project's data."""
        b = self.root / INTERIM
        reading_file = self.root / "data/final/mit_reading_items.csv"
        csv_file(reading_file, [{"course_id": "c1"}])
        csv_file(b / "query_plan.csv", [{"query_id": "q1"}])
        plan_sha = sha((b / "query_plan.csv").read_bytes())
        json_file(b / "query_summary.json", {"unique_queries": 1, "input_sha256": sha(reading_file.read_bytes())})
        ol = "data/raw/open_library/isbn/response.json"
        author = "data/raw/open_library/authors/author.json"
        gb = "data/raw/google_books/volumes/page.json"
        csv_file(b / "open_library_queries.csv", [{"query_id":"q1", "status":"found", "candidate_count":1,
                                                   "primary_raw_file":ol,"fallback_raw_file":""}])
        csv_file(b / "open_library_candidates.csv", [{"query_id":"q1","candidate_id":"o1","primary_raw_file":ol,
                "work_raw_file":"","author_keys_raw":json.dumps(["/authors/OL1A"])}])
        refs = [{"query_id":"q1","candidate_id":"o1","author_key":"/authors/OL1A","primary_raw_file":ol,"work_raw_file":""}]
        csv_file(b / "open_library_author_refs.csv", refs)
        base_summary = {"pilot":False,"processed_queries":1,"query_plan_count":1,"candidate_rows":1,"query_plan_sha256":plan_sha}
        json_file(b / "open_library_summary.json", {**base_summary,"status_counts":{"found":1},"author_ref_rows":1,"unique_author_refs":1})
        csv_file(b / "open_library_authors.csv", [{"author_key":"/authors/OL1A","status":"found","raw_file":author}])
        csv_file(b / "open_library_candidate_authors.csv", [{**refs[0],"author_raw_file":author}])
        json_file(b / "open_library_author_summary.json", {"pilot":False,"unique_author_keys":1,"author_reference_rows":1,
                  "author_link_rows":1,"duplicate_author_lookups_avoided":0,"status_counts":{"found":1},
                  "author_refs_sha256":sha((b / "open_library_author_refs.csv").read_bytes())})
        csv_file(b / "google_books_queries.csv", [{"query_id":"q1","status":"candidates_found","candidate_count":1,"raw_files":json.dumps([gb]),
                                                   "page_count":1,"raw_item_rows":2,"duplicate_volume_occurrences":1}])
        csv_file(b / "google_books_candidates.csv", [{"query_id":"q1","candidate_id":"g1","raw_file":gb}])
        csv_file(b / "google_books_pages.csv", [{"query_id":"q1","raw_file":gb,"raw_item_count":2,"new_volume_count":1}])
        json_file(b / "google_books_summary.json", {**base_summary,"status_counts":{"candidates_found":1},"page_rows":1,
                                                  "raw_item_rows":2,"duplicate_volume_occurrences":1})
        records = [{"file":ol,"source":"Open Library","cacheable":"yes","rows":1},
                   {"file":author,"source":"Open Library","cacheable":"yes","rows":1},
                   {"file":gb,"source":"Google Books","cacheable":"yes","rows":2}]
        return b, records

    def test_full_output_reconciliation(self):
        _, records = self.fixture_outputs()
        result = validate_outputs(self.root, records)
        self.assertEqual(result["authors"]["unique_keys"], 1)
        self.assertEqual(result["google_books"]["page_count"], 1)

    def test_google_candidate_count_tamper_fails(self):
        b, records = self.fixture_outputs()
        page = b / "google_books_pages.csv"
        csv_file(page, [{"query_id":"q1","raw_file":records[2]["file"],"raw_item_count":2,"new_volume_count":2}])
        with self.assertRaises(AuditError):
            validate_outputs(self.root, records)

    def test_unmanifested_author_lineage_fails(self):
        b, records = self.fixture_outputs()
        with self.assertRaises(AuditError):
            validate_outputs(self.root, [records[0], records[2]])


if __name__ == "__main__":
    unittest.main()
