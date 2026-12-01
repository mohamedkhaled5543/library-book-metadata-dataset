"""Stage 4 — Google Books metadata collection with resumable pagination.

Live: python -m src.api_collection.google_books --pilot
Full: python -m src.api_collection.google_books
Offline: python -m src.api_collection.google_books --offline
API credentials are not stored in the manifest, snapshots, or logs.
"""
import argparse
import csv
import getpass
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import requests

from src.api_collection.open_library import ROOT, INTERIM, FetchError, jd, read_csv, sha, write_csv
from src.mit_collection.isbn import to_isbn13, is_valid_isbn13

BASE = "https://www.googleapis.com/books/v1/volumes"
RAW = Path("data/raw/google_books")
MANIFEST_FIELDS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes",
                   "request_kind", "http_status", "start_index", "max_results", "attempt", "cacheable"]
QUERY_FIELDS = ["query_id", "query_type", "query_isbn13", "query_title", "query_author", "status",
                "candidate_count", "page_count", "raw_item_rows", "duplicate_volume_occurrences",
                "first_reported_total", "last_reported_total", "stop_reason", "notes", "raw_files"]
PAGE_FIELDS = ["query_id", "search_method", "start_index", "max_results", "reported_total",
               "raw_item_count", "new_volume_count", "raw_file", "source_url"]
CANDIDATE_FIELDS = ["query_id", "candidate_id", "candidate_rank", "query_isbn13", "volume_id", "title",
                    "subtitle", "authors_raw", "publisher", "published_date_raw", "industry_identifiers_raw",
                    "categories_raw", "language_raw", "page_count_raw", "print_type", "availability_raw",
                    "identifier_match_status", "query_method", "page_start_index", "item_position", "raw_file"]
DUPLICATE_FIELDS = ["query_id", "volume_id", "reject_reason", "retained_candidate_id",
                    "retained_raw_file", "retained_page_start_index", "retained_item_position",
                    "raw_file", "search_method", "page_start_index", "item_position", "raw_item_json"]
RETRYABLE = {408, 429, 500, 502, 503, 504}


def redact(value, key):
    value = str(value)
    if key:
        for variant in {key, quote(key, safe=""), quote_plus(key)}:
            value = value.replace(variant, "[REDACTED]")
    return value


def canonical_url(query, start, limit):
    return BASE + "?" + urlencode({"q": query, "startIndex": start, "maxResults": limit,
                                   "printType": "books", "orderBy": "relevance", "projection": "full"})


def valid_payload(payload):
    if not isinstance(payload, dict) or "error" in payload:
        return False
    count = payload.get("totalItems")
    return (type(count) is int and count >= 0 and isinstance(payload.get("items", []), list)
            and all(isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"]
                    and isinstance(x.get("volumeInfo"), dict) for x in payload.get("items", [])))


def error_details(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("error"), dict):
        return ""
    error = payload["error"]
    raw_reasons = error.get("errors")
    reasons = [str(x.get("reason", "")) for x in raw_reasons if isinstance(x, dict)] if isinstance(raw_reasons, list) else []
    return "; ".join(x for x in [str(error.get("message", "")), *reasons] if x)


