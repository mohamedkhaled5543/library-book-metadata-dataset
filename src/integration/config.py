"""Person 5 uses only local interim data; nothing in data/raw, data/final or data/rejected is touched.

Matching thresholds come from config.yaml (the same file Person 3's cleaning stage uses), so a change there moves
both stages together:
    cleaning.fuzzy_title_threshold  -> AUTO_SIMILARITY   (auto-accept at or above, with author overlap)
    cleaning.review_threshold       -> REVIEW_SIMILARITY (below this: no candidate)
    integration.tie_margin          -> TIE_MARGIN        (optional, default 0.02)
    integration.title_disagree      -> TITLE_DISAGREE    (optional, default 0.60)
If a key (or the file) is missing the documented default is used, so the stage still runs offline.
"""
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

DEFAULTS = {"auto": 0.90, "review": 0.60, "tie_margin": 0.02, "title_disagree": 0.60}


def _load() -> dict:
    try:
        from src.settings import load_config
        return load_config() or {}
    except Exception:          # no yaml / no file: fall back to documented defaults
        return {}


def _value(section: str, key: str, default: float) -> float:
    try:
        return float(_load().get(section, {}).get(key, default))
    except (TypeError, ValueError):
        return default


AUTO_SIMILARITY = _value("cleaning", "fuzzy_title_threshold", DEFAULTS["auto"])
REVIEW_SIMILARITY = _value("cleaning", "review_threshold", DEFAULTS["review"])
TIE_MARGIN = _value("integration", "tie_margin", DEFAULTS["tie_margin"])
TITLE_DISAGREE = _value("integration", "title_disagree", DEFAULTS["title_disagree"])
assert 0 <= REVIEW_SIMILARITY <= AUTO_SIMILARITY <= 1, "config.yaml thresholds must satisfy 0 <= review <= auto <= 1"
