# Library Book Metadata Dataset

Data reference date (UTC): **2026-12-01**.
Project: `library_book_metadata`.

## 1. Question

Which books are assigned in MIT OpenCourseWare reading lists, and
what do Open Library and Google Books say about them (authors,
subjects, editions, language, publication date, and page count)?

The dataset links each reading-list item to a verified book record
so a library can enrich its course reading lists.

## 2. Sources

| Source | How collected | What it contains | Main defects (details: `reports/source_evaluation.md`) |
|---|---|---|---|
| MIT OpenCourseWare (12 course "Readings" pages) | Ethical scraper, cached HTML | 93 reading items as free-text citations | ISBNs with/without hyphens, ISBN-10 and ISBN-13, edition text inside titles, author names in different orders, articles with no ISBN |
| Open Library API | Search + ISBN lookup, retries, author cache | 69 candidate records | Redirects, authors stored as references needing a second request, missing pages, mixed language formats, multilingual subjects |
| Google Books API | Paginated search, timeout/retry | 137 candidate records | Identifiers and categories stored as lists, dates as year / month / full date, `pageCount = 0` for unknown, duplicate listings |

MIT provides the reading-list relationships.
Open Library and Google Books provide complementary book metadata.

The project uses saved raw snapshots and a SHA256 manifest to support
reproducibility and offline processing.

