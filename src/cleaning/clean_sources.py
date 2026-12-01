"""Per-source cleaning for the 3 raw sources. Raw files are never modified.

Every function returns (clean_df, rejected_df, links_df) and writes to the shared ChangeLog.
"""
import json
import re

import numpy as np
import pandas as pd

from src.cleaning import config as C
from src.cleaning.changelog import ChangeLog, first_example
from src.cleaning.text_utils import author_overlap, normalize_title, title_similarity
from src.mit_collection.isbn import is_valid_isbn13, normalize_isbn, to_isbn13

EMPTY_TOKENS = {"", "nan", "none", "null", "[]", "{}", "n/a"}
YEAR_RE = re.compile(r"\b(1[4-9]\d{2}|20\d{2})\b")
LANG_3_TO_2 = {"eng": "en", "ger": "de", "deu": "de", "spa": "es", "ita": "it", "fre": "fr", "fra": "fr",
               "rus": "ru", "chi": "zh", "zho": "zh", "jpn": "ja", "por": "pt", "tur": "tr", "ara": "ar"}
DECISION_RANK = {"accepted_isbn": 0, "accepted_title_auto": 1, "accepted_manual": 1, "needs_review": 2}


# ----------------------------------------------------------------------------- helpers
def blank_to_nan(df: pd.DataFrame, source: str, log: ChangeLog) -> pd.DataFrame:
    """Turn '', 'nan', '[]', '{}' into real NaN so missingness is measured honestly."""
    df = df.copy()
    for col in df.columns:
        s = df[col]
        mask = s.notna() & s.astype(str).str.strip().str.lower().isin(EMPTY_TOKENS)
        if mask.any():
            log.add(source, col, "empty-like token ('', '[]', '{}', 'nan') -> NaN", mask.sum(),
                    repr(s[mask].iloc[0]), "NaN")
            df.loc[mask, col] = np.nan
    return df


def strip_text(df: pd.DataFrame, cols, source: str, log: ChangeLog) -> pd.DataFrame:
    df = df.copy()
    for col in cols:
        if col not in df:
            continue
        before = df[col].copy()
        after = before.where(before.isna(), before.astype(str).str.replace(r"\s+", " ", regex=True).str.strip())
        changed = before.notna() & (before != after)
        if changed.any():
            b, a = first_example(before, after, changed)
            log.add(source, col, "collapse repeated whitespace + strip", changed.sum(), b, a)
        df[col] = after
    return df


def parse_json_list(value):
    if not isinstance(value, str):
        return []
    try:
        out = json.loads(value)
    except (ValueError, TypeError):
        return []
    return out if isinstance(out, list) else []


def validated_isbn13s(values):
    """Valid ISBN-13s from a mix of ISBN-10/13 strings (ISBN-10 converted). Returns (valid, invalid_count)."""
    valid, invalid = [], 0
    for raw in values:
        code = to_isbn13(str(raw))
        if code:
            if code not in valid:
                valid.append(code)
        elif normalize_isbn(str(raw)):
            invalid += 1
    return valid, invalid


def rough_year(text):
    """Rough 4-digit year ONLY for matching/dup-detection. Real date parsing belongs to Member 4."""
    m = YEAR_RE.search(text) if isinstance(text, str) else None
    return int(m.group(1)) if m else np.nan


def language_code(value):
    """Normalise both Open Library shapes ('[{"key":"/languages/eng"}]', '["eng"]') and Google ('en')."""
    if not isinstance(value, str):
        return np.nan
    value = value.strip()
    if value.startswith("["):
        codes = []
        for item in parse_json_list(value):
            code = item.get("key", "").rsplit("/", 1)[-1] if isinstance(item, dict) else str(item)
            if code:
                codes.append(LANG_3_TO_2.get(code.lower(), code.lower()))
        return ";".join(dict.fromkeys(codes)) if codes else np.nan
    return LANG_3_TO_2.get(value.lower(), value.lower())


