import hashlib
import unittest
from collections import Counter
from datetime import date
from src.transformation import config as C
from src.transformation.run_transformation import (
    check_invariants, identifier_row, read_rows, transform_books, transform_readings,
)

def hash_tree(directory):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.rglob("*") if p.is_file()}


class TransformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = hash_tree(C.ROOT / "data/raw")
        cls.mit_fields, cls.mit = read_rows(C.MIT)
        _, cls.ol = read_rows(C.OPEN_LIBRARY)
        _, cls.gb = read_rows(C.GOOGLE_BOOKS)
        _, cls.links = read_rows(C.AUTHOR_LINKS)
        cls.invalid_dates, cls.issues = [], []
        cutoff = date(2026,12,1)
        cls.books, cls.authors, cls.categories, cls.identifiers = transform_books(
            cls.ol, cls.gb, cls.links, cutoff, cls.invalid_dates, cls.issues)
        cls.fields, cls.readings = transform_readings(cls.mit_fields, cls.mit, cutoff, cls.invalid_dates, cls.issues)

    def test_reconciliation_and_child_keys(self):
        check_invariants(self.books, self.authors, self.categories, self.identifiers,
                         self.readings, self.ol, self.gb, self.mit)

    def test_source_rows_preserved(self):
        counts = Counter(r["source"] for r in self.books)
        self.assertEqual(counts["Open Library"], len(self.ol))
        self.assertEqual(counts["Google Books"], len(self.gb))
        self.assertEqual(len(self.readings), len(self.mit))

    def test_source_readings_preserve_input_columns(self):
        for before, after in zip(self.mit, self.readings):
            self.assertEqual({k: after[k] for k in self.mit_fields}, before)

    def test_no_arbitrary_primary_isbn(self):
        for r in self.books:
            if ";" in r["isbn13_all"]:
                self.assertEqual(r["isbn13_primary"], "")

    def test_identifier_validity(self):
        good = identifier_row("b", "Google Books", 1, "ISBN_10", "0-306-40615-2")
        self.assertEqual(good["isbn13"], "9780306406157")
        bad = identifier_row("b", "Google Books", 1, "ISBN_13", "9780306406158")
        self.assertEqual((bad["identifier_status"], bad["isbn13"]), ("invalid_isbn", ""))
        other = identifier_row("b", "Google Books", 1, "OTHER", "OCLC:1234")
        self.assertEqual(other["normalized_identifier"], "OCLC:1234")

    def test_work_search_date_basis_is_distinct(self):
        for r in self.books:
            if r["date_basis"] == "first_publish_year":
                self.assertEqual(r["record_level"], "work_search")

    def test_handoff_links_resolve_to_transformed_tables(self):
        _, reading_map = read_rows(C.INTERIM / "api_collection/reading_query_map.csv")
        _, candidate_links = read_rows(C.INTERIM / "candidate_links.csv")
        self.assertEqual({r["reading_id"] for r in reading_map},
                         {r["reading_id"] for r in self.readings})
        self.assertEqual({(r["source"], r["canonical_candidate_id"]) for r in candidate_links
                          if r["canonical_candidate_id"]},
                         {(r["source"], r["candidate_id"]) for r in self.books})

    def test_missing_placeholder_does_not_claim_date_basis(self):
        row = dict(self.gb[0], published_date_raw="nan")
        books, *_ = transform_books([], [row], self.links, date(2026,12,1), [], [])
        self.assertEqual(books[0]["date_status"], "missing")
        self.assertEqual(books[0]["date_basis"], "")

    def test_no_raw_changes(self):
        self.assertEqual(self.before, hash_tree(C.ROOT / "data/raw"))

    def test_invalid_date_logged_and_row_retained(self):
        row = dict(self.gb[0], published_date_raw="2020-02-30")
        bad, issues = [], []
        books, *_ = transform_books([], [row], self.links, date(2026,12,1), bad, issues)
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]["date_status"], "invalid")
        self.assertEqual(bad[0]["reason"], "invalid_calendar_date")
        self.assertEqual(bad[0]["raw_value"], "2020-02-30")

if __name__ == "__main__":
    unittest.main()
