"""Member 4: python -m src.transformation.run_transformation (offline).

Candidate-level book IDs are scoped to their source. MIT remains a reading list;
no cross-source matching or deduplication is performed here.
"""
import argparse
import csv
import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from src.mit_collection.isbn import is_valid_isbn10, is_valid_isbn13, normalize_isbn, to_isbn13
from src.transformation import config as C
from src.transformation.dates import parse_publication_date
from src.transformation.figures import plot_year_histogram
from src.transformation.text import clean_text, extract_edition, normalize_author, normalize_mit_citation_authors

BOOK_FIELDS = [
    "book_id", "source", "candidate_id", "source_record_id", "record_level",
    "query_id", "query_ids", "query_isbn13", "title", "subtitle", "title_key",
    "edition_number", "edition_evidence", "edition_status",
    "publication_date_raw", "first_publish_year_raw", "date_basis", "publication_date_utc",
    "date_precision", "publication_year", "date_status",
    "publisher", "language", "page_count", "isbn13_all", "isbn13_primary",
    "work_key", "edition_key", "volume_id", "match_basis", "decision",
    "title_similarity", "author_overlap", "query_isbn_in_candidate", "possible_duplicate_group",
    "author_count", "category_count", "identifier_count", "primary_raw_file", "work_raw_file",
    "identifier_match_status", "query_method", "source_item_position", "source_page_start_index",
    "availability_raw", "print_type"
]
AUTHOR_FIELDS = ["book_id", "source", "author_position", "author_key", "author_name_raw",
                 "author_name", "name_status", "author_status", "author_raw_file"]
CATEGORY_FIELDS = ["book_id", "source", "category_position", "category_type", "category_raw", "category"]
ID_FIELDS = ["book_id", "source", "identifier_position", "identifier_type", "identifier_raw",
             "normalized_identifier", "isbn13", "identifier_status"]
DATE_FIELDS = ["source", "record_id", "field", "raw_value", "reason"]
ISSUE_FIELDS = ["source", "record_id", "field", "raw_value", "reason"]


def read_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        return reader.fieldnames or [], list(reader)