# ----------------------------------------------------------------------------- query reference
def load_query_reference() -> pd.DataFrame:
    """One row per (query_id, reading): the MIT title/author each API query was made for."""
    rq = pd.read_csv(C.READING_QUERY_MAP, dtype=str, encoding="utf-8-sig")
    return rq[["query_id", "reading_id", "title", "author", "year", "item_type"]].rename(
        columns={"title": "mit_title", "author": "mit_author", "year": "mit_year"})


def score_against_query(title, authors, query_id, qref):
    """Best title similarity (and author overlap) of one candidate over the readings behind a query."""
    best = {"title_similarity": 0.0, "author_overlap": False, "mit_title": "", "mit_authors": "", "mit_year": np.nan,
            "mit_item_type": ""}
    for _, ref in qref[qref.query_id == query_id].iterrows():
        sim = title_similarity(title, ref.mit_title)
        if sim > best["title_similarity"]:
            best.update(title_similarity=sim, mit_title=ref.mit_title, mit_authors=ref.mit_author,
                        mit_year=ref.mit_year, mit_item_type=ref.item_type, author_overlap=author_overlap(ref.mit_author, authors))
    return best


def decide(match_basis, sim, overlap, item_type=""):
    """Turn evidence into a decision. A row is REJECTED only with affirmative evidence against it:
    title too different AND no ISBN support (thresholds in config.py)."""
    if match_basis == "isbn_confirmed":
        if item_type == "article":
            return "accepted_isbn"      # ISBN of the article's host book/proceedings: title differs by design
        return "accepted_isbn" if sim >= C.REVIEW_THRESHOLD else "needs_review"   # ISBN ok, title conflict -> human
    if match_basis == "isbn_search_unverified":    # Google found it with an isbn: search but the record lacks the ISBN
        return "accepted_title_auto" if (sim >= C.ACCEPT_THRESHOLD and overlap) else "needs_review"
    if sim >= C.ACCEPT_THRESHOLD and overlap:
        return "accepted_title_auto"
    return "needs_review" if sim >= C.REVIEW_THRESHOLD else "rejected"


def apply_overrides(frame, overrides, source):
    """Human decisions from match_review.csv (reviewer_decision = keep|reject) beat the automatic rule."""
    if overrides is None or overrides.empty:
        return frame
    ov = overrides[overrides.source == source].set_index("candidate_id").reviewer_decision.to_dict()
    for i, row in frame.iterrows():
        choice = str(ov.get(row.candidate_id, "")).strip().lower()
        if choice == "keep":
            frame.at[i, "decision"] = "accepted_manual"
        elif choice == "reject":
            frame.at[i, "decision"] = "rejected"
            frame.at[i, "reject_reason"] = "manual_review_rejected"
    return frame