def retry_delay(headers, attempt):
    raw = headers.get("Retry-After", "")
    try:
        seconds = int(raw)
    except (ValueError, TypeError):
        try:
            seconds = (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            seconds = 0
    return max(2 ** attempt, 0, seconds)


class GoogleBooksCache:
    def __init__(self, root=ROOT, api_key="", offline=False, session=None, delay=1.1,
                 retries=3, timeout=(10, 35), sleep=time.sleep, clock=time.monotonic):
        self.root = Path(root)
        self.api_key = api_key
        self.offline = offline
        self.session = session if session is not None else requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "LibraryBookMetadataDataset/1.0"})
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self.sleep, self.clock = sleep, clock
        self.last = None
        self.halt_reason = ""
        self.manifest = self.root / RAW / "MANIFEST.csv"
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.cache = {}
        self.stats = Counter()
        if self.manifest.exists():
            for row in read_csv(self.manifest):
                if row["cacheable"] == "yes":
                    self.cache[row["source_url"]] = row

    def _get_cached(self, url):
        rec = self.cache[url]
        path = self.root / rec["file"]
        if not path.is_file() or sha(path.read_bytes()) != rec["sha256"]:
            raise FetchError(f"Missing or corrupt Google Books snapshot: {rec['file']}")
        try:
            payload = json.loads(path.read_bytes())
        except (ValueError, UnicodeDecodeError) as exc:
            raise FetchError("Invalid cached Google Books JSON") from exc
        if not valid_payload(payload):
            raise FetchError("Invalid cached Google Books response structure")
        self.stats["cache_hits"] += 1
        return payload, rec

    def _snapshot(self, url, start, limit, response, payload, attempt, cacheable):
        body = response.content
        # Do not save a response if a server unexpectedly reflects the live credential.
        if self.api_key and any(v.encode() in body for v in {self.api_key, quote(self.api_key, safe=""), quote_plus(self.api_key)}):
            raise FetchError("Response contained a credential; refused to save it")
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        ext = ".json" if payload is not None else ".body"
        path = self.root / RAW / "volumes" / f"{stamp}_{sha(url.encode())[:16]}_a{attempt}_{uuid4().hex[:12]}{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(body)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        record = {"file": path.relative_to(self.root).as_posix(), "source_url": url,
                  "retrieved_at_utc": now.isoformat(), "sha256": sha(body),
                  "rows": len(items) if isinstance(items, list) and cacheable else 0,
                  "notes": "Original response bytes" if cacheable else "Non-success or invalid Google Books response",
                  "request_kind": "volumes_search", "http_status": response.status_code,
                  "start_index": start, "max_results": limit, "attempt": attempt,
                  "cacheable": "yes" if cacheable else "no"}
        exists = self.manifest.exists() and self.manifest.stat().st_size > 0
        with self.manifest.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
            if not exists:
                w.writeheader()
            w.writerow(record)
        self.stats["snapshots"] += 1
        if cacheable:
            self.cache[url] = {k: str(v) for k, v in record.items()}
        return record

    def get(self, query, start, limit):
        url = canonical_url(query, start, limit)
        if url in self.cache:
            return self._get_cached(url)
        if self.offline:
            raise FetchError(f"Offline cache miss for Google Books startIndex={start}")
        if self.halt_reason:
            raise FetchError(self.halt_reason)
        if not self.api_key:
            raise FetchError("No Google Books API key; configure the private .env file or use --prompt-key")
        last_error = ""
        for attempt in range(1, self.retries + 1):
            if self.last is not None:
                self.sleep(max(0, self.delay - (self.clock() - self.last)))
            try:
                self.stats["requests"] += 1
                # The credential is passed through the HTTP client only, never into the canonical URL.
                response = self.session.get(url, params={"key": self.api_key}, timeout=self.timeout, allow_redirects=False)
            except requests.RequestException as exc:
                last_error = redact(f"{type(exc).__name__}: {exc}", self.api_key)
                self.last = self.clock()
                if attempt < self.retries:
                    self.sleep(2 ** attempt)
                continue
            self.last = self.clock()
            try:
                payload = json.loads(response.content)
            except (ValueError, UnicodeDecodeError):
                payload = None
            status = response.status_code
            valid = status == 200 and valid_payload(payload)
            rec = self._snapshot(url, start, limit, response, payload, attempt, valid)
            if valid:
                return payload, rec
            detail = redact(error_details(payload), self.api_key)
            last_error = f"HTTP {status}: {detail}" if detail else f"HTTP {status}"
            if status == 200:
                last_error = "HTTP 200 with malformed Google Books JSON"
            low = last_error.lower()
            daily = any(x in low for x in ("queries per day", "dailylimitexceeded", "daily limit", "daily quota"))
            if (status in (403, 429) and daily) or status in (400, 401, 403):
                self.halt_reason = last_error + "; check the API key, enabled API and quota before retrying"
                raise FetchError(self.halt_reason)
            if status not in RETRYABLE and status != 200:
                break
            if attempt < self.retries:
                wait = retry_delay(response.headers, attempt)
                if wait > 120:
                    self.halt_reason = f"{last_error}; server requests a long wait; resume later"
                    raise FetchError(self.halt_reason)
                self.sleep(wait)
        if last_error.startswith("HTTP 429"):
            self.halt_reason = last_error + "; stop new uncached requests for this run"
        raise FetchError(last_error or "Google Books request failed")


