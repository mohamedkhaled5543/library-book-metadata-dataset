"""Stage 6 — Generate reproducible source evaluation for the three project sources."""
import json
import re
from collections import Counter
from pathlib import Path

from src.api_collection.open_library import ROOT, INTERIM, read_csv, write_csv
from src.api_collection.manifest_audit import (
    AuditError, COMMON, collect_mit, collect_api, validate_outputs, verify_inventory, auxiliary_inventory, require,
)

METRIC_FIELDS = ["source", "metric", "value", "denominator", "unit", "interpretation"]
EVAL_FIELDS = ["source", "reliability", "readability", "cleanliness", "longevity", "decision", "official_documentation"]


def missing(value):
    if value is None:
        return True
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return True
        if value.startswith(("[", "{")) or value == "null":
            try:
                return json.loads(value) in (None, [], {})
            except ValueError:
                return False
    return False


def missing_count(rows, field):
    return sum(missing(row.get(field)) for row in rows)


def date_precision(value):
    """Describe the raw date shape, not a parsed or validated publication date."""
    if missing(value):
        return "missing"
    if re.fullmatch(r"\d{4}", value.strip()):
        return "year_shape"
    if re.fullmatch(r"\d{4}-\d{2}", value.strip()):
        return "month_shape"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return "day_shape"
    return "other_shape"


def positive_queries(rows):
    return {r["query_id"] for r in rows if int(r["candidate_count"]) > 0}


def percent(n, total):
    return f"{100*n/total:.1f}%" if total else "N/A"


def build_metrics(records, mit, plan, ol_queries, ol_candidates, gb_queries, gb_candidates, gb_pages, authors, refs, aux):
    snap = Counter(r["source"] for r in records)
    http = Counter((r["source"], r["http_status"]) for r in records)
    types = Counter(r["item_type"] for r in mit)
    book_rows = [r for r in mit if r["item_type"] == "book"]
    ol_positive, gb_positive = positive_queries(ol_queries), positive_queries(gb_queries)
    all_queries = {r["query_id"] for r in plan}
    require(ol_positive.union(gb_positive).issubset(all_queries), "Unexpected query IDs in API coverage")
    overlap = {
        "both_sources": len(ol_positive & gb_positive),
        "open_library_only": len(ol_positive - gb_positive),
        "google_books_only": len(gb_positive - ol_positive),
        "neither_source": len(all_queries - (ol_positive | gb_positive)),
        "at_least_one_source": len(ol_positive | gb_positive),
    }
    require(sum(overlap[k] for k in ("both_sources", "open_library_only", "google_books_only", "neither_source")) == len(plan),
            "Cross-source query coverage does not reconcile")

    ol_n, gb_n = len(ol_candidates), len(gb_candidates)
    dates = Counter(date_precision(r.get("published_date_raw", "")) for r in gb_candidates)
    ids = Counter(r["identifier_match_status"] for r in gb_candidates)
    ol_refs = Counter(r["author_key"] for r in refs)
    summary = {
        "snapshot_counts": dict(snap),
        "http_status_counts": {f"{source}: HTTP {status}": n for (source, status), n in sorted(http.items())},
        "mit": {"courses": len({r["course_id"] for r in mit}), "reading_items": len(mit), "books": types["book"],
                "articles": types["article"], "missing_author": missing_count(mit, "author"),
                "missing_title": missing_count(mit, "title"), "missing_year": missing_count(mit, "year"),
                "missing_edition": missing_count(mit, "edition_text"), "missing_isbn": missing_count(mit, "isbn13"),
                "books_missing_isbn": missing_count(book_rows, "isbn13"),
                "multiple_isbn_cells": sum(";" in r.get("isbn13", "") for r in mit),
                "review_flags": sum(r.get("review_status") == "needs_review" for r in mit),
                "robots_line_ending_differences": sum(r["status"] == "line_endings_differ" for r in aux),
                "robots_other_hash_differences": sum(r["status"] == "original_hash_mismatch" for r in aux)},
        "open_library": {"queries": len(ol_queries), "queries_with_candidates": len(ol_positive),
                         "not_found_queries": len(ol_queries)-len(ol_positive), "candidate_rows": ol_n,
                         "edition_candidates": sum(r["record_level"] == "edition" for r in ol_candidates),
                         "work_search_candidates": sum(r["record_level"] == "work_search" for r in ol_candidates),
                         "missing_language": missing_count(ol_candidates, "languages_raw"),
                         "missing_subjects": missing_count(ol_candidates, "subjects_raw"),
                         "missing_author_refs": missing_count(ol_candidates, "author_keys_raw"),
                         "missing_publication_date_or_year": sum(missing(r.get("publication_date_raw")) and missing(r.get("first_publish_year")) for r in ol_candidates),
                         "author_reference_rows": len(refs), "unique_author_keys": len(ol_refs),
                         "authors_found": sum(r["status"] == "found" for r in authors),
                         "duplicate_author_lookups_avoided": len(refs)-len(ol_refs),
                         "http_404_responses": http[("Open Library", "404")]},
        "google_books": {"queries": len(gb_queries), "queries_with_candidates": len(gb_positive),
                         "not_found_queries": len(gb_queries)-len(gb_positive), "candidate_rows": gb_n,
                         "pages": len(gb_pages), "multi_page_queries": sum(int(r["page_count"]) > 1 for r in gb_queries),
                         "raw_item_rows": sum(int(r["raw_item_count"]) for r in gb_pages),
                         "duplicate_volume_occurrences": sum(int(r["duplicate_volume_occurrences"]) for r in gb_queries),
                         "missing_industry_identifiers": missing_count(gb_candidates, "industry_identifiers_raw"),
                         "missing_categories": missing_count(gb_candidates, "categories_raw"),
                         "missing_languages": missing_count(gb_candidates, "language_raw"),
                         "missing_authors": missing_count(gb_candidates, "authors_raw"),
                         "identifier_status_counts": dict(sorted(ids.items())), "raw_date_shape_counts": dict(sorted(dates.items())),
                         "non_success_http_responses": sum(r["source"]=="Google Books" and r["http_status"]!="200" for r in records)},
        "cross_source_coverage": {"unique_queries": len(plan), **overlap},
    }
    return summary


