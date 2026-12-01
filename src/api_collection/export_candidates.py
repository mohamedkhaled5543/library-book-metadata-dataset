"""Rebuild the Person 2 combined API candidate export without network access.

Run from the repository root:
    python -m src.api_collection.export_candidates

This is a pre-cleaning candidate export, not the final integrated books dataset.
Only the existing derived CSV is written. Raw snapshots are never modified.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.api_collection.open_library import ROOT, INTERIM, read_csv, write_csv

OUTPUT = Path("data/final/library&google data.csv")
FIELDS = [
    "source_candidate_id", "source", "candidate_id", "query_id", "title",
    "query_isbn13", "candidate_rank", "record_level", "edition_key", "work_key",
    "publication_date_raw", "first_publish_year", "isbn10_raw", "isbn13_raw",
    "publisher_raw", "languages_raw", "subjects_raw", "author_keys_raw",
    "author_names_raw", "availability_raw", "primary_raw_file", "work_raw_file",
    "query_method", "work_status", "volume_id", "subtitle", "authors_raw",
    "publisher", "published_date_raw", "industry_identifiers_raw", "categories_raw",
    "language_raw", "page_count_raw", "print_type", "identifier_match_status",
    "page_start_index", "item_position", "raw_file", "query_type", "query_title",
    "query_author", "source_query_status", "mit_reading_ids_for_query_raw",
    "ol_author_lookup_raw",
]


def unique_index(rows, key, label):
    index = {}
    for row in rows:
        value = row[key]
        if not value or value in index:
            raise ValueError(f"{label}: missing or duplicate {key}: {value!r}")
        index[value] = row
    return index


def build_export(root=ROOT):
    base = Path(root) / INTERIM
    plan = unique_index(read_csv(base / "query_plan.csv"), "query_id", "query plan")
    if not plan:
        raise ValueError("Empty query plan")

    readings = defaultdict(list)
    for row in read_csv(base / "reading_query_map.csv"):
        query_id = row["query_id"]
        if not query_id:
            continue
        if query_id not in plan:
            raise ValueError(f"Reading map references unknown query {query_id}")
        if row["reading_id"] not in readings[query_id]:
            readings[query_id].append(row["reading_id"])
    if set(readings) != set(plan):
        raise ValueError("Missing reading-query links")

    authors = unique_index(read_csv(base / "open_library_authors.csv"),
                           "author_key", "Open Library authors")
    author_links = defaultdict(list)
    for link in read_csv(base / "open_library_candidate_authors.csv"):
        key = link["author_key"]
        if key not in authors:
            raise ValueError(f"Missing author lookup for {key}")
        author_links[link["candidate_id"]].append({"link": link, "author": authors[key]})

    output = []
    for source, prefix, valid_statuses in (
        ("Open Library", "open_library", {"found", "candidates_found", "not_found"}),
        ("Google Books", "google_books", {"candidates_found", "not_found"}),
    ):
        queries = unique_index(read_csv(base / f"{prefix}_queries.csv"), "query_id", source)
        candidates = read_csv(base / f"{prefix}_candidates.csv")
        candidate_index = unique_index(candidates, "candidate_id", f"{source} candidates")
        if set(queries) != set(plan):
            raise ValueError(f"{source}: query coverage differs from the plan")
        counts = Counter(row["query_id"] for row in candidates)
        if not set(counts).issubset(queries):
            raise ValueError(f"{source}: candidate has unknown query")
        for query_id, result in queries.items():
            if result["status"] not in valid_statuses:
                raise ValueError(f"{source}: incomplete query {query_id}")
            if int(result["candidate_count"]) != counts[query_id]:
                raise ValueError(f"{source}: candidate count mismatch for {query_id}")
        if prefix == "open_library" and not set(author_links).issubset(candidate_index):
            raise ValueError("Author link references unknown Open Library candidate")

        for candidate in candidates:
            query_id = candidate["query_id"]
            candidate_id = candidate["candidate_id"]
            query = plan[query_id]
            row = dict(candidate)
            row.update(
                source_candidate_id=f"{source}::{candidate_id}",
                source=source,
                query_type=query["query_type"],
                query_title=query["query_title"],
                query_author=query["query_author"],
                source_query_status=queries[query_id]["status"],
                mit_reading_ids_for_query_raw=json.dumps(readings[query_id], ensure_ascii=False),
                ol_author_lookup_raw=(json.dumps(author_links[candidate_id], ensure_ascii=False)
                                      if prefix == "open_library" else ""),
            )
            output.append(row)
    unique_index(output, "source_candidate_id", "combined export")
    return output


def main(root=ROOT):
    root = Path(root)
    rows = build_export(root)
    write_csv(root / OUTPUT, FIELDS, rows)
    counts = Counter(row["source"] for row in rows)
    print(f"PASS: Open Library={counts['Open Library']}, Google Books={counts['Google Books']}, total={len(rows)}")
    print(f"Saved: {OUTPUT}")
    return rows


if __name__ == "__main__":
    main()
