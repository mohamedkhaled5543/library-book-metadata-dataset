
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from src.api_collection import open_library as ol
from src.api_collection import google_books as gb

URL = "https://www.googleapis.com/books/v1/volumes?q=test"


def response(status, data, url=URL):
    result = requests.Response()
    result.status_code = status
    result.url = url
    result._content = json.dumps(data).encode("utf-8")
    return result


class TestAPIBehavior(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        for p in [
            patch.object(ol, "RAW", Path(folder.name)),
            patch.object(ol.time, "sleep"),
            patch.object(ol.requests, "get"),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def test_timeout_retry(self):
        ol.requests.get.side_effect = [
            requests.exceptions.Timeout(),
            response(200, {"totalItems": 0})
        ]

        _, _, status = ol.fetch(
            URL, "volumes_search", {}, False, "test-key"
        )

        self.assertEqual(status, "ok")
        self.assertEqual(ol.requests.get.call_count, 2)
        self.assertEqual(
            ol.requests.get.call_args.kwargs["timeout"], 30
        )

    def test_rate_limit_retry(self):
        limited = response(429, {"error": "rate limited"})
        limited.headers["Retry-After"] = "3"

        ol.requests.get.side_effect = [
            limited,
            response(200, {"totalItems": 0})
        ]

        _, _, status = ol.fetch(
            URL, "volumes_search", {}, False, "test-key"
        )

        self.assertEqual(status, "ok")
        self.assertEqual(ol.requests.get.call_count, 2)
        ol.time.sleep.assert_any_call(3)

    def test_404_cache(self):
        url = "https://openlibrary.org/isbn/9780262529624.json"

        ol.requests.get.return_value = response(
            404, {"error": "not found"}, url
        )

        cache = {}

        _, _, status1 = ol.fetch(
            url, "isbn", cache, False
        )

        _, _, status2 = ol.fetch(
            url, "isbn", cache, True
        )

        self.assertEqual(status1, "not_found")
        self.assertEqual(status2, "not_found")
        self.assertEqual(ol.requests.get.call_count, 1)

    def test_offline_cache_miss(self):
        with self.assertRaisesRegex(ValueError, "Offline cache miss"):
            ol.fetch(URL, "volumes_search", {}, True)

        ol.requests.get.assert_not_called()

    def test_pagination_with_duplicate_page(self):
        query = {
            "query_id": "test",
            "isbn13": "9780262033848",
            "query_title": "",
            "query_author": ""
        }

        book_a = {
            "id": "A",
            "volumeInfo": {"title": "Book A"}
        }

        book_b = {
            "id": "B",
            "volumeInfo": {"title": "Book B"}
        }

        fake_pages = [
            ({"totalItems": 3, "items": [book_a]}, "page1.json"),
            ({"totalItems": 3, "items": [book_a]}, "page2.json"),
            ({"totalItems": 3, "items": [book_b]}, "page3.json")
        ]

        duplicates = []

        with patch.object(
            gb, "get_page", side_effect=fake_pages
        ) as get_page:

            books, pages = gb.collect(
                query, {}, True, "", duplicates, 10
            )

        self.assertEqual(pages, 3)
        self.assertEqual(get_page.call_count, 3)

        self.assertEqual(
            [b["volume_id"] for b in books], ["A", "B"]
        )

        self.assertEqual(len(duplicates), 1)

        self.assertEqual(
            duplicates[0]["reject_reason"],
            "duplicate_volume_within_query"
        )


if __name__ == "__main__":
    unittest.main()