def evaluations(m):
    mit, ol, gb = m["mit"], m["open_library"], m["google_books"]
    return [
      {"source": "MIT OpenCourseWare",
       "reliability": f"Official MIT course reading lists establish course-to-reading provenance. {mit['courses']} saved course pages and {mit['reading_items']} extracted reading items passed the primary snapshot audit; a citation is not necessarily complete or error-free.",
       "readability": "Human-oriented HTML containing free-text citations and multiple page layouts; the original strings and page references are retained. Requires parsing, rather than direct tabular ingestion.",
       "cleanliness": f"{mit['missing_isbn']} reading items lack ISBNs, including {mit['books_missing_isbn']} book rows; {mit['missing_year']} lack a year and {mit['multiple_isbn_cells']} cells contain multiple ISBNs. Edition text and mixed articles require downstream review.",
       "longevity": "Institutionally maintained educational publication with stable course archives, but layouts and URLs may change. Cached HTML and recorded URLs support offline reproduction; review scraping rules before future updates.",
       "decision": "Use as the authoritative source for course-reading relationships, not as the sole bibliographic metadata source.",
       "official_documentation": "https://ocw.mit.edu/about/; https://ocw.mit.edu/pages/get-started/"},
      {"source": "Open Library",
       "reliability": f"Internet Archive's editable public catalog supplies work, edition and author identifiers. {ol['queries_with_candidates']}/{ol['queries']} queries returned candidates; {ol['authors_found']} author keys had names. Editable metadata can be incomplete or inconsistent.",
       "readability": "Structured JSON is machine-readable, but editions, works and authors are separate linked records. Redirects and author references require extra requests; caching avoids redundant lookups.",
       "cleanliness": f"{ol['missing_language']}/{ol['candidate_rows']} candidate rows lack language metadata; {ol['missing_subjects']} lack subjects and {ol['missing_publication_date_or_year']} have neither raw date nor first-publication-year. Search results are work-level candidates, not guaranteed edition matches.",
       "longevity": "Established open catalog with documented APIs and data exports. API schemas, endpoints, rate limits and records may change; retain dated snapshots and SHA256, and follow access guidance.",
       "decision": "Use as a complementary source for edition/work relationships, author identities, subjects and language; review missing or competing records.",
       "official_documentation": "https://openlibrary.org/about; https://openlibrary.org/help/faq/about; https://openlibrary.org/developers/api; https://openlibrary.org/dev/docs/api/books; https://openlibrary.org/dev/docs/api/authors"},
      {"source": "Google Books",
       "reliability": f"Documented Google Books metadata API complements the other sources. {gb['queries_with_candidates']}/{gb['queries']} queries returned candidates. Publisher/catalog records and region-dependent availability may differ; returned search candidates are not confirmed matches.",
       "readability": "Structured JSON pages with nested volumeInfo, industryIdentifiers, categories, accessInfo and saleInfo. Pagination is necessary; the collector retains actual returned items and source URLs.",
       "cleanliness": f"{gb['missing_industry_identifiers']}/{gb['candidate_rows']} candidates lack an identifier list; {gb['missing_categories']} lack categories, {gb['missing_languages']} lack language, and raw publication dates have variable precision. {gb['duplicate_volume_occurrences']} repeated volume occurrence(s) are reconciled while keeping every raw page.",
       "longevity": "Documented v1 API, but identification, quotas, metadata availability, access conditions and region restrictions may change. Verified cache and offline re-runs mitigate future network failures.",
       "decision": "Use as a second bibliographic source, retaining all candidates and identifier-match evidence for later integration review.",
       "official_documentation": "https://developers.google.com/books/docs/v1/using; https://developers.google.com/books/docs/v1/reference/volumes/list; https://developers.google.com/books/docs/v1/reference/volumes"},
    ]


