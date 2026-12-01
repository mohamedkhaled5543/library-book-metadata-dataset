import unittest

from src.api_collection.source_evaluation import (
    missing, missing_count, date_precision, positive_queries, percent,
    build_metrics, evaluations, render_report, metrics_table,
)


def fixture():
    records = [{"source": "MIT", "http_status": "200"},
               {"source": "Open Library", "http_status": "200"},
               {"source": "Open Library", "http_status": "404"},
               {"source": "Google Books", "http_status": "200"}]
    mit = [{"course_id": "C1", "item_type": "book", "author": "A", "title": "Book", "year": "2016",
            "edition_text": "", "isbn13": "", "review_status": "needs_review"},
           {"course_id": "C1", "item_type": "article", "author": "B", "title": "Article", "year": "",
            "edition_text": "", "isbn13": "9780306406157;9780201000290", "review_status": "auto_parsed"}]
    plan = [{"query_id": q} for q in ("q1", "q2", "q3", "q4")]
    olq = [{"query_id": q, "candidate_count": int(q in ("q1", "q2"))} for q in ("q1", "q2", "q3", "q4")]
    olc = [{"record_level":"edition","languages_raw":'[]',"subjects_raw":'["Computing"]',"author_keys_raw":'["/authors/OL1A"]',
            "publication_date_raw":"2016","first_publish_year":""},
           {"record_level":"work_search","languages_raw":'["eng"]',"subjects_raw":"","author_keys_raw":"[]",
            "publication_date_raw":"","first_publish_year":"2015"}]
    gbq = [{"query_id":q,"candidate_count":int(q in ("q2","q3")),"page_count":1,
            "duplicate_volume_occurrences":1 if q=="q2" else 0} for q in ("q1","q2","q3","q4")]
    gbc = [{"industry_identifiers_raw":"[]","categories_raw":'["Science"]',"language_raw":"en","authors_raw":'["A"]',
            "identifier_match_status":"returned_isbn_missing","published_date_raw":"2016-02"},
           {"industry_identifiers_raw":'[{"type":"ISBN_13","identifier":"9780306406157"}]',"categories_raw":"","language_raw":"",
            "authors_raw":"","identifier_match_status":"title_review","published_date_raw":"2015"}]
    pages = [{"raw_item_count":2},{"raw_item_count":1}]
    authors = [{"author_key":"/authors/OL1A","status":"found"}]
    refs = [{"author_key":"/authors/OL1A"},{"author_key":"/authors/OL1A"}]
    aux = [{"status":"line_endings_differ"}]
    return build_metrics(records,mit,plan,olq,olc,gbq,gbc,pages,authors,refs,aux)


class TestSourceEvaluation(unittest.TestCase):
    def test_missing_values_include_empty_json(self):
        for val in (None, "", "   ", "[]", "{}", "null"):
            self.assertTrue(missing(val))
        for val in ("0", "False", "en", '["eng"]'):
            self.assertFalse(missing(val))
        self.assertEqual(missing_count([{"x":"[]"},{"x":"en"},{}],"x"),2)

    def test_date_shapes_do_not_validate_calendar(self):
        self.assertEqual(date_precision("2016"),"year_shape")
        self.assertEqual(date_precision("2016-02"),"month_shape")
        self.assertEqual(date_precision("2016-02-03"),"day_shape")
        self.assertEqual(date_precision("February 2016"),"other_shape")
        self.assertEqual(date_precision(""),"missing")

    def test_coverage_is_query_based(self):
        m = fixture()
        self.assertEqual(m["cross_source_coverage"], {"unique_queries":4,"both_sources":1,"open_library_only":1,
                                                      "google_books_only":1,"neither_source":1,"at_least_one_source":3})

    def test_real_metric_logic(self):
        m = fixture()
        self.assertEqual(m["mit"]["books_missing_isbn"],1)
        self.assertEqual(m["mit"]["multiple_isbn_cells"],1)
        self.assertEqual(m["open_library"]["missing_language"],1)
        self.assertEqual(m["open_library"]["duplicate_author_lookups_avoided"],1)
        self.assertEqual(m["google_books"]["raw_item_rows"],3)
        self.assertEqual(m["google_books"]["raw_date_shape_counts"],{"month_shape":1,"year_shape":1})

    def test_three_sources_all_four_criteria(self):
        ev = evaluations(fixture())
        self.assertEqual(len(ev),3)
        for row in ev:
            for field in ("reliability","readability","cleanliness","longevity","decision","official_documentation"):
                self.assertTrue(row[field])

    def test_report_contains_decisions_and_limitations(self):
        m = fixture()
        report = render_report(m,evaluations(m))
        self.assertIn("not a validated unique book",report)
        self.assertIn("At least one API | 3/4", report)
        self.assertIn("Reliability",report)
        self.assertIn("https://openlibrary.org/about",report)
        self.assertIn("Raw date string shapes",report)

    def test_metrics_have_denominators(self):
        rows = metrics_table(fixture())
        r = next(r for r in rows if r["source"]=="Google Books" and r["metric"]=="queries_with_candidates")
        self.assertEqual((r["value"],r["denominator"]),(2,4))
        self.assertEqual(percent(3,4),"75.0%")
        self.assertEqual(percent(0,0),"N/A")


if __name__ == "__main__":
    unittest.main()
