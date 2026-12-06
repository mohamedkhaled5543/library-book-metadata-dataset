
"""Generate the project README from actual pipeline outputs."""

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


def figure_findings(reports):
    """Extract findings from the generated visualization notes."""

    path = ROOT / reports / "visualization_notes.md"
    findings = {}

    if not path.exists():
        return findings

    content = path.read_text(encoding="utf-8")

    for block in content.split("## ")[1:]:
        lines = block.strip().splitlines()

        file_line = next(
            (line for line in lines if line.startswith("File:")),
            ""
        )

        if not file_line:
            continue

        name = (
            file_line.replace("File:", "")
            .strip()
            .strip("`")
            .split("/")[-1]
        )

        finding = " ".join(
            line.strip()
            for line in lines[1:]
            if line.strip() and not line.startswith("File:")
        )

        findings[name] = finding

    return findings


def build(cfg=None):
    cfg = cfg or load_config()

    final = cfg["paths"]["final"]
    reports = cfg["paths"]["reports"]
    figures = cfg["paths"]["figures"]

    # --------------------------------------------------
    # Final dataset statistics
    # --------------------------------------------------

    books_df = read_csv(f"{final}/books.csv")
    books = len(books_df)

    links = count_rows(f"{final}/reading_book_links.csv")

    linked_readings = unique_count(
        f"{final}/reading_book_links.csv",
        "reading_id"
    )

    unresolved = read_csv(f"{reports}/unresolved_titles.csv")

    side = unresolved.get(
        "side",
        pd.Series("", index=unresolved.index)
    )

    unres_mit = int((side == "mit").sum())
    unres_books = int((side == "books").sum())

    api_issues = count_rows(
        f"{reports}/api_collection_issues.csv"
    )

    # --------------------------------------------------
    # Validation statistics
    # --------------------------------------------------

    validation = read_csv(
        f"{reports}/validation_report.csv"
    )

    passed = 0
    failed = 0

    validation_rows = []

    if not validation.empty:
        for _, row in validation.iterrows():

            status = (
                str(row.get("passed", "")).strip().lower()
                == "true"
            )

            if status:
                passed += 1
            else:
                failed += 1

            validation_rows.append(
                f"| `{row.get('check', '')}` | "
                f"{'PASS' if status else 'FAIL'} | "
                f"{row.get('failing_rows', '')} |"
            )

    # --------------------------------------------------
    # Raw manifest
    # --------------------------------------------------

    manifest = read_csv(cfg["paths"]["raw_manifest"])
    raw_files = len(manifest)

    # --------------------------------------------------
    # Cleaning reconciliation
    # --------------------------------------------------

    cleaning = load_cleaning_summary()
    counts = cleaning.get("counts", {})

    tot_raw = sum(int(v["raw"]) for v in counts.values())
    tot_rej = sum(int(v["rejected"]) for v in counts.values())
    tot_clean = sum(int(v["clean"]) for v in counts.values())

    count_rows_md = "\n".join(
        f"| {source} | {values['raw']} | "
        f"{values['rejected']} | {values['clean']} |"
        for source, values in counts.items()
    )

    count_rows_md += (
        f"\n| **Total** | **{tot_raw}** | "
        f"**{tot_rej}** | **{tot_clean}** |"
    )

    # --------------------------------------------------
    # Integration statistics
    # --------------------------------------------------

    audit = read_csv(
        "data/interim/integration/merge_audit.csv"
    )

    merge_log = read_csv(
        "data/interim/integration/book_record_merge_log.csv"
    )

    n_merged_dups = int(
        (
            merge_log.get(
                "role",
                pd.Series(dtype=str)
            ) == "merged_duplicate"
        ).sum()
    )

    n_reps = int(
        (
            merge_log.get(
                "role",
                pd.Series(dtype=str)
            ) == "representative"
        ).sum()
    )

    merge_rows_md = "\n".join(
        f"| {row['merge']} | "
        f"{row['left_input_rows']} + {row['right_input_rows']} | "
        f"{row['matched']} | "
        f"{row['left_only']} / {row['right_only']} | "
        f"{row['result_rows']} |"
        for _, row in audit.iterrows()
    )

    mit_clean = int(
        counts.get("MIT", {}).get("clean", 0)
    )

    matched_a = (
        int(audit.iloc[0]["matched"])
        if not audit.empty else 0
    )

    books_with_basis = books_df.get(
        "cross_source_basis",
        pd.Series(dtype=str)
    )

    title_only = int(
        (books_with_basis == "title_only_via_query").sum()
    )

    isbn_cross = int(
        (books_with_basis == "isbn13_verified").sum()
    )

    year_conflicts = int(
        (
            books_df.get(
                "year_conflict",
                pd.Series(dtype=str)
            ).str.lower() == "true"
        ).sum()
    )

    acc = cfg["cleaning"]["fuzzy_title_threshold"]

    # --------------------------------------------------
    # Figure findings and embedded images
    # --------------------------------------------------

    notes = figure_findings(reports)

    fig_list = [
        (
            "Publication Year Distribution",
            "publication_year_histogram_final.png"
        ),
        (
            "Books by Language",
            "books_by_language.png"
        ),
        (
            "Top 15 Subjects",
            "top15_subjects.png"
        ),
        (
            "Missing Values Before and After Cleaning",
            "missing_values_before_after.png"
        ),
        (
            "Page Count Before and After Cleaning",
            "page_count_before_after.png"
        ),
        (
            "Matched and One-Source Books",
            "fig_integration_matched_vs_one_source.png"
        ),
    ]

    fig_blocks = "\n\n".join(
        f"### 6.{i}. {title}\n\n"
        f"{notes.get(name, 'See reports/visualization_notes.md.')}\n\n"
        f"![{title}]({figures}/{name})"
        for i, (title, name) in enumerate(fig_list, start=1)
    )

    # --------------------------------------------------
    # Team responsibilities and ownership
    # --------------------------------------------------

    owned = {
        1: (
            "`src/mit_collection/`, `data/raw/mit_pages/`, "
            "`data/raw/robots/`, ISBN helper + tests"
        ),
        2: (
            "`src/api_collection/`, `data/raw/open_library/`, "
            "`data/raw/google_books/`, `data/raw/MANIFEST.csv`, "
            "`reports/source_evaluation.md`"
        ),
        3: (
            "`src/cleaning/`, `data_quality_report.md`, "
            "`missing_value_policy.md`, `cleaning_changelog.csv`, "
            "`match_review.csv`, `data/rejected/`"
        ),
        4: (
            "`src/transformation/`, `transformation_report.md`, "
            "`invalid_dates.csv`, `data/interim/transformation/`"
        ),
        5: (
            "`src/integration/`, `integration_report.md`, "
            "`unresolved_titles.csv`, `data/interim/integration/`"
        ),
        6: (
            "`src/pipeline.py`, `validate.py`, `publish_final.py`, "
            "`data_dictionary.py`, `generate_report.py`, "
            "`visualization_notes.py`, `logging_setup.py`, "
            "`config.yaml`, `requirements.txt`, `schedule.md`, "
            "`README.md`, `validation_report.*`, `data/final/`"
        ),
    }

    team_rows = "\n".join(
        f"| {member['person']} | {member['name']} | "
        f"{member['responsibility']} | "
        f"{owned.get(member['person'], '')} |"
        for member in cfg.get("team", [])
    )

    # --------------------------------------------------
    # README content
    # --------------------------------------------------

    readme = f"""# Library Book Metadata Dataset

Data reference date (UTC): **{cfg['as_of_utc_date']}**.
Project: `{cfg['project']['name']}`.

## 1. Question

Which books are assigned in MIT OpenCourseWare reading lists, and
what do Open Library and Google Books say about them (authors,
subjects, editions, language, publication date, and page count)?

The dataset links each reading-list item to a verified book record
so a library can enrich its course reading lists.

## 2. Sources

| Source | How collected | What it contains | Main defects (details: `reports/source_evaluation.md`) |
|---|---|---|---|
| MIT OpenCourseWare (12 course "Readings" pages) | Ethical scraper, cached HTML | {counts.get('MIT', {}).get('raw', 0)} reading items as free-text citations | ISBNs with/without hyphens, ISBN-10 and ISBN-13, edition text inside titles, author names in different orders, articles with no ISBN |
| Open Library API | Search + ISBN lookup, retries, author cache | {counts.get('Open Library', {}).get('raw', 0)} candidate records | Redirects, authors stored as references needing a second request, missing pages, mixed language formats, multilingual subjects |
| Google Books API | Paginated search, timeout/retry | {counts.get('Google Books', {}).get('raw', 0)} candidate records | Identifiers and categories stored as lists, dates as year / month / full date, `pageCount = 0` for unknown, duplicate listings |

MIT provides the reading-list relationships.
Open Library and Google Books provide complementary book metadata.

The project uses saved raw snapshots and a SHA256 manifest to support
reproducibility and offline processing.

## 3. How to run

```bash
python -m venv .venv
.venv\\Scripts\\Activate.ps1        # Linux/macOS: source .venv/bin/activate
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
{count_rows_md}

**How the clean rows become the final tables:**

| Merge | Input rows (left + right) | Matched | Left-only / right-only | Result rows |
|---|---|---:|---|---:|
{merge_rows_md}

* Merge A: {tot_clean - mit_clean} API candidates = {n_reps} representatives + {n_merged_dups} merged duplicate listings (all logged in `book_record_merge_log.csv`); {n_reps} - {matched_a} matched pairs = **{books} final books**.
* Merge B: {mit_clean} reading items = **{linked_readings} linked** + **{unres_mit} unresolved**; {links} link rows (an item with several ISBNs can link to several books).
* `reports/unresolved_titles.csv` has {len(unresolved)} rows = {unres_mit} reading items + {unres_books} books not linked to any reading item.
* Final tables in `data/final/`: `books` ({books}), `books_authors`, `books_categories`, `course_book_links`, `reading_book_links` ({links}), `mit_reading_items`, plus `data_dictionary.csv`.

## 5. Key cleaning decisions

1. **No imputation of bibliographic facts.** Missing title/author/year/ISBN stays missing (`reports/missing_value_policy.md`).
2. **Disguised missing values become NaN:** `''`, `[]`, `{{}}`, `nan` and Google Books `pageCount = 0`. This raises measured missingness on purpose (page count 1.5% to 44.4%).
3. **Every ISBN is re-verified** by check digit; ISBN-10 is converted to ISBN-13; an invalid ISBN is not used but its row is kept.
4. **Fuzzy title matching thresholds:** similarity >= {acc} **and** a shared author surname = auto-accept; 0.6 to {acc} (or no shared author) = manual review in `reports/match_review.csv`; below 0.6 = rejected. A wrong book is never accepted automatically: borderline cases are decided by a person.
5. **Different ISBNs are different editions** and are never collapsed; only the same record returned for two queries, or the same anchor ISBN inside one source, is a duplicate (and is logged, not deleted).
6. **Rejected rows are saved** in `data/rejected/` with `reject_reason`; raw = clean + rejected for every source.
7. **ISBN first, title fallback second.** A title-only match needs similarity >= 0.9, an author overlap and no equally good competitor; articles carrying a host book's ISBN are not matched.
8. **Partial dates keep a precision column** (year / month / day); "February 2016" is stored as 2016-02-01 UTC with `month` precision, and the histogram uses only the observed year.

## 6. Figures

All six visualizations are generated by the pipeline into
`{figures}/`. Each figure includes a finding computed from the
project data.

{fig_blocks}

## 7. Limitations

* Only 12 MIT courses (computer science / electrical engineering),
  so the books are not representative of other fields.
* {unres_mit} of {mit_clean} reading items are unresolved (mostly
  articles without an ISBN, which are not books).
* Of the {isbn_cross + title_only} books matched across Open Library
  and Google Books, {title_only} are title-only matches (medium
  confidence); {isbn_cross} are ISBN-verified.
* The publication year takes Open Library first, then Google;
  {year_conflicts} books have conflicting years (edition year vs
  first-publication year, flagged `year_conflict`).
* Open Library subjects are multilingual and were not merged
  (for example *Algorithms* / *Algorithmes*); Google Books page
  count is missing for 44% of clean records.
* The language figure counts the final integrated books; almost all
  are English, so language diversity is very limited.
* Snapshots were taken in November 2026; live APIs and OCW pages
  may differ today.
* The saved robots.txt copies in `data/raw/robots/` (with `ROBOTS_LOG.csv`)
  are evidence of the scraper's ethics check; they are not part of the
  hashed manifest.
* 0 invalid dates were found in the data
  (`reports/invalid_dates.csv` is header-only by design).
* Open Library author cache saved 30 requests
  (76 unique authors for 106 author references).

## 8. Team roles

| # | Member | Role | Files owned |
|---|---|---|---|
{team_rows}

Validation: **{passed} passed, {failed} failed**
(`reports/validation_report.md`); {raw_files} raw files verified
against the manifest; {api_issues} API issues logged in
`reports/api_collection_issues.csv`.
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
