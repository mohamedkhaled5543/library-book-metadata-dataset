import unittest

import pandas as pd

from src.integration import merge as m


def book(book_id, source, isbn=None, title="Algorithms", decision="accepted_isbn", query="isbn13:1", year="2000", primary=None, dup=None):
    return {"book_id": book_id, "source": source, "title": title, "decision": decision, "query_ids": query, "query_id": query,
            "query_isbn13": "", "isbn13_primary": primary if primary is not None else (isbn or ""), "publication_year": year,
            "possible_duplicate_group": dup, "publisher": "", "language": "en", "page_count": "", "subtitle": "",
            "publication_date_utc": "", "date_precision": "year", "date_status": "valid", "edition_number": "",
            "availability_raw": "", "query_isbn13": ""}


AUTHORS = pd.DataFrame({"book_id": ["OL:1"], "author_position": ["1"], "author_name": ["Donald Knuth"]})


def run_a(rows, isbns):
    return m.merge_open_library_google(pd.DataFrame(rows), AUTHORS, isbns)


class MergeATests(unittest.TestCase):
    def test_duplicate_google_listings_collapse_to_one_row(self):
        rows = [book("OL:1", "Open Library", "9780000000001"),
                book("GB:a", "Google Books", "9780000000001"),
                book("GB:b", "Google Books", "9780000000001", dup="1")]
        isbns = {"OL:1": ["9780000000001"], "GB:a": ["9780000000001"], "GB:b": ["9780000000001"]}
        integrated, log, audit = run_a(rows, isbns)
        self.assertEqual(len(integrated), 1)
        self.assertEqual(audit["matched"], 1)
        self.assertEqual(len(log), 3)
        self.assertEqual(log.set_index("book_id").loc["GB:b", "role"], "merged_duplicate")

    def test_shared_secondary_isbn_does_not_chain_books(self):
        rows = [book("OL:1", "Open Library", "9780000000001", primary="9780000000001"),
                book("OL:2", "Open Library", "9780000000002", primary="9780000000002")]
        isbns = {"OL:1": ["9780000000001", "9780000000099"], "OL:2": ["9780000000002", "9780000000099"]}
        integrated, _, _ = run_a(rows, isbns)
        self.assertEqual(len(integrated), 2)

    def test_one_source_only_counts(self):
        rows = [book("OL:1", "Open Library", "9780000000001"), book("GB:1", "Google Books", "9780000000002")]
        isbns = {"OL:1": ["9780000000001"], "GB:1": ["9780000000002"]}
        _, _, audit = run_a(rows, isbns)
        self.assertEqual((audit["matched"], audit["left_only"], audit["right_only"], audit["result_rows"]), (0, 1, 1, 2))

    def test_isbnless_record_attached_only_when_unique(self):
        rows = [book("OL:1", "Open Library", "9780000000001", title="Data Structures", query="text:q"),
                book("GB:x", "Google Books", None, title="Data Structures", query="text:q")]
        isbns = {"OL:1": ["9780000000001"]}
        integrated, _, _ = run_a(rows, isbns)
        self.assertEqual(len(integrated), 1)
        rows.append(book("OL:2", "Open Library", "9780000000002", title="Data Structures", query="text:q"))
        isbns["OL:2"] = ["9780000000002"]
        integrated, _, _ = run_a(rows, isbns)
        self.assertEqual(len(integrated), 3)   # ambiguous -> stays its own row


class ConfidenceTests(unittest.TestCase):
    def test_query_only_isbn_is_not_verified_and_joins_book_that_lists_it(self):
        rows = [book("OL:1", "Open Library", None, primary="9780000000001", query="isbn13:9780000000001|isbn13:9780000000002"),
                book("GB:1", "Google Books", None, primary="", query="isbn13:9780000000002", decision="accepted_title_auto")]
        rows[0]["query_isbn13"] = "9780000000001"
        rows[1]["query_isbn13"] = "9780000000002"
        isbns = {"OL:1": ["9780000000001", "9780000000002"]}
        integrated, _, _ = run_a(rows, isbns)
        self.assertEqual(len(integrated), 1)
        self.assertEqual(integrated.iloc[0]["cross_source_basis"], "title_only_via_query")

    def test_unverified_anchor_links_as_medium(self):
        rows = [book("GB:1", "Google Books", None, primary="", query="isbn13:9780000000005", decision="accepted_title_auto")]
        rows[0]["query_isbn13"] = "9780000000005"
        integrated, _, _ = run_a(rows, {})
        self.assertEqual(str(integrated.iloc[0]["anchor_verified"]), "False")
        items = items_df([{"reading_id": "r1", "title": "x", "isbn13_all": "9780000000005", "isbn13": "9780000000005"}])
        links, _, _ = m.link_reading_items(items, integrated)
        self.assertEqual((links.iloc[0]["match_method"], links.iloc[0]["confidence"]), ("isbn13_query_title_only", "medium"))

    def test_availability_is_carried_per_source(self):
        rows = [book("OL:1", "Open Library", "9780000000001"), book("GB:1", "Google Books", "9780000000001")]
        rows[0]["availability_raw"] = '{"ocaid":"x"}'
        rows[1]["availability_raw"] = '{"accessInfo":{}}'
        integrated, _, _ = run_a(rows, {"OL:1": ["9780000000001"], "GB:1": ["9780000000001"]})
        self.assertEqual(integrated.iloc[0]["ol_availability_raw"], '{"ocaid":"x"}')
        self.assertEqual(integrated.iloc[0]["gb_availability_raw"], '{"accessInfo":{}}')

    def test_thresholds_come_from_config(self):
        from src.integration import config
        self.assertTrue(0 <= config.REVIEW_SIMILARITY <= config.AUTO_SIMILARITY <= 1)


