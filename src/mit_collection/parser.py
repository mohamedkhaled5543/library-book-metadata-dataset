import csv
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString

from src.mit_collection.isbn import to_isbn13


PROJECT_ROOT = Path(__file__).resolve().parents[2]

COURSE_REGISTRY = PROJECT_ROOT / "data" / "course_sources.csv"
RAW_PAGES_DIR = PROJECT_ROOT / "data" / "raw" / "mit_pages"

OUTPUT_DIR = PROJECT_ROOT / "data" / "interim" / "mit_collection"
OUTPUT_FILE = OUTPUT_DIR / "mit_reading_items_parsed.csv"
FINAL_PATH = PROJECT_ROOT / "data" / "final" / "mit_reading_items.csv"

MANIFEST_PATH = PROJECT_ROOT / "data" / "MANIFEST.csv"
MANUAL_REVIEW_REPORT = PROJECT_ROOT / "reports" / "mit_manual_review.csv"


OUTPUT_FIELDS = [
    "course_id",
    "course_title",
    "source_url",
    "source_html",
    "element_index",
    "author",
    "title",
    "edition_text",
    "year",
    "isbn_raw",
    "isbn13",
    "item_type",
    "original_citation",
    "citation_text",
    "review_status",
    "review_notes",
]

MANUAL_REVIEW_FIELDS = [
    "course_id",
    "title",
    "missing_fields",
    "source_evidence",
    "review_decision",
]


ISBN_PATTERN = re.compile(
    r"(?i)\bISBN(?:-1[03])?\s*:?\s*"
    r"((?:97[89][-\s]?)?"
    r"[0-9Xx][0-9Xx\-\s]{8,20}[0-9Xx])"
)

YEAR_PATTERN = re.compile(
    r"\b(?:15|16|17|18|19|20)\d{2}\b"
)

EDITION_PATTERN = re.compile(
    r"(?i)\b(?:"
    r"\d+(?:st|nd|rd|th)\s+ed(?:ition)?\.?"
    r"|"
    r"(?:first|second|third|fourth|fifth|sixth|"
    r"seventh|eighth|ninth|tenth)\s+edition"
    r")(?!\w)"
)

QUOTED_TITLE_PATTERN = re.compile(
    r'[“"]([^”"]+)[”"]'
)

DITTO_AUTHOR_PATTERN = re.compile(r"^[-—–]+$")

ARTICLE_CUES = (
    "journal",
    "transactions",
    "proceedings",
    "doi:",
    "issn:",
    "to appear in",
)