def metrics_table(m):
    rows = []
    def add(source, metric, value, denom="", unit="count", interpretation=""):
        rows.append({"source":source,"metric":metric,"value":value,"denominator":denom,"unit":unit,"interpretation":interpretation})
    for source, count in sorted(m["snapshot_counts"].items()):
        add(source, "raw_snapshots_verified", count, interpretation="Primary HTTP snapshots, including documented errors.")
    for key, count in m["mit"].items():
        denom = m["mit"]["reading_items"] if key.startswith("missing_") or key in ("multiple_isbn_cells","review_flags") else ""
        if key == "books_missing_isbn":
            denom = m["mit"]["books"]
        add("MIT", key, count, denom)
    for label, prefix in (("Open Library","open_library"),("Google Books","google_books")):
        d = m[prefix]
        for key, value in d.items():
            if isinstance(value, dict):
                for category, count in value.items():
                    add(label, f"{key}:{category}", count, d["candidate_rows"])
            else:
                denom = d["queries"] if key in ("queries_with_candidates","not_found_queries","multi_page_queries") else d["candidate_rows"] if key.startswith("missing_") else ""
                add(label, key, value, denom)
    for key, value in m["cross_source_coverage"].items():
        add("Cross-source", key, value, m["cross_source_coverage"]["unique_queries"], interpretation="Query-level candidate coverage, not confirmed book matches.")
    for key, value in m["http_status_counts"].items():
        source, status = key.rsplit(": ",1)
        add(source, status, value, m["snapshot_counts"][source], interpretation="Recorded HTTP snapshots.")
    return rows


