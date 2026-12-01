
from pathlib import Path
from collections import Counter
from urllib.parse import urlparse, parse_qs

from src.api_collection.prepare_queries import read_csv, write_csv
from src.api_collection.google_books import search_terms

BASE = Path("data/interim/api_collection")
OUTPUT = Path("reports/api_collection_issues.csv")

FIELDS = [
    "source",
    "query_id",
    "candidate_id",
    "issue_type",
    "http_status",
    "raw_file",
    "notes"
]


def matches_query(source, row, query):
    url = urlparse(row["source_url"])
    params = parse_qs(url.query)

    if source == "Open Library":
        if query["isbn13"]:
            return url.path == f'/isbn/{query["isbn13"]}.json'

        return (
            params.get("title", [""])[0]
            == query["query_title"].strip()
            and row["request_kind"] == "search"
        )

    terms = [term for _, term in search_terms(query)]
    return params.get("q", [""])[0] in terms


def main():
    queries = read_csv(BASE / "query_plan.csv")
    manifests = read_csv(Path("data/raw/MANIFEST.csv"))
    issues = []

    def add(source, query_id="", candidate_id="",
            issue_type="", http_status="",
            raw_file="", notes=""):

        issues.append(dict(zip(FIELDS, [
            source, query_id, candidate_id,
            issue_type, http_status, raw_file, notes
        ])))

    sources = {
        "Open Library": "open_library_candidates.csv",
        "Google Books": "google_books_candidates.csv"
    }

    for source, filename in sources.items():

        candidates = read_csv(BASE / filename)

        snapshots = [
            r for r in manifests
            if r["source"] == source
        ]

        found = {r["query_id"] for r in candidates}

        # API response problems
        for r in snapshots:
            if r["http_status"] != "200" or r["cacheable"] != "yes":

                ids = [
                    q["query_id"] for q in queries
                    if matches_query(source, r, q)
                ]

                add(
                    source,
                    "; ".join(ids),
                    issue_type="api_response_issue",
                    http_status=r["http_status"],
                    raw_file=r["file"],
                    notes=r["notes"]
                )

        # Queries without candidates
        for q in queries:
            if q["query_id"] not in found:

                related = [
                    r for r in snapshots
                    if matches_query(source, r, q)
                    and r["cacheable"] == "yes"
                ]

                last = related[-1] if related else {}

                add(
                    source,
                    q["query_id"],
                    issue_type="no_candidates",
                    http_status=last.get("http_status", ""),
                    raw_file=last.get("file", ""),
                    notes="No candidates returned by this source."
                )

        # Google Books matching problems
        if source == "Google Books":
            for r in candidates:

                status = r["identifier_match_status"]

                if status != "requested_isbn_present":

                    add(
                        source,
                        r["query_id"],
                        r["candidate_id"],
                        issue_type=status,
                        http_status="200",
                        raw_file=r["raw_file"],
                        notes="Retained for cleaning and matching review."
                    )

    write_csv(OUTPUT, FIELDS, issues)

    counts = Counter(r["issue_type"] for r in issues)

    for issue, count in sorted(counts.items()):
        print(f"{issue}: {count}")

    print("Total issues:", len(issues))
    print("Saved:", OUTPUT)


if __name__ == "__main__":
    main()
