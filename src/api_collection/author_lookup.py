"""Stage 3: resolve Open Library author references once per unique key.

Uses the verified, immutable Open Library raw response cache from Stage 2.
Run python -m src.api_collection.author_lookup [--pilot] [--offline].
"""
import argparse
import json
import os
from collections import Counter
from pathlib import Path

from src.api_collection.open_library import (
    AUTHOR_RE, BASE, INTERIM, ROOT, FetchError, JsonCache, jd, key_for, read_csv,
    sha, verify_manifest, write_csv,
)

AUTHOR_FIELDS = ["author_key", "resolved_author_key", "status", "name", "personal_name",
                 "alternate_names_raw", "reference_count", "raw_file", "notes"]
LINK_FIELDS = ["query_id", "candidate_id", "author_key", "resolved_author_key", "author_status",
               "author_name", "author_raw_file", "primary_raw_file", "work_raw_file"]


def validate_refs(refs):
    """Reject malformed or duplicate candidate-author mappings; keep different candidate links."""
    seen = set()
    for row in refs:
        key = row.get("author_key", "")
        if not key or key_for(key, AUTHOR_RE, "/authors/") != key:
            raise ValueError(f"Invalid author key: {key!r}")
        pair = (row.get("query_id"), row.get("candidate_id"), key)
        if not pair[0] or not pair[1]:
            raise ValueError("Missing query_id or candidate_id in author reference")
        if pair in seen:
            raise ValueError(f"Duplicate candidate-author reference: {pair}")
        seen.add(pair)


def load_inputs(root, pilot=False):
    """Ensure stage 2 coverage and author candidate counts match its output."""
    root = Path(root)
    base = root / INTERIM
    suffix = ""
    if not (base / "open_library_author_refs.csv").exists():
        if not pilot:
            raise ValueError("Full Open Library collection must finish before author collection")
        suffix = "_pilot"
    ref_path = base / f"open_library_author_refs{suffix}.csv"
    refs = read_csv(ref_path)
    candidates = read_csv(base / f"open_library_candidates{suffix}.csv")
    summary = json.loads((base / f"open_library_summary{suffix}.json").read_text(encoding="utf-8"))
    if summary.get("status_counts", {}).get("error", 0) or summary.get("status_counts", {}).get("partial_error", 0):
        raise ValueError("Open Library stage contains unresolved errors")
    if not suffix and summary.get("processed_queries") != summary.get("query_plan_count"):
        raise ValueError("Full Open Library stage lacks query coverage")
    if len(refs) != summary.get("author_ref_rows") or len(candidates) != summary.get("candidate_rows"):
        raise ValueError("Open Library reference/candidate counts differ from its summary")
    if sha((base / "query_plan.csv").read_bytes()) != summary.get("query_plan_sha256"):
        raise ValueError("Query plan changed after Open Library collection; rebuild Stage 2")
    validate_refs(refs)
    if len({r["author_key"] for r in refs}) != summary.get("unique_author_refs"):
        raise ValueError("Unique author-key count differs from Open Library summary")
    expected = set()
    for c in candidates:
        for key in json.loads(c["author_keys_raw"] or "[]"):
            expected.add((c["query_id"], c["candidate_id"], key, c["primary_raw_file"], c["work_raw_file"]))
    actual = {(r["query_id"], r["candidate_id"], r["author_key"], r["primary_raw_file"], r["work_raw_file"]) for r in refs}
    if expected != actual:
        raise ValueError("Author reference table does not match Stage 2 candidate data/lineage")
    return refs, ref_path, suffix


def select_pilot(refs, count=3):
    keys = list(dict.fromkeys(r["author_key"] for r in refs))[:count]
    return [r for r in refs if r["author_key"] in keys]


