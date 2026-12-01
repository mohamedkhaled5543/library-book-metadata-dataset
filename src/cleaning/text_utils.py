"""Title / author normalisation and similarity used for fuzzy matching (stdlib only)."""
import re
import unicodedata
from difflib import SequenceMatcher

_ORD = r"(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
_EDITION = re.compile(rf"(?i)[\s,(\[-]*\b{_ORD}\s+ed(?:ition|\.)?\)?")
_LEADING_ARTICLE = re.compile(r"^(the|a|an)\s+")
_STOP_AUTHOR = {"and", "et", "al", "jr", "sr", "the", "ed", "eds"}


def _ascii_fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def normalize_title(title) -> str:
    """Lower-case, accent-free, edition-free key used ONLY for matching (never published)."""
    if not isinstance(title, str):
        return ""
    text = _ascii_fold(unicodedata.normalize("NFKC", title)).casefold()
    text = text.replace("&", " and ")
    text = _EDITION.sub(" ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return _LEADING_ARTICLE.sub("", text)


def main_title(title) -> str:
    """Title without subtitle / series note: text before ':' , ' - ' or '(' (used for fuzzy matching only)."""
    if not isinstance(title, str):
        return ""
    return re.split(r"\s*(?::|\s-\s|\(|\[)", title, maxsplit=1)[0]


def _ratio(ka: str, kb: str) -> float:
    plain = SequenceMatcher(None, ka, kb).ratio()
    token_sorted = SequenceMatcher(None, " ".join(sorted(ka.split())), " ".join(sorted(kb.split()))).ratio()
    return max(plain, token_sorted)


def title_similarity(a, b) -> float:
    """0..1 similarity of two titles. Three signals, the highest wins:
    1. full normalised titles;  2. main titles (subtitle dropped) x 0.95 (a dropped subtitle costs 5 points);
    3. one title's words fully inside the other's (>=2 words) = 0.85 (never enough for auto-accept)."""
    ka, kb = normalize_title(a), normalize_title(b)
    if not ka or not kb:
        return 0.0
    score = _ratio(ka, kb)
    ma, mb = normalize_title(main_title(a)), normalize_title(main_title(b))
    if ma and mb:
        score = max(score, 0.95 * _ratio(ma, mb))
    ta, tb = ka.split(), kb.split()
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(short) >= 2 and set(short) <= set(long_):
        score = max(score, 0.85)
    return round(score, 4)


def author_tokens(authors) -> set:
    """Set of lower-case surname-ish tokens (len>2) from any author string / list of strings."""
    if authors is None or isinstance(authors, float):      # None / NaN
        return set()
    if not isinstance(authors, str):
        authors = " ".join(str(a) for a in authors)
    text = _ascii_fold(unicodedata.normalize("NFKC", authors)).casefold()
    return {t for t in re.findall(r"[a-z]+", text) if len(t) > 2 and t not in _STOP_AUTHOR}


def author_overlap(query_authors, candidate_authors) -> bool:
    """True if at least one author token is shared (cheap, high-recall check)."""
    return bool(author_tokens(query_authors) & author_tokens(candidate_authors))