def verify_manifest(root=ROOT):
    manifest = Path(root) / RAW / "MANIFEST.csv"
    if not manifest.exists():
        return 0
    seen = set()
    for row in read_csv(manifest):
        path = Path(root) / row["file"]
        if row["file"] in seen or not path.is_file() or sha(path.read_bytes()) != row["sha256"]:
            raise FetchError(f"Google Books manifest integrity failure: {row['file']}")
        seen.add(row["file"])
        if any(k.lower() == "key" for k, _ in parse_qsl(urlsplit(row["source_url"]).query)):
            raise FetchError("Unexpected API credential in manifest URL")
    return len(seen)


def quoted_search(value):
    # Maintain the MIT original in the plan; remove quotes only inside the search phrase.
    return '"' + " ".join(value.replace('"', " ").split()) + '"'


def query_terms(query):
    if query["query_type"] == "isbn":
        if not is_valid_isbn13(query["isbn13"]):
            raise ValueError(f"Invalid ISBN-13: {query['isbn13']}")
        return [("isbn_search", "isbn:" + query["isbn13"])]
    if query["query_type"] == "title_author":
        title = query["query_title"].strip()
        if not title:
            raise ValueError("No title for search")
        title_q = "intitle:" + quoted_search(title)
        author = query["query_author"].strip()
        # Convert one common LAST, FIRST citation form into a searchable name; leave raw metadata unchanged.
        if author.count(",") == 1 and " and " not in author.casefold():
            last, first = author.split(",", 1)
            author = first.strip() + " " + last.strip()
        if author:
            return [("title_author_search", title_q + " inauthor:" + quoted_search(author)),
                    ("title_only_search", title_q)]
        return [("title_only_search", title_q)]
    raise ValueError(f"Unknown query type: {query['query_type']}")


def make_candidate(query, item, rank, method, start, position, raw_file):
    info = item["volumeInfo"]
    ids = info.get("industryIdentifiers")
    returned = {to_isbn13(x.get("identifier", "")) for x in ids if isinstance(x, dict)} if isinstance(ids, list) else set()
    returned.discard("")
    requested = query["isbn13"]
    match = ("requested_isbn_present" if requested in returned else
             "returned_isbn_differs" if returned else "returned_isbn_missing") if requested else "title_review"
    return {"query_id": query["query_id"], "candidate_id": f'{query["query_id"]}:{item["id"]}',
            "candidate_rank": rank, "query_isbn13": requested, "volume_id": item["id"],
            "title": info.get("title", ""), "subtitle": info.get("subtitle", ""), "authors_raw": jd(info.get("authors")),
            "publisher": info.get("publisher", ""), "published_date_raw": info.get("publishedDate", ""),
            "industry_identifiers_raw": jd(ids), "categories_raw": jd(info.get("categories")),
            "language_raw": info.get("language", ""), "page_count_raw": info.get("pageCount", ""),
            "print_type": info.get("printType", ""),
            "availability_raw": jd({k: item[k] for k in ("accessInfo", "saleInfo") if k in item}),
            "identifier_match_status": match, "query_method": method, "page_start_index": start,
            "item_position": position, "raw_file": raw_file}


