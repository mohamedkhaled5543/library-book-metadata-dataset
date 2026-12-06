"""Figure + integration_report.md. Every number comes from the pipeline objects passed in (nothing typed by hand)."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.integration import config

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"   # categorical slots 1-3, validated (validate_palette.js)
TEXT, MUTED = "#191919", "#666666"


def write_figure(a: dict, b: dict) -> None:
    config.FIGURES.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(
        {
            "Matched in both": [a["matched"], b["matched"]],
            "Only in left source": [a["left_only"], b["left_only"]],
            "Only in right source": [a["right_only"], b["right_only"]],
        },
        index=[
            f"Books: Open Library (left)\nvs Google Books (right)\n[unit: books]",
            f"Reading list: MIT items (left)\nvs book table (right)\n[unit: items | books]",
        ],
    )
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=200)
    frame.plot.bar(ax=ax, color=[BLUE, ORANGE, AQUA], width=0.72, edgecolor="white", linewidth=2, rot=0)
    ax.set_title("Rows matched vs rows found in only one source, per merge", loc="left", fontsize=13, color=TEXT)
    ax.set_ylabel("Rows (count)", color=MUTED)
    ax.set_xlabel("")
    ax.set_ylim(0, max(frame.max()) * 1.15)
    for container in ax.containers:
        ax.bar_label(container, fontsize=10, color=TEXT, padding=3)
    ax.legend(frameon=False, loc="upper right")
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=MUTED)
    fig.tight_layout()
    fig.savefig(config.FIGURES / "fig_integration_matched_vs_one_source.png")
    plt.close(fig)

    note = (
        "# Visualization note: matched vs one-source rows\n\n"
        f"Figure: `reports/figures/fig_integration_matched_vs_one_source.png` (computed by `src/integration/run_integration.py`).\n\n"
        f"Of {a['left_keys']} Open Library books and {a['right_keys']} Google Books books, {a['matched']} are the same book in both "
        f"sources; {a['left_only']} exist only in Open Library and {a['right_only']} only in Google Books. "
        f"Of {b['left_input_rows']} MIT reading items, {b['matched']} were linked to a book; {b['left_only']} are listed as unresolved "
        f"(mostly articles, which are not books), and {b['right_only']} of {b['right_input_rows']} books are not linked to any reading item "
        "(alternate editions returned by title searches, and host books of articles).\n"
    )
    (config.REPORTS / "integration_visualization_note.md").write_text(note, encoding="utf-8")


def _table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(out)


def write_report(items, books, integrated, record_log, links, unresolved, courses, a, b, calib, profiles) -> None:
    n_items = len(items)
    method = links.groupby("match_method")["reading_id"].nunique().to_dict()
    by_reason = unresolved.groupby(["side", "reason"]).size().reset_index(name="rows")
    merged_dups = int((record_log["role"] == "merged_duplicate").sum())
    basis = integrated["cross_source_basis"].value_counts().to_dict()
    year_conf = int(integrated["year_conflict"].sum())
    low_title = integrated[pd.to_numeric(integrated["cross_source_title_similarity"], errors="coerce") < 0.6]
    anchor_rules = integrated["anchor_rule"].value_counts().to_dict()
    outcome = calib["outcome"].value_counts().to_dict()
    ca, wa, rv = outcome.get("correct_auto", 0), outcome.get("wrong_auto", 0), outcome.get("not_auto_review", 0) + outcome.get("not_auto_none", 0)
    precision = ca / (ca + wa) if ca + wa else float("nan")
    coverage = (ca + wa) / len(calib) if len(calib) else float("nan")
    api_agree = int(links["in_api_query_results"].sum())
    title_links = links[links["match_method"] == "title_author_auto"]
    year_known = links[(links["reading_year"].notna()) & (links["book_year"].notna()) & (links["reading_year"] != "")]
    year_same = int((year_known["reading_year"] == year_known["book_year"]).sum())
    wrong = calib[calib["outcome"] == "wrong_auto"]

    audit = pd.DataFrame([a, b])[["merge", "left_input_rows", "right_input_rows", "left_keys", "right_keys",
                                  "matched", "left_only", "right_only", "result_rows"]]
    prof = pd.DataFrame([{"table.key": k, **v} for k, v in profiles.items()])

    text = f"""# Integration report (Person 5)

Reproduce: `python -m src.integration.run_integration` (offline, reads `data/interim/`, writes `data/interim/integration/`, nothing in `data/raw`, `data/rejected` or `data/final` is touched).

## 1. What was merged

| Input | Rows | Grain |
|---|---|---|
| `reading_items_transformed.csv` (MIT) | {n_items} | one row per reading item (`reading_id`) |
| `books.csv` (Open Library + Google Books candidates) | {len(books)} | one row per source-scoped candidate (`book_id`) |
| `books_identifiers.csv` | verified ISBN-13 values | one row per identifier |

Two merges, in this order: **A** Open Library x Google Books -> one row per book; **B** MIT reading items x books -> reading-item/book links. The course-book table is derived from B.

