"""Person 5 uses only local interim data; nothing in data/raw, data/final or data/rejected is touched."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTERIM = ROOT / "data/interim"
TRANSFORMED = INTERIM / "transformation"
OUTPUT = INTERIM / "integration"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"

READING_ITEMS = TRANSFORMED / "reading_items_transformed.csv"
BOOKS = TRANSFORMED / "books.csv"
BOOK_AUTHORS = TRANSFORMED / "books_authors.csv"
BOOK_IDENTIFIERS = TRANSFORMED / "books_identifiers.csv"
READING_QUERY_MAP = INTERIM / "api_collection/reading_query_map.csv"
CANDIDATE_LINKS = INTERIM / "candidate_links.csv"

# Title-only matching thresholds (same numbers Person 3 used for API candidates, so the two stages agree)
AUTO_SIMILARITY = 0.90     # >= this AND author overlap -> accepted automatically (medium confidence)
REVIEW_SIMILARITY = 0.60   # >= this but not auto -> needs_review (reported, never joined)
TIE_MARGIN = 0.02          # best and runner-up (different books) closer than this -> ambiguous -> needs_review
TITLE_DISAGREE = 0.60      # ISBN match whose titles are below this similarity is flagged for a look
