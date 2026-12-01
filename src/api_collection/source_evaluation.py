"""Generate the required source evaluation from the saved data."""
from pathlib import Path
from src.api_collection.prepare_queries import read_csv

OUT = Path("data/interim/api_collection")
REPORT = Path("reports/source_evaluation.md")


def missing(rows, column):
    count = 0
    for row in rows:
        if row[column].strip() in ("", "[]", "null"):
            count += 1
    return count


def unique_count(rows, column):
    values = set()
    for row in rows:
        if row[column]:
            values.add(row[column])
    return len(values)


def main():
    mit = read_csv(Path("data/final/mit_reading_items.csv"))
    ol = read_csv(OUT / "open_library_candidates.csv")
    gb = read_csv(OUT / "google_books_candidates.csv")
    queries = read_csv(OUT / "query_plan.csv")
    snapshots = read_csv(Path("data/raw/MANIFEST.csv"))

    counts = {"MIT": 0, "Open Library": 0, "Google Books": 0}
    for row in snapshots:
        counts[row["source"]] += 1

    report = f"""# Source Evaluation

## Overview

| Source | Raw snapshots | Reading items or candidates |
|---|---:|---:|
| MIT OpenCourseWare | {counts["MIT"]} | {len(mit)} |
| Open Library | {counts["Open Library"]} | {len(ol)} |
| Google Books | {counts["Google Books"]} | {len(gb)} |

## 1. MIT OpenCourseWare

- **Reliability:** Official university reading lists from {unique_count(mit, "course_id")} courses. They provide evidence of which books and articles were assigned.
- **Readability:** HTML pages contain free-text citations that need parsing.
- **Cleanliness:** {missing(mit, "isbn13")} readings have no ISBN and {missing(mit, "year")} have no year. Citation formats and editions vary.
- **Longevity:** Course archives support reproducibility, but page URLs or layouts can change. Saved HTML reduces dependence on the live site.
- **Reason for use:** Provides the original course-reading relationships.

Source: https://ocw.mit.edu/

## 2. Open Library

- **Reliability:** An editable public book catalog. It returned candidates for {unique_count(ol, "query_id")} of {len(queries)} queries. Metadata can be incomplete.
- **Readability:** JSON responses contain edition, work and author references. Redirects and author lookups require extra requests.
- **Cleanliness:** {missing(ol, "languages_raw")} candidates lack language information and {missing(ol, "subjects_raw")} lack subjects.
- **Longevity:** Documented API and saved JSON support reuse, although endpoints and metadata may change.
- **Reason for use:** Provides book editions, authors, subjects and identifiers.

Source: https://openlibrary.org/developers/api

## 3. Google Books

- **Reliability:** A documented bibliographic API. It returned candidates for {unique_count(gb, "query_id")} of {len(queries)} queries. Search results are not confirmed matches.
- **Readability:** JSON contains nested identifiers, categories and author lists. Results require pagination.
- **Cleanliness:** {missing(gb, "categories_raw")} candidates lack categories and {missing(gb, "published_date_raw")} lack publication dates. Date formats vary.
- **Longevity:** API quotas and metadata availability may change. Local snapshots allow offline reproduction.
- **Reason for use:** Provides complementary metadata including language, publication dates, categories and availability.

Source: https://developers.google.com/books/docs/v1/using

## Conclusion

The three sources complement each other. MIT provides reading lists; Open Library and Google Books enrich the book metadata. Candidates still need cleaning and matching before integration. Raw snapshots and SHA256 hashes are preserved for reproducibility.
"""
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(report, encoding="utf-8")
    print("Saved:", REPORT)


if __name__ == "__main__":
    main()
