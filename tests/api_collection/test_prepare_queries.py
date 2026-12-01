import unittest
from src.api_collection.prepare_queries import build_query_plan, isbn_tokens


def row(element, kind="book", isbn="", title="Sample title", author="Sample Author", year="2000", edition=""):
    return {"course_id": "C1", "element_index": str(element), "source_html": "data/raw/mit_pages/C1.html",
            "item_type": kind, "title": title, "author": author, "year": year, "edition_text": edition,
            "isbn13": isbn}


class TestQueryPreparation(unittest.TestCase):
    def test_multiple_isbns(self):
        q, m = build_query_plan([row(1, isbn="9780306406157; 9780201000290")])
        self.assertEqual(len(q), 2)
        self.assertEqual(len(m), 2)
        self.assertEqual(len({x["reading_id"] for x in m}), 1)

    def test_duplicate_isbn(self):
        q, m = build_query_plan([row(1, isbn="9780306406157"), row(2, isbn="9780306406157")])
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["reading_count"], 2)
        self.assertEqual(len(m), 2)

    def test_isbn_validation_and_conversion(self):
        self.assertEqual(isbn_tokens("0306406152; 9780306406157; invalid"),
                         (["9780306406157"], ["invalid"]))

    def test_title_only_book(self):
        q, m = build_query_plan([row(1)])
        self.assertEqual(q[0]["query_type"], "title_author")
        self.assertEqual(m[0]["status"], "book_title_author")

    def test_distinct_editions(self):
        q, _ = build_query_plan([row(1, edition="1st ed"), row(2, edition="2nd ed")])
        self.assertEqual(len(q), 2)

    def test_article_with_host_isbn(self):
        q, m = build_query_plan([row(1, kind="article", isbn="9780306406157")])
        self.assertEqual(len(q), 1)
        self.assertEqual(m[0]["status"], "host_isbn_review")

    def test_article_without_isbn_is_preserved(self):
        q, m = build_query_plan([row(1, kind="article")])
        self.assertFalse(q)
        self.assertEqual(m[0]["status"], "non_book_without_isbn")

    def test_invalid_isbn_falls_back_with_note(self):
        q, m = build_query_plan([row(1, isbn="invalid")])
        self.assertEqual(q[0]["query_type"], "title_author")
        self.assertIn("invalid", m[0]["notes"])

    def test_duplicate_id_is_rejected(self):
        with self.assertRaises(ValueError):
            build_query_plan([row(1), row(1)])

    def test_empty_title_is_preserved(self):
        q, m = build_query_plan([row(1, title="")])
        self.assertFalse(q)
        self.assertEqual(m[0]["status"], "unresolved_missing_title")


if __name__ == "__main__":
    unittest.main()
