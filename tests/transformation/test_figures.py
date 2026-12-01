import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.transformation.figures import generate_final_histogram, plot_year_histogram


class FigureTests(unittest.TestCase):
    def test_histogram_excludes_missing_invalid_and_fractional_years(self):
        frame = pd.DataFrame({
            "publication_year": ["1999", "2000", "2010", "", "2020", "2001.5"],
            "date_status": ["valid", "valid", "valid", "missing", "invalid", "valid"],
        })
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "hist.png"
            counts = plot_year_histogram(frame, destination)
            self.assertTrue(destination.is_file())
            self.assertEqual(sum(r["records"] for r in counts), 3)
            self.assertEqual([r["records"] for r in counts], [1, 1, 1])

    def test_final_histogram_generates_counts_notes_and_png(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            books = root / "books.csv"
            pd.DataFrame({"book_id": ["b1", "b2"], "publication_year": [2016, 2017]}).to_csv(books, index=False)
            result = generate_final_histogram(books, root)
            self.assertEqual(sum(r["records"] for r in result), 2)
            self.assertTrue((root / "figures/publication_year_histogram_final.png").is_file())
            self.assertTrue((root / "publication_year_histogram_final_counts.csv").is_file())
            self.assertTrue((root / "publication_year_histogram_final_notes.md").is_file())

    def test_final_histogram_rejects_duplicate_book_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            books = Path(folder) / "books.csv"
            pd.DataFrame({"book_id": ["b1", "b1"], "publication_year": [2016, 2017]}).to_csv(books, index=False)
            with self.assertRaisesRegex(ValueError, "unique book_id"):
                generate_final_histogram(books, folder)


if __name__ == "__main__":
    unittest.main()