# ----------------------------------------------------------------------------- MIT
def clean_mit(log: ChangeLog):
    src = "MIT"
    raw = pd.read_csv(C.MIT_PARSED, dtype=str, encoding="utf-8-sig")
    df = blank_to_nan(raw, src, log)
    df = strip_text(df, ["author", "title", "edition_text", "course_title"], src, log)

    # ISBN: re-verify every check digit, split multi-ISBN cells, keep first valid as primary
    parts = df.isbn13.fillna("").str.split(r"\s*;\s*")
    checked = parts.apply(lambda items: validated_isbn13s([p for p in items if p]))
    df["isbn13_all"] = checked.apply(lambda t: ";".join(t[0])).replace("", np.nan)
    df["isbn_invalid_count"] = checked.apply(lambda t: t[1])
    df["isbn_count"] = checked.apply(lambda t: len(t[0]))
    primary = df.isbn13_all.str.split(";").str[0]
    multi = df.isbn_count > 1
    log.add(src, "isbn13", "multi-ISBN cell split: isbn13 = first valid, all kept in isbn13_all",
            multi.sum(), df.loc[multi, "isbn13"].iloc[0] if multi.any() else "", primary[multi].iloc[0] if multi.any() else "")
    bad = df.isbn_invalid_count > 0
    log.add(src, "isbn13", "ISBN failed check-digit test -> not used (flag isbn_invalid_count)", bad.sum(), "", "")
    df["isbn13"] = primary

    # year: numeric + plausibility
    year = pd.to_numeric(df.year, errors="coerce")
    bad_year = year.notna() & ((year < C.MIN_BOOK_YEAR) | (year > pd.Timestamp.now().year))
    log.add(src, "year", f"year outside {C.MIN_BOOK_YEAR}..current year -> NaN", bad_year.sum(), "", "")
    df["year"] = year.mask(bad_year).astype("Int64")

    # matching helpers + flags (nothing is dropped here, only flagged)
    df["title_key"] = df.title.apply(normalize_title)
    df["isbn_is_host_publication"] = (df.item_type == "article") & df.isbn13.notna()
    df["needs_title_match"] = (df.item_type == "book") & df.isbn13.isna()
    ntm_ex = df.loc[df.needs_title_match, "title"].iloc[0] if df.needs_title_match.any() else ""
    log.add(src, "needs_title_match", "book without usable ISBN -> flagged for title fallback",
            df.needs_title_match.sum(), f"title={ntm_ex} (isbn13=NaN)" if ntm_ex else "", "needs_title_match=True" if ntm_ex else "")
    host_ex = df.loc[df.isbn_is_host_publication, ["title", "isbn13"]].iloc[0] if df.isbn_is_host_publication.any() else None
    log.add(src, "isbn_is_host_publication", "article row carrying the ISBN of its host book -> flagged",
            df.isbn_is_host_publication.sum(),
            f"{host_ex['title']} ({host_ex['isbn13']})" if host_ex is not None else "",
            "isbn_is_host_publication=True" if host_ex is not None else "")

    # exact duplicates only (same course, same title key, same ISBNs, same year); other repeats are legitimate
    key = ["course_id", "title_key", "isbn13_all", "year"]
    dup = df.duplicated(key, keep="first") & df.isbn13_all.notna() | df.duplicated(["course_id", "original_citation"], keep="first")
    rejected = df[dup].assign(reject_reason="exact_duplicate_in_same_course")
    df = df[~dup].copy()
    log.add(src, "(row)", "exact duplicate reading item inside the same course -> rejected", dup.sum(), "", "")

    # near-duplicate titles across courses (typos, edition words): cluster, never delete
    cluster = pd.Series(np.nan, index=df.index)
    reps = []                                             # (cluster_id, row index) of each cluster's first row
    for i, row in df[df.item_type == "book"].iterrows():
        for cid, j in reps:
            if title_similarity(row.title, df.at[j, "title"]) >= C.ACCEPT_THRESHOLD and author_overlap(row.author, df.at[j, "author"]):
                cluster[i] = cid
                break
        else:
            reps.append((len(reps) + 1, i))
            cluster[i] = len(reps)
    df["title_cluster_id"] = cluster.astype("Int64")
    sizes = cluster.map(cluster.value_counts())
    cl_rows = df[sizes > 1]
    cl_b = f"{cl_rows.iloc[0].title} ({cl_rows.iloc[0].course_id})" if len(cl_rows) else ""
    cl_a = f"title_cluster_id={cl_rows.iloc[0].title_cluster_id}" if len(cl_rows) else ""
    log.add(src, "title_cluster_id", "fuzzy title+author clustering of book rows across courses (kept, not merged)",
            (sizes > 1).sum(), cl_b, cl_a)

    # one book used by several courses is NOT a duplicate: it is a course-book link
    df["courses_using_isbn"] = df.groupby("isbn13").course_id.transform("nunique").where(df.isbn13.notna())
    return df.reset_index(drop=True), rejected.reset_index(drop=True), raw


