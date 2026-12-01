import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

from src.api_collection.google_books import (GoogleBooksCache, canonical_url, collect_query, query_terms,
                                            valid_payload, verify_manifest, BASE, load_api_key)
from src.api_collection.open_library import FetchError, read_csv


def item(id_, isbn="9780306406157"):
    return {"id": id_, "volumeInfo": {"title": "Test Book", "publishedDate": "2016-02",
            "industryIdentifiers": [{"type": "ISBN_13", "identifier": isbn}],
            "categories": ["Computers", "Science"], "language": "en", "authors": ["Sample Author"]}}


def query(kind="isbn"):
    return {"query_id": "q1", "query_type": kind, "isbn13": "9780306406157" if kind == "isbn" else "",
            "query_title": "Test Book", "query_author": "Author, Sample"}


def payload(total, items):
    return {"kind": "books#volumes", "totalItems": total, "items": items}


def page(total, items, filename="snapshot.json"):
    return payload(total, items), {"file": filename, "source_url": BASE}


class Response:
    def __init__(self, status, body, retry_after=None):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {} if retry_after is None else {"Retry-After": str(retry_after)}


class Session:
    def __init__(self, *responses):
        self.headers = {}
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected network call")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class TestGoogleBooks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, session, **kwargs):
        return GoogleBooksCache(root=self.root, api_key="SECRET_TEST_KEY_123", session=session,
                                delay=0, sleep=lambda _: None, **kwargs)

    def test_query_types_and_author_order(self):
        self.assertEqual(query_terms(query())[0][1], "isbn:9780306406157")
        terms = query_terms(query("title_author"))
        self.assertEqual(terms[0][1], 'intitle:"Test Book" inauthor:"Sample Author"')
        self.assertEqual(terms[1][1], 'intitle:"Test Book"')

    def test_pagination_follows_actual_item_count(self):
        client = Mock()
        client.get.side_effect = [page(5, [item("A"), item("B")], "p1.json"),
                                  page(5, [item("C"), item("D")], "p2.json"),
                                  page(5, [item("E")], "p3.json")]
        row, candidates, pages = collect_query(client, query(), page_size=2)
        self.assertEqual([p["start_index"] for p in pages], [0, 2, 4])
        self.assertEqual(row["candidate_count"], 5)
        self.assertEqual(row["stop_reason"], "reported_total_reached")

    def test_short_page_and_inflated_reported_total(self):
        client = Mock()
        client.get.side_effect = [page(449, [item("A"), item("B"), item("C")]), page(449, [])]
        row, candidates, pages = collect_query(client, query(), page_size=10)
        self.assertEqual([p["start_index"] for p in pages], [0, 3])
        self.assertEqual(row["candidate_count"], 3)
        self.assertEqual(row["stop_reason"], "empty_page")
        self.assertIn("totalItems exceeds", row["notes"])

    def test_repeated_volume_ids_are_retained_in_page_audit(self):
        client = Mock()
        client.get.side_effect = [page(4, [item("A"), item("B")]), page(4, [item("B"), item("C")])]
        row, candidates, pages = collect_query(client, query(), page_size=2)
        self.assertEqual(len(candidates), 3)
        self.assertEqual(row["raw_item_rows"], 4)
        self.assertEqual(row["duplicate_volume_occurrences"], 1)

    def test_duplicate_log_preserves_both_raw_locations_and_full_item(self):
        client = Mock()
        repeated = item("B")
        client.get.side_effect = [page(4, [item("A"), repeated], "first.json"),
                                  page(4, [repeated, item("C")], "later.json")]
        duplicates = []
        row, candidates, pages = collect_query(client, query(), page_size=2,
                                                duplicate_rows=duplicates)
        self.assertEqual(len(duplicates), 1)
        duplicate = duplicates[0]
        self.assertEqual(duplicate["volume_id"], "B")
        self.assertEqual(duplicate["reject_reason"], "duplicate_volume_within_query")
        self.assertEqual(duplicate["retained_candidate_id"], candidates[1]["candidate_id"])
        self.assertEqual(duplicate["retained_raw_file"], "first.json")
        self.assertEqual(duplicate["retained_page_start_index"], 0)
        self.assertEqual(duplicate["retained_item_position"], 2)
        self.assertEqual(duplicate["raw_file"], "later.json")
        self.assertEqual(duplicate["page_start_index"], 2)
        self.assertEqual(duplicate["item_position"], 1)
        self.assertEqual(json.loads(duplicate["raw_item_json"]), repeated)
        self.assertEqual(row["raw_item_rows"], len(candidates) + len(duplicates))

    def test_same_volume_in_different_queries_is_not_rejected(self):
        duplicates = []
        for query_id in ("q1", "q2"):
            request = dict(query(), query_id=query_id)
            client = Mock()
            client.get.return_value = page(1, [item("A")])
            row, candidates, _ = collect_query(client, request, duplicate_rows=duplicates)
            self.assertEqual(candidates[0]["candidate_id"], f"{query_id}:A")
            self.assertEqual(row["candidate_count"], 1)
        self.assertEqual(duplicates, [])

    def test_repeated_page_stops(self):
        client = Mock()
        client.get.side_effect = [page(20, [item("A")]), page(20, [item("A")])]
        row, _, _ = collect_query(client, query())
        self.assertEqual(row["stop_reason"], "repeated_page")
        self.assertEqual(client.get.call_count, 2)

    def test_page_cap_is_incomplete(self):
        client = Mock()
        client.get.return_value = page(100, [item("A")])
        row, _, _ = collect_query(client, query(), max_pages=1)
        self.assertEqual(row["status"], "capped")

    def test_title_author_fallback(self):
        client = Mock()
        client.get.side_effect = [page(0, []), page(1, [item("A")])]
        row, candidates, pages = collect_query(client, query("title_author"))
        self.assertEqual(row["status"], "candidates_found")
        self.assertEqual(candidates[0]["query_method"], "title_only_search")
        self.assertEqual(candidates[0]["identifier_match_status"], "title_review")
        self.assertEqual(len(pages), 2)

    def test_zero_results_preserved(self):
        client = Mock()
        client.get.return_value = page(0, [])
        row, candidates, _ = collect_query(client, query())
        self.assertEqual(row["status"], "not_found")
        self.assertFalse(candidates)

    def test_raw_metadata_preserved(self):
        client = Mock()
        client.get.return_value = page(1, [item("A")])
        _, rows, _ = collect_query(client, query())
        self.assertEqual(rows[0]["published_date_raw"], "2016-02")
        self.assertEqual(json.loads(rows[0]["categories_raw"]), ["Computers", "Science"])
        self.assertEqual(rows[0]["identifier_match_status"], "requested_isbn_present")

    def test_mismatch_is_not_automatic_match(self):
        client = Mock()
        client.get.return_value = page(1, [item("A", "9780201000290")])
        _, candidates, _ = collect_query(client, query())
        self.assertEqual(candidates[0]["identifier_match_status"], "returned_isbn_differs")

    def test_partial_transport_error_retains_downloaded_candidates(self):
        client = Mock()
        client.get.side_effect = [page(10, [item("A")]), FetchError("timeout")]
        result, rows, pages = collect_query(client, query())
        self.assertEqual(result["status"], "partial_error")
        self.assertEqual(len(rows), 1)

    def test_raw_snapshot_and_offline_cache_no_key_leak(self):
        session = Session(Response(200, payload(1, [item("A")])))
        client = self.client(session)
        result, meta = client.get("isbn:9780306406157", 0, 10)
        self.assertEqual(verify_manifest(self.root), 1)
        self.assertNotIn("SECRET_TEST_KEY", client.manifest.read_text())
        self.assertNotIn("key=", meta["source_url"])
        self.assertEqual(session.calls[0][1]["params"]["key"], "SECRET_TEST_KEY_123")
        offline = GoogleBooksCache(root=self.root, offline=True, session=Session())
        self.assertEqual(offline.get("isbn:9780306406157", 0, 10)[0], result)
        self.assertEqual(offline.stats["requests"], 0)

    def test_multi_page_offline_rebuild_is_identical(self):
        session = Session(Response(200, payload(3, [item("A"), item("B")])),
                          Response(200, payload(3, [item("C")])))
        live = self.client(session)
        before = collect_query(live, query(), page_size=2)
        existing = {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        offline = GoogleBooksCache(root=self.root, offline=True, session=Session())
        after = collect_query(offline, query(), page_size=2)
        self.assertEqual(before, after)
        self.assertEqual(offline.stats["requests"], 0)
        self.assertEqual(offline.stats["cache_hits"], 2)
        self.assertEqual(existing, {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_retry_429_and_integrity(self):
        session = Session(Response(429, {"error": {"message": "too many requests"}}, retry_after=1),
                          Response(200, payload(0, [])))
        client = self.client(session)
        client.get("isbn:9780306406157", 0, 10)
        self.assertEqual(client.stats["requests"], 2)
        self.assertEqual([r["cacheable"] for r in read_csv(client.manifest)], ["no", "yes"])
        self.assertEqual(verify_manifest(self.root), 2)

    def test_daily_quota_halts_without_retry(self):
        session = Session(Response(429, {"error": {"message": "Quota exceeded for Queries per day"}}))
        client = self.client(session)
        with self.assertRaises(FetchError):
            client.get("isbn:9780306406157", 0, 10)
        with self.assertRaises(FetchError):
            client.get("isbn:9780201000290", 0, 10)
        self.assertEqual(len(session.calls), 1)

    def test_timeout_redacts_credentials(self):
        session = Session(*[requests.Timeout("url=...?key=SECRET_TEST_KEY_123")] * 3)
        client = self.client(session)
        with self.assertRaises(FetchError) as exc:
            client.get("isbn:9780306406157", 0, 10)
        self.assertNotIn("SECRET_TEST_KEY_123", str(exc.exception))
        self.assertIn("[REDACTED]", str(exc.exception))

    def test_corrupted_cache_is_rejected(self):
        client = self.client(Session(Response(200, payload(0, []))))
        _, meta = client.get("isbn:9780306406157", 0, 10)
        (self.root / meta["file"]).write_text("corrupted")
        with self.assertRaises(FetchError):
            self.client(Session(), offline=True).get("isbn:9780306406157", 0, 10)
        with self.assertRaises(FetchError):
            verify_manifest(self.root)

    def test_credential_echo_never_saved(self):
        client = self.client(Session(Response(403, {"error": {"message": "SECRET_TEST_KEY_123"}})))
        with self.assertRaises(FetchError):
            client.get("isbn:9780306406157", 0, 10)
        self.assertFalse(client.manifest.exists())
        self.assertFalse(list((self.root / "data" / "raw").rglob("*.json")))

    def test_private_env_file_key(self):
        (self.root / ".env").write_text("# Private local settings\nGOOGLE_BOOKS_API_KEY=SECRET_EXAMPLE\n", encoding="utf-8-sig")
        self.assertEqual(load_api_key(self.root, environ={}), "SECRET_EXAMPLE")

    def test_environment_variable_takes_priority(self):
        (self.root / ".env").write_text("GOOGLE_BOOKS_API_KEY=local\n")
        self.assertEqual(load_api_key(self.root, environ={"GOOGLE_BOOKS_API_KEY": "override"}), "override")

    def test_missing_env_file(self):
        self.assertEqual(load_api_key(self.root, environ={}), "")

    def test_payload_validation(self):
        self.assertTrue(valid_payload({"totalItems": 0}))
        self.assertFalse(valid_payload({"error": {"code": 429}}))
        self.assertFalse(valid_payload({"totalItems": 1, "items": [{"volumeInfo": {}}]}))


if __name__ == "__main__":
    unittest.main()
