import unittest
from datetime import date

from src.transformation.dates import parse_publication_date

AS_OF = date(2026, 12, 1)

class DateTests(unittest.TestCase):
    def parse(self, value):
        return parse_publication_date(value, as_of=AS_OF)

    def test_year_only(self):
        r = self.parse("2016")
        self.assertEqual((r.date_utc, r.precision, r.year), ("2016-01-01T00:00:00Z", "year", 2016))

    def test_iso_month(self):
        r = self.parse("2016-02")
        self.assertEqual((r.date_utc, r.precision), ("2016-02-01T00:00:00Z", "month"))

    def test_text_month(self):
        r = self.parse("February 2016")
        self.assertEqual((r.date_utc, r.precision), ("2016-02-01T00:00:00Z", "month"))

    def test_full_date_leap_year(self):
        self.assertEqual(self.parse("2016-02-29").precision, "day")

    def test_english_full_date(self):
        self.assertEqual(self.parse("Dec 24, 1968").date_utc, "1968-12-24T00:00:00Z")

    def test_day_month_name_year(self):
        r = self.parse("24 Dec 1968")
        self.assertEqual((r.date_utc, r.precision), ("1968-12-24T00:00:00Z", "day"))
        self.assertEqual(self.parse("30 February 2016").status, "invalid")

    def test_invalid_dates(self):
        for value in ("2015-02-29", "2016-13", "2016-04-31", "February 30, 2016", "Fakemonth 2016", "2016-00"):
            with self.subTest(value=value):
                r = self.parse(value)
                self.assertEqual(r.status, "invalid")
                self.assertTrue(r.reason)
                self.assertEqual(r.date_utc, "")
                self.assertIsNone(r.year)

    def test_ambiguous_formats_are_not_guessed(self):
        for value in ("02/03/2016", "Spring 2016", "2016/2017", "circa 1950"):
            self.assertEqual(self.parse(value).status, "invalid")

    def test_missing(self):
        for value in ("", "   ", None, "nan"):
            self.assertEqual(self.parse(value).status, "missing")

    def test_year_range_and_future(self):
        for value in ("1449", "2027", "2026-12-02"):
            self.assertEqual(self.parse(value).status, "invalid")
        self.assertEqual(self.parse("2026-12").status, "valid")

    def test_precision_consistent(self):
        self.assertEqual(self.parse("2016-01-01").precision, "day")
        self.assertEqual(self.parse("2016-01").precision, "month")
        self.assertEqual(self.parse("2016").precision, "year")


if __name__ == "__main__":
    unittest.main()
