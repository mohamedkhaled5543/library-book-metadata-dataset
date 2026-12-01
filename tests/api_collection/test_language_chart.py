import tempfile
import unittest
from collections import Counter
from pathlib import Path

from src.api_collection.language_chart import (
    language_set, normalize_language, category, distinct_counts, candidate_distribution,
    language_order, metric_rows, render_figure, MULTI_LABEL, dominant,
)


class TestLanguageChart(unittest.TestCase):
    def test_iso_language_aliases(self):
        self.assertEqual(normalize_language("/languages/eng"),"English")
        self.assertEqual(normalize_language("en"),"English")
        self.assertEqual(normalize_language("fre"),"French")
        self.assertEqual(normalize_language("en-US"),"English")

    def test_nested_language_json(self):
        self.assertEqual(language_set('[{"key":"/languages/eng"},{"key":"/languages/fre"}]'),{"English","French"})
        self.assertEqual(language_set('["en","eng"]'),{"English"})

    def test_unknown_and_new_codes_are_preserved(self):
        self.assertEqual(language_set("[]"),set())
        self.assertEqual(language_set("und"),set())
        self.assertEqual(normalize_language("xyz"),"Code: xyz")
        self.assertEqual(category(set()),"Unknown")

    def test_multiple_language_group(self):
        self.assertEqual(category(language_set("en;fr")),MULTI_LABEL)
        self.assertEqual(category(language_set("mul")),MULTI_LABEL)

    def test_distinct_ids_and_conflicts(self):
        rows=[{"id":"1","language":"en"},{"id":"1","language":"eng"},{"id":"2","language":""},
              {"id":"3","language":"en"},{"id":"3","language":"fr"}]
        counts, n=distinct_counts(rows,"id","language")
        self.assertEqual(n,3)
        self.assertEqual(counts,Counter({"English":1,"Unknown":1,MULTI_LABEL:1}))

    def test_missing_record_id_rejected(self):
        with self.assertRaises(ValueError):
            distinct_counts([{"id":"","language":"en"}],"id","language")

    def test_collection_dedup_and_work_exclusion(self):
        ol=[{"record_level":"edition","edition_key":"/books/OL1M","languages_raw":'["eng"]'},
            {"record_level":"edition","edition_key":"/books/OL1M","languages_raw":'["eng"]'},
            {"record_level":"work_search","edition_key":"","languages_raw":'["fra","eng"]'}]
        gb=[{"volume_id":"x","language_raw":"en"},{"volume_id":"x","language_raw":"en"},
            {"volume_id":"y","language_raw":"fr"}]
        counts, stats=candidate_distribution(ol,gb)
        self.assertEqual(counts["Open Library"],Counter({"English":1}))
        self.assertEqual(counts["Google Books"],Counter({"English":1,"French":1}))
        self.assertEqual(stats["open_library_work_search_rows_excluded"],1)
        self.assertEqual(stats["google_books_repeated_volume_occurrences"],1)

    def test_sorted_counts_and_csv_units(self):
        counts={"Open Library":Counter({"French":1,"English":5}),"Google Books":Counter({"Unknown":2,"English":4})}
        self.assertEqual(language_order(counts),["English","Unknown","French"])
        self.assertEqual(sum(r["distinct_records"] for r in metric_rows(counts)),12)
        self.assertIn("5/6",dominant(counts["Open Library"]))

    def test_plot_is_generated_from_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"chart.png"
            counts={"Open Library":Counter({"English":5,"Unknown":1}),
                    "Google Books":Counter({"English":7,"French":3,MULTI_LABEL:1})}
            frame=render_figure(counts,dest)
            self.assertTrue(dest.is_file())
            self.assertEqual(dest.read_bytes()[:8],b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int(frame["Open Library"].sum()),6)
            self.assertEqual(int(frame["Google Books"].sum()),11)


if __name__ == "__main__":
    unittest.main()
