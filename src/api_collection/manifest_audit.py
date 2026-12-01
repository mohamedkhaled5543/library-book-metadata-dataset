"""Stage 5: build a verified unified manifest from all three original source manifests.

Run: python -m src.api_collection.manifest_audit
No network, no edits to source snapshots or Person 1's files.
"""
import csv
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, urlsplit

from src.api_collection.open_library import ROOT, INTERIM, read_csv, sha, write_csv

COMMON = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes",
          "source", "request_kind", "http_status", "cacheable", "source_manifest"]
AUX_FIELDS = ["file", "classification", "observed_sha256", "declared_sha256", "status", "notes"]
SOURCES = {
    "MIT": Path("data/MANIFEST.csv"),
    "Open Library": Path("data/raw/open_library/MANIFEST.csv"),
    "Google Books": Path("data/raw/google_books/MANIFEST.csv"),
}
RAW_DIRS = {"MIT": Path("data/raw/mit_pages"), "Open Library": Path("data/raw/open_library"),
            "Google Books": Path("data/raw/google_books")}


class AuditError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def relative_file(root, name):
    """Require an existing project-relative raw path without traversal."""
    raw = PurePosixPath(name.replace("\\", "/"))
    require(not raw.is_absolute() and ".." not in raw.parts and ":" not in str(raw),
            f"Unsafe source path: {name}")
    require(raw.parts[:2] == ("data", "raw"), f"File is not in data/raw: {name}")
    path = root.joinpath(*raw.parts)
    require(path.is_file() and path.resolve().is_relative_to(root.resolve()), f"Missing/unsafe raw file: {name}")
    return raw.as_posix(), path


def utc_timestamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError) as exc:
        raise AuditError(f"Invalid retrieval timestamp: {value!r}") from exc
    require(stamp.utcoffset() == timedelta(0), f"Retrieval timestamp is not UTC: {value}")
    return value


def no_credentials(url):
    require(urlsplit(url).scheme == "https" and bool(urlsplit(url).hostname), f"Invalid HTTPS source URL: {url}")
    require(not any(k.casefold() in ("key", "api_key", "apikey", "access_token", "token")
                    for k, _ in parse_qsl(urlsplit(url).query)), "Credential parameter found in source URL")
    return url


def checked_hash(path, declared):
    require(bool(re.fullmatch(r"[a-fA-F0-9]{64}", declared)), f"Invalid SHA256: {path.name}")
    require(sha(path.read_bytes()) == declared.lower(), f"SHA256 mismatch: {path}")
    return declared.lower()


def as_count(value, label):
    try:
        n = int(value)
    except (TypeError, ValueError) as exc:
        raise AuditError(f"Invalid row count for {label}: {value!r}") from exc
    require(n >= 0, f"Negative row count for {label}")
    return n


def collect_mit(root):
    manifest = SOURCES["MIT"]
    readings = read_csv(root / "data/final/mit_reading_items.csv")
    registry = read_csv(root / "data/course_sources.csv")
    counts = Counter(r["course_id"] for r in readings)
    registry_ids = {r["course_id"] for r in registry}
    require(len(registry_ids) == len(registry), "Duplicate MIT registry course ID")
    require(10 <= len(registry_ids) <= 15, "MIT course count outside project specification")
    rows = read_csv(root / manifest)
    require(len(rows) == len(registry_ids) and {r["course_id"] for r in rows} == registry_ids,
            "MIT manifest does not cover the course registry")
    require(set(counts).issubset(registry_ids), "MIT reading refers to unknown course")
    result = []
    for r in rows:
        file, path = relative_file(root, r["local_path"])
        count = as_count(r["row_count"], file)
        require(count == counts[r["course_id"]], f"MIT reading row count mismatch: {r['course_id']}")
        require(r["http_status"] == "200", f"MIT manifest has unsuccessful page: {file}")
        result.append(dict(file=file, source_url=no_credentials(r["source_url"]), retrieved_at_utc=utc_timestamp(r["retrieved_at_utc"]),
                           sha256=checked_hash(path, r["sha256"]), rows=count, notes=r["notes"], source="MIT",
                           request_kind="reading_page", http_status=r["http_status"], cacheable="yes",
                           source_manifest=manifest.as_posix()))
    require(sum(r["rows"] for r in result) == len(readings), "MIT reading totals do not reconcile")
    return result


