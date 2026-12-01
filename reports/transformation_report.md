# Member 4 — Dates, Text & Transformation

Run: `python -m src.transformation.run_transformation` (offline).
Test: `python -m unittest discover -s tests/transformation -v`.

## Input/output reconciliation

| Table | Rows |
|---|---:|
| MIT reading items | 93 |
| Open Library transformed records | 68 |
| Google Books transformed records | 124 |
| books (source records, not globally unique books) | 192 |
| books_authors | 262 |
| books_categories | 701 |
| books_identifiers | 324 |

All source reading/candidate rows are retained. The child tables reference book_id with a position; no Cartesian multiplication is performed. The transformation reads saved cleaned files and author links, and does not write raw snapshots.

## Dates

Explicit parsing supports ISO year, year-month and full date, and English month/year, month/day/year and day/month-name/year. UTC midnight is a storage anchor. For February 2016 the value is 2016-02-01T00:00:00Z and date_precision=month. A missing or invalid date has no timestamp, year or precision. Invalid non-empty dates are logged in invalid_dates.csv; missing values are counted separately. Dates are checked against 2026-12-01 and the minimum printed-book year 1450.

Book precision counts: {'day': 40, 'missing': 1, 'month': 3, 'year': 148}.
Book date status: {'missing': 1, 'valid': 191}; MIT date status: {'missing': 3, 'valid': 90}.
Invalid dates: 0.
Open Library work-search first-publication dates are identified separately by date_basis and never substituted into an edition's missing publication date.

## Text & reshape

Edition extraction recognizes explicit ordinal/numeric edition markers; volume numbers are not editions. Conflicting multiple edition numbers remain ambiguous. Book edition status: {'ambiguous_multiple_editions': 1, 'extracted': 6, 'not_stated': 185}. MIT edition status: {'extracted': 14, 'not_stated': 79}. Author order is normalized conservatively; raw names, author keys and source positions are retained, and ambiguous cases are logged for review. Categories and Open Library subjects are exploded into ordered child rows. All identifier occurrences (including other identifiers) are retained, ISBN check digits are verified and ISBN-10 is converted to ISBN-13; multi-ISBN records keep all versions without arbitrarily selecting a primary. Non-fatal uncertainties are saved in transformation_issues.csv.

## Outputs & handoff

See `data/interim/transformation/` for books, books_authors, books_categories, books_identifiers and reading_items_transformed CSVs. Person 5 must use existing query map and candidate_links for deduplicated query references, source-scoped book_id/candidate_id for joins, and isbn13_all for validated ISBN matches. Preserve record levels, edition distinctions, ambiguous dates/editions, and source raw paths. Do not equate title-only matches with verified ISBN matches. Person 6 can integrate the transformation entry point and regenerate figures automatically.

See transformation_summary.json for machine-readable counts and transformation_visualization_notes.md for the histogram finding.