def items_df(rows):
    base = {"course_id": "c", "course_title": "C", "author": "Donald Knuth", "year": "", "isbn_is_host_publication": "False",
            "status": "book_isbn", "item_type": "book"}
    return pd.DataFrame([{**base, **r} for r in rows])


def integrated_df(rows):
    base = {"authors": "Donald Knuth", "publication_year": "2000", "date_precision": "year", "date_status": "valid",
            "source_status": "both", "anchor_verified": "True"}
    out = pd.DataFrame([{**base, **r} for r in rows])
    out["anchor_isbn13"] = out["book_key"].str.replace("ISBN:", "", regex=False)
    return out


class MergeBTests(unittest.TestCase):
    def setUp(self):
        self.books = integrated_df([
            {"book_key": "ISBN:9780000000001", "title": "The Art of Computer Programming", "isbn13_all": "9780000000001"},
            {"book_key": "ISBN:9780000000002", "title": "Graph Theory", "isbn13_all": "9780000000002;9780000000003"},
        ])

    def test_isbn_match_and_no_fanout(self):
        items = items_df([{"reading_id": "r1", "title": "TAOCP", "isbn13_all": "9780000000001", "isbn13": "9780000000001"}])
        links, unresolved, audit = m.link_reading_items(items, self.books)
        self.assertEqual(len(links), 1)
        self.assertEqual(links.iloc[0]["match_method"], "isbn13_anchor")
        self.assertEqual(audit["left_only"], 0)

    def test_secondary_isbn_matches_as_secondary(self):
        items = items_df([{"reading_id": "r1", "title": "Graph Theory", "isbn13_all": "9780000000003", "isbn13": "9780000000003"}])
        links, _, _ = m.link_reading_items(items, self.books)
        self.assertEqual(links.iloc[0]["match_method"], "isbn13_secondary")

    def test_host_isbn_article_is_not_matched(self):
        items = items_df([{"reading_id": "r1", "title": "A paper", "item_type": "article", "isbn13_all": "9780000000001",
                           "isbn13": "9780000000001", "isbn_is_host_publication": "True", "status": "host_isbn_review"}])
        links, unresolved, _ = m.link_reading_items(items, self.books)
        self.assertEqual(len(links), 0)
        self.assertEqual(unresolved.iloc[0]["reason"], "host_isbn_not_the_item")

    def test_article_without_isbn_is_unresolved(self):
        items = items_df([{"reading_id": "r1", "title": "Graph Theory", "item_type": "article", "isbn13_all": "", "isbn13": "",
                           "status": "non_book_without_isbn"}])
        links, unresolved, _ = m.link_reading_items(items, self.books)
        self.assertEqual((len(links), unresolved.iloc[0]["reason"]), (0, "non_book_no_isbn"))

    def test_title_fallback_auto_and_tie(self):
        items = items_df([{"reading_id": "r1", "title": "The Art of Computer Programming", "isbn13_all": "", "isbn13": "",
                           "status": "book_title_author"}])
        links, _, _ = m.link_reading_items(items, self.books)
        self.assertEqual(links.iloc[0]["match_method"], "title_author_auto")
        self.assertEqual(links.iloc[0]["confidence"], "medium")
        twin = integrated_df([{"book_key": "ISBN:9780000000009", "title": "The Art of Computer Programming", "isbn13_all": "9780000000009"}])
        both = pd.concat([self.books, twin], ignore_index=True)
        links, unresolved, _ = m.link_reading_items(items, both)
        self.assertEqual(len(links), 0)                       # two editions, same evidence -> not joined
        self.assertEqual(unresolved.iloc[0]["reason"], "title_only_needs_review")

    def test_year_breaks_edition_tie(self):
        twin = integrated_df([{"book_key": "ISBN:9780000000009", "title": "The Art of Computer Programming",
                               "isbn13_all": "9780000000009", "publication_year": "1997"}])
        both = pd.concat([self.books, twin], ignore_index=True)
        items = items_df([{"reading_id": "r1", "title": "The Art of Computer Programming", "year": "1997",
                           "isbn13_all": "", "isbn13": "", "status": "book_title_author"}])
        links, _, _ = m.link_reading_items(items, both)
        self.assertEqual(links.iloc[0]["book_key"], "ISBN:9780000000009")

    def test_course_book_links_are_unique_per_pair(self):
        items = items_df([{"reading_id": "r1", "title": "x", "isbn13_all": "9780000000001", "isbn13": "9780000000001"},
                          {"reading_id": "r2", "title": "x", "isbn13_all": "9780000000001", "isbn13": "9780000000001"}])
        links, _, _ = m.link_reading_items(items, self.books)
        courses = m.course_book_links(links, self.books, items)
        self.assertEqual(len(courses), 1)
        self.assertEqual(courses.iloc[0]["n_reading_items"], 2)


if __name__ == "__main__":
    unittest.main()