def write_rows(path, fields, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def issue(issues, source, record_id, field, value, reason):
    issues.append(dict(source=source, record_id=record_id, field=field, raw_value=value, reason=reason))


def parse_list(value, source, record_id, field, issues):
    if not value or value.casefold() in {"nan", "none", "null"}:
        return []
    try:
        rows = json.loads(value)
    except (TypeError, ValueError):
        issue(issues, source, record_id, field, value, "invalid_json_list")
        return []
    if not isinstance(rows, list):
        issue(issues, source, record_id, field, value, "expected_json_list")
        return []
    return rows


def parse_date_fields(value, basis, source, record_id, invalid_dates, as_of):
    result = parse_publication_date(value, as_of=as_of, min_year=C.MIN_YEAR)
    if result.status == "invalid":
        issue(invalid_dates, source, record_id, basis, value, result.reason)
    return {
        "date_basis": basis if result.status != "missing" else "",
        "publication_date_utc": result.date_utc,
        "date_precision": result.precision,
        "publication_year": result.year if result.year is not None else "",
        "date_status": result.status,
    }


def identifier_row(book_id, source, pos, kind, value):
    raw = str(value or "")
    norm = normalize_isbn(raw) if kind in {"ISBN_10", "ISBN_13"} else clean_text(raw)
    checked = (is_valid_isbn10(norm) if kind == "ISBN_10" else is_valid_isbn13(norm)
               if kind == "ISBN_13" else None)
    status = ("valid_isbn" if checked else "invalid_isbn") if checked is not None else (
        "not_isbn" if norm else "missing")
    return dict(book_id=book_id, source=source, identifier_position=pos, identifier_type=kind,
                identifier_raw=raw, normalized_identifier=norm,
                isbn13=to_isbn13(norm) if checked else "", identifier_status=status)


def transform_identifiers(row, source, book_id, issues):
    pairs = []
    if source == "Open Library":
        for kind, field in (("ISBN_10", "isbn10_raw"), ("ISBN_13", "isbn13_raw")):
            for val in parse_list(row[field], source, book_id, field, issues):
                if not isinstance(val, str):
                    issue(issues, source, book_id, field, str(val), "non_string_identifier")
                    continue
                pairs.append((kind, val))
    else:
        for val in parse_list(row["industry_identifiers_raw"], source, book_id, "industry_identifiers_raw", issues):
            if not isinstance(val, dict) or not isinstance(val.get("identifier"), str):
                issue(issues, source, book_id, "industry_identifiers_raw", str(val), "invalid_identifier_entry")
                continue
            pairs.append((str(val.get("type") or "UNKNOWN"), val["identifier"]))
    return [identifier_row(book_id, source, i, kind, value)
            for i, (kind, value) in enumerate(pairs, 1)]


def transform_authors(row, source, book_id, lookup, issues):
    if source == "Open Library":
        keys = parse_list(row["author_keys_raw"], source, book_id, "author_keys_raw", issues)
        entries = []
        for key in keys:
            if not isinstance(key, str):
                issue(issues, source, book_id, "author_keys_raw", str(key), "invalid_author_key")
                continue
            link = lookup.get((row["candidate_id"], key), {})
            if not link:
                issue(issues, source, book_id, "author_keys_raw", key, "author_link_not_found")
            entries.append((key, link.get("author_name", ""), link.get("author_status", "unresolved"),
                            link.get("author_raw_file", "")))
    else:
        entries = []
        for val in parse_list(row["authors_raw"], source, book_id, "authors_raw", issues):
            if isinstance(val, str):
                entries.append(("", val, "provided", ""))
            else:
                issue(issues, source, book_id, "authors_raw", str(val), "non_string_author")
    result = []
    for i, (key, raw, status, raw_file) in enumerate(entries, 1):
        name, name_status = normalize_author(raw)
        if name_status.startswith("ambiguous"):
            issue(issues, source, book_id, "author_name", raw, name_status)
        result.append(dict(book_id=book_id, source=source, author_position=i, author_key=key,
                           author_name_raw=raw, author_name=name, name_status=name_status,
                           author_status=status, author_raw_file=raw_file))
    return result


def transform_categories(row, source, book_id, issues):
    field, kind = ("subjects_raw", "subject") if source == "Open Library" else ("categories_raw", "category")
    values = parse_list(row[field], source, book_id, field, issues)
    result = []
    for i, raw in enumerate(values, 1):
        if not isinstance(raw, str) or not clean_text(raw):
            issue(issues, source, book_id, field, str(raw), "invalid_category_entry")
            continue
        result.append(dict(book_id=book_id, source=source, category_position=i,
                           category_type=kind, category_raw=raw, category=clean_text(raw)))
    return result


def transform_books(ol, gb, author_links, as_of, invalid_dates, issues):
    lookup = {(r["candidate_id"], r["author_key"]): r for r in author_links}
    if len(lookup) != len(author_links):
        raise ValueError("Duplicate candidate-author key in the author link input")
    books, authors, categories, identifiers = [], [], [], []
    for source, prefix, rows in (("Open Library", "OL", ol), ("Google Books", "GB", gb)):
        for r in rows:
            book_id = prefix + ":" + r["candidate_id"]
            is_ol = source == "Open Library"
            if is_ol:
                raw_date = r["publication_date_raw"]
                first_year = r["first_publish_year"]
                # A work's first publication year is useful, but must not masquerade
                # as an edition publication date. Use it only for work-search rows.
                basis, value = ("first_publish_year", first_year) if not raw_date and r["record_level"] == "work_search" else ("publication_date_raw", raw_date)
            else:
                raw_date, first_year = r["published_date_raw"], ""
                basis, value = "published_date_raw", raw_date
            dates = parse_date_fields(value, basis, source, book_id, invalid_dates, as_of)
            subtitle = r.get("subtitle", "")
            ed, evidence, ed_status = extract_edition(r["title"], subtitle=subtitle)
            if ed_status.startswith("ambiguous"):
                issue(issues, source, book_id, "title", r["title"], ed_status)
            a = transform_authors(r, source, book_id, lookup, issues)
            c = transform_categories(r, source, book_id, issues)
            ids = transform_identifiers(r, source, book_id, issues)
            isbn_all = list(dict.fromkeys(x["isbn13"] for x in ids if x["isbn13"]))
            clean_all = [x.strip() for x in r["isbn13_valid"].split(";") if x.strip()]
            if set(isbn_all) != set(clean_all):
                issue(issues, source, book_id, "isbn13_valid", r["isbn13_valid"], "identifier_validation_disagreement")
            if any(x["identifier_status"] == "invalid_isbn" for x in ids):
                issue(issues, source, book_id, "identifiers", "|".join(x["identifier_raw"] for x in ids if x["identifier_status"] == "invalid_isbn"), "invalid_isbn_preserved")
            # No arbitrary primary ISBN when source provides several valid ISBNs.
            book = {field: r.get(field, "") for field in BOOK_FIELDS}
            book.update(book_id=book_id, source=source,
                        source_record_id=(r.get("edition_key") or r.get("work_key")) if is_ol else r["volume_id"],
                        record_level=r["record_level"] if is_ol else "volume", edition_number=ed,
                        edition_evidence=evidence, edition_status=ed_status,
                        publication_date_raw=raw_date, first_publish_year_raw=first_year,
                        publisher=r.get("publisher_raw", "") if is_ol else r.get("publisher", ""),
                        language=r["language_code"], isbn13_all=";".join(isbn_all),
                        isbn13_primary=isbn_all[0] if len(isbn_all) == 1 else "",
                        author_count=len(a), category_count=len(c), identifier_count=len(ids),
                        primary_raw_file=r.get("primary_raw_file", "") if is_ol else r["raw_file"],
                        source_item_position=r.get("item_position", ""),
                        source_page_start_index=r.get("page_start_index", ""), **dates)
            books.append(book)
            authors.extend(a)
            categories.extend(c)
            identifiers.extend(ids)
    return books, authors, categories, identifiers


def transform_readings(fields, rows, as_of, invalid_dates, issues):
    output = []
    extra = ["reading_id", "publication_date_utc", "date_precision", "publication_year", "date_status",
             "date_basis", "edition_number", "edition_evidence", "edition_status", "author_normalized",
             "author_normalization_status"]
    for r in rows:
        key = r["course_id"] + ":" + r["element_index"]
        dates = parse_date_fields(r["year"], "year", "MIT", key, invalid_dates, as_of)
        ed, evidence, ed_status = extract_edition(r["title"], r["edition_text"])
        name, status = normalize_mit_citation_authors(r["author"])
        if ed_status.startswith("ambiguous"):
            issue(issues, "MIT", key, "title", r["title"], ed_status)
        if status.startswith("ambiguous"):
            issue(issues, "MIT", key, "author", r["author"], status)
        output.append(dict(r, reading_id=key, edition_number=ed, edition_evidence=evidence,
                           edition_status=ed_status, author_normalized=name,
                           author_normalization_status=status, **dates))
    return fields + extra, output


def check_invariants(books, authors, categories, identifiers, readings, ol, gb, mit):
    ids = {r["book_id"] for r in books}
    assert len(ids) == len(books) == len(ol) + len(gb)
    assert len({r["reading_id"] for r in readings}) == len(readings) == len(mit)
    for child, pos, count in ((authors, "author_position", "author_count"),
                              (categories, "category_position", "category_count"),
                              (identifiers, "identifier_position", "identifier_count")):
        keys = [(r["book_id"], r[pos]) for r in child]
        assert len(keys) == len(set(keys))
        assert {r["book_id"] for r in child}.issubset(ids)
        counts = Counter(r["book_id"] for r in child)
        assert all(counts[b["book_id"]] == b[count] for b in books)
    for r in books + readings:
        if r["date_status"] == "valid":
            assert r["date_precision"] in {"year", "month", "day"}
            assert r["publication_date_utc"].endswith("Z")
            assert int(r["publication_date_utc"][:4]) == r["publication_year"]
        else:
            assert not r["publication_date_utc"] and not r["publication_year"] and not r["date_precision"]
    assert all(is_valid_isbn13(i) for b in books for i in b["isbn13_all"].split(";") if i)
    assert all(r["primary_raw_file"] for r in books)
    assert all((C.ROOT / r["primary_raw_file"]).is_file() for r in books)
    assert all((C.ROOT / r["source_html"]).is_file() for r in readings)
    # Every non-empty provenance link must point to a manifest-listed raw snapshot.
    _, manifest = read_rows(C.ROOT / "data/raw/MANIFEST.csv")
    known = {r["file"].replace("\\", "/") for r in manifest}
    provenance = (
        [r["primary_raw_file"] for r in books]
        + [r["work_raw_file"] for r in books if r["work_raw_file"]]
        + [r["author_raw_file"] for r in authors if r["author_raw_file"]]
        + [r["source_html"] for r in readings]
    )
    assert all(p.replace("\\", "/") in known and (C.ROOT / p).is_file() for p in provenance)


def summarize(books, authors, categories, identifiers, readings, invalid_dates, issues, bins, as_of):
    def count_by(rows, column):
        return dict(sorted(Counter(r[column] or "missing" for r in rows).items()))
    years = [b["publication_year"] for b in books if b["date_status"] == "valid"]
    return {
        "status": "PASS", "as_of_utc_date": as_of.isoformat(), "network_requests": 0,
        "input_readings": len(readings), "books": len(books), "books_by_source": count_by(books, "source"),
        "record_levels": count_by(books, "record_level"), "books_authors": len(authors),
        "books_categories": len(categories), "books_identifiers": len(identifiers),
        "book_dates": count_by(books, "date_status"), "book_date_precisions": count_by(books, "date_precision"),
        "date_basis": count_by(books, "date_basis"), "reading_dates": count_by(readings, "date_status"),
        "invalid_dates": len(invalid_dates), "book_edition_status": count_by(books, "edition_status"),
        "reading_edition_status": count_by(readings, "edition_status"),
        "author_name_status": count_by(authors, "name_status"),
        "reading_author_name_status": count_by(readings, "author_normalization_status"),
        "identifier_status": count_by(identifiers, "identifier_status"),
        "books_with_multiple_isbns": sum(";" in b["isbn13_all"] for b in books),
        "books_without_authors": sum(b["author_count"] == 0 for b in books),
        "books_without_categories": sum(b["category_count"] == 0 for b in books),
        "issues": count_by(issues, "reason"), "valid_book_years": len(years),
        "publication_year_min": min(years), "publication_year_max": max(years),
        "histogram_bins": bins,
    }


def reports(summary):
    s = summary
    bins = s["histogram_bins"]
    top = max(bins, key=lambda b: b["records"])
    notes = f"""# Visualization notes — Member 4

## Publication year histogram
File: `reports/figures/publication_year_histogram.png`

The distribution includes {s['valid_book_years']} of {s['books']} transformed source records with a valid publication year, spanning {s['publication_year_min']}–{s['publication_year_max']}. The most populated decade bin is {top['year_from']}–{top['year_to']} ({top['records']} records). Partial dates contribute their observed year only; invented anchor days/months are not interpreted as real precision.

This is a source-record histogram before cross-source integration, not a count of unique global books. Work-search records use their first publication year (identified by date_basis). Regenerate with the integrated books table after Person 5 finishes: `python -m src.transformation.figures --books data/final/books.csv` (use the actual final books path).
"""
    (C.REPORTS / "transformation_visualization_notes.md").write_text(notes, encoding="utf-8")
    report = f"""# Member 4 — Dates, Text & Transformation

Run: `python -m src.transformation.run_transformation` (offline).
Test: `python -m unittest discover -s tests/transformation -v`.

## Input/output reconciliation

| Table | Rows |
|---|---:|
| MIT reading items | {s['input_readings']} |
| Open Library transformed records | {s['books_by_source'].get('Open Library',0)} |
| Google Books transformed records | {s['books_by_source'].get('Google Books',0)} |
| books (source records, not globally unique books) | {s['books']} |
| books_authors | {s['books_authors']} |
| books_categories | {s['books_categories']} |
| books_identifiers | {s['books_identifiers']} |

All source reading/candidate rows are retained. The child tables reference book_id with a position; no Cartesian multiplication is performed. The transformation reads saved cleaned files and author links, and does not write raw snapshots.

## Dates

Explicit parsing supports ISO year, year-month and full date, and English month/year, month/day/year and day/month-name/year. UTC midnight is a storage anchor. For February 2016 the value is 2016-02-01T00:00:00Z and date_precision=month. A missing or invalid date has no timestamp, year or precision. Invalid non-empty dates are logged in invalid_dates.csv; missing values are counted separately. Dates are checked against {s['as_of_utc_date']} and the minimum printed-book year {C.MIN_YEAR}.

Book precision counts: {s['book_date_precisions']}.
Book date status: {s['book_dates']}; MIT date status: {s['reading_dates']}.
Invalid dates: {s['invalid_dates']}.
Open Library work-search first-publication dates are identified separately by date_basis and never substituted into an edition's missing publication date.

## Text & reshape

Edition extraction recognizes explicit ordinal/numeric edition markers; volume numbers are not editions. Conflicting multiple edition numbers remain ambiguous. Book edition status: {s['book_edition_status']}. MIT edition status: {s['reading_edition_status']}. Author order is normalized conservatively; raw names, author keys and source positions are retained, and ambiguous cases are logged for review. Categories and Open Library subjects are exploded into ordered child rows. All identifier occurrences (including other identifiers) are retained, ISBN check digits are verified and ISBN-10 is converted to ISBN-13; multi-ISBN records keep all versions without arbitrarily selecting a primary. Non-fatal uncertainties are saved in transformation_issues.csv.

## Outputs & handoff

See `data/interim/transformation/` for books, books_authors, books_categories, books_identifiers and reading_items_transformed CSVs. Person 5 must use existing query map and candidate_links for deduplicated query references, source-scoped book_id/candidate_id for joins, and isbn13_all for validated ISBN matches. Preserve record levels, edition distinctions, ambiguous dates/editions, and source raw paths. Do not equate title-only matches with verified ISBN matches. Person 6 can integrate the transformation entry point and regenerate figures automatically.

See transformation_summary.json for machine-readable counts and transformation_visualization_notes.md for the histogram finding.
"""
    (C.REPORTS / "transformation_report.md").write_text(report, encoding="utf-8")
    write_rows(C.REPORTS / "publication_year_histogram_counts.csv", ["year_from", "year_to", "records"], bins)


def main(as_of=None):
    as_of = as_of or datetime.now(timezone.utc).date()
    C.OUTPUT.mkdir(parents=True, exist_ok=True)
    C.REPORTS.mkdir(parents=True, exist_ok=True)
    mit_fields, mit = read_rows(C.MIT)
    _, ol = read_rows(C.OPEN_LIBRARY)
    _, gb = read_rows(C.GOOGLE_BOOKS)
    _, author_links = read_rows(C.AUTHOR_LINKS)
    if not (mit and ol and gb):
        raise ValueError("Cleaned source inputs must not be empty")
    invalid_dates, issues = [], []
    books, authors, categories, identifiers = transform_books(ol, gb, author_links, as_of, invalid_dates, issues)
    reading_fields, readings = transform_readings(mit_fields, mit, as_of, invalid_dates, issues)
    check_invariants(books, authors, categories, identifiers, readings, ol, gb, mit)
    for filename, fields, rows in (
        ("books.csv", BOOK_FIELDS, books), ("books_authors.csv", AUTHOR_FIELDS, authors),
        ("books_categories.csv", CATEGORY_FIELDS, categories), ("books_identifiers.csv", ID_FIELDS, identifiers),
        ("reading_items_transformed.csv", reading_fields, readings)):
        write_rows(C.OUTPUT / filename, fields, rows)
    write_rows(C.REPORTS / "invalid_dates.csv", DATE_FIELDS, invalid_dates)
    write_rows(C.REPORTS / "transformation_issues.csv", ISSUE_FIELDS, issues)
    bins = plot_year_histogram(pd.DataFrame(books), C.FIGURES / "publication_year_histogram.png")
    assert sum(b["records"] for b in bins) == sum(r["date_status"] == "valid" for r in books)
    summary = summarize(books, authors, categories, identifiers, readings, invalid_dates, issues, bins, as_of)
    (C.REPORTS / "transformation_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    reports(summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("PASS: dates, editions, source row preservation, child-table keys, ISBNs, provenance and histogram")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, help="Explicit UTC cutoff date (YYYY-MM-DD)")
    args = parser.parse_args()
    main(as_of=args.as_of)
