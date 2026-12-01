import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from src.mit_collection.isbn import to_isbn13

INPUT = Path("data/final/mit_reading_items.csv")
OUTPUT = Path("data/interim/api_collection")

READING_FIELDS = ["course_id", "element_index", "source_html", "item_type",
                  "title", "author", "year", "edition_text"]
QUERY_FIELDS = ["query_id", "query_type", "isbn13", "query_title",
                "query_author", "year_hint", "edition_hint", "reading_count"]
MAP_FIELDS = ["reading_id"] + READING_FIELDS + ["isbn13", "query_id", "status", "notes"]


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def isbn_tokens(text):
    valid = []
    invalid = []
    for token in text.split(";"):
        token = token.strip()
        if not token:
            continue
        isbn = to_isbn13(token)
        if isbn:
            if isbn not in valid:
                valid.append(isbn)
        elif token not in invalid:
            invalid.append(token)
    return valid, invalid


def build_query_plan(readings):
    queries = {}
    mappings = []
    seen = set()
    for row in readings:
        reading_id = row["course_id"].strip() + ":" + row["element_index"].strip()
        if reading_id in seen:
            raise ValueError("Duplicate reading ID: " + reading_id)
        seen.add(reading_id)

        is_book = row["item_type"].strip().lower() == "book"
        isbns, invalid = isbn_tokens(row["isbn13"])
        note = ""
        if invalid:
            note = "Invalid ISBN tokens retained for review: " + ", ".join(invalid)
        if not isbns:
            isbns = [""]

        for isbn in isbns:
            query_id = ""
            notes = note
            query = {"isbn13": isbn, "query_title": "", "query_author": "",
                     "year_hint": "", "edition_hint": "", "reading_count": 0}

            if isbn:
                query_id = "isbn13:" + isbn
                query["query_type"] = "isbn"
                status = "book_isbn"
                if not is_book:
                    status = "host_isbn_review"
                    caution = "ISBN is a containing publication; do not infer article-title equivalence."
                    notes = caution
                    if note:
                        notes += "; " + note
            elif is_book and normalize(row["title"]):
                # Keep the same IDs so existing cleaning decisions still refer to the right book.
                parts = []
                for field in ["title", "author", "year", "edition_text"]:
                    parts.append(normalize(row[field]))
                text = json.dumps(parts, ensure_ascii=False)
                query_id = "text:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
                query.update(query_type="title_author", query_title=row["title"],
                             query_author=row["author"], year_hint=row["year"],
                             edition_hint=row["edition_text"])
                status = "book_title_author"
                if not notes:
                    notes = "Missing ISBN: return search candidates for later integration review"
            else:
                status = "non_book_without_isbn"
                if is_book:
                    status = "unresolved_missing_title"
                notes = "Retained for unresolved-item reporting; no automatic book match"
                if is_book and row["title"].strip():
                    notes = note or "No usable title"
                elif note:
                    notes += "; " + note

            mapping = {"reading_id": reading_id, "isbn13": isbn, "query_id": query_id,
                       "status": status, "notes": notes}
            for field in READING_FIELDS:
                mapping[field] = row[field]
            mappings.append(mapping)

            if query_id:
                if query_id not in queries:
                    query["query_id"] = query_id
                    queries[query_id] = query
                queries[query_id]["reading_count"] += 1
    return list(queries.values()), mappings


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def main():
    readings = read_csv(INPUT)
    queries, mappings = build_query_plan(readings)
    write_csv(OUTPUT / "query_plan.csv", QUERY_FIELDS, queries)
    write_csv(OUTPUT / "reading_query_map.csv", MAP_FIELDS, mappings)
    print("MIT readings:", len(readings))
    print("Unique queries:", len(queries))
    print("Reading mappings:", len(mappings))


if __name__ == "__main__":
    main()
