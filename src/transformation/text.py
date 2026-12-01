"""Conservative text transformations. Originals are always retained."""
import re
import unicodedata

ORDINALS = {word: i for i, word in enumerate(
    ("first", "second", "third", "fourth", "fifth", "sixth", "seventh",
     "eighth", "ninth", "tenth", "eleventh", "twelfth"), 1)}
NUMBER = r"(?:[1-9]\d{0,2}(?:st|nd|rd|th)?|" + "|".join(ORDINALS) + r")"
EDITION = re.compile(rf"\b({NUMBER})\s*[- ]?\s*(?:(?:revised|expanded|updated|enlarged)\s+)*(?:ed(?:ition)?s?\b\.?)(?!\w)", re.I)
EDITION_REVERSE = re.compile(rf"\bedition\s*(?:no\.?\s*|#\s*)?({NUMBER})\b", re.I)


def clean_text(value):
    return " ".join(unicodedata.normalize("NFC", str(value or "")).split())


def edition_numbers(value):
    """Return distinct explicit edition numbers, never volume/printing numbers."""
    text = clean_text(value)
    found = []
    for match in sorted([*EDITION.finditer(text), *EDITION_REVERSE.finditer(text)], key=lambda x: x.start()):
        token = match[1].casefold()
        n = ORDINALS[token] if token in ORDINALS else int(re.match(r"\d+", token)[0])
        if n not in found:
            found.append(n)
    return found


def extract_edition(title, explicit="", subtitle=""):
    """Return (edition_number, evidence, status). Conflicts/sets stay unknown."""
    explicit_numbers = edition_numbers(explicit)
    title_numbers = edition_numbers(clean_text(title) + " " + clean_text(subtitle))
    combined = list(dict.fromkeys(explicit_numbers + title_numbers))
    if len(combined) > 1:
        return "", "explicit/title/subtitle", "ambiguous_multiple_editions"
    if combined:
        return combined[0], "edition_text" if explicit_numbers else "title_or_subtitle", "extracted"
    return "", "", "not_stated"


def normalize_author(value):
    """Convert clear 'Family, Given' names to Given Family; retain ambiguous entries.
    Do not merge identities, expand initials, or infer an author from a title.
    """
    name = clean_text(value)
    if not name:
        return "", "missing"
    if "," not in name:
        return name, "as_given"
    parts = [p.strip() for p in name.split(",")]
    if len(parts) != 2 or not all(parts):
        return name, "ambiguous_name_order"
    family, given = parts
    # A catalogue suffix like ', Algorithms' is not a given name. Leave it for review.
    if (given.casefold() in {"algorithms", "ed", "eds", "jr", "sr", "ii", "iii"}
            or re.search(r"\d|\bet\s+al\b|\band\b|&", given, re.I)
            or len(family.split()) > 3):
        return name, "ambiguous_name_order"
    # Strip citation-terminal punctuation without stripping initial markers (e.g. "E.").
    if re.search(r"\b[^\W\d_]{2,}\.$", given, re.UNICODE):
        given = given[:-1]
    # Catalogues occasionally repeat the family name at the end of the given-name field.
    if given.casefold().endswith(" " + family.casefold()):
        return given, "reordered_repeated_family"
    return f"{given} {family}", "reordered"


def normalize_mit_citation_authors(value):
    """MIT has one citation string, not a structured list.
    Normalize the explicit first Family, Given pair, retain other names/roles.
    Never turn 'Sleator, and Tarjan' or 'et al.' into invented author identities.
    """
    name = clean_text(value)
    if not name or "," not in name:
        return normalize_author(name)
    parts = [p.strip() for p in name.split(",")]
    if len(parts) == 2:
        if parts[1].casefold().startswith(("and ", "et al")):
            return name, "ambiguous_name_order"
        return normalize_author(name)
    if not parts[1] or parts[1].casefold().startswith(("and ", "et al")):
        return name, "ambiguous_name_order"
    first, status = normalize_author(", ".join(parts[:2]))
    if status.startswith("ambiguous"):
        return name, status
    return ", ".join([first, *parts[2:]]), "citation_first_author_reordered"
