# Validation report

Checks: 14. Passed: 14. Failed: 0.

| Check | Passed | Failing rows | Detail |
|---|---|---|---|
| isbn13_check_digit_valid | yes | 0 | 73 books with an anchor ISBN-13 checked |
| missing_isbn_only_where_expected | yes | 0 | blank anchor ISBN allowed only for anchor_rule=no_isbn_own_row |
| publication_year_not_in_future | yes | 0 | cutoff year 2026 |
| date_precision_valid | yes | 0 | allowed: ['day', 'month', 'year'] |
| book_key_unique | yes | 0 |  |
| title_not_empty | yes | 0 |  |
| authors_reference_existing_books | yes | 0 |  |
| categories_reference_existing_books | yes | 0 |  |
| course_links_reference_existing_books | yes | 0 |  |
| every_reading_item_resolved_or_flagged | yes | 0 | 93 items = 67 linked + 26 flagged |
| reading_book_links_unique | yes | 0 |  |
| merge_row_counts_reconcile | yes | 0 | merge A result 75 rows, books.csv 75 rows |
| raw_equals_clean_plus_rejected | yes | 0 | MIT: 93=93+0; Open Library: 69=68+1; Google Books: 137=124+13 |
| raw_files_match_manifest_sha256 | yes | 0 | 277 files hashed |
