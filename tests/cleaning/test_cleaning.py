import numpy as np
import pandas as pd

from src.cleaning import config as C
from src.cleaning.changelog import ChangeLog
from src.cleaning.clean_sources import (blank_to_nan, decide, language_code, rough_year, validated_isbn13s)


def test_blank_to_nan_converts_hidden_missing_and_logs():
    log = ChangeLog()
    df = pd.DataFrame({"a": ["x", "", "[]", "{}", "nan", None]})
    out = blank_to_nan(df, "T", log)
    assert out.a.isna().sum() == 5 and out.a.iloc[0] == "x"
    assert log.rows[0]["rows_affected"] == 4          # None was already missing


def test_validated_isbn13s_converts_10_to_13_and_counts_invalid():
    valid, invalid = validated_isbn13s(["0262033844", "9780262033848", "0262033845", "abc"])
    assert valid == ["9780262033848"] and invalid == 2      # 10 and 13 of the same book collapse; bad check digit + "abc" = 2 invalid


def test_language_code_accepts_all_three_shapes():
    assert language_code('[{"key":"/languages/eng"}]') == "en"
    assert language_code('["eng"]') == "en"
    assert language_code("en") == "en"
    assert pd.isna(language_code(np.nan))


def test_rough_year():
    assert rough_year("March 22, 2007") == 2007 and rough_year("1983-01-01") == 1983
    assert pd.isna(rough_year(None)) and pd.isna(rough_year("n.d."))


def test_decide_rules():
    hi, lo = C.ACCEPT_THRESHOLD, C.REVIEW_THRESHOLD
    assert decide("isbn_confirmed", 0.95, False) == "accepted_isbn"
    assert decide("isbn_confirmed", 0.1, False) == "needs_review"               # ISBN fine, title conflicts -> human
    assert decide("isbn_confirmed", 0.1, False, "article") == "accepted_isbn"   # host-book ISBN
    assert decide("title_author_search", hi, True) == "accepted_title_auto"
    assert decide("title_author_search", 1.0, False) == "needs_review"          # same title, no shared author
    assert decide("title_author_search", lo, True) == "needs_review"
    assert decide("title_author_search", lo - 0.01, True) == "rejected"
    assert decide("isbn_search_unverified", 0.1, False) == "needs_review"       # never auto-rejected
