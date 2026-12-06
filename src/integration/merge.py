"""Pure functions for Person 5 (Integration). No file I/O here, so every rule is unit-testable.

Two merges, each audited before/after:
  A. Open Library candidates  +  Google Books candidates  -> one row per book (edition level)
  B. MIT reading items        +  books                    -> reading_item <-> book links

Identity rules (see reports/integration_report.md):
  * the book key is an ISBN-13 that passed the check-digit test, never a raw string
  * records are NOT chained through shared ISBNs (Knuth's 4 ISBNs would collapse 50 records into one blob);
    every record gets exactly one anchor ISBN, and records with the same anchor are one book
  * a reading item is joined to a book by ISBN first; title + author is only a fallback and is labelled as such
"""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from src.cleaning.text_utils import author_overlap, title_similarity
from src.integration import config

VERIFIED_ANCHOR_RULES = {"isbn13_primary", "isbn13_query_in_record", "isbn13_first_of_many"}
DECISION_RANK = {"accepted_isbn": 0, "accepted_manual": 1, "accepted_title_auto": 2}


def split_isbns(value) -> list[str]:
    """'978...;978...' -> ['978...', '978...']; blank/NaN -> []."""
    if not isinstance(value, str) or not value.strip():
        return []
    return [part.strip() for part in value.split(";") if part.strip()]


