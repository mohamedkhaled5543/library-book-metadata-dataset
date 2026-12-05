
"""Build the published tables in data/final/ from integration and transformation outputs."""

import logging
import pandas as pd

from src.settings import ROOT, load_config

log = logging.getLogger("publish_final")


def _read(path):
    return pd.read_csv(
        ROOT / path,
        dtype=str,
        encoding="utf-8-sig"
    ).fillna("")


def _write(df, path):
    out = ROOT / path
    out.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(
        out,
        index=False,
        encoding="utf-8-sig"
    )

    log.info("wrote %s (%d rows)", path, len(df))


def build_final(cfg=None):
    cfg = cfg or load_config()

    interim = cfg["paths"]["interim"]
    final = cfg["paths"]["final"]
    reports = cfg["paths"]["reports"]

    # Read integrated books and merge log
    books = _read(
        f"{interim}/integration/books_integrated.csv"
    )

    merge_log = _read(
        f"{interim}/integration/book_record_merge_log.csv"
    )

    # Keep only representative records
    rep = merge_log.loc[
        merge_log["role"] == "representative",
        ["book_id", "book_key"]
    ]

    # Build final authors table
    authors = _read(
        f"{interim}/transformation/books_authors.csv"
    ).merge(rep, on="book_id", how="inner")

    authors["author_name_key"] = (
        authors["author_name"].str.lower().str.strip()
    )

    authors = (
        authors.sort_values(
            ["book_key", "source", "author_position"]
        )
        .drop_duplicates(
            ["book_key", "author_name_key"]
        )
    )

    authors["author_position"] = (
        authors.groupby("book_key").cumcount() + 1
    )

    authors = authors[
        [
            "book_key",
            "author_position",
            "author_name",
            "name_status",
            "source"
        ]
    ]

    # Build final categories table
    cats = _read(
        f"{interim}/transformation/books_categories.csv"
    ).merge(rep, on="book_id", how="inner")

    cats["category_key"] = (
        cats["category"].str.lower().str.strip()
    )

    cats = (
        cats.sort_values(
            ["book_key", "source", "category_position"]
        )
        .drop_duplicates(
            ["book_key", "category_type", "category_key"]
        )
    )

    cats = cats[
        [
            "book_key",
            "category_type",
            "category",
            "source"
        ]
    ]

    # Add book_id to the published books table
    books.insert(0, "book_id", books["book_key"])

 

    # Write final tables
    _write(books, f"{final}/books.csv")
    _write(authors, f"{final}/books_authors.csv")
    _write(cats, f"{final}/books_categories.csv")

    _write(
        _read(f"{interim}/integration/course_book_links.csv"),
        f"{final}/course_book_links.csv"
    )

    _write(
        _read(f"{interim}/integration/reading_book_links.csv"),
        f"{final}/reading_book_links.csv"
    )

    _write(
        _read(f"{interim}/integration/unresolved_items.csv"),
        f"{reports}/unresolved_titles.csv"
    )

    return {
        "books": len(books),
        "books_authors": len(authors),
        "books_categories": len(cats)
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(build_final())