def load_courses():
    """Load and validate the MIT course registry."""
    with COURSE_REGISTRY.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        courses = list(csv.DictReader(file))

    seen_ids = set()
    seen_urls = set()

    for index, course in enumerate(courses, start=1):
        course_id = (course.get("course_id") or "").strip()
        source_url = (course.get("source_url") or "").strip()

        if not course_id:
            raise ValueError(f"Row {index}: course_id is empty.")

        if course_id in seen_ids:
            raise ValueError(f"Duplicate course_id in registry: {course_id}")

        parsed = urlparse(source_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(
                f"Invalid source_url for {course_id}: {source_url!r}"
            )

        if source_url in seen_urls:
            raise ValueError(f"Duplicate source_url in registry: {source_url}")

        seen_ids.add(course_id)
        seen_urls.add(source_url)

    return courses


def clean_element(element):
    """
    Make a copy of an HTML element and remove
    purchase links without modifying the raw page.
    """
    copy = BeautifulSoup(str(element), "html.parser")

    for link in copy.find_all("a"):
        link_text = link.get_text(" ", strip=True).lower()
        if link_text.startswith("buy at"):
            link.decompose()

    return copy


def clean_citation_text(element):
    """Convert citation HTML into readable text."""
    copy = clean_element(element)
    text = copy.get_text(" ", strip=True)
    text = re.sub(r"\[\s*\]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def get_text_before_element(target):
    """Extract text preceding an HTML element."""
    previous_text = [
        str(node)
        for node in target.previous_elements
        if isinstance(node, NavigableString)
    ]

    return "".join(reversed(previous_text)).strip()


def extract_isbns(text):
    """Extract ISBN values without changing their formatting."""
    values = []

    for match in ISBN_PATTERN.findall(text):
        value = match.strip().rstrip(".,;:")
        if value and value not in values:
            values.append(value)

    return "; ".join(values)


def extract_year(text):
    """Extract the most likely publication year."""
    isbn_position = re.search(r"(?i)\bISBN", text)

    relevant_text = (
        text[:isbn_position.start()]
        if isbn_position
        else text
    )

    years = YEAR_PATTERN.findall(relevant_text)
    return years[-1] if years else ""


def extract_edition(text):
    """Extract explicitly stated edition wording."""
    match = EDITION_PATTERN.search(text)
    return match.group(0).rstrip(".").strip() if match else ""


def clean_title(title):
    """Normalize whitespace and strip trailing citation punctuation from titles."""
    cleaned = re.sub(r"\s+", " ", title).strip()
    return cleaned.rstrip(".,").strip()


def extract_quoted_title(text):
    """Extract a title enclosed in quotation marks."""
    match = QUOTED_TITLE_PATTERN.search(text)
    return clean_title(match.group(1)) if match else ""


def extract_author(text_before_title):
    """Clean the author text preceding a title."""
    author = text_before_title.strip()

    stripped = author.strip(" .,:;")
    if DITTO_AUTHOR_PATTERN.fullmatch(stripped):
        return stripped

    author = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", author)

    prefixes = (
        "the textbook is",
        "textbook:",
        "required reading:",
        "recommended reading:",
        "recommended:",
        "optional reading:",
        "reference:",
    )

    for prefix in prefixes:
        if author.lower().startswith(prefix):
            author = author[len(prefix):].strip()
            break

    author = re.sub(r"(?i)\s*['’]s$", "", author)

    return author.strip(" .,:;-")


def classify_item(text, has_quoted_title=False):
    """Classify a citation as a book or article."""
    lowered = text.lower()

    if any(cue in lowered for cue in ARTICLE_CUES):
        return "article"

    if has_quoted_title and "lectures on" not in lowered:
        return "article"

    return "book"


def is_explanatory_text(element, citation_text):
    """Reject known explanatory paragraphs."""
    normalized = citation_text.lower().strip()

    known_non_citation_starts = (
        "notes on the table below",
    )

    return normalized.startswith(known_non_citation_starts)


def build_review_status(author, title, year, isbn_raw, isbn13, item_type):
    """Compute review_status and review_notes from parsed fields."""
    review_reasons = []

    if not title:
        review_reasons.append("missing_title")

    if not author:
        review_reasons.append("missing_author")
    elif DITTO_AUTHOR_PATTERN.fullmatch(author):
        review_reasons.append("uncertain_author")

    if not year:
        review_reasons.append("missing_year")

    if item_type == "book" and not isbn13:
        if not isbn_raw:
            review_reasons.append("missing_isbn")
        else:
            review_reasons.append("invalid_isbn")

    review_status = "needs_review" if review_reasons else "auto_parsed"
    review_notes = "; ".join(review_reasons)

    return review_status, review_notes


def parse_element(element, course, element_index):
    """Extract bibliographic fields from one HTML element."""
    original_citation = element.get_text(" ", strip=True)
    citation_text = clean_citation_text(element)

    if len(citation_text) < 25:
        return None

    if is_explanatory_text(element, citation_text):
        return None

    author = ""
    title = ""
    has_quoted_title = False

    quoted_title = extract_quoted_title(citation_text)

    if quoted_title:
        title = quoted_title
        has_quoted_title = True

        quote_match = QUOTED_TITLE_PATTERN.search(citation_text)
        if quote_match:
            author = extract_author(citation_text[:quote_match.start()])

        if (
            not author
            or len(author) > 160
            or (":" in author and not ISBN_PATTERN.search(citation_text) and not YEAR_PATTERN.search(citation_text))
        ):
            return None
    else:
        copy = clean_element(element)
        title_element = copy.find("em")

        if title_element is not None:
            title = clean_title(title_element.get_text(" ", strip=True))
            author = extract_author(get_text_before_element(title_element))
        else:
            if not ISBN_PATTERN.search(citation_text):
                return None

    isbn_raw = extract_isbns(citation_text)
    year = extract_year(citation_text)
    edition_text = extract_edition(citation_text)
    item_type = classify_item(citation_text, has_quoted_title)

    isbn13_values = []
    for raw_isbn in isbn_raw.split(";"):
        converted = to_isbn13(raw_isbn.strip())
        if converted and converted not in isbn13_values:
            isbn13_values.append(converted)

    isbn13 = "; ".join(isbn13_values)

    review_status, review_notes = build_review_status(
        author,
        title,
        year,
        isbn_raw,
        isbn13,
        item_type,
    )

    source_html = (
        Path("data")
        / "raw"
        / "mit_pages"
        / f"{course['course_id']}.html"
    ).as_posix()

    return {
        "course_id": course["course_id"],
        "course_title": course["course_title"],
        "source_url": course["source_url"],
        "source_html": source_html,
        "element_index": element_index,
        "author": author,
        "title": title,
        "edition_text": edition_text,
        "year": year,
        "isbn_raw": isbn_raw,
        "isbn13": isbn13,
        "item_type": item_type,
        "original_citation": original_citation,
        "citation_text": citation_text,
        "review_status": review_status,
        "review_notes": review_notes,
    }


def extract_course_records(course):
    """Extract citations from one saved MIT course page."""
    course_id = course["course_id"]
    html_path = RAW_PAGES_DIR / f"{course_id}.html"

    if not html_path.exists():
        print(f"[MISSING] {course_id}")
        return []

    soup = BeautifulSoup(html_path.read_bytes(), "html.parser")
    article = soup.select_one("article.content")

    if article is None:
        print(f"[NO ARTICLE] {course_id}")
        return []

    elements = []

    for element in article.select("p, li"):
        if element.find_parent("tr"):
            continue

        if element.name == "li" and element.find_parent("li"):
            continue

        if element.find(["tr", "td", "table"]):
            continue

        elements.append(element)

    for row in article.select("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue

        citation_cell = cells[-1]
        citation_text = clean_citation_text(citation_cell)

        if len(citation_text) < 25:
            continue

        looks_like_citation = (
            citation_cell.find("em") is not None
            or ISBN_PATTERN.search(citation_text)
            or QUOTED_TITLE_PATTERN.search(citation_text)
        )

        if looks_like_citation:
            elements.append(citation_cell)

    records = []
    seen_citations = set()
    last_real_author = ""

    for index, element in enumerate(elements, start=1):
        record = parse_element(element, course, index)

        if record is None:
            continue

        if DITTO_AUTHOR_PATTERN.fullmatch(record["author"]):
            record["author"] = last_real_author
            record["review_status"], record["review_notes"] = build_review_status(
                record["author"],
                record["title"],
                record["year"],
                record["isbn_raw"],
                record["isbn13"],
                record["item_type"],
            )
        elif record["author"]:
            last_real_author = record["author"]

        normalized_citation = re.sub(
            r"\s+",
            " ",
            record["citation_text"],
        ).strip().lower()

        duplicate_key = (course_id, normalized_citation)
        if duplicate_key in seen_citations:
            continue

        seen_citations.add(duplicate_key)
        records.append(record)

    return records


def _write_csv_records(records, fieldnames, output_path):
    """Write a list of dicts to a UTF-8-SIG CSV file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)


def save_records(records):
    """Save structured citations to the parsed CSV."""
    _write_csv_records(records, OUTPUT_FIELDS, OUTPUT_FILE)


def save_final_records(records):
    """Save structured citations to the final dataset CSV."""
    _write_csv_records(records, OUTPUT_FIELDS, FINAL_PATH)


def sync_manual_review_report(records, report_path=MANUAL_REVIEW_REPORT):
    """Synchronize the manual review report with needs_review records."""
    existing_by_key = {}

    if report_path.exists():
        with report_path.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as file:
            for row in csv.DictReader(file):
                key = (
                    row.get("course_id", "").strip(),
                    clean_title(row.get("title", "")).lower(),
                )
                existing_by_key[key] = row

    reason_to_field = {
        "missing_title": "title",
        "missing_author": "author",
        "uncertain_author": "author",
        "missing_year": "year",
        "missing_isbn": "isbn13",
        "invalid_isbn": "isbn13",
    }

    report_rows = []

    for record in records:
        if record["review_status"] != "needs_review":
            continue

        reasons = [
            item.strip()
            for item in record["review_notes"].split(";")
            if item.strip()
        ]
        missing_fields = ";".join(
            dict.fromkeys(reason_to_field.get(r, r) for r in reasons)
        )

        key = (
            record["course_id"].strip(),
            clean_title(record["title"]).lower(),
        )
        previous = existing_by_key.get(key, {})

        source_evidence = (
            previous.get("source_evidence", "").strip()
            or f"Flagged automatically during parsing ({record['review_notes']})."
        )
        review_decision = (
            previous.get("review_decision", "").strip()
            or f"Keep {missing_fields or 'flagged fields'} empty; retain needs_review."
        )

        report_rows.append({
            "course_id": record["course_id"],
            "title": record["title"],
            "missing_fields": missing_fields,
            "source_evidence": source_evidence,
            "review_decision": review_decision,
        })

    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(file, fieldnames=MANUAL_REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(report_rows)

    return report_rows


def update_manifest_row_counts(records):
    """
    Update each manifest row with the actual number
    of parsed, deduplicated records for that course.
    """
    if not MANIFEST_PATH.exists():
        print(f"[MANIFEST WARNING] Not found: {MANIFEST_PATH}")
        return False

    counts = Counter(record["course_id"] for record in records)

    with MANIFEST_PATH.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        reader = csv.DictReader(file)
        fieldnames = reader.fieldnames
        manifest_records = list(reader)

    if not fieldnames or "course_id" not in fieldnames:
        raise ValueError("Manifest is missing the course_id column.")

    if "row_count" not in fieldnames:
        raise ValueError("Manifest is missing the row_count column.")

    updated_ids = set()

    for manifest_record in manifest_records:
        course_id = manifest_record["course_id"]
        manifest_record["row_count"] = str(counts.get(course_id, 0))

        if "local_path" in fieldnames and manifest_record.get("local_path"):
            manifest_record["local_path"] = (
                manifest_record["local_path"].replace("\\", "/")
            )

        if "notes" in fieldnames:
            manifest_record["notes"] = (
                "Raw HTML snapshot preserved; reading items parsed"
            )

        updated_ids.add(course_id)

    unmatched_courses = set(counts) - updated_ids

    if unmatched_courses:
        print(
            "[MANIFEST WARNING] Parsed courses not found "
            f"in manifest: {sorted(unmatched_courses)}"
        )

    temporary_path = MANIFEST_PATH.with_suffix(
        MANIFEST_PATH.suffix + ".tmp"
    )

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
            newline="",
        ) as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(manifest_records)

        temporary_path.replace(MANIFEST_PATH)

    except Exception:
        if temporary_path.exists():
            temporary_path.unlink()
        raise

    print(
        "[MANIFEST UPDATED] "
        f"{len(manifest_records)} course counts synchronized"
    )
    print(
        "[MANIFEST TOTAL] "
        f"{sum(int(row['row_count'] or 0) for row in manifest_records)}"
    )

    return True


def main():
    courses = load_courses()
    print(f"Courses to parse: {len(courses)}")

    all_records = []

    for course in courses:
        records = extract_course_records(course)
        all_records.extend(records)
        print(f"[PARSED] {course['course_id']}: {len(records)} record(s)")

    save_records(all_records)
    save_final_records(all_records)
    sync_manual_review_report(all_records)
    update_manifest_row_counts(all_records)

    total = len(all_records)
    with_author = sum(bool(record["author"]) for record in all_records)
    with_title = sum(bool(record["title"]) for record in all_records)
    with_edition = sum(bool(record["edition_text"]) for record in all_records)
    with_year = sum(bool(record["year"]) for record in all_records)
    with_raw_isbn = sum(bool(record["isbn_raw"]) for record in all_records)
    with_valid_isbn13 = sum(bool(record["isbn13"]) for record in all_records)
    needs_review = sum(
        record["review_status"] == "needs_review"
        for record in all_records
    )
    auto_parsed = sum(
        record["review_status"] == "auto_parsed"
        for record in all_records
    )

    print("\n" + "=" * 45)
    print("MIT COLLECTION PARSING SUMMARY")
    print("=" * 45)
    print(f"Courses processed: {len(courses)}")
    print(f"Total records: {total}")
    print(f"Records with author: {with_author}")
    print(f"Records with title: {with_title}")
    print(f"Records with edition: {with_edition}")
    print(f"Records with year: {with_year}")
    print(f"Records with raw ISBN: {with_raw_isbn}")
    print(f"Records with valid ISBN-13: {with_valid_isbn13}")
    print(f"Records needing review: {needs_review}")
    print(f"Automatically parsed records: {auto_parsed}")
    print(f"Parsed output: {OUTPUT_FILE.relative_to(PROJECT_ROOT).as_posix()}")
    print(f"Final output: {FINAL_PATH.relative_to(PROJECT_ROOT).as_posix()} ({total} rows)")
    print(f"Review report: {MANUAL_REVIEW_REPORT.relative_to(PROJECT_ROOT).as_posix()}")


if __name__ == "__main__":
    main()
