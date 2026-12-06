# Integration report (Person 5)

Reproduce: `python -m src.integration.run_integration` (offline, reads `data/interim/`, writes `data/interim/integration/`, nothing in `data/raw`, `data/rejected` or `data/final` is touched).

## 1. What was merged

| Input | Rows | Grain |
|---|---|---|
| `reading_items_transformed.csv` (MIT) | 93 | one row per reading item (`reading_id`) |
| `books.csv` (Open Library + Google Books candidates) | 192 | one row per source-scoped candidate (`book_id`) |
| `books_identifiers.csv` | verified ISBN-13 values | one row per identifier |

Two merges, in this order: **A** Open Library x Google Books -> one row per book; **B** MIT reading items x books -> reading-item/book links. The course-book table is derived from B.

## 2. Keys and cardinality (checked before merging)

| table.key | rows | distinct_keys | null_keys | duplicated_key_rows |
|---|---|---|---|---|
| reading_items.reading_id | 93 | 93 | 0 | 0 |
| books.book_id | 192 | 192 | 0 | 0 |
| books.query_id (not a key) | 192 | 65 | 0 | 187 |

* `reading_id` and `book_id` are unique, so each input is safe on its own side.
* `query_id` is **not** a key in `books.csv`: several candidates answer one query (editions, duplicate Google listings), and one candidate answers several queries (`query_ids`, `|`-separated). Joining on it would multiply rows, so it is used only as provenance, never as a join key.
* `isbn13_primary` is blank when a record has several verified ISBNs, so it is not used as the join column on its own. Matching uses every verified ISBN-13 (`isbn13_all` / `identifier_status = valid_isbn`).
* Reading items with several ISBNs are single rows in `reading_items_transformed.csv` (the `;`-separated `isbn13_all`); the repeated `reading_id` rows exist only in `reading_query_map.csv` (one per queried ISBN) and are not joined.

### Identity rule (why there is no transitive ISBN chaining)
Each candidate gets **one anchor ISBN-13** (isbn13_primary: 65, isbn13_query_in_record: 6, no_isbn_own_row: 2, isbn13_first_of_many: 1). Records with the same anchor are the same book. Records are **not** chained through shared secondary ISBNs: Knuth's *The Art of Computer Programming* lists the box-set ISBN plus the volume ISBNs, and chaining would collapse one 50-record blob out of 192 records into a single "book". Different ISBNs stay different books (different editions/volumes).
Google Books often returns several listings for the same ISBN. Per (book, source) one representative is kept (best decision, has a verified ISBN, not flagged `possible_duplicate_group`, has a year, most filled fields); the other 60 are logged in `book_record_merge_log.csv` as `merged_duplicate` (nothing is deleted silently: every one of the 192 candidate records appears once in the log).
Records with no ISBN at all are attached to an ISBN book only when unique evidence exists (same API query, title similarity >= 0.9, equal year or missing year, exactly one candidate); otherwise they stay as their own row.

## 3. Row counts before and after each merge

| merge | left_input_rows | right_input_rows | left_keys | right_keys | matched | left_only | right_only | result_rows |
|---|---|---|---|---|---|---|---|---|
| A: Open Library x Google Books (book level) | 68 | 124 | 64 | 68 | 58 | 6 | 10 | 74 |
| B: MIT reading items x books (reading item level) | 93 | 74 | 93 | 74 | 67 | 26 | 17 | 72 |

Reconciliation, asserted in code (`check_invariants`):
* Merge A: 64 Open Library books + 68 Google Books books - 58 matched = **74** book rows (`books_integrated.csv`). No row is multiplied: input candidate rows 68 + 124 = 192 = 132 representatives + 60 merged duplicates (listed in `book_record_merge_log.csv`); 132 representatives - 58 matched pairs = 74 books.
* Merge B: 67 of 93 reading items linked + 26 unresolved = 93; 72 link rows (more than linked items only because some items list several ISBNs); `(reading_id, book_key)` is unique; no item has more links than ISBNs; the ISBN link count equals an independent pandas merge on the anchor ISBN.
* 17 of 74 books are not linked to any reading item (section 6).

Cross-source basis of the 58 matched books: `isbn13_verified`: 32, `title_only_via_query`: 26.
`title_only_via_query` means the Google record has no ISBN, and was joined through the ISBN query it answered plus title/author checks done in Person 3's stage; it is medium confidence, ISBN-verified ones are high.
1 matched book(s) have an Open Library vs Google title similarity below 0.6 despite sharing an ISBN: ISBN:9780201896855 (listed for review; the ISBN is trusted).
Availability: `books_integrated.csv` carries `ol_availability_raw` and `gb_availability_raw` (the source JSON, unparsed, kept separate because the two sources describe different things: Open Library's Internet Archive id vs Google's viewability/saleability). Blank when the source gives none.
Thresholds are read from `config.yaml` (`cleaning.fuzzy_title_threshold` = 0.9, `cleaning.review_threshold` = 0.6) so Cleaning and Integration cannot drift apart.
Publication year differs between the two sources for 16 books (edition vs first-publication year); `books_integrated.publication_year` takes Open Library first, then Google, and `year_conflict=True` marks these rows. Date precision and status are carried unchanged from Person 4.

