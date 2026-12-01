import json
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from pathlib import Path

import requests

from src.api_collection.open_library import BASE, FetchError, JsonCache, author_refs, collect_query, read_csv, verify_manifest


class Response:
    def __init__(self, status, data, url, location="", headers=None):
        self.status_code = status
        self.content = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.url = url
        self.headers = dict(headers or {})
        if location:
            self.headers["Location"] = location
        self.history = []


class Session:
    def __init__(self, *results):
        self.headers = {}
        self.results = list(results)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.results:
            raise AssertionError("Unexpected network request")
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def q(kind="isbn", isbn="9780306406157"):
    return {"query_id": "q1", "query_type": kind, "isbn13": isbn if kind == "isbn" else "",
            "query_title": "Book title", "query_author": "Author, A"}


class TestOpenLibrary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, session, **kwargs):
        return JsonCache(root=self.root, session=session, delay=0, sleep=lambda _: None, **kwargs)

    def test_redirect_snapshot_and_hash(self):
        url = BASE + "/isbn/9780306406157.json"
        final = BASE + "/books/OL1M.json"
        s = Session(Response(302, b"", url, location="/books/OL1M.json"), Response(200, {"key": "/books/OL1M", "title": "Book"}, final))
        client = self.client(s)
        status, obj, meta = client.get(url, "isbn")
        self.assertEqual(status, "ok")
        self.assertEqual(len(s.calls), 2)
        self.assertEqual(meta["final_url"], final)
        self.assertEqual(json.loads(meta["redirects"])[0]["status"], 302)
        self.assertEqual(verify_manifest(self.root), 1)
        self.assertEqual((self.root / meta["file"]).read_bytes(), json.dumps(obj).encode())

    def test_offline_cache_no_network(self):
        url = BASE + "/works/OL1W.json"
        self.client(Session(Response(200, {"key": "/works/OL1W"}, url))).get(url, "works")
        session = Session()
        cached = self.client(session, offline=True)
        self.assertEqual(cached.get(url, "works")[0], "ok")
        self.assertEqual(cached.stats["cache_hits"], 1)
        self.assertFalse(session.calls)

    def test_not_found_cached(self):
        url = BASE + "/isbn/9780306406157.json"
        client = self.client(Session(Response(404, b"not found", url)))
        self.assertEqual(client.get(url, "isbn")[0], "not_found")
        self.assertEqual(self.client(Session(), offline=True).get(url, "isbn")[0], "not_found")

    def test_retry_http_429(self):
        url = BASE + "/works/OL1W.json"
        client = self.client(Session(Response(429, {"error": "slow down"}, url, headers={"Retry-After": "2"}),
                                     Response(200, {"key": "/works/OL1W"}, url)))
        self.assertEqual(client.get(url, "works")[0], "ok")
        self.assertEqual(client.stats["requests"], 2)
        rows = read_csv(client.manifest)
        self.assertEqual([r["cacheable"] for r in rows], ["no", "yes"])
        self.assertEqual(verify_manifest(self.root), 2)

    def test_same_timestamp_snapshots_have_unique_names(self):
        # Reproduce the Windows clock-resolution issue even on other platforms.
        url = BASE + "/works/OL1W.json"
        client = self.client(Session(
            Response(429, {"error": "slow down"}, url),
            Response(429, {"error": "slow down again"}, url),
            Response(200, {"key": "/works/OL1W"}, url),
        ))
        with patch("src.api_collection.open_library.datetime") as frozen_clock:
            frozen_clock.now.return_value = datetime(2026, 11, 29, tzinfo=timezone.utc)
            self.assertEqual(client.get(url, "works")[0], "ok")
        rows = read_csv(client.manifest)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r["file"] for r in rows}), 3)
        self.assertEqual(verify_manifest(self.root), 3)
        self.assertEqual([r["cacheable"] for r in rows], ["no", "no", "yes"])

    def test_timeout_retry(self):
        url = BASE + "/works/OL1W.json"
        client = self.client(Session(requests.Timeout("timeout"), Response(200, {"key": "/works/OL1W"}, url)))
        self.assertEqual(client.get(url, "works")[0], "ok")
        self.assertEqual(client.stats["requests"], 2)

    def test_reject_corrupted_cache(self):
        url = BASE + "/works/OL1W.json"
        _, _, meta = self.client(Session(Response(200, {"key": "/works/OL1W"}, url))).get(url, "works")
        (self.root / meta["file"]).write_text("corrupt")
        with self.assertRaises(FetchError):
            self.client(Session(), offline=True).get(url, "works")
        with self.assertRaises(FetchError):
            verify_manifest(self.root)

    def test_offline_miss(self):
        with self.assertRaises(FetchError):
            self.client(Session(), offline=True).get(BASE + "/works/OL1W.json", "works")

    def test_edition_work_and_author_refs(self):
        url = BASE + "/isbn/9780306406157.json"
        workurl = BASE + "/works/OL1W.json"
        edition = {"key": "/books/OL1M", "title": "A title", "isbn_13": ["9780306406157"],
                   "authors": [{"key": "/authors/OL1A"}], "works": [{"key": "/works/OL1W"}]}
        work = {"key": "/works/OL1W", "subjects": ["Subject"], "authors": [{"author": {"key": "/authors/OL2A"}}]}
        row, candidates = collect_query(self.client(Session(Response(200, edition, url), Response(200, work, workurl))), q())
        self.assertEqual(row["status"], "found")
        self.assertEqual(candidates[0]["work_key"], "/works/OL1W")
        self.assertEqual(json.loads(candidates[0]["author_keys_raw"]), ["/authors/OL1A", "/authors/OL2A"])
        self.assertEqual(json.loads(candidates[0]["subjects_raw"]), ["Subject"])

    def test_title_search_fallback_is_candidate(self):
        s = Session(Response(200, {"docs": []}, BASE + "/search.json"),
                    Response(200, {"docs": [{"key": "/works/OL1W", "title": "Book title", "author_key": ["OL1A"]}]}, BASE + "/search.json"))
        result, candidates = collect_query(self.client(s), q("title_author"))
        self.assertEqual(result["status"], "candidates_found")
        self.assertEqual(candidates[0]["record_level"], "work_search")
        self.assertEqual(candidates[0]["query_method"], "title_only_search")
        self.assertEqual(json.loads(candidates[0]["author_keys_raw"]), ["/authors/OL1A"])
        self.assertTrue(result["fallback_raw_file"])

    def test_missing_work_retains_edition(self):
        url = BASE + "/isbn/9780306406157.json"
        edition = {"key": "/books/OL1M", "title": "Book", "works": [{"key": "/works/OL1W"}]}
        row, candidates = collect_query(self.client(Session(Response(200, edition, url),
             Response(404, b"not found", BASE + "/works/OL1W.json"))), q())
        self.assertEqual(row["status"], "found")
        self.assertEqual(candidates[0]["work_status"], "not_found")

    def test_persistent_429_stops_new_requests(self):
        url = BASE + "/works/OL1W.json"
        s = Session(*[Response(429, {"error": "slow down"}, url) for _ in range(3)])
        client = self.client(s)
        with self.assertRaises(FetchError):
            client.get(url, "works")
        with self.assertRaises(FetchError):
            client.get(BASE + "/works/OL2W.json", "works")
        self.assertEqual(len(s.calls), 3)

    def test_malformed_success_is_not_cached(self):
        url = BASE + "/isbn/9780306406157.json"
        client = self.client(Session(Response(200, {"error": "temporary"}, url),
                                     Response(200, {"key": "/books/OL1M", "title": "Book"}, url)))
        self.assertEqual(client.get(url, "isbn")[0], "ok")
        self.assertEqual([r["cacheable"] for r in read_csv(client.manifest)], ["no", "yes"])

    def test_author_reference_deduplication(self):
        self.assertEqual(author_refs({"author_key": ["OL1A", "OL1A"]},
                                     {"authors": [{"author": {"key": "/authors/OL1A"}}, {"key": "/authors/OL2A"}]}),
                         ["/authors/OL1A", "/authors/OL2A"])


if __name__ == "__main__":
    unittest.main()