# ----------------------------------------------------------------------------- API sources
def _clean_api(raw, source, id_col, log, qref, overrides, build):
    df = blank_to_nan(raw, source, log)
    df = build(df)                                     # source specific parsing -> adds columns
    scored = [score_against_query(r.title, r.authors_for_match, r.query_id, qref) for r in df.itertuples()]
    df = pd.concat([df, pd.DataFrame(scored, index=df.index)], axis=1)
    df["title_key"] = df.title.apply(normalize_title)
    df["decision"] = [decide(b, s, o, t) for b, s, o, t in zip(df.match_basis, df.title_similarity, df.author_overlap, df.mit_item_type)]
    df["reject_reason"] = np.where(df.decision == "rejected", "low_title_similarity", "")
    df = apply_overrides(df, overrides, source)
    dec_counts = df.decision.value_counts().to_dict()
    dec_ex = df.iloc[0] if len(df) else None
    log.add(source, "decision", f"title similarity: accept>={C.ACCEPT_THRESHOLD}+author overlap, "
            f"review>={C.REVIEW_THRESHOLD}, else reject (+ manual review overrides)",
            len(df),
            f"{dec_ex.title} (sim={dec_ex.title_similarity})" if dec_ex is not None else "",
            f"{dec_ex.decision} | totals={dec_counts}" if dec_ex is not None else "")

    links = df[["query_id", "candidate_id", id_col, "decision"]].copy()
    links.insert(0, "source", source)

    rejected = df[df.decision == "rejected"].copy()
    df = df[df.decision != "rejected"].copy()

    # de-duplicate the SAME record returned for 2 queries (same id); different editions have different ids
    df["_rank"] = df.decision.map(DECISION_RANK)
    df = df.sort_values(["_rank", "title_similarity"], ascending=[True, False], kind="stable")
    ids = df[id_col].fillna(df.candidate_id)
    dup = ids.duplicated(keep="first")
    canon = df.assign(_id=ids)[~dup].set_index("_id").candidate_id
    qids = df.assign(_id=ids).groupby("_id").query_id.agg(lambda s: "|".join(dict.fromkeys(s)))
    dups = df[dup].assign(reject_reason=lambda d: "duplicate_" + id_col + "_merged_into:" + ids[dup].map(canon).values)
    df = df[~dup].copy()
    df["query_ids"] = ids[~dup].map(qids).values
    dup_b = f"{dups.iloc[0].candidate_id} ({dups.iloc[0][id_col]})" if len(dups) else ""
    dup_a = str(dups.iloc[0].reject_reason) if len(dups) else ""
    log.add(source, id_col, "same record returned for 2 queries -> keep best, merge query_ids, link table keeps both",
            dup.sum(), dup_b, dup_a)
    links["canonical_candidate_id"] = links[id_col].fillna(links.candidate_id).map(canon).fillna("")
    links.loc[links.decision == "rejected", "canonical_candidate_id"] = ""
    rejected = pd.concat([rejected, dups], ignore_index=True)

    # possible duplicate listings: same query + same title key + same rough year AND (shared ISBN, or no ISBN on both).
    # Different ISBNs = different editions/volumes -> NOT duplicates (Q3 of the defense).
    df["possible_duplicate_group"] = np.nan
    gid = 0
    for _, grp in df.groupby(["query_id", "title_key", "year_rough"], dropna=False):
        if len(grp) < 2:
            continue
        isbns = {i: set(str(v).split(";")) if isinstance(v, str) else set() for i, v in grp.isbn13_valid.items()}
        flagged = [i for i in grp.index
                   if any(j != i and ((isbns[i] & isbns[j]) or (not isbns[i] and not isbns[j])) for j in grp.index)]
        if flagged:
            gid += 1
            df.loc[flagged, "possible_duplicate_group"] = gid
    pd_rows = df[df.possible_duplicate_group.notna()]
    pd_b = f"{pd_rows.iloc[0].candidate_id} ({pd_rows.iloc[0].title})" if len(pd_rows) else ""
    pd_a = f"possible_duplicate_group={int(pd_rows.iloc[0].possible_duplicate_group)}" if len(pd_rows) else ""
    log.add(source, "possible_duplicate_group", "same query+title+year and shared/no ISBN, different record id -> flagged, kept",
            df.possible_duplicate_group.notna().sum(), pd_b, pd_a)
    return (df.drop(columns=["_rank", "authors_for_match"]).reset_index(drop=True),
            rejected.drop(columns=["_rank", "authors_for_match"], errors="ignore").reset_index(drop=True), links)


