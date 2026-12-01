"""Paths and thresholds for Member 3 (profiling & cleaning). Edit values here only."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ---- inputs (produced by Member 1 and Member 2) --------------------------------
MIT_PARSED = ROOT / "data" / "final" / "mit_reading_items.csv"
OL_CANDIDATES = ROOT / "data" / "interim" / "api_collection" / "open_library_candidates.csv"
OL_CAND_AUTHORS = ROOT / "data" / "interim" / "api_collection" / "open_library_candidate_authors.csv"
GB_CANDIDATES = ROOT / "data" / "interim" / "api_collection" / "google_books_candidates.csv"
QUERY_PLAN = ROOT / "data" / "interim" / "api_collection" / "query_plan.csv"
READING_QUERY_MAP = ROOT / "data" / "interim" / "api_collection" / "reading_query_map.csv"

# ---- outputs ---------------------------------------------------------------------
INTERIM = ROOT / "data" / "interim"
REJECTED = ROOT / "data" / "rejected"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"

MIT_CLEAN = INTERIM / "mit_reading_items_clean.csv"
OL_CLEAN = INTERIM / "open_library_clean.csv"
GB_CLEAN = INTERIM / "google_books_clean.csv"
CANDIDATE_LINKS = INTERIM / "candidate_links.csv"
MATCH_REVIEW = REPORTS / "match_review.csv"
CHANGELOG = REPORTS / "cleaning_changelog.csv"
QUALITY_REPORT = REPORTS / "data_quality_report.md"
MISSING_POLICY = REPORTS / "missing_value_policy.md"
CLEANING_SUMMARY = REPORTS / "cleaning_summary.json"
VIZ_NOTES = REPORTS / "cleaning_visualization_notes.md"

# ---- thresholds (documented in the README "key cleaning decisions") ----------------
ACCEPT_THRESHOLD = 0.90   # title similarity >= this AND author overlap  -> auto accepted
REVIEW_THRESHOLD = 0.60   # between REVIEW and ACCEPT (or no author overlap) -> human review
                          # below REVIEW_THRESHOLD -> rejected (low_title_similarity)
MIN_BOOK_YEAR = 1450      # Gutenberg; earlier years are impossible for a printed book
MAX_PAGE_COUNT = 5000     # larger values are treated as implausible
