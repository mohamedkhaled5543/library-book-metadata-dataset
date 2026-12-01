"""Member 3 entry point:  python -m src.cleaning.run_cleaning   (offline, reads saved data only)."""
import json
import logging
from datetime import datetime, timezone

import pandas as pd

from src.cleaning import config as C
from src.cleaning.changelog import ChangeLog
from src.cleaning.clean_sources import clean_google_books, clean_mit, clean_open_library, load_query_reference
from src.cleaning.figures import missing_before_after, page_count_before_after
from src.cleaning.profiling import api_checks, mit_checks, profile
from src.cleaning.reports import write_missing_policy, write_quality_report, write_visualization_notes

log = logging.getLogger("cleaning")
REVIEW_COLS = ["source", "candidate_id", "query_id", "review_reason", "decision", "title_similarity", "author_overlap",
               "mit_title", "candidate_title", "mit_authors", "candidate_authors", "mit_year", "candidate_year_rough",
               "isbn_status", "reviewer_decision", "reviewer_note"]


def load_overrides():
    """Keep human decisions across re-runs (reviewer_decision = keep | reject)."""
    if C.MATCH_REVIEW.exists():
        old = pd.read_csv(C.MATCH_REVIEW, dtype=str, encoding="utf-8-sig").fillna("")
        return old[old.reviewer_decision.str.strip() != ""][["source", "candidate_id", "reviewer_decision", "reviewer_note"]]
    return pd.DataFrame(columns=["source", "candidate_id", "reviewer_decision", "reviewer_note"])


