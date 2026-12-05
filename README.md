# Library Book Metadata Dataset

## 1. Project Overview

This project builds an integrated and validated book metadata dataset
using MIT OpenCourseWare reading lists, Open Library, and Google Books.

The pipeline collects, cleans, transforms, and integrates bibliographic
records, then publishes structured datasets and quality reports.

**Project name:** `library_book_metadata`

**Data reference date:** `2026-12-01`

## 2. Problem Statement & Objectives

Bibliographic information is distributed across different sources.
Records may contain missing fields, inconsistent dates, duplicate
listings, different ISBN formats, and inconsistent author names.

The project aims to:

- Collect reading-list citations and book metadata.
- Validate and normalize ISBN identifiers.
- Clean missing, invalid, and duplicated records.
- Preserve different editions and book volumes.
- Integrate records using ISBN-based matching and cautious title matching.
- Connect MIT reading items to the corresponding books.
- Validate the published tables and preserve data provenance.

## 3. Team Members & Responsibilities

| Person | Member | Responsibility |
|---|---|---|
| 1 | Mohamed Khaled | MIT Collection |
| 2 | Yara Anwar | API Collection |
| 3 | Sarah Sayed | Profiling & Cleaning |
| 4 | Abdelrahman Wael | Dates, Text & Transformation |
| 5 | Doha Mostafaa | Integration |
| 6 | Hager Hasanin Mohamed Abdelgawad | Validation & Publishing |

## 4. Data Sources

| Source | Purpose |
|---|---|
| MIT OpenCourseWare | Original course reading lists and citations |
| Open Library | Book editions, authors, subjects, and identifiers |
| Google Books | Complementary bibliographic metadata, categories, and page counts |

MIT provides the reading-list relationships.
Open Library and Google Books provide complementary book metadata.

The project uses saved raw snapshots and a SHA256 manifest to support
reproducibility and offline processing.

## 5. Methodology

The project follows these stages:

1. **Collection:** retrieve and preserve MIT pages and API responses.
2. **Cleaning:** normalize text, handle disguised missing values,
   detect duplicates, and record rejected rows.
3. **Transformation:** parse dates, preserve date precision,
   normalize author names, extract edition numbers, and flatten
   identifiers and categories.
4. **Integration:** merge Open Library and Google Books records,
   then connect MIT reading items to book records.
5. **Publishing:** create final relational tables and a data dictionary.
6. **Validation:** run integrity checks and generate reports and figures.

ISBN-13 verification is used as the primary matching method.
Title-based matching is used only when the available evidence is
sufficient; uncertain matches are flagged for review.

## 6. Data Quality & Validation

### Cleaning reconciliation

| Source | Raw | Clean | Rejected |
|---|---:|---:|---:|
| MIT | 93 | 93 | 0 |
| Open Library | 69 | 68 | 1 |
| Google Books | 137 | 124 | 13 |

Rejected records are retained in the rejected-data outputs with reasons.
Records are not silently discarded.

### Published dataset

- Final books: **75**
- Reading-to-book link rows: **72**
- Distinct linked reading items: **67**
- Unresolved report rows: **43**
- API issue report rows: **63**

### Validation results

| Check | Result | Failing rows |
|---|---|---:|
| `isbn13_check_digit_valid` | PASS | 0 |
| `missing_isbn_only_where_expected` | PASS | 0 |
| `publication_year_not_in_future` | PASS | 0 |
| `date_precision_valid` | PASS | 0 |
| `book_key_unique` | PASS | 0 |
| `title_not_empty` | PASS | 0 |
| `authors_reference_existing_books` | PASS | 0 |
| `categories_reference_existing_books` | PASS | 0 |
| `course_links_reference_existing_books` | PASS | 0 |
| `every_reading_item_resolved_or_flagged` | PASS | 0 |
| `reading_book_links_unique` | PASS | 0 |
| `merge_row_counts_reconcile` | PASS | 0 |
| `raw_equals_clean_plus_rejected` | PASS | 0 |
| `raw_files_match_manifest_sha256` | PASS | 0 |

**Validation summary:** 14 passed, 0 failed.

Raw files checked against the SHA256 manifest: **277**.

### Data quality policy

- Missing values are not replaced with invented metadata.
- Invalid dates are recorded in a separate report.
- Date precision is preserved as year, month, or day.
- Different ISBNs are not automatically collapsed into one book.
- Uncertain title matches are flagged rather than accepted automatically.
- Source provenance is retained in the published tables.

## 7. Results & Visualizations

The final integrated dataset contains **75 books**.

The integration analysis identifies shared books across the two API
sources and records books available from only one source.

### Publication years

![Publication year distribution](reports/figures/publication_year_histogram_final.png)

### Books by language

![Books by language](reports/figures/books_by_language_api_candidates.png)

### Top 15 subjects

![Top subjects](reports/figures/top15_subjects.png)

### Missing values before and after cleaning

![Missing values](reports/figures/missing_values_before_after.png)

### Page counts before and after cleaning

![Page counts](reports/figures/page_count_before_after.png)

### Matched and one-source books

![Integration results](reports/figures/fig_integration_matched_vs_one_source.png)

### Additional reports

Detailed reports are available in the `reports/` directory:

- `source_evaluation.md`
- `data_quality_report.md`
- `integration_report.md`
- `transformation_report.md`
- `validation_report.md`
- `visualization_notes.md`
- `api_collection_issues.csv`
- `unresolved_titles.csv`

The published data dictionary is available at:

`data/final/data_dictionary.csv`

## 8. How to Run the Project

### Requirements

- Python 3
- Git
- The packages listed in `requirements.txt`

### Installation

Create and activate a virtual environment:

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

### Run the complete pipeline

From the project root:

```bash
python -m src.pipeline
```

The pipeline runs offline using saved raw data.
It verifies the raw-file hashes before processing and stops if a stage
fails.

A successful run should finish with:

`pipeline finished OK`

### Tests

Run the test suite:

```bash
python -m pytest -v
```

### Main output directories

| Directory | Contents |
|---|---|
| `data/raw/` | Original saved source data and manifest |
| `data/interim/` | Intermediate cleaned and transformed data |
| `data/rejected/` | Rejected records with reasons |
| `data/final/` | Published relational datasets |
| `reports/` | Quality, validation, integration, and source reports |
| `reports/figures/` | Generated visualizations |
| `logs/` | Pipeline execution logs |