def clean_open_library(log: ChangeLog, qref, overrides=None):
    src = "Open Library"
    raw = pd.read_csv(C.OL_CANDIDATES, dtype=str, encoding="utf-8-sig")
    names = pd.read_csv(C.OL_CAND_AUTHORS, dtype=str, encoding="utf-8-sig")
    names = names.dropna(subset=["author_name"]).groupby("candidate_id").author_name.agg(" ; ".join)

    def build(df):
        df = strip_text(df, ["title"], src, log)
        isbns = df.apply(lambda r: validated_isbn13s(parse_json_list(r.isbn13_raw) + parse_json_list(r.isbn10_raw)), axis=1)
        df["isbn13_valid"] = isbns.apply(lambda t: ";".join(t[0])).replace("", np.nan)
        df["isbn_invalid_count"] = isbns.apply(lambda t: t[1])
        log.add(src, "isbn13_valid", "ISBN-10/13 lists validated; ISBN-10 converted to ISBN-13", df.isbn13_valid.notna().sum(),
                df.isbn10_raw.dropna().iloc[0], df.isbn13_valid.dropna().iloc[0])
        df["language_code"] = df.languages_raw.apply(language_code)
        log.add(src, "language_code", "two JSON shapes of language -> one ISO-639-1 code", df.language_code.notna().sum(),
                df.languages_raw.dropna().iloc[0], df.language_code.dropna().iloc[0])
        df["year_rough"] = df.publication_date_raw.apply(rough_year).fillna(pd.to_numeric(df.first_publish_year, errors="coerce"))
        df["authors_for_match"] = df.candidate_id.map(names).fillna(df.author_names_raw)
        df["query_isbn_in_candidate"] = [isinstance(q, str) and isinstance(v, str) and q in v.split(";")
                                         for q, v in zip(df.query_isbn13.str.replace(r"\.0$", "", regex=True), df.isbn13_valid)]
        df["match_basis"] = np.where(df.query_method == "isbn_lookup", "isbn_confirmed", "title_author_search")
        return df

    clean, rejected, links = _clean_api(raw, src, "edition_key", log, qref, overrides, build)
    clean["author_names"] = clean.candidate_id.map(names)
    return clean, rejected, links, raw


def clean_google_books(log: ChangeLog, qref, overrides=None):
    src = "Google Books"
    raw = pd.read_csv(C.GB_CANDIDATES, dtype=str, encoding="utf-8-sig")

    def build(df):
        df = strip_text(df, ["title", "subtitle", "publisher"], src, log)
        pages = pd.to_numeric(df.page_count_raw, errors="coerce")
        zero = pages == 0
        too_big = pages > C.MAX_PAGE_COUNT
        log.add(src, "page_count", "0 pages is Google's placeholder for 'unknown' -> NaN", zero.sum(), "0", "NaN")
        log.add(src, "page_count", f"> {C.MAX_PAGE_COUNT} pages implausible -> NaN", too_big.sum(), "", "")
        df["page_count"] = pages.mask(zero | too_big)
        ids = df.industry_identifiers_raw.apply(parse_json_list)
        isbns = ids.apply(lambda lst: validated_isbn13s([i.get("identifier", "") for i in lst
                                                         if i.get("type") in ("ISBN_10", "ISBN_13")]))
        df["isbn13_valid"] = isbns.apply(lambda t: ";".join(t[0])).replace("", np.nan)
        df["isbn_invalid_count"] = isbns.apply(lambda t: t[1])
        df["language_code"] = df.language_raw.apply(language_code)
        df["year_rough"] = df.published_date_raw.apply(rough_year)
        df["authors_for_match"] = df.authors_raw.apply(lambda v: " ".join(parse_json_list(v)))
        df["query_isbn_in_candidate"] = df.identifier_match_status == "requested_isbn_present"
        df["match_basis"] = df.identifier_match_status.map({"requested_isbn_present": "isbn_confirmed",
                                                            "returned_isbn_missing": "isbn_search_unverified"}).fillna("title_author_search")
        return df

    return (*_clean_api(raw, src, "volume_id", log, qref, overrides, build), raw)