def build_review(source, clean, rejected, overrides):
    rows = []
    for frame, label in ((clean, "kept"), (rejected, "rejected")):
        is_manual = (frame.decision == "accepted_manual") | ((frame.reject_reason == "manual_review_rejected") if "reject_reason" in frame else False)
        sel = frame[(frame.decision == "needs_review") | is_manual
                    | (frame.get("possible_duplicate_group").notna() if "possible_duplicate_group" in frame else False)
                    | ((frame.reject_reason == "low_title_similarity") if "reject_reason" in frame else False)]
        for r in sel.itertuples():
            in_review = r.decision in ("needs_review", "accepted_manual") or getattr(r, "reject_reason", "") == "manual_review_rejected"
            reason = ("title_similarity_in_review_band" if in_review else
                      "rejected_low_similarity" if getattr(r, "reject_reason", "") == "low_title_similarity" else "possible_duplicate_listing")
            if r.match_basis == "isbn_confirmed" and in_review:
                reason = "isbn_matches_but_title_differs"
            elif r.match_basis == "isbn_search_unverified" and in_review:
                reason = "isbn_search_hit_not_verified"
            cand_auth = getattr(r, "author_names", "") if source == "Open Library" else getattr(r, "authors_raw", "")
            if pd.isna(cand_auth):
                cand_auth = ""
            rows.append({
                "source": source, "candidate_id": r.candidate_id, "query_id": r.query_id, "review_reason": reason,
                "decision": r.decision if label == "kept" else "rejected", "title_similarity": r.title_similarity,
                "author_overlap": r.author_overlap, "mit_title": r.mit_title, "candidate_title": r.title,
                "mit_authors": r.mit_authors, "candidate_authors": cand_auth,
                "mit_year": r.mit_year, "candidate_year_rough": r.year_rough, "isbn_status": r.match_basis,
            })
    out = pd.DataFrame(rows, columns=REVIEW_COLS[:-2])
    out = out.merge(overrides[overrides.source == source][["candidate_id", "reviewer_decision", "reviewer_note"]],
                    on="candidate_id", how="left").fillna({"reviewer_decision": "", "reviewer_note": ""})
    return out


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%S")
    logging.Formatter.converter = lambda *_: datetime.now(timezone.utc).timetuple()
    for d in (C.INTERIM, C.REJECTED, C.REPORTS, C.FIGURES):
        d.mkdir(parents=True, exist_ok=True)

    changes, qref, overrides = ChangeLog(), load_query_reference(), load_overrides()
    mit, mit_rej, mit_raw = clean_mit(changes)
    ol, ol_rej, ol_links, ol_raw = clean_open_library(changes, qref, overrides)
    gb, gb_rej, gb_links, gb_raw = clean_google_books(changes, qref, overrides)
    # API candidates were never given reject_reason columns; make sure rejected files always have it
    for rej in (mit_rej, ol_rej, gb_rej):
        if "reject_reason" not in rej:
            rej["reject_reason"] = ""

    # ---- reconciliation: raw = clean + rejected (hard check) -------------------------------------
    for name, raw, clean, rej in (("MIT", mit_raw, mit, mit_rej), ("Open Library", ol_raw, ol, ol_rej),
                                  ("Google Books", gb_raw, gb, gb_rej)):
        assert len(raw) == len(clean) + len(rej), f"{name}: {len(raw)} != {len(clean)} + {len(rej)}"
        log.info("%s: raw=%d clean=%d rejected=%d", name, len(raw), len(clean), len(rej))

    # ---- write data ---------------------------------------------------------------------------------
    mit.to_csv(C.MIT_CLEAN, index=False, encoding="utf-8-sig")
    ol.to_csv(C.OL_CLEAN, index=False, encoding="utf-8-sig")
    gb.to_csv(C.GB_CLEAN, index=False, encoding="utf-8-sig")
    pd.concat([ol_links, gb_links]).to_csv(C.CANDIDATE_LINKS, index=False, encoding="utf-8-sig")
    mit_rej.to_csv(C.REJECTED / "mit_rejected.csv", index=False, encoding="utf-8-sig")
    ol_rej.to_csv(C.REJECTED / "open_library_rejected.csv", index=False, encoding="utf-8-sig")
    gb_rej.to_csv(C.REJECTED / "google_books_rejected.csv", index=False, encoding="utf-8-sig")
    review = pd.concat([build_review("Open Library", ol, ol_rej, overrides), build_review("Google Books", gb, gb_rej, overrides)])
    review.sort_values(["review_reason", "title_similarity"]).to_csv(C.MATCH_REVIEW, index=False, encoding="utf-8-sig")
    changes.to_frame().to_csv(C.CHANGELOG, index=False, encoding="utf-8-sig")

    # ---- figures + reports --------------------------------------------------------------------------
    missing_before_after({"MIT reading items": (mit_raw, mit), "Open Library": (ol_raw, ol), "Google Books": (gb_raw, gb)})
    page_count_before_after(pd.to_numeric(gb_raw.page_count_raw, errors="coerce"), gb.page_count)
    profiles = {"MIT": profile(mit_raw, ["course_id", "original_citation"]),
                "Open Library": profile(ol_raw, ["candidate_id"]), "Google Books": profile(gb_raw, ["candidate_id"])}
    checks = {"mit": mit_checks(mit_raw), "api": api_checks(ol_raw, gb_raw)}
    counts = {n: {"raw": len(r), "clean": len(c), "rejected": len(j)} for n, r, c, j in
              (("MIT", mit_raw, mit, mit_rej), ("Open Library", ol_raw, ol, ol_rej), ("Google Books", gb_raw, gb, gb_rej))}
    decisions = {"Open Library": ol.decision.value_counts().to_dict(), "Google Books": gb.decision.value_counts().to_dict()}
    rejected_reasons = {n: j.reject_reason.str.split(":").str[0].value_counts().to_dict()
                        for n, j in (("MIT", mit_rej), ("Open Library", ol_rej), ("Google Books", gb_rej))}
    write_quality_report(profiles, checks, counts, decisions, rejected_reasons, mit_raw, mit, ol_raw, ol, gb_raw, gb, review)
    write_missing_policy(profiles, mit_raw, mit, gb_raw, gb)
    write_visualization_notes(mit_raw, mit, ol_raw, ol, gb_raw, gb)
    C.CLEANING_SUMMARY.write_text(json.dumps({"counts": counts, "decisions": decisions, "rejected_reasons": rejected_reasons,
                                              "review_rows": len(review)}, indent=2), encoding="utf-8")
    log.info("done: %s", counts)
    return counts


if __name__ == "__main__":
    main()
