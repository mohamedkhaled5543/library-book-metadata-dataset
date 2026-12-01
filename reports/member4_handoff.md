# Person 4 handoff — Dates, Text & Transformation

## Install into existing project
The overlay ZIP contains only reviewed Person 4 files (source, tests, generated outputs and reports). Extract it into the root of the existing project (the directory containing src/, data/ and reports/). It does not replace any Person 1–3 files. The existing requirements already include pandas and matplotlib.

From the root:

    python -m unittest discover -s tests/transformation -v
    python -m src.transformation.run_transformation --as-of 2026-12-01

Omit --as-of for the current UTC date on future updates. For reproducibility of the supplied snapshot use the date shown above. If People 1–3 update their inputs, regenerate the tables using the second command. All 40 tests pass on the supplied snapshot; the checks also validate manifest-listed provenance and the Person 5 handoff keys.

## Output contract for Person 5
- data/interim/transformation/books.csv: one row per accepted, cleaned API candidate, source-scoped book_id (OL:<candidate_id> / GB:<candidate_id>). This is not yet a globally deduplicated books table.
- books_authors.csv: keyed by book_id and author_position; author_key/raw provenance preserved for Open Library.
- books_categories.csv: keyed by book_id and category_position; distinguish Open Library subjects from Google Books categories.
- books_identifiers.csv: keyed by book_id and identifier_position; raw identifier, type, normalized identifier, and verified ISBN-13. Filter by identifier_status before matching.
- reading_items_transformed.csv: all cleaned MIT reading rows plus stable reading_id, normalized author string, date and edition fields. Article host ISBN flags and the original citation remain.
- Use data/interim/candidate_links.csv in addition to books.csv to recover all query links to canonical candidates after cleaning. Use reading_query_map.csv for MIT reading-to-query mapping.
- Match using all verified ISBN-13 values, not just isbn13_primary, which is deliberately blank when more than one valid ISBN exists. Different ISBNs may designate different editions, formats or volumes; do not collapse them blindly.
- Resolve one-to-many matches with source evidence and cardinality checks. Do not confuse work-search first publication dates with edition dates. Timestamps of partial dates are anchors; retain date_precision.
- reports/transformation_issues.csv keeps one ambiguous multi-edition record and six ambiguous author strings for review, rather than guessing.
- reports/invalid_dates.csv has a header and zero data rows for the current snapshot; synthetic invalid inputs are covered by tests.
- There are 192 transformed API source records and 93 reading rows; no new records have been rejected at this stage.
- For Person 6: run src.transformation.run_transformation.main() in the offline pipeline after cleaning, using a stable snapshot cutoff if configured. The publication-year histogram uses the source records and must be regenerated after integration for the final unique-book chart. Run `python -m src.transformation.figures --books data/final/books.csv` (replace the path with the actual final CSV). This checks unique book_id values and produces publication_year_histogram_final.png, matching counts and visualization notes. The final dataset must contain book_id and publication_year; retain date_status and date_precision when available.

## Defense
Q4: February 2016 becomes 2016-02-01T00:00:00Z with date_precision=month. The first day is a storage anchor, not an asserted publication day.
Q6: Every valid record contributes its observed publication year to the histogram. Partial month/year precision does not affect the year bin. Missing or invalid years are excluded.

## Git handoff (from Person 4's own authenticated account)
Review the code and test results before committing. Extract the overlay into a clean branch based on the latest shared main. Stage only the Person 4 directories and report files, then create a pull request. Do not stage raw snapshots, other members' files or Python bytecode.

```powershell
git switch main
git pull --ff-only origin main
git switch -c person4-transformation
# Extract the overlay into the repository root before running the tests.
python -m unittest discover -s tests/transformation -v
python -m src.transformation.run_transformation --as-of 2026-12-01
git add -- src/transformation tests/transformation data/interim/transformation reports/member4_handoff.md reports/transformation_report.md reports/transformation_summary.json reports/transformation_visualization_notes.md reports/invalid_dates.csv reports/transformation_issues.csv reports/publication_year_histogram_counts.csv reports/figures/publication_year_histogram.png
git diff --cached --stat
git status --short
git commit -m "Add dates, text and tidy book transformation"
git push -u origin person4-transformation
```

Use the member's own configured Git name and verified email, and their own account to push. If the branch already exists, review it first rather than creating or overwriting it.
