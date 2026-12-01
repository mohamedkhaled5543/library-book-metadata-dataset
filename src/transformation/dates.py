"""Explicit bibliographic date parsing without guessing missing precision."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
import re

MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"), 1)}
MONTHS.update({name[:3]: i for name, i in MONTHS.copy().items()})
MONTHS["sept"] = 9
MISSING = {"", "nan", "none", "null", "n/a"}

@dataclass(frozen=True)
class ParsedDate:
    date_utc: str = ""
    precision: str = ""
    year: int | None = None
    status: str = "missing"
    reason: str = ""


def parse_publication_date(value, *, as_of=None, min_year=1450):
    """Parse YYYY, YYYY-MM, YYYY-MM-DD, English Month YYYY / Month D, YYYY / D Month YYYY.
    UTC midnight on Jan 1 / day 1 is a storage anchor, not a claimed exact date.
    Invalid calendar dates, ambiguous formats and future dates are never guessed.
    """
    text = "" if value is None else str(value).strip()
    if text.casefold() in MISSING:
        return ParsedDate()
    as_of = as_of or datetime.now(timezone.utc).date()
    year = month = day = None
    precision = ""
    if re.fullmatch(r"\d{4}", text):
        year, month, day, precision = int(text), 1, 1, "year"
    elif match := re.fullmatch(r"(\d{4})-(\d{2})", text):
        year, month, day, precision = int(match[1]), int(match[2]), 1, "month"
    elif match := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text):
        year, month, day, precision = int(match[1]), int(match[2]), int(match[3]), "day"
    elif match := re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{4})", text):
        year, month, day, precision = int(match[2]), MONTHS.get(match[1].casefold()), 1, "month"
    elif match := re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", text):
        year, month, day, precision = int(match[3]), MONTHS.get(match[1].casefold()), int(match[2]), "day"
    elif match := re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", text):
        year, month, day, precision = int(match[3]), MONTHS.get(match[2].casefold()), int(match[1]), "day"
    else:
        return ParsedDate(status="invalid", reason="unsupported_date_format")
    if month is None:
        return ParsedDate(status="invalid", reason="unknown_month")
    if not min_year <= year <= as_of.year:
        return ParsedDate(status="invalid", reason="year_out_of_range")
    try:
        parsed = date(year, month, day)
    except ValueError:
        return ParsedDate(status="invalid", reason="invalid_calendar_date")
    if parsed > as_of:
        return ParsedDate(status="invalid", reason="future_date")
    return ParsedDate(parsed.isoformat() + "T00:00:00Z", precision, year, "valid")
