
"""Build data/final/data_dictionary.csv from the real published tables.

Descriptions are written here; type, example and missing share are computed from the data.
If a published column has no description (or a description names a column that no longer
exists) the script stops, so the dictionary can never drift from the data.
"""
import logging

import pandas as pd

from src.settings import ROOT, load_config

log = logging.getLogger("data_dictionary")

D = {
    "books": {
        "book_id": "Published book identifier (same value as book_key).",
        "book_key": "Book identity: 'ISBN:<anchor ISBN-13>' or an own key for books without ISBN. Unique; join key for child tables.",
        "anchor_isbn13": "The one ISBN-13 that identifies this book (blank only for books without any ISBN).",
        "anchor_rule": "Rule that chose the anchor ISBN (isbn13_primary, isbn13_query_in_record, isbn13_first_of_many, query_isbn_title_only, no_isbn_own_row).",
        "isbn13_all": "All verified ISBN-13 values of the book, ';'-separated (other editions/formats/volumes stay different books).",
        "title": "Book title as published by the source.",
        "subtitle": "Subtitle when the source gives one.",
        "authors": "Author names as one string, ';'-separated, order normalized conservatively.",
        "publisher": "Publisher names as a JSON list (sources may give several spellings).",
        "language": "ISO 639-1 language code (en, es, ...); blank when the source gives none.",
        "page_count": "Number of pages (Google Books); blank when unknown.",
        "publication_year": "Publication year taken from Open Library first, then Google Books.",
        "publication_date_utc": "Publication date as ISO-8601 UTC. For year/month precision the date is a storage anchor (first day), not a claim about the day.",
        "date_precision": "Precision of the original date: year, month or day (blank when the date is missing).",
        "date_status": "valid or missing (invalid dates are logged in reports/invalid_dates.csv).",
        "edition_number": "Edition number extracted from the title text (blank when not stated or ambiguous).",
        "in_open_library": "True when an Open Library record backs this book.",
        "in_google_books": "True when a Google Books record backs this book.",
        "ol_book_id": "Source-scoped id of the Open Library record (provenance).",
        "gb_book_id": "Source-scoped id of the Google Books record (provenance).",
        "n_ol_records": "Number of Open Library candidate records merged into this book.",
        "n_gb_records": "Number of Google Books candidate records merged into this book (duplicate listings are logged in the merge log).",
        "cross_source_basis": "How the two sources were joined: isbn13_verified or title_only_via_query (medium confidence); blank for one-source books.",
        "cross_source_title_similarity": "Normalized title similarity between the two source records (0-1).",
        "year_conflict": "True when Open Library and Google Books give different publication years (edition vs first publication).",
        "source_status": "both, open_library_only or google_books_only.",
    },
    "books_authors": {
        "book_key": "Foreign key to books.book_key.",
        "author_position": "Order of the author within the book (1 = first).",
        "author_name": "Author name (family-name order normalized when unambiguous).",
        "name_status": "as_given or ambiguous_name_order (kept for review, never guessed).",
        "source": "Source that supplied the name: Open Library or Google Books.",
    },
    "books_categories": {
        "book_key": "Foreign key to books.book_key.",
        "category_type": "subject (Open Library subjects) or category (Google Books categories).",
        "category": "Subject or category label as published (labels can be in other languages).",
        "source": "Source that supplied the label.",
    },
    "course_book_links": {
        "course_id": "MIT OpenCourseWare course id and term.",
        "book_key": "Foreign key to books.book_key.",
        "course_title": "Course title.",
        "n_reading_items": "Number of reading-list items of the course that point to the book.",
        "reading_ids": "Reading item ids behind the link, ';'-separated.",
        "match_methods": "Methods used for those items (isbn13_anchor or title_author_auto).",
        "weakest_confidence": "Lowest confidence among the items: high (ISBN) or medium (title and author).",
        "title": "Book title (copied from books for readability).",
        "authors": "Book authors (copied from books).",
        "publication_year": "Book publication year (copied from books).",
        "date_precision": "Date precision of the book (copied from books).",
        "date_status": "Date status of the book (copied from books).",
        "source_status": "Source coverage of the book (copied from books).",
    },
    "reading_book_links": {
        "reading_id": "Reading item id: <course_id>:<element index>.",
        "course_id": "Course the item belongs to.",
        "reading_title": "Title parsed from the reading list.",
        "book_key": "Foreign key to books.book_key.",
        "match_method": "isbn13_anchor (verified ISBN-13 equals the anchor) or title_author_auto (no usable ISBN).",
        "matched_isbn13": "The ISBN-13 that produced the match (blank for title matches).",
        "confidence": "high for ISBN matches, medium for title-only matches.",
        "title_similarity": "Similarity between the reading title and the book title (0-1).",
        "title_check": "ok when the title check passed.",
        "year_agrees": "Whether reading-list year equals book year (only evaluated for title matches).",
        "in_api_query_results": "True when the book was also returned by the API search for that reading item (independent cross-check).",
        "reading_year": "Year written in the reading list (blank when missing).",
        "book_year": "Publication year of the matched book.",
    },
    "mit_reading_items": {
        "course_id": "MIT OpenCourseWare course id and term (foreign key to course_book_links.course_id).",
        "course_title": "Course title.",
        "source_url": "URL of the OCW readings page the item was scraped from.",
        "source_html": "Path of the saved raw HTML snapshot in data/raw/mit_pages/ (provenance).",
        "element_index": "Position of the item on the readings page; reading_id = <course_id>:<element_index>.",
        "author": "Authors as written in the citation (name order not normalized).",
        "title": "Title parsed from the citation.",
        "edition_text": "Edition text found in the citation (for example '3rd ed'); blank when not stated.",
        "year": "Publication year written in the citation; blank when missing.",
        "isbn_raw": "ISBN exactly as written in the citation (hyphens and ISBN-10 kept).",
        "isbn13": "Verified ISBN-13 (ISBN-10 converted; several ISBNs are ';'-separated); blank when none.",
        "item_type": "book or article.",
        "original_citation": "Full citation text as scraped, kept for traceability.",
        "citation_text": "Citation text after removing page chrome such as 'Buy at MIT Press'.",
        "review_status": "auto_parsed or manually reviewed (see reports/mit_manual_review.csv).",
        "review_notes": "Reviewer note for manually checked items; blank otherwise.",
    },
}


def build(cfg=None):
    cfg = cfg or load_config()
    final = ROOT / cfg["paths"]["final"]
    rows = []
    for table, cols in D.items():
        df = pd.read_csv(final / f"{table}.csv", dtype=str, encoding="utf-8-sig").fillna("")
        actual, described = list(df.columns), list(cols)
        undocumented = [c for c in actual if c not in cols]
        stale = [c for c in described if c not in actual]
        if undocumented or stale:
            raise SystemExit(f"{table}: undocumented columns {undocumented}, stale descriptions {stale}")
        for c in actual:
            col = df[c]
            non_empty = col[col != ""]
            numeric = pd.to_numeric(non_empty, errors="coerce").notna().all() and len(non_empty) > 0 and "isbn" not in c  # ISBNs are identifiers, not numbers
            rows.append({
                "table": table, "column": c,
                "type": "number" if numeric else "text",
                "description": cols[c],
                "example": non_empty.iloc[0] if len(non_empty) else "",
                "missing_share": round((col == "").mean(), 3),
            })
    out = pd.DataFrame(rows)
    out.to_csv(final / "data_dictionary.csv", index=False, encoding="utf-8-sig")
    log.info("wrote %s/data_dictionary.csv (%d columns documented)", cfg["paths"]["final"], len(out))
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build()
    