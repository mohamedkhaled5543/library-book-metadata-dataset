# Member 3 hand-off (profiling & cleaning) - read before using the interim files

Run: `python -m src.cleaning.run_cleaning` (offline, ~1 s, reads only saved files, never touches `data/raw/`).
Tests: `python -m pytest tests/cleaning`.

## What Member 3 produced

| File | What it is |
|---|---|
| `data/interim/mit_reading_items_clean.csv` | 93 reading items (nothing dropped) + new columns below |
| `data/interim/open_library_clean.csv` | 68 unique Open Library records |
| `data/interim/google_books_clean.csv` | 124 unique Google Books records (after 7 manual-review rejections) |
| `data/interim/candidate_links.csv` | EVERY raw candidate -> `canonical_candidate_id`; no query link is lost when a duplicate is merged |
| `data/rejected/*_rejected.csv` | 1 Open Library + 13 Google Books rows, each with `reject_reason` |
| `reports/data_quality_report.md`, `missing_value_policy.md`, `cleaning_changelog.csv`, `match_review.csv`, `cleaning_summary.json`, `cleaning_visualization_notes.md` | reports & figure findings |
| `reports/figures/missing_values_before_after.png`, `page_count_before_after.png` | Member 3 figures |

Reconciliation (asserted in code): raw = clean + rejected for every source (93=93+0, 69=68+1, 137=124+13).

Dependencies note: Member 3 adds `pandas` and `matplotlib` (please ensure both are listed in the team `requirements.txt`).

## New columns you can rely on

**MIT:** `isbn13` (first valid ISBN-13), `isbn13_all` (all valid, `;`-separated), `isbn_count`, `isbn_invalid_count`,
`needs_title_match` (book without ISBN -> Member 5 title fallback), `isbn_is_host_publication` (article carrying its host book's ISBN),
`title_key` (normalised, matching only), `title_cluster_id` (same book written differently across courses), `courses_using_isbn`.

**Open Library / Google Books:** `isbn13_valid` (check-digit verified, ISBN-10 converted), `language_code` (ISO 639-1),
`year_rough` (4-digit year for matching ONLY - Member 4 still does the real date parsing), `page_count` (Google; 0 -> NaN),
`title_key`, `title_similarity`, `author_overlap`, `match_basis`, `decision`, `query_ids`, `possible_duplicate_group`.
The original `*_raw` columns are untouched, so Member 4 can still flatten identifiers/categories and parse dates from them.

## `decision` values (important for Member 5)

| decision | meaning | use for integration |
|---|---|---|
| `accepted_isbn` | found through the ISBN (or ISBN of an article's host book) | yes, confidence high |
| `accepted_title_auto` | title similarity >= 0.90 and a shared author | yes, confidence medium-high |
| `accepted_manual` | a human wrote `keep` in `match_review.csv` | yes |
| `needs_review` | kept but NOT confirmed (title differs, or ISBN search hit not verified) | only after review; report as unresolved otherwise |

Rows with `rejected` are not in the clean tables at all (see `data/rejected/`).

## Member 4 / 5 / 6 notes

- **Member 4:** do not rely on `year_rough`; parse `publication_date_raw` / `published_date_raw` / `first_publish_year`. Flatten from the untouched `*_raw` list columns.
- **Member 5:** two Google/Open Library rows with the same ISBN set + same title + same year but different record id are flagged with the same `possible_duplicate_group` (many Google "listings" of the same Knuth volume). Pick ONE per ISBN before merging so the merge does not multiply rows. Different ISBN = different edition/volume = separate rows (kept on purpose).
- **Member 6:** Member 3's validation-relevant facts: 0 ISBN check-digit failures in MIT, raw=clean+rejected reconciles, rejected rows carry a reason. Re-running `run_cleaning` keeps human decisions already written in `match_review.csv`.

## Human step still required (marks: "reviewed fuzzy matches")

Open `reports/match_review.csv`, fill `reviewer_decision` with `keep` or `reject` (and a short `reviewer_note`), then re-run the command. Kept = `accepted_manual`; rejected = moved to `data/rejected/` with `manual_review_rejected`.
