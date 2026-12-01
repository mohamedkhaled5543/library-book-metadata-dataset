"""Prepare deterministic API queries from Person 1's parsed MIT reading list.

Run from the project root: python -m src.api_collection.prepare_queries
This stage is entirely offline; it never changes Person 1's files.
"""
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from src.mit_collection.isbn import to_isbn13

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "data/final/mit_reading_items.csv"
OUTPUT = ROOT / "data/interim/api_collection"
REQUIRED = {"course_id", "element_index", "title", "author", "year", "edition_text",
            "isbn13", "item_type", "source_html"}
QUERY_FIELDS = ["query_id", "query_type", "isbn13", "query_title", "query_author",
                "year_hint", "edition_hint", "reading_count"]
MAP_FIELDS = ["reading_id", "course_id", "element_index", "source_html", "item_type",
              "title", "author", "year", "edition_text", "isbn13", "query_id", "status", "notes"]


def normalize_text(value):
    """Normalize only search identity, not the original MIT strings."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def isbn_tokens(value):
    """Split Person 1's semicolon-separated field and reuse the tested ISBN helper."""
    valid, invalid = [], []
    for token in value.split(";"):
        token = token.strip()
        if not token:
            continue
        normalized = to_isbn13(token)
        if normalized:
            if normalized not in valid:
                valid.append(normalized)
        elif token not in invalid:
            invalid.append(token)
    return valid, invalid


def load_readings(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not REQUIRED.issubset(reader.fieldnames or []):
            raise ValueError(f"Missing input columns: {sorted(REQUIRED - set(reader.fieldnames or []))}")
        rows = list(reader)
    if not rows:
        raise ValueError("MIT input is empty")
    return rows


def build_query_plan(rows):
    plans, mappings = {}, []
    seen_reading_ids = set()
    for row in rows:
        course_id = row["course_id"].strip()
        element_index = row["element_index"].strip()
        if not course_id or not element_index:
            raise ValueError("A reading lacks a course_id or element_index")
        reading_id = f"{course_id}:{element_index}"
        if reading_id in seen_reading_ids:
            raise ValueError(f"Duplicate reading ID: {reading_id}")
        seen_reading_ids.add(reading_id)
        kind = row["item_type"].strip().lower()
        base = {key: row[key] for key in ("course_id", "element_index", "source_html",
                                      "item_type", "title", "author", "year", "edition_text")}
        base["reading_id"] = reading_id
        valid, invalid = isbn_tokens(row["isbn13"])
        invalid_note = f"Invalid ISBN tokens retained for review: {', '.join(invalid)}" if invalid else ""

        def add_link(query_id="", isbn13="", status="", notes="", query=None):
            mappings.append({**base, "isbn13": isbn13, "query_id": query_id, "status": status, "notes": notes})
            if query is not None:
                entry = plans.setdefault(query_id, {**query, "query_id": query_id, "reading_count": 0})
                entry["reading_count"] += 1

        if valid:
            for isbn in valid:
                # For a chapter/article, this ISBN identifies the containing publication.
                status = "book_isbn" if kind == "book" else "host_isbn_review"
                caution = "" if kind == "book" else "ISBN is a containing publication; do not infer article-title equivalence."
                notes = "; ".join(x for x in (caution, invalid_note) if x)
                add_link(f"isbn13:{isbn}", isbn, status, notes,
                         {"query_type": "isbn", "isbn13": isbn, "query_title": "", "query_author": "",
                          "year_hint": "", "edition_hint": ""})
        elif kind == "book" and row["title"].strip():
            # Include author, year and edition in the identity to avoid collapsing known editions.
            parts = [normalize_text(row[k]) for k in ("title", "author", "year", "edition_text")]
            if not parts[0]:
                add_link(status="unresolved_missing_title", notes=invalid_note or "No usable title")
                continue
            key = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()
            add_link(f"text:{key}", status="book_title_author",
                     notes=invalid_note or "Missing ISBN: return search candidates for later integration review",
                     query={"query_type": "title_author", "isbn13": "",
                            "query_title": row["title"], "query_author": row["author"],
                            "year_hint": row["year"], "edition_hint": row["edition_text"]})
        else:
            status = "non_book_without_isbn" if kind != "book" else "unresolved_missing_title"
            notes = "; ".join(x for x in ("Retained for unresolved-item reporting; no automatic book match", invalid_note) if x)
            add_link(status=status, notes=notes)
    return list(plans.values()), mappings


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    readings = load_readings(INPUT)
    queries, mappings = build_query_plan(readings)

    query_ids = {q["query_id"] for q in queries}
    assert len(query_ids) == len(queries)
    assert {m["reading_id"] for m in mappings} == {
        f'{r["course_id"].strip()}:{r["element_index"].strip()}' for r in readings
    }
    assert {m["query_id"] for m in mappings if m["query_id"]} == query_ids
    assert sum(q["reading_count"] for q in queries) == sum(bool(m["query_id"]) for m in mappings)
    assert all(to_isbn13(q["isbn13"]) == q["isbn13"] for q in queries if q["query_type"] == "isbn")

    write_csv(OUTPUT / "query_plan.csv", QUERY_FIELDS, queries)
    write_csv(OUTPUT / "reading_query_map.csv", MAP_FIELDS, mappings)
    qcounts = Counter(q["query_type"] for q in queries)
    mcounts = Counter(m["status"] for m in mappings)
    summary = {
        "input_readings": len(readings),
        "input_courses": len({r["course_id"] for r in readings}),
        "mapping_rows": len(mappings),
        "unique_queries": len(queries),
        "isbn_queries": qcounts["isbn"],
        "title_author_queries": qcounts["title_author"],
        "query_links": sum(bool(m["query_id"]) for m in mappings),
        "duplicate_queries_avoided": sum(bool(m["query_id"]) for m in mappings) - len(queries),
        "non_query_readings": len({m["reading_id"] for m in mappings if not m["query_id"]}),
        "mapping_status_counts": dict(sorted(mcounts.items())),
        "input_sha256": hashlib.sha256(INPUT.read_bytes()).hexdigest(),
    }
    (OUTPUT / "query_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("PASS: query IDs, reading coverage and ISBN checks")
    print(f"Output: {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