## 2. Keys and cardinality (checked before merging)

{_table(prof)}

* `reading_id` and `book_id` are unique, so each input is safe on its own side.
* `query_id` is **not** a key in `books.csv`: several candidates answer one query (editions, duplicate Google listings), and one candidate answers several queries (`query_ids`, `|`-separated). Joining on it would multiply rows, so it is used only as provenance, never as a join key.
* `isbn13_primary` is blank when a record has several verified ISBNs, so it is not used as the join column on its own. Matching uses every verified ISBN-13 (`isbn13_all` / `identifier_status = valid_isbn`).
* Reading items with several ISBNs are single rows in `reading_items_transformed.csv` (the `;`-separated `isbn13_all`); the repeated `reading_id` rows exist only in `reading_query_map.csv` (one per queried ISBN) and are not joined.

### Identity rule (why there is no transitive ISBN chaining)
Each candidate gets **one anchor ISBN-13** ({', '.join(f'{k}: {v}' for k, v in anchor_rules.items())}). Records with the same anchor are the same book. Records are **not** chained through shared secondary ISBNs: Knuth's *The Art of Computer Programming* lists the box-set ISBN plus the volume ISBNs, and chaining would collapse one 50-record blob out of {len(books)} records into a single "book". Different ISBNs stay different books (different editions/volumes).
Google Books often returns several listings for the same ISBN. Per (book, source) one representative is kept (best decision, has a verified ISBN, not flagged `possible_duplicate_group`, has a year, most filled fields); the other {merged_dups} are logged in `book_record_merge_log.csv` as `merged_duplicate` (nothing is deleted silently: every one of the {len(books)} candidate records appears once in the log).
Records with no ISBN at all are attached to an ISBN book only when unique evidence exists (same API query, title similarity >= {config.AUTO_SIMILARITY}, equal year or missing year, exactly one candidate); otherwise they stay as their own row.

## 3. Row counts before and after each merge

{_table(audit)}

Reconciliation, asserted in code (`check_invariants`):
* Merge A: {a['left_keys']} Open Library books + {a['right_keys']} Google Books books - {a['matched']} matched = **{a['result_rows']}** book rows (`books_integrated.csv`). No row is multiplied: input candidate rows {a['left_input_rows']} + {a['right_input_rows']} = {a['left_input_rows'] + a['right_input_rows']} = {a['left_keys'] + a['right_keys']} representatives + {merged_dups} merged duplicates (listed in `book_record_merge_log.csv`); {a['left_keys'] + a['right_keys']} representatives - {a['matched']} matched pairs = {a['result_rows']} books.
* Merge B: {b['matched']} of {n_items} reading items linked + {b['left_only']} unresolved = {n_items}; {b['result_rows']} link rows (more than linked items only because some items list several ISBNs); `(reading_id, book_key)` is unique; no item has more links than ISBNs; the ISBN link count equals an independent pandas merge on the anchor ISBN.
* {b['right_only']} of {b['right_input_rows']} books are not linked to any reading item (section 6).

Cross-source basis of the {a['matched']} matched books: {', '.join(f'`{k}`: {v}' for k, v in basis.items() if isinstance(k, str) and k)}.
`title_only_via_query` means the Google record has no ISBN, and was joined through the ISBN query it answered plus title/author checks done in Person 3's stage; it is medium confidence, ISBN-verified ones are high.
{len(low_title)} matched book(s) have an Open Library vs Google title similarity below 0.6 despite sharing an ISBN: {', '.join(low_title['book_key'].tolist()) or 'none'} (listed for review; the ISBN is trusted).
Availability: `books_integrated.csv` carries `ol_availability_raw` and `gb_availability_raw` (the source JSON, unparsed, kept separate because the two sources describe different things: Open Library's Internet Archive id vs Google's viewability/saleability). Blank when the source gives none.
Thresholds are read from `config.yaml` (`cleaning.fuzzy_title_threshold` = {config.AUTO_SIMILARITY}, `cleaning.review_threshold` = {config.REVIEW_SIMILARITY}) so Cleaning and Integration cannot drift apart.
Publication year differs between the two sources for {year_conf} books (edition vs first-publication year); `books_integrated.publication_year` takes Open Library first, then Google, and `year_conflict=True` marks these rows. Date precision and status are carried unchanged from Person 4.

## 4. Reading item -> book matching

