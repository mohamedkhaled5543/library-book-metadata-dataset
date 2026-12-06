import argparse
import hashlib
import json
import time
import csv
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit, quote, quote_plus
from uuid import uuid4

import requests
from src.api_collection.prepare_queries import read_csv, write_csv
from src.settings import load_config

_CFG = load_config()
TIMEOUT = _CFG["api"]["timeout_seconds"]
MAX_RETRIES = _CFG["api"]["max_retries"]
BACKOFF = _CFG["api"]["backoff_seconds"]
DELAY = _CFG["scraper"]["delay_seconds"]
USER_AGENT = _CFG["scraper"]["user_agent"]

BASE = _CFG["api"]["open_library_base"]
OUT = Path("data/interim/api_collection")
RAW = Path("data/raw")
COMMON = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes",
          "request_kind", "http_status"]
OL_FIELDS = COMMON + ["final_url", "redirects", "attempt", "cacheable"]
GB_FIELDS = COMMON + ["start_index", "max_results", "attempt", "cacheable"]
SEARCH_FIELDS = "key,title,author_key,author_name,first_publish_year,edition_key,isbn,language,subject,publisher,ebook_access,has_fulltext,public_scan_b"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def jd(value):
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def load_cache(source):
    cache = {}
    manifest = RAW / source / "MANIFEST.csv"
    if manifest.exists():
        for row in read_csv(manifest):
            if row["cacheable"] == "yes":
                cache[row["source_url"]] = row
    return cache


# Return the number of records, or -1 if the response is invalid.
def response_count(data, kind):
    if not isinstance(data, dict) or "error" in data:
        return -1
    if kind == "search":
        if isinstance(data.get("docs"), list):
            return len(data["docs"])
        return -1
    if kind == "volumes_search":
        items = data.get("items", [])
        total = data.get("totalItems")
        if type(total) is not int or total < 0 or not isinstance(items, list):
            return -1
        for item in items:
            if not isinstance(item, dict):
                return -1
            if not isinstance(item.get("id"), str) or not item["id"]:
                return -1
            if not isinstance(item.get("volumeInfo"), dict):
                return -1
        return len(items)
    if kind == "isbn" and ol_key(data.get("key"), "/books/", "M") and data.get("title"):
        return 1
    if kind == "works" and ol_key(data.get("key"), "/works/", "W"):
        return 1
    if kind == "authors" and ol_key(data.get("key"), "/authors/", "A"):
        return 1
    return -1