def nonblank(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


# ----------------------------------------------------------------------------- audit helpers
def key_profile(df: pd.DataFrame, key: str) -> dict:
    """Rows, distinct non-null keys, null keys and duplicated keys of one table (cardinality evidence)."""
    values = df[key]
    return {
        "rows": int(len(df)),
        "distinct_keys": int(values.dropna().nunique()),
        "null_keys": int(values.isna().sum()),
        "duplicated_key_rows": int(values.dropna().duplicated(keep=False).sum()),
    }


# ----------------------------------------------------------------------------- merge A: OL + GB
def valid_isbn_sets(identifiers: pd.DataFrame) -> dict[str, list[str]]:
    """book_id -> sorted verified ISBN-13 values (identifier_status == valid_isbn only)."""
    valid = identifiers[identifiers["identifier_status"] == "valid_isbn"]
    out: dict[str, set] = defaultdict(set)
    for book_id, isbn in zip(valid["book_id"], valid["isbn13"]):
        if nonblank(isbn):
            out[book_id].add(isbn)
    return {k: sorted(v) for k, v in out.items()}


def choose_anchor(record: pd.Series, isbns: list[str]) -> tuple[str, str]:
    """One anchor per record -> (book_key, anchor_rule). Never chains records through secondary ISBNs."""
    primary = record.get("isbn13_primary")
    query_isbn = record.get("query_isbn13")
    if nonblank(primary):
        return f"ISBN:{primary}", "isbn13_primary"
    if isbns:
        if nonblank(query_isbn) and query_isbn in isbns:
            return f"ISBN:{query_isbn}", "isbn13_query_in_record"
        return f"ISBN:{isbns[0]}", "isbn13_first_of_many"
    if nonblank(query_isbn):
        return f"ISBN:{query_isbn}", "query_isbn_title_only"   # record carries no ISBN; joined via the query it answered
    return f"NOISBN:{record['book_id']}", "no_isbn_own_row"


def representative_sort_key(record: pd.Series, isbns: list[str]):
    """Lower is better: strongest decision, has verified ISBN, not a flagged duplicate, has year, most filled fields."""
    filled = sum(nonblank(record.get(c)) for c in ("publisher", "language", "page_count", "publication_year"))
    return (
        DECISION_RANK.get(record["decision"], 9),
        0 if isbns else 1,
        1 if nonblank(record.get("possible_duplicate_group")) else 0,
        0 if nonblank(record.get("publication_year")) else 1,
        -filled,
        record["book_id"],
    )


def _query_tokens(value) -> set[str]:
    return {t.strip() for t in value.split("|") if t.strip()} if isinstance(value, str) else set()


def attach_isbnless(out: pd.DataFrame) -> pd.DataFrame:
    """A record with no ISBN at all is attached to an ISBN book only when the evidence is unique:
    same API query, title similarity >= AUTO_SIMILARITY, publication year equal (or missing on one side) and exactly
    ONE candidate book fits. Otherwise it stays its own row (never guessed)."""
    out = out.copy()
    for idx, rec in out[out["anchor_rule"] == "no_isbn_own_row"].iterrows():
        tokens = _query_tokens(rec.get("query_ids")) | _query_tokens(rec.get("query_id"))
        pool = out[(out["anchor_rule"] != "no_isbn_own_row") & out["book_key"].str.startswith("ISBN:")]
        pool = pool[[bool(tokens & (_query_tokens(a) | _query_tokens(b))) for a, b in zip(pool["query_ids"], pool["query_id"])]]
        fits = set()
        for _, cand in pool.iterrows():
            same_year = (not nonblank(rec.get("publication_year")) or not nonblank(cand.get("publication_year"))
                         or rec["publication_year"] == cand["publication_year"])
            if same_year and title_similarity(rec["title"], cand["title"]) >= config.AUTO_SIMILARITY:
                fits.add(cand["book_key"])
        if len(fits) == 1:
            out.loc[idx, "book_key"] = next(iter(fits))
            out.loc[idx, "anchor_rule"] = "no_isbn_title_year_same_query"
    return out


def attach_to_secondary_isbn(out: pd.DataFrame) -> pd.DataFrame:
    """ISBN-less record whose query ISBN is a verified SECONDARY ISBN of one (and only one) other book -> same book.
    Evidence is the query + title/author check from the API stage, so the book stays medium confidence."""
    out = out.copy()
    verified = out[out["anchor_rule"].isin(VERIFIED_ANCHOR_RULES)]
    owners: dict[str, set] = defaultdict(set)
    for key, isbns in zip(verified["book_key"], verified["valid_isbn13_all"]):
        for isbn in split_isbns(isbns):
            owners[isbn].add(key)
    for idx, rec in out[out["anchor_rule"] == "query_isbn_title_only"].iterrows():
        isbn = rec["book_key"].split(":", 1)[1]
        if len(owners.get(isbn, set())) == 1:
            out.loc[idx, "book_key"] = next(iter(owners[isbn]))
            out.loc[idx, "anchor_rule"] = "query_isbn_is_secondary_title_only"
    return out


def assign_anchors(books: pd.DataFrame, isbn_sets: dict[str, list[str]]) -> pd.DataFrame:
    out = books.copy()
    keys, rules, all_isbns = [], [], []
    for _, rec in out.iterrows():
        isbns = isbn_sets.get(rec["book_id"], [])
        key, rule = choose_anchor(rec, isbns)
        keys.append(key)
        rules.append(rule)
        all_isbns.append(";".join(isbns))
    out["book_key"] = keys
    out["anchor_rule"] = rules
    out["valid_isbn13_all"] = all_isbns
    return attach_to_secondary_isbn(attach_isbnless(out))


def merge_open_library_google(books: pd.DataFrame, authors: pd.DataFrame, isbn_sets: dict[str, list[str]]):
    """Merge A. Returns (books_integrated, record_log, audit_row).

    record_log has one row per input candidate record (192 -> role representative | merged_duplicate), so
    nothing disappears silently. books_integrated has one row per book_key.
    """
    anchored = assign_anchors(books, isbn_sets)
    ordered_authors = authors.assign(_pos=pd.to_numeric(authors["author_position"], errors="coerce")).sort_values(["book_id", "_pos"])
    author_lookup = (
        ordered_authors.groupby("book_id")["author_name"].apply(lambda s: "; ".join(x for x in s if nonblank(x))).to_dict()
    )

    # Pick one representative per (book_key, source) -- this is what removes the Google duplicate-listing fan-out.
    reps: dict[tuple[str, str], pd.Series] = {}
    log_rows = []
    for (key, source), group in anchored.groupby(["book_key", "source"], sort=True):
        ordered = sorted(
            (row for _, row in group.iterrows()),
            key=lambda r: representative_sort_key(r, isbn_sets.get(r["book_id"], [])),
        )
        reps[(key, source)] = ordered[0]
        for pos, row in enumerate(ordered):
            log_rows.append({
                "book_id": row["book_id"], "source": source, "book_key": key, "anchor_rule": row["anchor_rule"],
                "role": "representative" if pos == 0 else "merged_duplicate",
                "merged_into": "" if pos == 0 else ordered[0]["book_id"],
                "reason": "" if pos == 0 else "same anchor ISBN-13 and same source (duplicate listing of one book)",
            })
    record_log = pd.DataFrame(log_rows)

    rows = []
    for key in sorted({k for k, _ in reps}):
        ol, gb = reps.get((key, "Open Library")), reps.get((key, "Google Books"))
        primary = ol if ol is not None else gb
        both = ol is not None and gb is not None
        ol_isbns = set(isbn_sets.get(ol["book_id"], [])) if ol is not None else set()
        gb_isbns = set(isbn_sets.get(gb["book_id"], [])) if gb is not None else set()
        if both:
            basis = "isbn13_verified" if ol_isbns & gb_isbns else "title_only_via_query"
            sim = title_similarity(ol["title"], gb["title"])
        else:
            basis, sim = "", None

        def first(col):
            for rec in (ol, gb):
                if rec is not None and nonblank(rec.get(col)):
                    return rec[col], ("Open Library" if rec is ol else "Google Books")
            return "", ""

        years = {int(float(r["publication_year"])) for r in (ol, gb) if r is not None and nonblank(r.get("publication_year"))}
        pub_year, _ = first("publication_year")
        rows.append({
            "book_key": key,
            "anchor_isbn13": key.split(":", 1)[1] if key.startswith("ISBN:") else "",
            "anchor_rule": primary["anchor_rule"],
            "anchor_verified": primary["anchor_rule"] in VERIFIED_ANCHOR_RULES,
            "isbn13_all": ";".join(sorted(ol_isbns | gb_isbns)),
            "title": primary["title"],
            "subtitle": first("subtitle")[0],
            "authors": next((author_lookup[r["book_id"]] for r in (ol, gb)
                             if r is not None and r["book_id"] in author_lookup), ""),
            "publisher": first("publisher")[0],
            "language": first("language")[0],
            "page_count": first("page_count")[0],
            "publication_year": pub_year,
            "publication_date_utc": first("publication_date_utc")[0],
            "date_precision": first("date_precision")[0],
            "date_status": primary["date_status"],
            "edition_number": first("edition_number")[0],
            "ol_availability_raw": ol["availability_raw"] if ol is not None and nonblank(ol.get("availability_raw")) else "",
            "gb_availability_raw": gb["availability_raw"] if gb is not None and nonblank(gb.get("availability_raw")) else "",
            "in_open_library": ol is not None,
            "in_google_books": gb is not None,
            "ol_book_id": ol["book_id"] if ol is not None else "",
            "gb_book_id": gb["book_id"] if gb is not None else "",
            "n_ol_records": int(((anchored["book_key"] == key) & (anchored["source"] == "Open Library")).sum()),
            "n_gb_records": int(((anchored["book_key"] == key) & (anchored["source"] == "Google Books")).sum()),
            "cross_source_basis": basis,
            "cross_source_title_similarity": sim if sim is not None else "",
            "year_conflict": len(years) > 1,
            "source_status": "both" if both else ("open_library_only" if ol is not None else "google_books_only"),
        })
    integrated = pd.DataFrame(rows)

    ol_keys = set(anchored.loc[anchored["source"] == "Open Library", "book_key"])
    gb_keys = set(anchored.loc[anchored["source"] == "Google Books", "book_key"])
    audit = {
        "merge": "A: Open Library x Google Books (book level)",
        "left_name": "Open Library", "right_name": "Google Books",
        "left_input_rows": int((anchored["source"] == "Open Library").sum()),
        "right_input_rows": int((anchored["source"] == "Google Books").sum()),
        "left_keys": len(ol_keys), "right_keys": len(gb_keys),
        "matched": len(ol_keys & gb_keys), "left_only": len(ol_keys - gb_keys), "right_only": len(gb_keys - ol_keys),
        "result_rows": len(integrated), "expected_rows": len(ol_keys | gb_keys),
    }
    return integrated, record_log, audit


# ----------------------------------------------------------------------------- merge B: MIT + books
def build_isbn_index(integrated: pd.DataFrame) -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for key, isbns in zip(integrated["book_key"], integrated["isbn13_all"]):
        for isbn in split_isbns(isbns):
            index[isbn].append(key)
    return index


def title_fallback(item: pd.Series, integrated: pd.DataFrame) -> dict:
    """Title + author (+ year as tie-breaker) fallback for ONE reading item without a usable ISBN.

    auto  : similarity >= AUTO_SIMILARITY, a shared author token, and no rival book with the same evidence
    review: similarity >= REVIEW_SIMILARITY but not auto (never joined; goes to the unresolved report)
    none  : nothing close
    A rival is a DIFFERENT book whose (similarity, author overlap, year match) is as good as the best one's,
    e.g. two editions of the same title. Title alone cannot choose between editions, so ties are never joined.
    """
    item_year = item.get("year") if nonblank(item.get("year")) else None
    scored = []
    for _, book in integrated.iterrows():
        sim = title_similarity(item["title"], book["title"])
        overlap = author_overlap(item.get("author"), book.get("authors"))
        year_ok = bool(item_year and nonblank(book.get("publication_year"))
                       and str(item_year) == str(int(float(book["publication_year"]))))
        scored.append((sim, overlap, year_ok, book["book_key"]))
    scored.sort(key=lambda t: (-t[0], not t[1], not t[2], t[3]))
    if not scored or scored[0][0] < config.REVIEW_SIMILARITY:
        return {"decision": "none", "book_key": "", "similarity": scored[0][0] if scored else 0.0,
                "author_overlap": False, "year_match": False, "tied_with": 0}
    best = scored[0]
    rivals = [s for s in scored[1:]
              if best[0] - s[0] < config.TIE_MARGIN and s[3] != best[3] and s[1] == best[1] and s[2] == best[2]]
    decision = "auto" if (best[0] >= config.AUTO_SIMILARITY and best[1] and not rivals) else "review"
    return {"decision": decision, "book_key": best[3], "similarity": best[0], "author_overlap": best[1],
            "year_match": best[2], "tied_with": len(rivals)}


CONFIDENCE = {
    "isbn13_anchor": "high",
    "isbn13_secondary": "high",
    "isbn13_query_title_only": "medium",   # the book's ISBN came from the query, not from the source record
    "title_author_auto": "medium",
}


def link_reading_items(items: pd.DataFrame, integrated: pd.DataFrame):
    """Merge B. Returns (links, unresolved_reading, audit_row).

    links: one row per (reading_id, book_key). A reading item that lists two ISBNs may legitimately link to two
    books; (reading_id, book_key) must still be unique.
    """
    isbn_index = build_isbn_index(integrated)
    verified = integrated[integrated["anchor_verified"].astype(str) == "True"]
    unverified = integrated[integrated["anchor_verified"].astype(str) != "True"]
    anchors = dict(zip(verified["anchor_isbn13"], verified["book_key"]))
    title_only_anchors = dict(zip(unverified["anchor_isbn13"], unverified["book_key"]))
    titles = dict(zip(integrated["book_key"], integrated["title"]))

    link_rows, unresolved = [], []
    for _, item in items.iterrows():
        rid = item["reading_id"]
        isbns = split_isbns(item.get("isbn13_all")) or ([item["isbn13"]] if nonblank(item.get("isbn13")) else [])
        status = item["status"]
        host = str(item.get("isbn_is_host_publication")) == "True"
        base = {"reading_id": rid, "course_id": item["course_id"], "reading_title": item["title"]}

        if host:
            hint = ";".join(sorted({k for i in isbns for k in isbn_index.get(i, [])}))
            unresolved.append({**base, "side": "mit", "reason": "host_isbn_not_the_item",
                               "detail": "article carries the ISBN of the book that contains it; equivalence is not assumed",
                               "best_book_key": hint, "similarity": "", "reading_status": status})
            continue

        linked = False
        for isbn in isbns:
            if isbn in anchors:
                key, method = anchors[isbn], "isbn13_anchor"
            elif len(isbn_index.get(isbn, [])) == 1:
                key, method = isbn_index[isbn][0], "isbn13_secondary"
            elif isbn in title_only_anchors and not isbn_index.get(isbn):
                key, method = title_only_anchors[isbn], "isbn13_query_title_only"
            elif len(isbn_index.get(isbn, [])) > 1:
                unresolved.append({**base, "side": "mit", "reason": "isbn_in_several_books",
                                   "detail": f"{isbn} appears as a secondary ISBN of {len(isbn_index[isbn])} books",
                                   "best_book_key": ";".join(isbn_index[isbn]), "similarity": "", "reading_status": status})
                continue
            else:
                continue
            sim = title_similarity(item["title"], titles[key])
            link_rows.append({**base, "book_key": key, "match_method": method, "matched_isbn13": isbn,
                              "confidence": CONFIDENCE[method], "title_similarity": sim,
                              "title_check": "ok" if sim >= config.TITLE_DISAGREE else "isbn_match_but_titles_differ"})
            linked = True
        if linked:
            continue

        if item["item_type"] != "book":
            unresolved.append({**base, "side": "mit", "reason": "non_book_no_isbn",
                               "detail": "article/non-book without ISBN; not matched on purpose",
                               "best_book_key": "", "similarity": "", "reading_status": status})
            continue

        fb = title_fallback(item, integrated)
        if fb["decision"] == "auto":
            link_rows.append({**base, "book_key": fb["book_key"], "match_method": "title_author_auto",
                              "matched_isbn13": "", "confidence": CONFIDENCE["title_author_auto"],
                              "title_similarity": fb["similarity"], "title_check": "ok",
                              "year_agrees": fb["year_match"]})
        else:
            reason = "isbn_no_book_found_title_review" if isbns else "title_only_needs_review"
            if fb["decision"] == "none":
                reason = "isbn_no_book_found_no_title_match" if isbns else "title_only_no_candidate"
            unresolved.append({**base, "side": "mit", "reason": reason,
                               "detail": f"best title match {fb['book_key'] or '-'} sim={fb['similarity']}"
                                         f" author_overlap={fb['author_overlap']} year_match={fb.get('year_match')}"
                                         f" tied_with={fb.get('tied_with', 0)}",
                               "best_book_key": fb["book_key"], "similarity": fb["similarity"], "reading_status": status})

    links = pd.DataFrame(link_rows)
    unresolved_df = pd.DataFrame(unresolved)

    matched_items = set(links["reading_id"]) if len(links) else set()
    linked_books = set(links["book_key"]) if len(links) else set()
    audit = {
        "merge": "B: MIT reading items x books (reading item level)",
        "left_name": "MIT reading items", "right_name": "Book entities",
        "left_input_rows": len(items), "right_input_rows": len(integrated),
        "left_keys": items["reading_id"].nunique(), "right_keys": integrated["book_key"].nunique(),
        "matched": len(matched_items), "left_only": len(items) - len(matched_items),
        "right_only": len(set(integrated["book_key"]) - linked_books),
        "result_rows": len(links), "expected_rows": None,
    }
    return links, unresolved_df, audit


def course_book_links(links: pd.DataFrame, integrated: pd.DataFrame, items: pd.DataFrame) -> pd.DataFrame:
    """One row per (course_id, book_key): the course-book link table the project asks for."""
    rank = {"high": 0, "medium": 1}
    merged = links.merge(items[["reading_id", "course_title"]], on="reading_id", how="left", validate="m:1")
    merged["_rank"] = merged["confidence"].map(rank)
    grouped = merged.groupby(["course_id", "book_key"], sort=True).agg(
        course_title=("course_title", "first"),
        n_reading_items=("reading_id", "nunique"),
        reading_ids=("reading_id", lambda s: ";".join(sorted(set(s)))),
        match_methods=("match_method", lambda s: ";".join(sorted(set(s)))),
        weakest_confidence=("_rank", lambda s: {0: "high", 1: "medium"}[int(s.max())]),
    ).reset_index()
    cols = ["book_key", "title", "authors", "publication_year", "date_precision", "date_status", "source_status"]
    return grouped.merge(integrated[cols], on="book_key", how="left", validate="m:1")


# ----------------------------------------------------------------------------- provenance cross-check
def api_query_book_keys(query_map: pd.DataFrame, links_api: pd.DataFrame, record_log: pd.DataFrame) -> dict[str, set]:
    """reading_id -> book_keys that Person 2's API search returned for that item (independent path).

    reading_query_map(query_id) -> candidate_links(canonical_candidate_id) -> book_id (= source prefix + id) -> book_key.
    """
    key_of = dict(zip(record_log["book_id"], record_log["book_key"]))
    by_query: dict[str, set] = defaultdict(set)
    prefix = {"Open Library": "OL:", "Google Books": "GB:"}
    for _, row in links_api.iterrows():
        cid = row.get("canonical_candidate_id")
        if nonblank(cid) and row["source"] in prefix:
            key = key_of.get(prefix[row["source"]] + cid)
            if key:
                by_query[row["query_id"]].add(key)
    out: dict[str, set] = defaultdict(set)
    for _, row in query_map.iterrows():
        out[row["reading_id"]] |= by_query.get(row["query_id"], set())
    return out


def calibrate_title_fallback(items: pd.DataFrame, links: pd.DataFrame, integrated: pd.DataFrame) -> pd.DataFrame:
    """Measure the title+author rule on items whose ISBN link is already known (ISBN = ground-truth proxy).

    For each ISBN-linked book item the ISBN is ignored and title_fallback runs on the full book table.
    outcome: correct_auto | wrong_auto | not_auto_review | not_auto_none
    """
    truth = links[links["match_method"].str.startswith("isbn13")].groupby("reading_id")["book_key"].apply(set).to_dict()
    rows = []
    for _, item in items.iterrows():
        if item["reading_id"] not in truth or item["item_type"] != "book":
            continue
        fb = title_fallback(item, integrated)
        if fb["decision"] == "auto":
            outcome = "correct_auto" if fb["book_key"] in truth[item["reading_id"]] else "wrong_auto"
        else:
            outcome = "not_auto_" + fb["decision"]
        rows.append({"reading_id": item["reading_id"], "title": item["title"], "outcome": outcome,
                     "predicted_book_key": fb["book_key"], "true_book_keys": ";".join(sorted(truth[item["reading_id"]])),
                     "similarity": fb["similarity"], "author_overlap": fb["author_overlap"],
                     "tied_with": fb.get("tied_with", 0)})
    return pd.DataFrame(rows)
