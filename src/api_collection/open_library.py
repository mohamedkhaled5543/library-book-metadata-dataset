"""Person 2, stage 2: collect Open Library edition, work, and search snapshots.

Network run: python -m src.api_collection.open_library --pilot
Full run:    python -m src.api_collection.open_library
Offline:     python -m src.api_collection.open_library --offline

Raw bytes are immutable. Cache entries are verified with SHA-256 before use.
Search hits are candidates, not confirmed matches.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
from uuid import uuid4

import requests

from src.mit_collection.isbn import is_valid_isbn13

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://openlibrary.org"
RAW = Path("data/raw/open_library")
INTERIM = Path("data/interim/api_collection")
MANIFEST_FIELDS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes",
                   "request_kind", "http_status", "final_url", "redirects", "attempt", "cacheable"]
CANDIDATE_FIELDS = ["query_id", "query_isbn13", "candidate_id", "candidate_rank", "record_level",
                    "edition_key", "work_key", "title", "publication_date_raw", "first_publish_year",
                    "isbn10_raw", "isbn13_raw", "publisher_raw", "languages_raw", "subjects_raw",
                    "author_keys_raw", "author_names_raw", "availability_raw",
                    "primary_raw_file", "work_raw_file", "query_method", "work_status"]
QUERY_FIELDS = ["query_id", "query_type", "query_isbn13", "query_title", "query_author",
                "status", "candidate_count", "notes", "primary_raw_file", "fallback_raw_file"]
AUTHORS_FIELDS = ["query_id", "candidate_id", "author_key", "primary_raw_file", "work_raw_file"]
SEARCH_FIELDS = "key,title,author_key,author_name,first_publish_year,edition_key,isbn,language,subject,publisher,ebook_access,has_fulltext,public_scan_b"
WORK_RE = re.compile(r"^(?:/works/)?(OL\d+W)$")
AUTHOR_RE = re.compile(r"^(?:/authors/)?(OL\d+A)$")
EDITION_RE = re.compile(r"^(?:/books/)?(OL\d+M)$")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def jd(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")) if value is not None else ""


def list_(value):
    return value if isinstance(value, list) else []


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def key_for(value, pattern, prefix):
    if isinstance(value, dict):
        value = value.get("key", "")
    if not isinstance(value, str):
        return ""
    match = pattern.fullmatch(value)
    return prefix + match.group(1) if match else ""


def author_refs(*objects):
    refs = []
    for obj in objects:
        for item in list_(obj.get("authors")) + list_(obj.get("author_key")):
            if isinstance(item, dict) and "author" in item:
                item = item["author"]
            ref = key_for(item, AUTHOR_RE, "/authors/")
            if ref and ref not in refs:
                refs.append(ref)
    return refs


def valid_payload(obj, kind):
    """Avoid treating malformed successful responses as permanent cache hits."""
    if not isinstance(obj, dict):
        return False
    if kind == "isbn":
        return bool(key_for(obj.get("key"), EDITION_RE, "/books/") and obj.get("title"))
    if kind == "works":
        return bool(key_for(obj.get("key"), WORK_RE, "/works/"))
    if kind == "search":
        return isinstance(obj.get("docs"), list)
    if kind == "authors":
        return bool(key_for(obj.get("key"), AUTHOR_RE, "/authors/"))
    return True


class FetchError(RuntimeError):
    """Transport/server error, missing cache or failed raw integrity."""


class JsonCache:
    def __init__(self, root=ROOT, offline=False, session=None, delay=1.1, retries=3,
                 timeout=(10, 35), contact_email="", sleep=time.sleep, clock=time.monotonic):
        self.root = Path(root)
        self.offline = offline
        self.session = session if session is not None else requests.Session()
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self.sleep, self.clock = sleep, clock
        self.last = None
        self.halt_reason = ""
        self.manifest = self.root / RAW / "MANIFEST.csv"
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.index = {}
        self.stats = Counter()
        self.session.headers.update({"Accept": "application/json", "User-Agent":
            "LibraryBookMetadataDataset/1.0 (university coursework" +
            (f"; contact: {contact_email}" if contact_email else "") + ")"})
        if self.manifest.exists():
            for row in read_csv(self.manifest):
                if row["cacheable"] == "yes":
                    self.index[row["source_url"]] = row

    def _read_cache(self, url):
        row = self.index[url]
        path = self.root / row["file"]
        if not path.is_file() or sha(path.read_bytes()) != row["sha256"]:
            raise FetchError(f"Raw cache SHA256 mismatch/missing: {row['file']}")
        self.stats["cache_hits"] += 1
        if row["http_status"] == "404":
            return "not_found", None, row
        try:
            obj = json.loads(path.read_bytes())
        except (ValueError, UnicodeDecodeError) as exc:
            raise FetchError(f"Invalid cached JSON: {row['file']}") from exc
        if not valid_payload(obj, row["request_kind"]):
            raise FetchError(f"Unexpected cached response shape: {row['file']}")
        return "ok", obj, row

    def _snapshot(self, url, kind, response, obj, attempt):
        body = response.content
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        suffix = ".json" if obj is not None else ".body"
        # Windows can return the same timestamp for consecutive fast responses.
        # The attempt and random identifier prevent collisions without overwriting raw bytes.
        name = f"{stamp}_{sha(url.encode())[:16]}_a{attempt}_{uuid4().hex[:12]}{suffix}"
        path = self.root / RAW / kind / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(body)
        status = response.status_code
        valid = status == 200 and valid_payload(obj, kind)
        cacheable = valid or status == 404
        rows = (len(obj["docs"]) if isinstance(obj, dict) and isinstance(obj.get("docs"), list)
                else 1 if valid else 0)
        record = {"file": path.relative_to(self.root).as_posix(), "source_url": url,
                  "retrieved_at_utc": now.isoformat(), "sha256": sha(body), "rows": rows,
                  "notes": "Original response bytes" if valid else ("Not found" if status == 404 else "Non-success or invalid JSON"),
                  "request_kind": kind, "http_status": status,
                  "final_url": response.url,
                  "redirects": jd([{"status": x.status_code, "url": x.url, "location": x.headers.get("Location", "")}
                                  for x in response.history]),
                  "attempt": attempt, "cacheable": "yes" if cacheable else "no"}
        exists = self.manifest.exists() and self.manifest.stat().st_size > 0
        with self.manifest.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
            if not exists:
                writer.writeheader()
            writer.writerow(record)
        self.stats["snapshots"] += 1
        if cacheable:
            self.index[url] = {k: str(v) for k, v in record.items()}
        return record

    def _request(self, url):
        """Follow redirects explicitly so every actual request respects the delay."""
        current, history = url, []
        for _ in range(9):
            target = urlsplit(current)
            if target.scheme != "https" or target.hostname not in ("openlibrary.org", "www.openlibrary.org"):
                raise requests.RequestException(f"Unsafe or unexpected redirect: {current}")
            if self.last is not None:
                self.sleep(max(0, self.delay - (self.clock() - self.last)))
            try:
                self.stats["requests"] += 1
                response = self.session.get(current, timeout=self.timeout, allow_redirects=False)
            finally:
                self.last = self.clock()
            if response.status_code not in (301, 302, 303, 307, 308) or not response.headers.get("Location"):
                response.history = history
                return response
            history.append(response)
            current = urljoin(current, response.headers["Location"])
        raise requests.TooManyRedirects(f"Redirect limit exceeded: {url}")

    def get(self, url, kind):
        if url in self.index:
            return self._read_cache(url)
        if self.offline:
            raise FetchError(f"Offline cache miss: {url}")
        if self.halt_reason:
            raise FetchError(self.halt_reason)
        error = ""
        for attempt in range(1, self.retries + 1):
            try:
                response = self._request(url)
            except requests.RequestException as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempt < self.retries:
                    self.sleep(min(60, 2 ** attempt))
                continue
            self.last = self.clock()
            try:
                obj = json.loads(response.content)
            except (ValueError, UnicodeDecodeError):
                obj = None
            record = self._snapshot(url, kind, response, obj, attempt)
            status = response.status_code
            self.stats["redirects"] += len(response.history)
            if status == 200 and valid_payload(obj, kind):
                return "ok", obj, record
            if status == 404:
                return "not_found", None, record
            error = f"HTTP {status}" if status != 200 else "Malformed or unexpected JSON response"
            if status not in (408, 429, 500, 502, 503, 504) and status != 200:
                break
            if attempt < self.retries:
                try:
                    retry_after = int(response.headers.get("Retry-After", "0"))
                except ValueError:
                    retry_after = 0
                # No immediate retry if the server requests a long delay.
                if retry_after > 120:
                    self.halt_reason = f"{error}: Retry-After {retry_after}s; retry later"
                    raise FetchError(self.halt_reason)
                self.sleep(max(min(60, 2 ** attempt), retry_after))
        if error in ("HTTP 429", "HTTP 403"):
            self.halt_reason = f"{error}: stop new requests for this run; retry later"
        raise FetchError(f"{url}: {error}")


def availability(obj):
    return {k: obj[k] for k in ("ebook_access", "has_fulltext", "public_scan_b", "ocaid", "ebooks",
                                "availability") if k in obj}


def make_candidate(query, primary, work, rank, method, record_level, primary_file, work_file="", work_status="not_requested"):
    edition_key = key_for(primary.get("key"), EDITION_RE, "/books/")
    work_key = key_for(work.get("key"), WORK_RE, "/works/")
    if not work_key:
        work_key = key_for(primary.get("key"), WORK_RE, "/works/")
    if not work_key:
        work_key = next((x for x in (key_for(v, WORK_RE, "/works/") for v in list_(primary.get("works"))) if x), "")
    refs = author_refs(primary, work)
    if record_level == "edition":
        isbn10, isbn13 = primary.get("isbn_10"), primary.get("isbn_13")
    else:
        # Search ISBN list covers the work's multiple editions; do not treat it as an edition ISBN.
        values = list_(primary.get("isbn"))
        isbn10 = [v for v in values if isinstance(v, str) and len(v.replace("-", "")) == 10]
        isbn13 = [v for v in values if isinstance(v, str) and len(v.replace("-", "")) == 13]
    return {"query_id": query["query_id"], "query_isbn13": query["isbn13"],
            "candidate_id": f'{query["query_id"]}:{rank}', "candidate_rank": rank, "record_level": record_level,
            "edition_key": edition_key, "work_key": work_key, "title": primary.get("title") or work.get("title", ""),
            "publication_date_raw": primary.get("publish_date", ""), "first_publish_year": primary.get("first_publish_year", ""),
            "isbn10_raw": jd(isbn10), "isbn13_raw": jd(isbn13), "publisher_raw": jd(primary.get("publishers", primary.get("publisher"))),
            "languages_raw": jd(primary.get("languages", primary.get("language"))),
            "subjects_raw": jd(work.get("subjects", primary.get("subjects", primary.get("subject")))),
            "author_keys_raw": jd(refs), "author_names_raw": jd(primary.get("author_name")),
            "availability_raw": jd(availability(primary)), "primary_raw_file": primary_file, "work_raw_file": work_file,
            "query_method": method, "work_status": work_status}


def collect_query(client, query, search_limit=5):
    q = {"query_id": query["query_id"], "query_type": query["query_type"], "query_isbn13": query["isbn13"],
         "query_title": query["query_title"], "query_author": query["query_author"], "status": "error",
         "candidate_count": 0, "notes": "", "primary_raw_file": "", "fallback_raw_file": ""}
    candidates = []
    try:
        if query["query_type"] == "isbn":
            isbn = query["isbn13"]
            if not is_valid_isbn13(isbn):
                raise FetchError(f"Invalid ISBN-13: {isbn}")
            status, obj, meta = client.get(f"{BASE}/isbn/{isbn}.json", "isbn")
            q["primary_raw_file"] = meta["file"]
            if status == "not_found":
                q["status"] = "not_found"
                q["notes"] = "No Open Library edition for this ISBN"
                return q, candidates
            if not key_for(obj.get("key"), EDITION_RE, "/books/") or not obj.get("title"):
                raise FetchError("Successful ISBN response lacks edition ID or title")
            work = {}
            work_file = ""
            work_status = "no_work_reference"
            work_ref = next((x for x in (key_for(v, WORK_RE, "/works/") for v in list_(obj.get("works"))) if x), "")
            if work_ref:
                try:
                    work_status, work_data, work_meta = client.get(f"{BASE}{work_ref}.json", "works")
                    work = work_data or {}
                    work_file = work_meta["file"]
                except FetchError as exc:
                    work_status = "error"
                    q["notes"] = str(exc)
            returned = list_(obj.get("isbn_13"))
            if returned and isbn not in returned:
                caution = "Returned edition ISBN list does not contain the requested ISBN; review candidate"
                q["notes"] = "; ".join(x for x in (q["notes"], caution) if x)
            candidates.append(make_candidate(query, obj, work, 1, "isbn_lookup", "edition", meta["file"], work_file, work_status))
            q["status"] = "partial_error" if work_status == "error" else "found"
        elif query["query_type"] == "title_author":
            title, author = query["query_title"].strip(), query["query_author"].strip()
            if not title:
                raise FetchError("Missing title for title search")
            params = {"title": title, "limit": search_limit, "fields": SEARCH_FIELDS}
            if author:
                params["author"] = author
            status, obj, meta = client.get(f"{BASE}/search.json?{urlencode(params)}", "search")
            q["primary_raw_file"] = meta["file"]
            if status == "ok" and not isinstance(obj.get("docs"), list):
                raise FetchError("Search response lacks docs list")
            docs = list_(obj.get("docs")) if obj else []
            method = "title_author_search" if author else "title_only_search"
            selected_file = meta["file"]
            if not docs and author:
                params.pop("author")
                status, obj, meta2 = client.get(f"{BASE}/search.json?{urlencode(params)}", "search")
                q["fallback_raw_file"] = meta2["file"]
                if status == "ok" and not isinstance(obj.get("docs"), list):
                    raise FetchError("Fallback response lacks docs list")
                docs = list_(obj.get("docs")) if obj else []
                method, selected_file = "title_only_search", meta2["file"]
            for rank, doc in enumerate(docs, 1):
                if not isinstance(doc, dict):
                    raise FetchError("Malformed search candidate")
                candidates.append(make_candidate(query, doc, {}, rank, method, "work_search", selected_file))
            q["status"] = "candidates_found" if candidates else "not_found"
            q["notes"] = "Search results require later matching review; no automatic acceptance"
        else:
            raise FetchError(f"Unknown query type: {query['query_type']}")
    except FetchError as exc:
        q["status"] = "error"
        q["notes"] = str(exc)
    q["candidate_count"] = len(candidates)
    return q, candidates


def verify_manifest(root):
    manifest = root / RAW / "MANIFEST.csv"
    if not manifest.exists():
        return 0
    unique = set()
    for row in read_csv(manifest):
        path = root / row["file"]
        if row["file"] in unique:
            raise FetchError(f"Duplicate manifest file: {row['file']}")
        unique.add(row["file"])
        if not path.is_file() or sha(path.read_bytes()) != row["sha256"]:
            raise FetchError(f"Manifest SHA256 mismatch/missing: {row['file']}")
    return len(unique)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true", help="One ISBN and one title query for sample testing")
    parser.add_argument("--offline", action="store_true", help="No network; rebuild from verified cached snapshots")
    parser.add_argument("--contact-email", default=os.environ.get("OPEN_LIBRARY_CONTACT", ""))
    args = parser.parse_args()
    queries = read_csv(ROOT / INTERIM / "query_plan.csv")
    if not queries or len({x["query_id"] for x in queries}) != len(queries):
        raise SystemExit("Invalid query plan; re-run prepare_queries")
    selected = queries
    if args.pilot:
        selected = [next(q for q in queries if q["query_type"] == kind) for kind in ("isbn", "title_author")
                    if any(q["query_type"] == kind for q in queries)]
    client = JsonCache(offline=args.offline, contact_email=args.contact_email)
    results, candidates = [], []
    for i, query in enumerate(selected, 1):
        row, items = collect_query(client, query)
        results.append(row)
        candidates.extend(items)
        print(f"[{i}/{len(selected)}] {query['query_id'][:32]}: {row['status']} ({len(items)} candidates)", flush=True)
    authors = [{"query_id": c["query_id"], "candidate_id": c["candidate_id"], "author_key": key,
                "primary_raw_file": c["primary_raw_file"], "work_raw_file": c["work_raw_file"]}
               for c in candidates for key in json.loads(c["author_keys_raw"] or "[]")]
    assert sum(int(r["candidate_count"]) for r in results) == len(candidates)
    assert len({c["candidate_id"] for c in candidates}) == len(candidates)
    assert len(results) == len(selected)
    suffix = "_pilot" if args.pilot else ""
    out = ROOT / INTERIM
    write_csv(out / f"open_library_queries{suffix}.csv", QUERY_FIELDS, results)
    write_csv(out / f"open_library_candidates{suffix}.csv", CANDIDATE_FIELDS, candidates)
    write_csv(out / f"open_library_author_refs{suffix}.csv", AUTHORS_FIELDS, authors)
    counts = Counter(r["status"] for r in results)
    summary = {"pilot": args.pilot, "offline": args.offline, "query_plan_count": len(queries),
               "processed_queries": len(selected), "status_counts": dict(sorted(counts.items())),
               "candidate_rows": len(candidates), "author_ref_rows": len(authors),
               "unique_author_refs": len({r["author_key"] for r in authors}), "requests": client.stats["requests"],
               "cache_hits": client.stats["cache_hits"], "redirects_observed": client.stats["redirects"],
               "new_snapshots": client.stats["snapshots"], "manifest_hashes_verified": verify_manifest(ROOT),
               "query_plan_sha256": sha((ROOT / INTERIM / "query_plan.csv").read_bytes())}
    (out / f"open_library_summary{suffix}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    errors = counts["error"] + counts["partial_error"]
    if errors:
        print("INCOMPLETE: retry after resolving errors. Existing good snapshots will be reused.")
        raise SystemExit(1)
    print("PASS: query coverage, candidate counts, all saved response hashes")


if __name__ == "__main__":
    main()