# Save the original response and append its SHA256 to the source manifest.
def save_response(source, url, kind, response, data, count, attempt, start):
    now = datetime.now(timezone.utc)
    filename = now.strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid4().hex[:12]
    extension = ".json"
    if data is None:
        extension = ".body"
    folder = kind
    if source == "google_books":
        folder = "volumes"
    path = RAW / source / folder / (filename + extension)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as file:
        file.write(response.content)

    status = response.status_code
    flag = "no"
    notes = "Non-success or invalid JSON"
    if status == 200 and count >= 0:
        flag = "yes"
        notes = "Original response bytes"
    elif source == "open_library" and status == 404:
        flag = "yes"
        notes = "Not found"
    row = {"file": path.as_posix(), "source_url": url, "retrieved_at_utc": now.isoformat(),
           "sha256": sha(response.content), "rows": max(count, 0), "notes": notes,
           "request_kind": kind, "http_status": str(status), "attempt": attempt, "cacheable": flag}
    if source == "open_library":
        redirects = []
        for item in response.history:
            redirects.append({"status": item.status_code, "url": item.url,
                              "location": item.headers.get("Location", "")})
        row["final_url"] = response.url
        row["redirects"] = jd(redirects)
        fields = OL_FIELDS
    else:
        row["start_index"] = start
        row["max_results"] = 10
        fields = GB_FIELDS
    manifest = RAW / source / "MANIFEST.csv"
    new_file = not manifest.exists() or manifest.stat().st_size == 0
    with open(manifest, "a", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        if new_file:
            writer.writeheader()
        writer.writerow(row)
    return row


# Both APIs use this same function: cache, timeout, retry and snapshots.
def fetch(url, kind, cache, offline, key="", start=0):
    if url in cache:
        row = cache[url]
        body = Path(row["file"]).read_bytes()
        if sha(body) != row["sha256"]:
            raise ValueError("SHA256 mismatch: " + row["file"])
        if row["http_status"] == "404":
            return {}, row["file"], "not_found"
        data = json.loads(body)
        if response_count(data, kind) < 0:
            raise ValueError("Invalid cached JSON: " + row["file"])
        return data, row["file"], "ok"
    if offline:
        raise ValueError("Offline cache miss: " + url)

    source = "open_library"
    params = {}
    if kind == "volumes_search":
        source = "google_books"
        if not key:
            raise ValueError("Set GOOGLE_BOOKS_API_KEY in your private .env")
        params["key"] = key

    for attempt in range(1, MAX_RETRIES + 1):
        time.sleep(DELAY)
        try:
            response = requests.get(url, params=params, timeout=TIMEOUT,
                                    allow_redirects=source == "open_library",
                                    headers={"User-Agent": USER_AGENT})
        except requests.RequestException:
            if attempt == MAX_RETRIES:
                raise ValueError(f"Connection failed after {MAX_RETRIES} attempts") from None
            time.sleep(BACKOFF * 2 ** (attempt - 1))
            continue

        if source == "open_library":
            if urlsplit(response.url).hostname not in ("openlibrary.org", "www.openlibrary.org"):
                raise ValueError("Unexpected redirect")
        if key:
            for secret in [key, quote(key, safe=""), quote_plus(key)]:
                if secret.encode() in response.content:
                    raise ValueError("Response contains the API key; not saved")

        try:
            data = response.json()
        except ValueError:
            data = None
        status = response.status_code
        count = -1
        if status == 200:
            count = response_count(data, kind)
        row = save_response(source, url, kind, response, data, count, attempt, start)

        if row["cacheable"] == "yes":
            cache[url] = row
            if status == 404:
                return {}, row["file"], "not_found"
            return data, row["file"], "ok"

        if source == "google_books" and status == 429:
            message = response.content.decode("utf-8", errors="replace").lower()
            if "daily" in message or "queries per day" in message:
                raise ValueError("Daily quota reached; resume later")
        if status not in (200, 408, 429, 500, 502, 503, 504):
            break
        if attempt < MAX_RETRIES:
            wait = BACKOFF * 2 ** (attempt - 1)
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdigit():
                wait = max(wait, int(retry_after))
            if wait > 120:
                break
            time.sleep(wait)
    raise ValueError("API request failed: HTTP " + str(status))


def ol_key(value, prefix, suffix):
    if isinstance(value, dict):
        value = value.get("key", "")
    if not isinstance(value, str):
        return ""
    key = value.split("/")[-1]
    if key.startswith("OL") and key.endswith(suffix) and key[2:-1].isdigit():
        return prefix + key
    return ""


def author_keys(book, work):
    keys = []
    for data in [book, work]:
        for field in ["authors", "author_key"]:
            for item in data.get(field, []) or []:
                if isinstance(item, dict) and "author" in item:
                    item = item["author"]
                key = ol_key(item, "/authors/", "A")
                if key and key not in keys:
                    keys.append(key)
    return keys


def candidate(query, book, work, rank, method, level, raw_file, work_file="", work_status="not_requested"):
    isbn10 = book.get("isbn_10")
    isbn13 = book.get("isbn_13")
    if level == "work_search":
        isbn10, isbn13 = [], []
        for isbn in book.get("isbn") or []:
            if isinstance(isbn, str):
                size = len(isbn.replace("-", ""))
                if size == 10:
                    isbn10.append(isbn)
                elif size == 13:
                    isbn13.append(isbn)
    work_key = ol_key(work.get("key"), "/works/", "W")
    if not work_key:
        work_key = ol_key(book.get("key"), "/works/", "W")
    if not work_key:
        for item in book.get("works") or []:
            work_key = ol_key(item, "/works/", "W")
            if work_key:
                break
    availability = {}
    for field in ["ebook_access", "has_fulltext", "public_scan_b", "ocaid", "ebooks", "availability"]:
        if field in book:
            availability[field] = book[field]

    return {
        "query_id": query["query_id"], "query_isbn13": query["isbn13"],
        "candidate_id": query["query_id"] + ":" + str(rank),
        "candidate_rank": rank, "record_level": level,
        "edition_key": ol_key(book.get("key"), "/books/", "M"),
        "work_key": work_key, "title": book.get("title") or work.get("title", ""),
        "publication_date_raw": book.get("publish_date", ""),
        "first_publish_year": book.get("first_publish_year", ""),
        "isbn10_raw": jd(isbn10), "isbn13_raw": jd(isbn13),
        "publisher_raw": jd(book.get("publishers", book.get("publisher"))),
        "languages_raw": jd(book.get("languages", book.get("language"))),
        "subjects_raw": jd(work.get("subjects", book.get("subjects", book.get("subject")))),
        "author_keys_raw": jd(author_keys(book, work)),
        "author_names_raw": jd(book.get("author_name")),
        "availability_raw": jd(availability), "primary_raw_file": raw_file,
        "work_raw_file": work_file, "query_method": method, "work_status": work_status,
    }


def collect(query, cache, offline):
    isbn = query["isbn13"]
    if isbn:
        book, raw, status = fetch(BASE + "/isbn/" + isbn + ".json", "isbn", cache, offline)
        if status == "not_found":
            return []
        work, work_file, work_status = {}, "", "no_work_reference"
        for item in book.get("works") or []:
            key = ol_key(item, "/works/", "W")
            if key:
                work, work_file, work_status = fetch(BASE + key + ".json", "works", cache, offline)
                break
        return [candidate(query, book, work, 1, "isbn_lookup", "edition", raw, work_file, work_status)]

    params = {"title": query["query_title"].strip(), "limit": 5, "fields": SEARCH_FIELDS}
    author = query["query_author"].strip()
    method = "title_only_search"
    if author:
        params["author"] = author
        method = "title_author_search"
    data, raw, status = fetch(BASE + "/search.json?" + urlencode(params), "search", cache, offline)
    if not data.get("docs") and author:
        del params["author"]
        method = "title_only_search"
        data, raw, status = fetch(BASE + "/search.json?" + urlencode(params), "search", cache, offline)
    rows = []
    for book in data.get("docs", []):
        rows.append(candidate(query, book, {}, len(rows) + 1, method, "work_search", raw))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    queries = read_csv(OUT / "query_plan.csv")
    cache = load_cache("open_library")

    suffix = ""
    if args.pilot:
        queries = queries[:10]
        suffix = "_pilot"

    books = []
    missing = 0
    for query in queries:
        rows = collect(query, cache, args.offline)
        books.extend(rows)
        if not rows:
            missing += 1
        print(query["query_id"], ":", len(rows), "candidates")

    # In-memory author cache: request each distinct author only once.
    authors = {}
    links = []
    for book in books:
        for key in json.loads(book["author_keys_raw"]):
            if key not in authors:
                authors[key] = fetch(BASE + key + ".json", "authors", cache, args.offline)
            data, raw, status = authors[key]
            name = data.get("name") or data.get("personal_name") or ""
            if status == "ok":
                status = "missing_name"
                if name:
                    status = "found"
            links.append({
                "query_id": book["query_id"], "candidate_id": book["candidate_id"],
                "author_key": key, "resolved_author_key": ol_key(data.get("key"), "/authors/", "A"),
                "author_status": status, "author_name": name, "author_raw_file": raw,
                "primary_raw_file": book["primary_raw_file"], "work_raw_file": book["work_raw_file"],
            })

    if not books or not links:
        raise ValueError("No book or author data collected")
    write_csv(OUT / f"open_library_candidates{suffix}.csv", list(books[0]), books)
    write_csv(OUT / f"open_library_candidate_authors{suffix}.csv", list(links[0]), links)
    # Record actual collection and cache savings for the defense.
    report = {
        "queries": len(queries), "candidates": len(books), "not_found": missing,
        "author_references": len(links), "unique_authors": len(authors),
        "requests_saved_by_author_cache": len(links) - len(authors),
    }
    (OUT / f"open_library_summary{suffix}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
