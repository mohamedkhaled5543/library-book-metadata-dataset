"""Profiling of the RAW sources (before cleaning) -> numbers for data_quality_report.md."""
import json

import numpy as np
import pandas as pd

from src.cleaning.clean_sources import EMPTY_TOKENS, YEAR_RE, parse_json_list
from src.mit_collection.isbn import is_valid_isbn13, normalize_isbn, to_isbn13


def missing_share(df: pd.DataFrame) -> pd.Series:
    return (df.isna().mean() * 100).round(1)


def disguised_missing(df: pd.DataFrame) -> pd.DataFrame:
    """Cells that LOOK filled but mean 'nothing' ('', '[]', '{}', 'nan', or 0 pages)."""
    rows = []
    for col in df.columns:
        s = df[col]
        n = (s.notna() & s.astype(str).str.strip().str.lower().isin(EMPTY_TOKENS)).sum()
        if col == "page_count_raw":
            n += (pd.to_numeric(s, errors="coerce") == 0).sum()
        if n:
            rows.append({"column": col, "disguised_missing_cells": int(n)})
    return pd.DataFrame(rows, columns=["column", "disguised_missing_cells"])


def profile(df: pd.DataFrame, key_cols=None) -> dict:
    out = {
        "rows": len(df), "columns": df.shape[1],
        "exact_duplicate_rows": int(df.duplicated().sum()),
        "key_duplicates": int(df.duplicated(key_cols).sum()) if key_cols else None,
        "missing_pct": missing_share(df),
        "disguised": disguised_missing(df),
    }
    return out


def mit_checks(raw: pd.DataFrame) -> dict:
    cells = raw.isbn13.dropna().str.split(r"\s*;\s*").explode()
    year = pd.to_numeric(raw.year, errors="coerce")
    return {
        "isbn_cells": int(raw.isbn13.notna().sum()),
        "multi_isbn_cells": int(raw.isbn13.dropna().str.contains(";").sum()),
        "isbn_failing_checkdigit": int((~cells.apply(is_valid_isbn13)).sum()),
        "year_min": float(year.min()), "year_max": float(year.max()), "year_missing": int(year.isna().sum()),
        "item_types": raw.item_type.value_counts().to_dict(),
        "books_without_isbn": int(((raw.item_type == "book") & raw.isbn13.isna()).sum()),
        "isbn_shared_by_several_rows": int(raw.isbn13.dropna().duplicated(keep=False).sum()),
        "title_with_edition_words": int(raw.title.str.contains(r"(?i)\bedition\b|\bed\.", regex=True).sum()),
    }


def api_checks(ol: pd.DataFrame, gb: pd.DataFrame) -> dict:
    pages = pd.to_numeric(gb.page_count_raw, errors="coerce")
    gb_dates = gb.published_date_raw.dropna()
    shape = np.where(gb_dates.str.fullmatch(r"\d{4}"), "year_only",
             np.where(gb_dates.str.fullmatch(r"\d{4}-\d{2}"), "year_month",
              np.where(gb_dates.str.fullmatch(r"\d{4}-\d{2}-\d{2}"), "full_date", "other")))
    ol_dates = ol.publication_date_raw.dropna()
    ol_shape = np.where(ol_dates.str.fullmatch(r"\d{4}"), "year_only",
                np.where(ol_dates.str.fullmatch(r"[A-Za-z]+ \d{4}"), "month_year_text",
                 np.where(ol_dates.str.fullmatch(r"[A-Za-z]+ \d{1,2}, \d{4}"), "full_date_text", "other")))
    return {
        "ol_records_by_level": ol.record_level.value_counts().to_dict(),
        "ol_language_shapes": ol.languages_raw.dropna().str[:2].map({"[{": "list_of_objects", '["': "list_of_codes"}).value_counts().to_dict(),
        "ol_date_shapes": pd.Series(ol_shape).value_counts().to_dict(),
        "ol_duplicate_edition_keys": int(ol.edition_key.dropna().duplicated().sum()),
        "gb_date_shapes": pd.Series(shape).value_counts().to_dict(),
        "gb_page_zero": int((pages == 0).sum()), "gb_page_missing": int(pages.isna().sum()),
        "gb_page_median_raw": float(pages.median()), "gb_page_max": float(pages.max()),
        "gb_duplicate_volume_ids": int(gb.volume_id.duplicated().sum()),
        "gb_identifier_status": gb.identifier_match_status.value_counts().to_dict(),
        "gb_languages": gb.language_raw.value_counts().to_dict(),
    }