def collect_query(client, query, page_size=10, max_pages=10, duplicate_rows=None):
    """Collect distinct volumes per query and optionally record every repeated raw item.

    The same volume in a different query is retained for downstream matching.
    The existing return tuple is unchanged for backward compatibility.
    """
    if duplicate_rows is None:
        duplicate_rows = []
    result = {"query_id": query["query_id"], "query_type": query["query_type"], "query_isbn13": query["isbn13"],
              "query_title": query["query_title"], "query_author": query["query_author"], "status": "error",
              "candidate_count": 0, "page_count": 0, "raw_item_rows": 0, "duplicate_volume_occurrences": 0,
              "first_reported_total": "", "last_reported_total": "", "stop_reason": "", "notes": "", "raw_files": ""}
    pages, candidates, seen = [], [], {}
    reasons = []
    try:
        terms = query_terms(query)
        for method, term in terms:
            start = 0
            stop = ""
            for index in range(max_pages):
                payload, meta = client.get(term, start, page_size)
                items = payload.get("items", [])
                total = payload["totalItems"]
                new = 0
                for position, item in enumerate(items, 1):
                    if item["id"] in seen:
                        result["duplicate_volume_occurrences"] += 1
                        first = seen[item["id"]]
                        duplicate_rows.append({
                            "query_id": query["query_id"],
                            "volume_id": item["id"],
                            "reject_reason": "duplicate_volume_within_query",
                            "retained_candidate_id": first["candidate_id"],
                            "retained_raw_file": first["raw_file"],
                            "retained_page_start_index": first["page_start_index"],
                            "retained_item_position": first["item_position"],
                            "raw_file": meta["file"],
                            "search_method": method,
                            "page_start_index": start,
                            "item_position": position,
                            "raw_item_json": jd(item),
                        })
                        continue
                    new += 1
                    candidate = make_candidate(query, item, len(candidates) + 1, method, start, position, meta["file"])
                    seen[item["id"]] = candidate
                    candidates.append(candidate)
                pages.append({"query_id": query["query_id"], "search_method": method, "start_index": start,
                              "max_results": page_size, "reported_total": total, "raw_item_count": len(items),
                              "new_volume_count": new, "raw_file": meta["file"], "source_url": meta["source_url"]})
                result["raw_item_rows"] += len(items)
                if not items:
                    stop = "empty_page"
                    if start < total:
                        reasons.append("API totalItems exceeds the retrievable items")
                    break
                if new == 0:
                    stop = "repeated_page"
                    reasons.append("API returned no new volume IDs; stopped repeated pagination")
                    break
                start += len(items)
                if total > 0 and start >= total:
                    stop = "reported_total_reached"
                    break
            else:
                stop = "page_cap_reached"
            result["stop_reason"] = stop
            if stop == "page_cap_reached":
                result["status"] = "capped"
                reasons.append("Increase --max-pages and rerun to continue from the verified cache")
                break
            if candidates:
                result["status"] = "candidates_found"
                break
            # Only try title-only fallback when title+author produced no items and no errors.
            if method == "title_author_search" and len(terms) > 1:
                reasons.append("Title+author produced no candidates; tried title-only search")
            result["status"] = "not_found"
    except (FetchError, ValueError) as exc:
        result["status"] = "partial_error" if candidates or pages else "error"
        result["stop_reason"] = "request_error"
        reasons.append(str(exc))
    result["candidate_count"] = len(candidates)
    result["page_count"] = len(pages)
    result["notes"] = "; ".join(reasons)
    result["raw_files"] = jd([p["raw_file"] for p in pages])
    if pages:
        result["first_reported_total"] = pages[0]["reported_total"]
        result["last_reported_total"] = pages[-1]["reported_total"]
    assert result["raw_item_rows"] == len(candidates) + result["duplicate_volume_occurrences"]
    return result, candidates, pages