def response_rows(path, source, row):
    status = str(row["http_status"])
    cached = row["cacheable"]
    require(cached in ("yes", "no"), f"Invalid cache flag: {path.name}")
    if cached == "no":
        return 0
    if source == "Open Library" and status == "404":
        return 0
    require(status == "200", f"Invalid cacheable HTTP status: {path.name}")
    try:
        obj = json.loads(path.read_bytes())
    except (ValueError, UnicodeDecodeError) as exc:
        raise AuditError(f"Invalid cacheable JSON: {path.name}") from exc
    require(isinstance(obj, dict), f"Raw JSON is not an object: {path.name}")
    if source == "Open Library":
        if row["request_kind"] == "search":
            require(isinstance(obj.get("docs"), list), f"Missing Open Library docs: {path.name}")
            return len(obj["docs"])
        require(row["request_kind"] in ("isbn", "works", "authors"), f"Unknown Open Library request kind: {row['request_kind']}")
        return 1
    require(row["request_kind"] == "volumes_search", "Unknown Google Books request kind")
    require(type(obj.get("totalItems")) is int and isinstance(obj.get("items", []), list), f"Malformed Google Books JSON: {path.name}")
    return len(obj.get("items", []))


def collect_api(root, source):
    manifest = SOURCES[source]
    rows = read_csv(root / manifest)
    require(bool(rows), f"{source} manifest has no snapshots")
    result = []
    for r in rows:
        file, path = relative_file(root, r["file"])
        require(file.startswith(RAW_DIRS[source].as_posix() + "/"), f"Wrong source directory: {file}")
        count = as_count(r["rows"], file)
        require(count == response_rows(path, source, r), f"Raw response row count mismatch: {file}")
        result.append(dict(file=file, source_url=no_credentials(r["source_url"]), retrieved_at_utc=utc_timestamp(r["retrieved_at_utc"]),
                           sha256=checked_hash(path, r["sha256"]), rows=count, notes=r["notes"], source=source,
                           request_kind=r["request_kind"], http_status=r["http_status"], cacheable=r["cacheable"],
                           source_manifest=manifest.as_posix()))
    return result


def verify_inventory(root, records):
    files = [r["file"] for r in records]
    require(len(files) == len(set(files)), "Duplicate snapshot path in source manifests")
    expected = set(files)
    observed = set()
    for source, directory in RAW_DIRS.items():
        for path in (root / directory).rglob("*"):
            if path.is_file() and path.relative_to(root) != SOURCES[source]:
                observed.add(path.relative_to(root).as_posix())
    require(expected == observed,
            f"Source snapshot inventory mismatch. Untracked: {sorted(observed-expected)}; absent: {sorted(expected-observed)}")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_summary(summary, expected, label):
    for name, value in expected.items():
        require(summary.get(name) == value, f"{label} summary mismatch in {name}: expected {value!r}, found {summary.get(name)!r}")