| Method | Reading items | Confidence |
|---|---|---|
| `isbn13_anchor` (verified ISBN-13 equals the book's anchor ISBN) | {method.get('isbn13_anchor', 0)} | high |
| `isbn13_secondary` (a secondary ISBN that a source record itself lists matches) | {method.get('isbn13_secondary', 0)} | high |
| `isbn13_query_title_only` (the book's ISBN came only from an API query, not from a source record) | {method.get('isbn13_query_title_only', 0)} | medium |
| `title_author_auto` (no usable ISBN; title + author fallback) | {method.get('title_author_auto', 0)} | medium |

Confidence is about **where the ISBN came from**. An ISBN printed in an Open Library or Google record is verified evidence (high). An ISBN that is only the ISBN we searched for, with the record accepted by title and author (a Google record without ISBNs), is `anchor_verified = False` and can never produce a `high` link. When such a record's query ISBN is a verified secondary ISBN of another book, it joins that book and the cross-source basis is `title_only_via_query` (medium).

Rules:
1. ISBN first. A reading item with several ISBNs can legitimately link to several books.
2. Articles that carry the ISBN of the book that contains them (`isbn_is_host_publication`) are **not** matched: the ISBN identifies the host, not the article. They are listed as unresolved with the host book as a hint.
3. Articles without ISBN are not matched (they are not books); listed as unresolved.
4. Books without ISBN use the title fallback (section 5). Items that do not clear the rule go to the unresolved report, never into the links table.
5. Independent cross-check: for all {len(links)} links, {api_agree} are also in the candidates Person 2's API search returned for that same reading item ({len(links) - api_agree} not: see below).
6. Reading `year` vs the book's publication year agree on {year_same} of {len(year_known)} links where both exist; editions differ, so a different year is not treated as a wrong match.

## 5. Title-only matching: how confident are we? (defense Q5)

Rule: normalised title similarity >= {config.AUTO_SIMILARITY} **and** at least one shared author surname token **and** no other book with equally good evidence (similarity within {config.TIE_MARGIN}, same author overlap, same year agreement). Year equal to the reading list's year is used only to break ties. Similarity between {config.REVIEW_SIMILARITY} and {config.AUTO_SIMILARITY}, a missing author overlap, or a tie -> `needs_review`, not joined.

Calibration: the rule was run **ignoring the ISBN** on the {len(calib)} reading books that were already linked by ISBN (ISBN = ground truth proxy):

| Outcome | Items |
|---|---|
| auto, correct | {ca} |
| auto, wrong | {wa} |
| not auto (tie / low similarity -> review) | {rv} |

Precision of the auto rule is {precision:.1%} ({ca}/{ca + wa}); coverage is {coverage:.1%} of items decided automatically. The wrong case: {'; '.join(f"'{r.title}' predicted {r.predicted_book_key} instead of {r.true_book_keys} (two volumes with identical title and author)" for r in wrong.itertuples()) or 'none'}.
So the honest statement is: **title-only is medium confidence**. It is reliable for a unique work, and fails where the same title has several editions or volumes. Therefore every title-only link is labelled `title_author_auto`/`medium`, carried to the course-book table as `weakest_confidence`, and ties are not joined.
The title-only reading items in this data: {', '.join(f"`{r.reading_id}`" for r in title_links.itertuples())} joined automatically ({int(title_links['in_api_query_results'].sum())} of {len(title_links)} also appear in the API search results for that item). Caveat: items without ISBN are older/rarer books than the calibration set, so real precision may be lower.

## 6. Unmatched records, both sides

{_table(by_reason)}

* **MIT side** (`side = mit`): {int((unresolved['reason'] == 'non_book_no_isbn').sum())} articles without ISBN (not books), {int((unresolved['reason'] == 'host_isbn_not_the_item').sum())} articles carrying a host ISBN, and {int(unresolved['reason'].str.contains('title').sum())} title-only item(s) that were ambiguous (several editions/volumes); `unresolved_items.csv` has each one with its best candidate and similarity.
* **Books side** (`side = books`): books no reading item links to: host books of article items, and alternate editions or volumes returned by the title searches for reading items with no edition information. They are kept in `books_integrated.csv`, not deleted.
* `books_integrated.source_status` shows which books are in both sources, or only in Open Library / Google Books.

## 7. Outputs (`data/interim/integration/`)

| File | Content |
|---|---|
| `books_integrated.csv` | {len(integrated)} books, one row per `book_key`, with `publication_year`, `date_precision`, `date_status`, source flags, `source_status` |
| `book_record_merge_log.csv` | every input candidate record -> representative or merged duplicate |
| `reading_book_links.csv` | {len(links)} reading item - book links with method, confidence, title check, API cross-check |
| `course_book_links.csv` | {len(courses)} (course, book) pairs: the course-book link table |
| `unresolved_items.csv` | unmatched records from both sides with reason |
| `merge_audit.csv` | the before/after counts behind the figure |
| `title_fallback_calibration.csv` | the evidence for section 5 |

Figure: `reports/figures/fig_integration_matched_vs_one_source.png` (note: `reports/integration_visualization_note.md`).

## 8. Limits to say out loud
* Book identity is edition-level (ISBN-13). Two ISBNs of the same work are two books, by design.
* `title_only_via_query` merges and `title_author_auto` links are medium confidence.
* Publication year follows Open Library first; a conflict is flagged, not resolved.
* The published final dataset in `data/final/` is Person 6's step; Person 5 does not overwrite the existing files there.
"""
    (config.REPORTS / "integration_report.md").write_text(text, encoding="utf-8")
