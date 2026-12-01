"""Member 4 uses only local cleaned data; nothing in data/raw is written."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTERIM = ROOT / "data/interim"
OUTPUT = INTERIM / "transformation"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
MIT = INTERIM / "mit_reading_items_clean.csv"
OPEN_LIBRARY = INTERIM / "open_library_clean.csv"
GOOGLE_BOOKS = INTERIM / "google_books_clean.csv"
AUTHOR_LINKS = INTERIM / "api_collection/open_library_candidate_authors.csv"
MIN_YEAR = 1450