def load_api_key(root=ROOT, environ=None):
    """Read a private .env file or a session variable, never a committed Python literal."""
    environ = os.environ if environ is None else environ
    value = environ.get("GOOGLE_BOOKS_API_KEY", "").strip()
    if value:
        return value
    path = Path(root) / ".env"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if sep and name.strip() == "GOOGLE_BOOKS_API_KEY":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            return value.strip()
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--prompt-key", action="store_true", help="Read an API key without echoing it")
    parser.add_argument("--page-size", type=int, default=10)
    parser.add_argument("--max-pages", type=int, default=10)
    args = parser.parse_args()
    if not (1 <= args.page_size <= 40 and args.max_pages >= 1):
        raise SystemExit("page size must be 1..40; max-pages must be positive")
    key = "" if args.offline else load_api_key(ROOT)
    if not args.offline and args.prompt_key:
        key = getpass.getpass("Google Books API key (hidden): ").strip()
    if not args.offline and not key:
        raise SystemExit("Set GOOGLE_BOOKS_API_KEY in the private .env file or use --prompt-key. Do not commit credentials.")
    plan = ROOT / INTERIM / "query_plan.csv"
    queries = read_csv(plan)
    if not queries or len({r["query_id"] for r in queries}) != len(queries):
        raise SystemExit("Invalid query plan")
    selected = queries
    if args.pilot:
        selected = [next(r for r in queries if r["query_type"] == kind) for kind in ("isbn", "title_author")
                    if any(r["query_type"] == kind for r in queries)]
    verify_manifest(ROOT)
    client = GoogleBooksCache(api_key=key, offline=args.offline)
    results, candidates, pages, duplicate_rows = [], [], [], []
    for i, query in enumerate(selected, 1):
        result, items, page_rows = collect_query(client, query, args.page_size, args.max_pages, duplicate_rows=duplicate_rows)
        results.append(result)
        candidates.extend(items)
        pages.extend(page_rows)
        print(f"[{i}/{len(selected)}] {query['query_id'][:32]}: {result['status']} ({len(items)} candidates, {len(page_rows)} pages)", flush=True)
    assert len(results) == len(selected)
    assert sum(r["candidate_count"] for r in results) == len(candidates)
    assert sum(r["page_count"] for r in results) == len(pages)
    assert len({c["candidate_id"] for c in candidates}) == len(candidates)
    assert len(duplicate_rows) == sum(r["duplicate_volume_occurrences"] for r in results)
    assert sum(r["raw_item_rows"] for r in results) == len(candidates) + len(duplicate_rows)
    suffix = "_pilot" if args.pilot else ""
    out = ROOT / INTERIM
    write_csv(out / f"google_books_queries{suffix}.csv", QUERY_FIELDS, results)
    write_csv(out / f"google_books_candidates{suffix}.csv", CANDIDATE_FIELDS, candidates)
    write_csv(out / f"google_books_pages{suffix}.csv", PAGE_FIELDS, pages)
    write_csv(ROOT / "data" / "rejected" / f"google_books_pagination_duplicates{suffix}.csv",
              DUPLICATE_FIELDS, duplicate_rows)
    counts = Counter(r["status"] for r in results)
    summary = {"pilot": args.pilot, "offline": args.offline, "query_plan_count": len(queries),
               "processed_queries": len(results), "status_counts": dict(sorted(counts.items())),
               "candidate_rows": len(candidates), "page_rows": len(pages), "queries_with_multiple_pages": sum(r["page_count"] > 1 for r in results),
               "raw_item_rows": sum(r["raw_item_rows"] for r in results),
               "duplicate_volume_occurrences": sum(r["duplicate_volume_occurrences"] for r in results),
               "identifier_match_status_counts": dict(sorted(Counter(c["identifier_match_status"] for c in candidates).items())),
               "pagination_stop_counts": dict(sorted(Counter(r["stop_reason"] for r in results).items())),
               "requests": client.stats["requests"], "cache_hits": client.stats["cache_hits"],
               "new_snapshots": client.stats["snapshots"], "manifest_hashes_verified": verify_manifest(ROOT),
               "page_size": args.page_size, "max_pages_per_search": args.max_pages, "query_plan_sha256": sha(plan.read_bytes())}
    (out / f"google_books_summary{suffix}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if counts["error"] or counts["partial_error"] or counts["capped"]:
        first = next(r["notes"] for r in results if r["status"] in ("error", "partial_error", "capped"))
        print(f"INCOMPLETE: {first}")
        print("Resume the same command after resolving the issue. Valid saved pages are reused.")
        raise SystemExit(1)
    print("PASS: query coverage, pagination reconciliation, candidate IDs and raw snapshot hashes")


if __name__ == "__main__":
    main()