def validate_outputs(root, records):
    """Cross-check full stage outputs, row coverage and raw-file lineage."""
    base = root / INTERIM
    index = {r["file"]: r for r in records}
    plan = read_csv(base / "query_plan.csv")
    query_ids = {r["query_id"] for r in plan}
    plan_sha = sha((base / "query_plan.csv").read_bytes())
    require(plan and len(query_ids) == len(plan), "Query plan absent or duplicate query IDs")
    stage1 = read_json(base / "query_summary.json")
    check_summary(stage1, {"unique_queries": len(plan), "input_sha256": sha((root / "data/final/mit_reading_items.csv").read_bytes())}, "Stage 1")
    def linked(file, source, optional=False):
        if not file and optional:
            return
        require(file in index, f"Unmanifested raw lineage path: {file}")
        require(index[file]["source"] == source and index[file]["cacheable"] == "yes",
                f"Raw lineage points to wrong source/non-cacheable response: {file}")

    outcomes = {}
    for prefix, source, allowed in (("open_library", "Open Library", {"found", "candidates_found", "not_found"}),
                                    ("google_books", "Google Books", {"candidates_found", "not_found"})):
        queries = read_csv(base / f"{prefix}_queries.csv")
        candidates = read_csv(base / f"{prefix}_candidates.csv")
        summary = read_json(base / f"{prefix}_summary.json")
        require(len(queries) == len(query_ids) and {r["query_id"] for r in queries} == query_ids,
                f"{source} query coverage mismatch")
        require(all(r["status"] in allowed for r in queries), f"{source} contains unresolved transport or paging errors")
        require(len({r["candidate_id"] for r in candidates}) == len(candidates), f"{source} duplicate candidate ID")
        counts = Counter(r["query_id"] for r in candidates)
        require(set(counts).issubset(query_ids), f"{source} candidate has unknown query ID")
        for q in queries:
            require(as_count(q["candidate_count"], q["query_id"]) == counts[q["query_id"]], f"{source} candidate count mismatch")
            if source == "Open Library":
                linked(q["primary_raw_file"], source)
                linked(q["fallback_raw_file"], source, optional=True)
            else:
                files = json.loads(q["raw_files"])
                require(len(files) == as_count(q["page_count"], q["query_id"]), "Google Books page lineage count mismatch")
                for file in files:
                    linked(file, source)
        for c in candidates:
            if source == "Open Library":
                linked(c["primary_raw_file"], source)
                linked(c["work_raw_file"], source, optional=True)
            else:
                linked(c["raw_file"], source)
        check_summary(summary, {"pilot": False, "processed_queries": len(plan), "query_plan_count": len(plan),
                                "status_counts": dict(sorted(Counter(q["status"] for q in queries).items())),
                                "candidate_rows": len(candidates), "query_plan_sha256": plan_sha}, source)
        outcomes[prefix] = {"query_count": len(queries), "candidate_count": len(candidates),
                            "status_counts": summary["status_counts"]}
        if prefix == "google_books":
            pages = read_csv(base / "google_books_pages.csv")
            page_counts = Counter(r["query_id"] for r in pages)
            item_counts = Counter()
            new_counts = Counter()
            files_by_query = {}
            for p in pages:
                linked(p["raw_file"], source)
                require(p["query_id"] in query_ids, "Google Books page has unknown query ID")
                n = as_count(p["raw_item_count"], "Google Books page")
                require(n == index[p["raw_file"]]["rows"], "Google Books page raw count differs from manifest")
                item_counts[p["query_id"]] += n
                new_counts[p["query_id"]] += as_count(p["new_volume_count"], "new volume count")
                files_by_query.setdefault(p["query_id"], []).append(p["raw_file"])
            for q in queries:
                key = q["query_id"]
                require(page_counts[key] == as_count(q["page_count"], key), "Google Books page count mismatch")
                require(item_counts[key] == as_count(q["raw_item_rows"], key), "Google Books raw item count mismatch")
                require(new_counts[key] == counts[key], "Google Books new volume count mismatch")
                require(item_counts[key] == counts[key] + as_count(q["duplicate_volume_occurrences"], key), "Google Books duplicate count mismatch")
                require(files_by_query.get(key, []) == json.loads(q["raw_files"]), "Google Books page file ordering mismatch")
            check_summary(summary, {"page_rows": len(pages), "raw_item_rows": sum(item_counts.values()),
                                    "duplicate_volume_occurrences": sum(item_counts.values())-len(candidates)}, source)
            outcomes[prefix]["page_count"] = len(pages)
        else:
            ol_candidate_ids = {r["candidate_id"] for r in candidates}
            refs = read_csv(base / "open_library_author_refs.csv")
            expected = {(c["query_id"], c["candidate_id"], key) for c in candidates for key in json.loads(c["author_keys_raw"] or "[]")}
            actual = {(r["query_id"], r["candidate_id"], r["author_key"]) for r in refs}
            require(expected == actual and len(actual) == len(refs), "Open Library author references mismatch")
            check_summary(summary, {"author_ref_rows": len(refs), "unique_author_refs": len({r["author_key"] for r in refs})}, source)
    authors = read_csv(base / "open_library_authors.csv")
    links = read_csv(base / "open_library_candidate_authors.csv")
    auth_summary = read_json(base / "open_library_author_summary.json")
    keys = {r["author_key"] for r in refs}
    require(len(authors) == len(keys) and {r["author_key"] for r in authors} == keys, "Author record coverage mismatch")
    require(len(links) == len(refs) and {(r["query_id"], r["candidate_id"], r["author_key"]) for r in links} == actual,
            "Candidate-author links do not preserve every source reference")
    require(all(r["status"] in ("found", "not_found", "missing_name") for r in authors), "Unresolved author lookup error")
    for r in authors:
        linked(r["raw_file"], "Open Library")
    for link in links:
        require(link["candidate_id"] in ol_candidate_ids, "Author link points to unknown candidate")
        linked(link["author_raw_file"], "Open Library")
        linked(link["primary_raw_file"], "Open Library")
        linked(link["work_raw_file"], "Open Library", optional=True)
    check_summary(auth_summary, {"pilot": False, "unique_author_keys": len(keys), "author_reference_rows": len(refs),
                                 "author_link_rows": len(links), "duplicate_author_lookups_avoided": len(refs)-len(keys),
                                 "status_counts": dict(sorted(Counter(r["status"] for r in authors).items())),
                                 "author_refs_sha256": sha((base / "open_library_author_refs.csv").read_bytes())}, "Author cache")
    outcomes["authors"] = {"unique_keys": len(keys), "references": len(refs), "duplicate_lookups_avoided": len(refs)-len(keys)}
    return outcomes