def render_report(m, evals):
    mit, ol, gb, cross = m["mit"], m["open_library"], m["google_books"], m["cross_source_coverage"]
    lines = ["# Source Evaluation — Library Book Metadata Dataset", "",
             "## Scope and methodology",
             "The evaluation is generated offline from verified primary snapshots, MIT reading items, the query plan and both API outputs. Reliability means origin and provenance; readability means ingestion structure; cleanliness describes observed defects before downstream cleaning; longevity means expected maintainability and reproducibility, not a guarantee of future availability.", "",
             "| Source | Primary snapshots | Data unit | Observed coverage |",
             "|---|---:|---|---|",
             f"| MIT OpenCourseWare | {m['snapshot_counts']['MIT']} | Course page / reading item | {mit['courses']} courses, {mit['reading_items']} reading items |",
             f"| Open Library | {m['snapshot_counts']['Open Library']} | Edition/work/search/author response | {ol['queries_with_candidates']}/{ol['queries']} queries with candidates ({percent(ol['queries_with_candidates'],ol['queries'])}); {ol['candidate_rows']} candidate rows |",
             f"| Google Books | {m['snapshot_counts']['Google Books']} | Search response page | {gb['queries_with_candidates']}/{gb['queries']} queries with candidates ({percent(gb['queries_with_candidates'],gb['queries'])}); {gb['candidate_rows']} candidate rows |",
             "", "A candidate row is an API search/lookup result, not a validated unique book or confirmed reading-list match. Counts across sources must not be added as a final book count.", ""]
    for i, ev in enumerate(evals, 1):
        lines += [f"## {i}. {ev['source']}", "",
                  f"- **Reliability:** {ev['reliability']}",
                  f"- **Readability:** {ev['readability']}",
                  f"- **Cleanliness:** {ev['cleanliness']}",
                  f"- **Longevity:** {ev['longevity']}",
                  f"- **Decision:** {ev['decision']}", ""]
        if i == 1:
            lines += [f"Observed reading types: {mit['books']} book rows, {mit['articles']} article rows; {mit['review_flags']} review flags. "
                      f"Supporting robots.txt evidence has {mit['robots_line_ending_differences']} line-ending difference(s) and {mit['robots_other_hash_differences']} other original-hash difference(s), recorded separately in the auxiliary inventory without changing the original files. All primary MIT HTML snapshots were verified.", ""]
        elif i == 2:
            lines += [f"Observed candidate levels: {ol['edition_candidates']} edition rows and {ol['work_search_candidates']} work-search rows. "
                      f"{ol['author_reference_rows']} author links lead to {ol['unique_author_keys']} unique keys; the implementation avoids {ol['duplicate_author_lookups_avoided']} duplicate author lookups. "
                      f"HTTP 404 responses recorded: {ol['http_404_responses']}.", ""]
        else:
            lines += [f"Observed pagination: {gb['pages']} pages, {gb['raw_item_rows']} returned item occurrences, {gb['candidate_rows']} retained candidates after within-query volume-ID deduplication. "
                      f"Queries with multiple pages: {gb['multi_page_queries']}. Non-success HTTP responses retained: {gb['non_success_http_responses']}.", "",
                      "Identifier evidence:", "",
                      "| Status | Candidate rows |", "|---|---:|"]
            lines += [f"| `{k}` | {v} |" for k,v in gb["identifier_status_counts"].items()]
            lines += ["", "Raw date string shapes (not validated date precision):", "", "| Shape | Candidate rows |", "|---|---:|"]
            lines += [f"| `{k}` | {v} |" for k,v in gb["raw_date_shape_counts"].items()]
            lines += [""]
        lines += ["Official documentation: " + " · ".join(f"[{url}]({url})" for url in ev["official_documentation"].split("; ")), ""]
    lines += ["## Cross-source coverage and decision", "", "| API candidate coverage | Unique queries |", "|---|---:|",
              f"| Both APIs | {cross['both_sources']} |", f"| Open Library only | {cross['open_library_only']} |",
              f"| Google Books only | {cross['google_books_only']} |", f"| Neither API | {cross['neither_source']} |",
              f"| At least one API | {cross['at_least_one_source']}/{cross['unique_queries']} |", "",
              "The three sources are complementary: MIT establishes course-reading evidence; Open Library provides linked bibliographic entities; Google Books supplies additional volume metadata and search candidates. The integration lead must still validate ISBNs, edition distinctions and title/author matching; availability must be interpreted in its source and geographic context.", "",
              "## Reproducibility and limitations",
              "- Primary raw snapshots are dated and SHA256-verified in `data/raw/MANIFEST.csv`. Source-specific manifests and unsuccessful responses are preserved.",
              "- All evaluated counts derive from local files; this report performs zero network calls.",
              "- A missing value or empty array is counted as missing; no value is imputed here. Date shapes are descriptive only; actual parsing and precision assignment belong to the transformation stage.",
              "- Search candidates and parent-publication ISBNs for articles need downstream review. We do not claim that every query with candidates is a confirmed match.",
              "- The catalog and its availability can change; the saved snapshot is the reproducible project observation.", ""]
    return "\n".join(lines)


def main():
    root = ROOT
    try:
        records = collect_mit(root) + collect_api(root, "Open Library") + collect_api(root, "Google Books")
        verify_inventory(root, records)
        validate_outputs(root, records)
        common = read_csv(root / "data/raw/MANIFEST.csv")
        require(common == [{k:str(r[k]) for k in COMMON} for r in records], "Unified manifest differs from validated sources; rerun manifest_audit")
        b = root / INTERIM
        m = build_metrics(records, read_csv(root / "data/final/mit_reading_items.csv"), read_csv(b / "query_plan.csv"),
                          read_csv(b / "open_library_queries.csv"), read_csv(b / "open_library_candidates.csv"),
                          read_csv(b / "google_books_queries.csv"), read_csv(b / "google_books_candidates.csv"),
                          read_csv(b / "google_books_pages.csv"), read_csv(b / "open_library_authors.csv"),
                          read_csv(b / "open_library_author_refs.csv"), auxiliary_inventory(root))
        ev = evaluations(m)
    except (AuditError, OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"INCOMPLETE: {exc}")
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "source_evaluation.md").write_text(render_report(m, ev), encoding="utf-8")
    write_csv(reports / "source_evaluation.csv", EVAL_FIELDS, ev)
    write_csv(reports / "source_evaluation_metrics.csv", METRIC_FIELDS, metrics_table(m))
    (reports / "source_evaluation_summary.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status":"PASS","evaluated_sources":len(ev),"primary_snapshots_verified":len(records),
                      "cross_source_coverage":m["cross_source_coverage"], "network_requests":0,
                      "report":"reports/source_evaluation.md"},indent=2))
    print("PASS: source evaluation for all three sources generated from verified project data")


if __name__ == "__main__":
    main()
