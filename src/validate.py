"""Validation checks (offline). Writes reports/validation_report.md and validation_report.csv.

Run alone:  python -m src.validate
"""
import hashlib
import json
import logging

import pandas as pd

from src.settings import ROOT, load_config

log = logging.getLogger("validate")


def _read(path):
    return pd.read_csv(ROOT / path, dtype=str, encoding="utf-8-sig").fillna("")


def isbn13_ok(value: str) -> bool:
    if len(value) != 13 or not value.isdigit():
        return False
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(value[:12]))
    return (10 - total % 10) % 10 == int(value[12])


def run_checks(cfg=None):
    cfg = cfg or load_config()
    p, v = cfg["paths"], cfg["validation"]
    interim, final, reports, rejected = p["interim"], p["final"], p["reports"], p["rejected"]

    books = _read(f"{final}/books.csv")
    authors = _read(f"{final}/books_authors.csv")
    cats = _read(f"{final}/books_categories.csv")
    course_links = _read(f"{final}/course_book_links.csv")
    reading_links = _read(f"{final}/reading_book_links.csv")
    unresolved = _read(f"{reports}/unresolved_titles.csv")
    readings = _read(f"{interim}/transformation/reading_items_transformed.csv")
    audit = _read(f"{interim}/integration/merge_audit.csv")
    manifest = _read(p["raw_manifest"])
    summary = json.loads((ROOT / reports / "cleaning_summary.json").read_text(encoding="utf-8"))["counts"]

    results = []

    def check(name, failing, detail=""):
        results.append({"check": name, "passed": len(failing) == 0, "failing_rows": len(failing), "detail": detail})

    # 1. ISBN-13 check digits
    has_isbn = books[books.anchor_isbn13 != ""]
    check("isbn13_check_digit_valid", has_isbn[~has_isbn.anchor_isbn13.map(isbn13_ok)],
          f"{len(has_isbn)} books with an anchor ISBN-13 checked")

    # 2. books without ISBN are only the ones the integration rule created on purpose
    no_isbn = books[(books.anchor_isbn13 == "") & (books.anchor_rule != "no_isbn_own_row")]
    check("missing_isbn_only_where_expected", no_isbn, "blank anchor ISBN allowed only for anchor_rule=no_isbn_own_row")

    # 3. publication year not in the future
    max_year = int(cfg["as_of_utc_date"][:4])
    years = pd.to_numeric(books.publication_year, errors="coerce")
    check("publication_year_not_in_future", books[years > max_year], f"cutoff year {max_year}")

    # 4. date precision values
    allowed = set(v["allowed_date_precisions"])
    bad_prec = books[(books.date_precision != "") & (~books.date_precision.isin(allowed))]
    unexplained = books[(books.date_precision == "") & (books.date_status == "valid")]
    check("date_precision_valid", pd.concat([bad_prec, unexplained]), f"allowed: {sorted(allowed)}")

    # 5. book key unique, title present
    check("book_key_unique", books[books.book_key.duplicated(keep=False)])
    check("title_not_empty", books[books.title.str.strip() == ""])

    # 6. child tables point to existing books
    keys = set(books.book_key)
    check("authors_reference_existing_books", authors[~authors.book_key.isin(keys)])
    check("categories_reference_existing_books", cats[~cats.book_key.isin(keys)])
    check("course_links_reference_existing_books", course_links[~course_links.book_key.isin(keys)])

    # 7. every reading item is resolved or flagged (exactly once)
    linked = set(reading_links.reading_id)
    flagged = set(unresolved[unresolved.side == "mit"].reading_id)
    all_ids = set(readings.reading_id)
    missing = all_ids - linked - flagged
    both = linked & flagged
    check("every_reading_item_resolved_or_flagged", pd.DataFrame({"reading_id": sorted(missing | both)}),
          f"{len(all_ids)} items = {len(linked)} linked + {len(flagged)} flagged")

    # 8. no duplicated link pairs
    check("reading_book_links_unique", reading_links[reading_links.duplicated(["reading_id", "book_key"], keep=False)])

    # 9. merge row counts reconcile and match the published table
    bad = audit[audit.result_rows != audit.expected_rows]
    final_rows = int(audit.iloc[0].result_rows)
    if final_rows != len(books):
        bad = pd.concat([bad, pd.DataFrame([{"merge": "books.csv rows differ from merge A result"}])])
    check("merge_row_counts_reconcile", bad, f"merge A result {final_rows} rows, books.csv {len(books)} rows")

    # 10. raw = clean + rejected, per source, and the saved files agree with the summary
    problems = []
    files = {"MIT": ("mit_reading_items_clean.csv", "mit_rejected.csv"),
             "Open Library": ("open_library_clean.csv", "open_library_rejected.csv"),
             "Google Books": ("google_books_clean.csv", "google_books_rejected.csv")}
    for src, c in summary.items():
        n_clean = len(_read(f"{interim}/{files[src][0]}"))
        n_rej = len(_read(f"{rejected}/{files[src][1]}"))
        if c["raw"] != c["clean"] + c["rejected"] or n_clean != c["clean"] or n_rej != c["rejected"]:
            problems.append({"source": src, **c, "clean_file": n_clean, "rejected_file": n_rej})
    check("raw_equals_clean_plus_rejected", pd.DataFrame(problems),
          "; ".join(f"{s}: {c['raw']}={c['clean']}+{c['rejected']}" for s, c in summary.items()))

    # 11. raw snapshots match the manifest hashes
    bad_hash = []
    for _, row in manifest.iterrows():
        f = ROOT / row["file"]
        if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != row["sha256"]:
            bad_hash.append(row["file"])
    check("raw_files_match_manifest_sha256", pd.DataFrame({"file": bad_hash}), f"{len(manifest)} files hashed")

    return pd.DataFrame(results)


def write_report(df, cfg=None):
    cfg = cfg or load_config()
    reports = ROOT / cfg["paths"]["reports"]
    df.to_csv(reports / "validation_report.csv", index=False, encoding="utf-8-sig")
    lines = ["# Validation report", "",
             f"Checks: {len(df)}. Passed: {int(df.passed.sum())}. Failed: {int((~df.passed).sum())}.", "",
             "| Check | Passed | Failing rows | Detail |", "|---|---|---|---|"]
    for r in df.itertuples():
        lines.append(f"| {r.check} | {'yes' if r.passed else 'NO'} | {r.failing_rows} | {r.detail} |")
    (reports / "validation_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    cfg = load_config()
    df = run_checks(cfg)
    write_report(df, cfg)
    for r in df.itertuples():
        log.info("%s: %s (failing_rows=%d)", r.check, "PASS" if r.passed else "FAIL", r.failing_rows)
    return bool(df.passed.all())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(0 if main() else 1)