def auxiliary_inventory(root):
    """Inventory supporting MIT evidence separately; do not rewrite original hashes."""
    extra = []
    robots_dir = root / "data/raw/robots"
    log = robots_dir / "ROBOTS_LOG.csv"
    declared = {}
    if log.is_file():
        for r in read_csv(log):
            declared[r["host"] + ".txt"] = r["sha256"]
    for directory, classification in ((robots_dir, "MIT scraping evidence"),
                                      (root / "data/raw/reading_items", "MIT derived reading CSV")):
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            raw = path.read_bytes()
            recorded = declared.get(path.name, "") if directory == robots_dir else ""
            observed = sha(raw)
            notes = "Supporting evidence or derived output; not a primary source snapshot."
            status = "inventoried"
            if recorded:
                if recorded == observed:
                    status = "original_hash_match"
                elif sha(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")) == recorded or sha(raw.replace(b"\r\n", b"\n")) == recorded:
                    status = "line_endings_differ"
                    notes += " Original robots log hash matches a different line-ending representation; both hashes retained. No file changed."
                else:
                    status = "original_hash_mismatch"
                    notes += " Original robots evidence hash differs; refer to Person 1. No file changed."
            extra.append({"file": path.relative_to(root).as_posix(), "classification": classification,
                          "observed_sha256": observed, "declared_sha256": recorded, "status": status, "notes": notes})
    return extra


def main():
    root = ROOT
    try:
        records = collect_mit(root) + collect_api(root, "Open Library") + collect_api(root, "Google Books")
        verify_inventory(root, records)
        outcomes = validate_outputs(root, records)
        auxiliary = auxiliary_inventory(root)
    except (AuditError, ValueError, OSError, KeyError) as exc:
        raise SystemExit(f"INCOMPLETE: {exc}")
    rows = Counter(r["source"] for r in records)
    statuses = Counter(f'{r["source"]}: HTTP {r["http_status"]}' for r in records)
    report = {"status": "PASS", "primary_raw_snapshots_verified": len(records),
              "source_snapshot_counts": dict(sorted(rows.items())),
              "http_status_counts": dict(sorted(statuses.items())),
              "non_cacheable_responses_retained": sum(r["cacheable"] == "no" for r in records),
              "mit_reading_count": sum(r["rows"] for r in records if r["source"] == "MIT"),
              "unified_manifest": "data/raw/MANIFEST.csv", "validated_outputs": outcomes,
              "auxiliary_status_counts": dict(sorted(Counter(r["status"] for r in auxiliary).items())),
              "network_requests": 0}
    write_csv(root / "data/raw/MANIFEST.csv", COMMON, records)
    write_csv(root / "reports/api_collection_auxiliary_inventory.csv", AUX_FIELDS, auxiliary)
    (root / "reports/api_collection_manifest_audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("PASS: all three source manifests, raw SHA256 hashes, snapshot inventory, and API output reconciliation")


if __name__ == "__main__":
    main()
