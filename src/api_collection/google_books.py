import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlencode

from src.api_collection.open_library import fetch, load_cache, jd, read_csv, write_csv, OUT
from src.mit_collection.isbn import to_isbn13
from src.settings import load_config

BASE = load_config()["api"]["google_books_base"]
PAGE_SIZE = 10


def api_key():
    key = os.getenv("GOOGLE_BOOKS_API_KEY", "").strip()
    if key:
        return key
    path = Path(".env")
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if name.strip() == "GOOGLE_BOOKS_API_KEY":
                return value.strip().strip("'\"")
    return ""


def get_page(term, start, cache, offline, key):
    params = {
        "q": term,
        "startIndex": start,
        "maxResults": PAGE_SIZE,
        "printType": "books",
        "orderBy": "relevance",
        "projection": "full"
    }
    url = BASE + "?" + urlencode(params)
    data, raw, status = fetch(
        url, "volumes_search", cache, offline, key, start
    )
    return data, raw


def quote_search(text):
    return '"' + " ".join(text.replace('"', " ").split()) + '"'


def search_terms(query):
    if query["isbn13"]:
        return [("isbn_search", "isbn:" + query["isbn13"])]

    title = "intitle:" + quote_search(query["query_title"].strip())
    author = query["query_author"].strip()

    if author.count(",") == 1 and " and " not in author.casefold():
        last, first = author.split(",", 1)
        author = first.strip() + " " + last.strip()

    terms = []
    if author:
        terms.append((
            "title_author_search",
            title + " inauthor:" + quote_search(author)
        ))

    terms.append(("title_only_search", title))
    return terms


def candidate(query, item, rank, method, start, position, raw):
    info = item["volumeInfo"]
    ids = info.get("industryIdentifiers")
    returned = []

    for identifier in ids or []:
        if isinstance(identifier, dict):
            isbn = to_isbn13(identifier.get("identifier", ""))
            if isbn:
                returned.append(isbn)

    requested = query["isbn13"]

    if not requested:
        match = "title_review"
    elif requested in returned:
        match = "requested_isbn_present"
    elif returned:
        match = "returned_isbn_differs"
    else:
        match = "returned_isbn_missing"

    availability = {}

    for field in ["accessInfo", "saleInfo"]:
        if field in item:
            availability[field] = item[field]

    return {
        "query_id": query["query_id"],
        "candidate_id": query["query_id"] + ":" + item["id"],
        "candidate_rank": rank,
        "query_isbn13": requested,
        "volume_id": item["id"],
        "title": info.get("title", ""),
        "subtitle": info.get("subtitle", ""),
        "authors_raw": jd(info.get("authors")),
        "publisher": info.get("publisher", ""),
        "published_date_raw": info.get("publishedDate", ""),
        "industry_identifiers_raw": jd(ids),
        "categories_raw": jd(info.get("categories")),
        "language_raw": info.get("language", ""),
        "page_count_raw": info.get("pageCount", ""),
        "print_type": info.get("printType", ""),
        "availability_raw": jd(availability),
        "identifier_match_status": match,
        "query_method": method,
        "page_start_index": start,
        "item_position": position,
        "raw_file": raw,
    }


DUPLICATE_FIELDS = [
    "query_id",
    "volume_id",
    "reject_reason",
    "retained_candidate_id",
    "retained_raw_file",
    "retained_page_start_index",
    "retained_item_position",
    "raw_file",
    "search_method",
    "page_start_index",
    "item_position",
    "raw_item_json"
]


def collect(query, cache, offline, key, duplicates, max_pages):
    books = []
    seen = {}
    pages = 0

    for method, term in search_terms(query):
        start = 0

        # Pagination advances by the actual returned items.
        for page in range(max_pages):

            data, raw = get_page(
                term, start, cache, offline, key
            )

            pages += 1
            items = data.get("items", [])

            if not items:
                break

            for position, item in enumerate(items, 1):

                volume = item["id"]

                if volume in seen:
                    first = seen[volume]

                    duplicates.append({
                        "query_id": query["query_id"],
                        "volume_id": volume,
                        "reject_reason": "duplicate_volume_within_query",
                        "retained_candidate_id": first["candidate_id"],
                        "retained_raw_file": first["raw_file"],
                        "retained_page_start_index": first["page_start_index"],
                        "retained_item_position": first["item_position"],
                        "raw_file": raw,
                        "search_method": method,
                        "page_start_index": start,
                        "item_position": position,
                        "raw_item_json": jd(item),
                    })

                    continue

                book = candidate(
                    query, item, len(books) + 1,
                    method, start, position, raw
                )

                books.append(book)
                seen[volume] = book

            start += len(items)

            # Continue even if the current page contains only duplicates.
            if data["totalItems"] > 0 and start >= data["totalItems"]:
                break

        else:
            raise ValueError(
                "Page limit reached. Increase --max-pages and rerun."
            )

        if books:
            break

    return books, pages


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--max-pages", type=int, default=10)

    args = parser.parse_args()

    if args.max_pages < 1:
        raise ValueError("max-pages must be positive")

    key = ""

    if not args.offline:
        key = api_key()

    queries = read_csv(OUT / "query_plan.csv")
    cache = load_cache("google_books")

    suffix = ""

    if args.pilot:
        queries = queries[:10]
        suffix = "_pilot"

    books = []
    duplicates = []
    pages = 0
    missing = 0

    for query in queries:

        rows, count = collect(
            query, cache, args.offline,
            key, duplicates, args.max_pages
        )

        books.extend(rows)
        pages += count

        if not rows:
            missing += 1

        print(
            query["query_id"], ":",
            len(rows), "candidates,",
            count, "pages"
        )

    if not books:
        raise ValueError("No Google Books data collected")

    write_csv(
        OUT / f"google_books_candidates{suffix}.csv",
        list(books[0]),
        books
    )

    write_csv(
        Path("data/rejected") /
        f"google_books_pagination_duplicates{suffix}.csv",
        DUPLICATE_FIELDS,
        duplicates
    )

    report = {
        "queries": len(queries),
        "candidates": len(books),
        "pages": pages,
        "not_found": missing,
        "raw_items": len(books) + len(duplicates),
        "pagination_duplicates": len(duplicates)
    }

    (OUT / f"google_books_summary{suffix}.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
