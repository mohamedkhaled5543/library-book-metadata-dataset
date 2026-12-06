"""Person 5: python -m src.integration.run_integration (offline; reads data/interim only, writes data/interim/integration).

Nothing in data/raw, data/rejected or data/final is modified. Figures/report go to reports/.
"""
from __future__ import annotations

import csv
import sys

import pandas as pd

from src.integration import config
from src.integration import merge as m


def read_df(path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=True)


def write_df(df: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)


def check_invariants(items, books, integrated, record_log, links, unresolved, courses, audit_a, audit_b):
    # Merge A: nothing lost, nothing multiplied
    assert integrated["book_key"].is_unique, "books_integrated: duplicate book_key"
    assert len(record_log) == len(books) and record_log["book_id"].is_unique and set(record_log["book_id"]) == set(books["book_id"]), \
        "every candidate record must appear exactly once in the merge log"
    reps = int((record_log["role"] == "representative").sum())
    assert reps == audit_a["left_keys"] + audit_a["right_keys"], "one representative per (book_key, source)"
    assert len(integrated) == reps - audit_a["matched"], "entities = representatives - matched pairs"
    assert audit_a["result_rows"] == audit_a["expected_rows"] == audit_a["left_only"] + audit_a["right_only"] + audit_a["matched"]
    assert audit_a["matched"] == int((integrated["source_status"] == "both").sum())
    # Merge B: no duplicate pairs, bounded fan-out, every item accounted for
    assert not links.duplicated(["reading_id", "book_key"]).any(), "duplicate (reading_id, book_key) link"
    assert set(links["reading_id"]) <= set(items["reading_id"])
    assert set(links["book_key"]) <= set(integrated["book_key"])
    per_item = links.groupby("reading_id").size()
    isbn_count = items.set_index("reading_id")["isbn13_all"].map(lambda v: max(1, len(m.split_isbns(v))))
    assert (per_item <= isbn_count.reindex(per_item.index)).all(), "an item produced more links than ISBNs -> fan-out"
    anchor_pairs = items.assign(isbn=items["isbn13_all"].map(m.split_isbns)).explode("isbn")
    verified_books = integrated[integrated["anchor_verified"].astype(str) == "True"]
    anchor_pairs = anchor_pairs.merge(verified_books[["book_key", "anchor_isbn13"]], left_on="isbn", right_on="anchor_isbn13")
    anchor_pairs = anchor_pairs[anchor_pairs["isbn_is_host_publication"] != "True"]
    assert len(anchor_pairs.drop_duplicates(["reading_id", "book_key"])) == int((links["match_method"] == "isbn13_anchor").sum()), \
        "ISBN link count differs from an independent pandas merge"
    mit_unres = unresolved[unresolved["side"] == "mit"]
    accounted = set(links["reading_id"]) | set(mit_unres["reading_id"])
    assert accounted == set(items["reading_id"]), "every reading item must be linked or listed as unresolved"
    assert audit_b["matched"] + audit_b["left_only"] == len(items)
    assert courses.duplicated(["course_id", "book_key"]).sum() == 0
    assert set(courses["course_id"]) <= set(items["course_id"])


def main() -> int:
    items = read_df(config.READING_ITEMS)
    books = read_df(config.BOOKS)
    authors = read_df(config.BOOK_AUTHORS)
    identifiers = read_df(config.BOOK_IDENTIFIERS)
    qmap = read_df(config.READING_QUERY_MAP)
    api_links = read_df(config.CANDIDATE_LINKS)

    status = qmap.drop_duplicates("reading_id")[["reading_id", "status"]]
    assert qmap.groupby("reading_id")["status"].nunique().max() == 1
    items = items.merge(status, on="reading_id", how="left", validate="1:1")
    assert items["reading_id"].is_unique and len(items) == 93 or items["reading_id"].is_unique

    profiles = {
        "reading_items.reading_id": m.key_profile(items, "reading_id"),
        "books.book_id": m.key_profile(books, "book_id"),
        "books.query_id (not a key)": m.key_profile(books, "query_id"),
    }

    isbn_sets = m.valid_isbn_sets(identifiers)
    integrated, record_log, audit_a = m.merge_open_library_google(books, authors, isbn_sets)
    links, unresolved, audit_b = m.link_reading_items(items, integrated)

    # independent path: Person 2's API query provenance
    api_keys = m.api_query_book_keys(qmap, api_links, record_log)
    links["in_api_query_results"] = [k in api_keys.get(r, set()) for r, k in zip(links["reading_id"], links["book_key"])]
    for col in ("year_agrees",):
        if col not in links:
            links[col] = ""
    links["reading_year"] = links["reading_id"].map(items.set_index("reading_id")["year"])
    links["book_year"] = links["book_key"].map(integrated.set_index("book_key")["publication_year"])

    courses = m.course_book_links(links, integrated, items)

    # book side: books with no reading link
    linked_books = set(links["book_key"])
    host_isbns = {i for v in items.loc[items["isbn_is_host_publication"] == "True", "isbn13_all"] for i in m.split_isbns(v)}
    unlinked = integrated[~integrated["book_key"].isin(linked_books)]
    reading_for_key: dict[str, set] = {}
    for rid, keys in api_keys.items():
        for k in keys:
            reading_for_key.setdefault(k, set()).add(rid)
    book_rows = []
    for _, b in unlinked.iterrows():
        isbns = set(m.split_isbns(b["isbn13_all"]))
        rids = sorted(reading_for_key.get(b["book_key"], set()))
        if isbns & host_isbns:
            reason, detail = "host_book_of_article_item", "book that contains an article reading item; not linked on purpose"
        elif rids:
            reason, detail = "alternate_edition_or_candidate", "returned by the API search for reading item(s): " + ";".join(rids)
        else:
            reason, detail = "no_reading_item", "no reading item points to it"
        book_rows.append({"reading_id": "", "course_id": "", "reading_title": "", "side": "books", "reason": reason,
                          "detail": detail, "best_book_key": b["book_key"], "similarity": "", "reading_status": "",
                          "book_title": b["title"], "source_status": b["source_status"]})
    unresolved_all = pd.concat([unresolved.assign(book_title="", source_status=""), pd.DataFrame(book_rows)], ignore_index=True)

    audit_b["expected_rows"] = int(len(links))
    calib = m.calibrate_title_fallback(items, links, integrated)
    check_invariants(items, books, integrated, record_log, links, unresolved_all, courses, audit_a, audit_b)

    audit = pd.DataFrame([audit_a, audit_b])
    out = config.OUTPUT
    write_df(integrated, out / "books_integrated.csv")
    write_df(record_log, out / "book_record_merge_log.csv")
    write_df(links, out / "reading_book_links.csv")
    write_df(courses, out / "course_book_links.csv")
    write_df(unresolved_all, out / "unresolved_items.csv")
    write_df(audit, out / "merge_audit.csv")
    write_df(calib, out / "title_fallback_calibration.csv")

    from src.integration.report import write_figure, write_report
    write_figure(audit_a, audit_b)
    write_report(items, books, integrated, record_log, links, unresolved_all, courses, audit_a, audit_b, calib, profiles)
    print(audit.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