def collect_authors(client, refs, progress=None):
    """Fetch each distinct key once; reuse known canonical keys for redirected aliases.

    Returns a unique-key dimension, an unchanged-cardinality candidate link table,
    and stats. Duplicate savings and alias savings are kept separate.
    """
    validate_refs(refs)
    usage = Counter(row["author_key"] for row in refs)
    rows = []
    by_key = {}
    known = {}
    alias_savings = 0
    for i, (key, count) in enumerate(usage.items(), 1):
        row = {"author_key": key, "resolved_author_key": "", "status": "error", "name": "",
               "personal_name": "", "alternate_names_raw": "", "reference_count": count,
               "raw_file": "", "notes": ""}
        try:
            if key in known:
                status, obj, meta = known[key]
                alias_savings += 1
            else:
                status, obj, meta = client.get(f"{BASE}{key}.json", "authors")
            row["raw_file"] = meta["file"]
            if status == "not_found":
                row["status"] = "not_found"
                row["notes"] = "Author reference does not resolve in Open Library"
            else:
                resolved = key_for(obj.get("key"), AUTHOR_RE, "/authors/")
                if not resolved:
                    raise FetchError(f"Author response does not contain a valid author key: {key}")
                row["resolved_author_key"] = resolved
                row["name"] = obj.get("name", "") or ""
                row["personal_name"] = obj.get("personal_name", "") or ""
                row["alternate_names_raw"] = jd(obj.get("alternate_names"))
                row["status"] = "found" if row["name"] or row["personal_name"] else "missing_name"
                if row["status"] == "missing_name":
                    row["notes"] = "Author record found, but no name or personal_name is present"
                if resolved != key:
                    note = "Requested author key resolves to a different canonical author key"
                    row["notes"] = "; ".join(x for x in (row["notes"], note) if x)
                # Same effective author can be referenced by its canonical key later in the run.
                known[resolved] = (status, obj, meta)
        except FetchError as exc:
            row["status"] = "error"
            row["notes"] = str(exc)
        rows.append(row)
        by_key[key] = row
        if progress:
            progress(i, len(usage), key, row["status"], count)

    links = []
    for ref in refs:
        author = by_key[ref["author_key"]]
        links.append({"query_id": ref["query_id"], "candidate_id": ref["candidate_id"], "author_key": ref["author_key"],
                      "resolved_author_key": author["resolved_author_key"], "author_status": author["status"],
                      "author_name": author["name"] or author["personal_name"], "author_raw_file": author["raw_file"],
                      "primary_raw_file": ref["primary_raw_file"], "work_raw_file": ref["work_raw_file"]})
    assert len(rows) == len(usage)
    assert len(links) == len(refs)
    assert sum(r["reference_count"] for r in rows) == len(refs)
    stats = {"author_reference_rows": len(refs), "unique_author_keys": len(usage),
             "duplicate_author_lookups_avoided": len(refs) - len(usage),
             "canonical_alias_lookups_avoided": alias_savings,
             "author_link_rows": len(links), "status_counts": dict(sorted(Counter(r["status"] for r in rows).items()))}
    return rows, links, stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true", help="Resolve three distinct author keys only")
    parser.add_argument("--offline", action="store_true", help="Rebuild without live requests")
    parser.add_argument("--contact-email", default=os.environ.get("OPEN_LIBRARY_CONTACT", ""))
    args = parser.parse_args()
    try:
        refs, ref_path, source_suffix = load_inputs(ROOT, args.pilot)
        hashes_before = verify_manifest(ROOT)
    except (ValueError, FetchError, OSError) as exc:
        raise SystemExit(f"INCOMPLETE: {exc}")
    if not refs:
        raise SystemExit("INCOMPLETE: no author references to process")
    selected = select_pilot(refs) if args.pilot else refs
    client = JsonCache(offline=args.offline, contact_email=args.contact_email)

    rows, links, stats = collect_authors(
        client, selected,
        lambda i, n, key, status, count: print(f"[{i}/{n}] {key}: {status} ({count} references)", flush=True),
    )
    suffix = "_pilot" if args.pilot else ""
    base = ROOT / INTERIM
    write_csv(base / f"open_library_authors{suffix}.csv", AUTHOR_FIELDS, rows)
    write_csv(base / f"open_library_candidate_authors{suffix}.csv", LINK_FIELDS, links)
    summary = {"pilot": args.pilot, "offline": args.offline, "using_stage2_pilot_input": bool(source_suffix),
               "input_author_reference_rows": len(refs), **stats, "requests": client.stats["requests"],
               "cache_hits": client.stats["cache_hits"], "redirects_observed": client.stats["redirects"],
               "new_snapshots": client.stats["snapshots"], "manifest_hashes_before": hashes_before,
               "manifest_hashes_verified": verify_manifest(ROOT), "author_refs_sha256": sha(ref_path.read_bytes())}
    (base / f"open_library_author_summary{suffix}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if stats["status_counts"].get("error", 0):
        print("INCOMPLETE: retry after resolving errors; verified raw author snapshots will be reused.")
        raise SystemExit(1)
    print("PASS: unique author lookups, reference coverage, all raw snapshot hashes")


if __name__ == "__main__":
    main()