## 3. How to run

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m src.pipeline
```

* No API key is needed: the pipeline reads the saved raw snapshots.
  A `GOOGLE_BOOKS_API_KEY` (see `.env.example`) is only for a fresh
  online collection.
* The first step re-hashes every raw file against
  `data/raw/MANIFEST.csv` and stops on any mismatch.
* A successful run ends with `pipeline finished OK` in
  `logs/pipeline.log`. Tests: `python -m pytest`.

## 4. Row counts

**Per source (raw = rejected + clean, checked by validation):**

| Source | Raw | Rejected | Clean |
|---|---:|---:|---:|
| MIT | 93 | 0 | 93 |
| Open Library | 69 | 1 | 68 |
| Google Books | 137 | 13 | 124 |
| **Total** | **299** | **14** | **285** |

**How the clean rows become the final tables:**

| Merge | Input rows (left + right) | Matched | Left-only / right-only | Result rows |
|---|---|---:|---|---:|
| A: Open Library x Google Books (book level) | 68 + 124 | 57 | 7 / 11 | 75 |
| B: MIT reading items x books (reading item level) | 93 + 75 | 67 | 26 / 17 | 72 |

* Merge A: 192 API candidates = 132 representatives + 60 merged duplicate listings (all logged in `book_record_merge_log.csv`); 132 - 57 matched pairs = **75 final books**.
* Merge B: 93 reading items = **67 linked** + **26 unresolved**; 72 link rows (an item with several ISBNs can link to several books).
* `reports/unresolved_titles.csv` has 43 rows = 26 reading items + 17 books not linked to any reading item.
* Final tables in `data/final/`: `books` (75), `books_authors`, `books_categories`, `course_book_links`, `reading_book_links` (72), `mit_reading_items`, plus `data_dictionary.csv`.

## 5. Key cleaning decisions

1. **No imputation of bibliographic facts.** Missing title/author/year/ISBN stays missing (`reports/missing_value_policy.md`).
2. **Disguised missing values become NaN:** `''`, `[]`, `{}`, `nan` and Google Books `pageCount = 0`. This raises measured missingness on purpose (page count 1.5% to 44.4%).
3. **Every ISBN is re-verified** by check digit; ISBN-10 is converted to ISBN-13; an invalid ISBN is not used but its row is kept.
4. **Fuzzy title matching thresholds:** similarity >= 0.9 **and** a shared author surname = auto-accept; 0.6 to 0.9 (or no shared author) = manual review in `reports/match_review.csv`; below 0.6 = rejected. A wrong book is never accepted automatically: borderline cases are decided by a person.
5. **Different ISBNs are different editions** and are never collapsed; only the same record returned for two queries, or the same anchor ISBN inside one source, is a duplicate (and is logged, not deleted).
6. **Rejected rows are saved** in `data/rejected/` with `reject_reason`; raw = clean + rejected for every source.
7. **ISBN first, title fallback second.** A title-only match needs similarity >= 0.9, an author overlap and no equally good competitor; articles carrying a host book's ISBN are not matched.
8. **Partial dates keep a precision column** (year / month / day); "February 2016" is stored as 2016-02-01 UTC with `month` precision, and the histogram uses only the observed year.

## 6. Figures

All six are drawn by the pipeline into `reports/figures/`; each finding
below is generated from the same data.

| Figure | File | Finding |
|---|---|---|
| Publication year (histogram) | `reports/figures/publication_year_histogram_final.png` | 74 of 75 books have a valid publication year, from 1968 to 2021. The busiest decade is 1980-1989 with 21 books; partial dates count only their observed year. |
| Books by language (bars) | `reports/figures/books_by_language_api_candidates.png` | Open Library: English is most common (54/58). Google Books: English is most common (132/135). This chart counts source candidates before integration, so its totals differ from the final 75 books. |
| Top 15 subjects (horizontal bars) | `reports/figures/top15_subjects.png` | 'Computers' is the most common subject (37 of 72 books that have a subject). The same topics repeat in several languages (Algorithms 26, Algorithmes 13, Algoritmen 9), because Open Library returns multilingual subjects; labels were not merged. |
| Missing values before/after cleaning | `reports/figures/missing_values_before_after.png` | Disguised missing values ({}, [] and pageCount = 0) became real NaN, so cleaned missingness is 36.8% for Open Library availability and 44.4% for Google Books page count. No title, author, year or ISBN was imputed. |
| Page count before/after cleaning | `reports/figures/page_count_before_after.png` | Google Books uses 0 as a placeholder for unknown page count; after turning those zeros into NaN, 69 of 124 clean records keep a page count, with a median of 488 pages (range 95-1313). |
| Matched vs one-source rows | `reports/figures/fig_integration_matched_vs_one_source.png` | Of 64 Open Library books and 68 Google Books books, 57 are the same book in both sources, 7 appear only in Open Library and 11 only in Google Books, giving 75 integrated books. |

## 7. Limitations

* Only 12 MIT courses (computer science / electrical engineering),
  so the books are not representative of other fields.
* 26 of 93 reading items are unresolved (mostly
  articles without an ISBN, which are not books).
* Of the 57 books matched across Open Library
  and Google Books, 25 are title-only matches (medium
  confidence); 32 are ISBN-verified.
* The publication year takes Open Library first, then Google;
  16 books have conflicting years (edition year vs
  first-publication year, flagged `year_conflict`).
* Open Library subjects are multilingual and were not merged
  (for example *Algorithms* / *Algorithmes*); Google Books page
  count is missing for 44% of clean records.
* The language figure counts source candidates before integration,
  and almost all are English.
* Snapshots were taken in November 2026; live APIs and OCW pages
  may differ today.

## 8. Team roles

| # | Member | Role | Files owned |
|---|---|---|---|
| 1 | Mohamed Khaled | MIT Collection | `src/mit_collection/`, `data/raw/mit_pages/`, `data/raw/robots/`, ISBN helper + tests |
| 2 | Yara Anwar | API Collection | `src/api_collection/`, `data/raw/open_library/`, `data/raw/google_books/`, `data/raw/MANIFEST.csv`, `reports/source_evaluation.md` |
| 3 | Sarah Sayed | Profiling & Cleaning | `src/cleaning/`, `data_quality_report.md`, `missing_value_policy.md`, `cleaning_changelog.csv`, `match_review.csv`, `data/rejected/` |
| 4 | Abdelrahman Wael | Dates, Text & Transformation | `src/transformation/`, `transformation_report.md`, `invalid_dates.csv`, `data/interim/transformation/` |
| 5 | Doha Mostafaa | Integration | `src/integration/`, `integration_report.md`, `unresolved_titles.csv`, `data/interim/integration/` |
| 6 | Hager Hasanin Mohamed Abdelgawad | Validation & Publishing | `src/pipeline.py`, `validate.py`, `publish_final.py`, `data_dictionary.py`, `generate_report.py`, `visualization_notes.py`, `logging_setup.py`, `config.yaml`, `requirements.txt`, `schedule.md`, `README.md`, `validation_report.*`, `data/final/` |

Validation: **14 passed, 0 failed**
(`reports/validation_report.md`); 277 raw files verified
against the manifest; 63 API issues logged in
`reports/api_collection_issues.csv`.
