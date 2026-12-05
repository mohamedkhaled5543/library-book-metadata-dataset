
"""Generate the project README from the actual saved outputs."""

import json
import logging

import pandas as pd

from src.settings import ROOT, load_config

log = logging.getLogger("generate_report")


def read_csv(path):
    full_path = ROOT / path
    if not full_path.exists():
        return pd.DataFrame()

    return pd.read_csv(
        full_path,
        dtype=str,
        encoding="utf-8-sig"
    ).fillna("")


def count_rows(path):
    return len(read_csv(path))


def unique_count(path, column):
    df = read_csv(path)

    if df.empty or column not in df.columns:
        return 0

    return df[column].replace("", pd.NA).nunique()


def load_cleaning_summary():
    path = ROOT / "reports/cleaning_summary.json"

    if not path.exists():
        return {}

    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build(cfg=None):
    cfg = cfg or load_config()

    final = cfg["paths"]["final"]
    reports = cfg["paths"]["reports"]
    figures = cfg["paths"]["figures"]

    books = count_rows(f"{final}/books.csv")
    links = count_rows(f"{final}/reading_book_links.csv")
    linked_readings = unique_count(
        f"{final}/reading_book_links.csv",
        "reading_id"
    )

    unresolved_rows = count_rows(
        f"{reports}/unresolved_titles.csv"
    )

    api_issues = count_rows(
        f"{reports}/api_collection_issues.csv"
    )

    validation = read_csv(
        f"{reports}/validation_report.csv"
    )

    passed = 0
    failed = 0
    validation_rows = []

    if not validation.empty:
        for _, row in validation.iterrows():
            status = str(row["passed"]).strip().lower() == "true"

            if status:
                passed += 1
            else:
                failed += 1

            validation_rows.append(
                f"| `{row['check']}` | "
                f"{'PASS' if status else 'FAIL'} | "
                f"{row['failing_rows']} |"
            )

    manifest = read_csv(cfg["paths"]["raw_manifest"])
    raw_files = len(manifest)

    team = cfg.get("team", [])

    team_rows = [
        f"| {member['person']} | {member['name']} | "
        f"{member['responsibility']} |"
        for member in team
    ]

    cleaning = load_cleaning_summary()
    counts = cleaning.get("counts", {})

    cleaning_rows = []

    for source, values in counts.items():
        cleaning_rows.append(
            f"| {source} | {values['raw']} | "
            f"{values['clean']} | {values['rejected']} |"
        )

    year_figure = f"{figures}/publication_year_histogram_final.png"
    language_figure = f"{figures}/books_by_language_api_candidates.png"
    subjects_figure = f"{figures}/top15_subjects.png"
    missing_figure = f"{figures}/missing_values_before_after.png"
    pages_figure = f"{figures}/page_count_before_after.png"
    integration_figure = (
        f"{figures}/fig_integration_matched_vs_one_source.png"
    )

    validation_table = "\n".join(validation_rows)
    team_table = "\n".join(team_rows)
    cleaning_table = "\n".join(cleaning_rows)

    readme = f"""# Library Book Metadata Dataset

## 1. Project Overview

This project builds an integrated and validated book metadata dataset
using MIT OpenCourseWare reading lists, Open Library, and Google Books.

The pipeline collects, cleans, transforms, and integrates bibliographic
records, then publishes structured datasets and quality reports.

**Project name:** `{cfg['project']['name']}`

**Data reference date:** `{cfg['as_of_utc_date']}`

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
{team_table}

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
{cleaning_table}

Rejected records are retained in the rejected-data outputs with reasons.
Records are not silently discarded.

### Published dataset

- Final books: **{books}**
- Reading-to-book link rows: **{links}**
- Distinct linked reading items: **{linked_readings}**
- Unresolved report rows: **{unresolved_rows}**
- API issue report rows: **{api_issues}**

### Validation results

| Check | Result | Failing rows |
|---|---|---:|
{validation_table}

**Validation summary:** {passed} passed, {failed} failed.

Raw files checked against the SHA256 manifest: **{raw_files}**.

### Data quality policy

- Missing values are not replaced with invented metadata.
- Invalid dates are recorded in a separate report.
- Date precision is preserved as year, month, or day.
- Different ISBNs are not automatically collapsed into one book.
- Uncertain title matches are flagged rather than accepted automatically.
- Source provenance is retained in the published tables.

## 7. Results & Visualizations

The final integrated dataset contains **{books} books**.

The integration analysis identifies shared books across the two API
sources and records books available from only one source.

### Publication years

![Publication year distribution]({year_figure})

### Books by language

![Books by language]({language_figure})

### Top 15 subjects

![Top subjects]({subjects_figure})

### Missing values before and after cleaning

![Missing values]({missing_figure})

### Page counts before and after cleaning

![Page counts]({pages_figure})

### Matched and one-source books

![Integration results]({integration_figure})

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
.venv\\Scripts\\Activate.ps1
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
"""

    output = ROOT / "README.md"
    output.write_text(readme, encoding="utf-8")

    log.info("Generated %s", output)

    print(f"README generated: {output}")
    print(f"Books: {books}")
    print(f"Reading link rows: {links}")
    print(f"Validation: {passed} passed, {failed} failed")
    print(f"Raw files in manifest: {raw_files}")

    return output


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build()