## 4. Reading item -> book matching

| Method | Reading items | Confidence |
|---|---|---|
| `isbn13_anchor` (verified ISBN-13 equals the book's anchor ISBN) | 62 | high |
| `isbn13_secondary` (a secondary ISBN that a source record itself lists matches) | 1 | high |
| `isbn13_query_title_only` (the book's ISBN came only from an API query, not from a source record) | 0 | medium |
| `title_author_auto` (no usable ISBN; title + author fallback) | 4 | medium |

Confidence is about **where the ISBN came from**. An ISBN printed in an Open Library or Google record is verified evidence (high). An ISBN that is only the ISBN we searched for, with the record accepted by title and author (a Google record without ISBNs), is `anchor_verified = False` and can never produce a `high` link. When such a record's query ISBN is a verified secondary ISBN of another book, it joins that book and the cross-source basis is `title_only_via_query` (medium).

Rules:
1. ISBN first. A reading item with several ISBNs can legitimately link to several books.
2. Articles that carry the ISBN of the book that contains them (`isbn_is_host_publication`) are **not** matched: the ISBN identifies the host, not the article. They are listed as unresolved with the host book as a hint.
3. Articles without ISBN are not matched (they are not books); listed as unresolved.
4. Books without ISBN use the title fallback (section 5). Items that do not clear the rule go to the unresolved report, never into the links table.
5. Independent cross-check: for all 72 links, 71 are also in the candidates Person 2's API search returned for that same reading item (1 not: see below).
6. Reading `year` vs the book's publication year agree on 54 of 70 links where both exist; editions differ, so a different year is not treated as a wrong match.

## 5. Title-only matching: how confident are we? (defense Q5)

Rule: normalised title similarity >= 0.9 **and** at least one shared author surname token **and** no other book with equally good evidence (similarity within 0.02, same author overlap, same year agreement). Year equal to the reading list's year is used only to break ties. Similarity between 0.6 and 0.9, a missing author overlap, or a tie -> `needs_review`, not joined.

Calibration: the rule was run **ignoring the ISBN** on the 63 reading books that were already linked by ISBN (ISBN = ground truth proxy):

| Outcome | Items |
|---|---|
| auto, correct | 54 |
| auto, wrong | 1 |
| not auto (tie / low similarity -> review) | 8 |

Precision of the auto rule is 98.2% (54/55); coverage is 87.3% of items decided automatically. The wrong case: 'An Introduction to Probability Theory and Its Applications' predicted ISBN:9780471257097 instead of ISBN:9780471257080 (two volumes with identical title and author).
So the honest statement is: **title-only is medium confidence**. It is reliable for a unique work, and fails where the same title has several editions or volumes. Therefore every title-only link is labelled `title_author_auto`/`medium`, carried to the course-book table as `weakest_confidence`, and ties are not joined.
The title-only reading items in this data: `6.854j-fall-2008:13`, `6.046j-spring-2012:13`, `6.046j-spring-2012:15`, `6.046j-spring-2012:16` joined automatically (3 of 4 also appear in the API search results for that item). Caveat: items without ISBN are older/rarer books than the calibration set, so real precision may be lower.

## 6. Unmatched records, both sides

| side | reason | rows |
|---|---|---|
| books | alternate_edition_or_candidate | 14 |
| books | host_book_of_article_item | 3 |
| mit | host_isbn_not_the_item | 3 |
| mit | non_book_no_isbn | 22 |
| mit | title_only_needs_review | 1 |

* **MIT side** (`side = mit`): 22 articles without ISBN (not books), 3 articles carrying a host ISBN, and 1 title-only item(s) that were ambiguous (several editions/volumes); `unresolved_items.csv` has each one with its best candidate and similarity.
* **Books side** (`side = books`): books no reading item links to: host books of article items, and alternate editions or volumes returned by the title searches for reading items with no edition information. They are kept in `books_integrated.csv`, not deleted.
* `books_integrated.source_status` shows which books are in both sources, or only in Open Library / Google Books.

## 7. Outputs (`data/interim/integration/`)

| File | Content |
|---|---|
| `books_integrated.csv` | 74 books, one row per `book_key`, with `publication_year`, `date_precision`, `date_status`, source flags, `source_status` |
| `book_record_merge_log.csv` | every input candidate record -> representative or merged duplicate |
| `reading_book_links.csv` | 72 reading item - book links with method, confidence, title check, API cross-check |
| `course_book_links.csv` | 72 (course, book) pairs: the course-book link table |
| `unresolved_items.csv` | unmatched records from both sides with reason |
| `merge_audit.csv` | the before/after counts behind the figure |
| `title_fallback_calibration.csv` | the evidence for section 5 |

Figure: `reports/figures/fig_integration_matched_vs_one_source.png` (note: `reports/integration_visualization_note.md`).

## 8. Limits to say out loud
* Book identity is edition-level (ISBN-13). Two ISBNs of the same work are two books, by design.
* `title_only_via_query` merges and `title_author_auto` links are medium confidence.
* Publication year follows Open Library first; a conflict is flagged, not resolved.
* The published final dataset in `data/final/` is Person 6's step; Person 5 does not overwrite the existing files there.
