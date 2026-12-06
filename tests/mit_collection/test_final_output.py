import csv
import re
from pathlib import Path

from src.mit_collection.isbn import is_valid_isbn13

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FINAL_PATH = PROJECT_ROOT / "data" / "final" / "mit_reading_items.csv"
PARSED_PATH = PROJECT_ROOT / "data" / "interim" / "mit_collection" / "mit_reading_items_parsed.csv"
MANIFEST_PATH = PROJECT_ROOT / "data" / "MANIFEST.csv"


def _read_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        return list(reader.fieldnames or []), list(reader)


def test_final_csv_exists_and_is_valid():
    assert FINAL_PATH.exists(), f"Missing final CSV: {FINAL_PATH}"
    assert PARSED_PATH.exists(), f"Missing parsed CSV: {PARSED_PATH}"
    assert MANIFEST_PATH.exists(), f"Missing manifest CSV: {MANIFEST_PATH}"

    fieldnames, final_rows = _read_csv(FINAL_PATH)
    _, parsed_rows = _read_csv(PARSED_PATH)
    _, manifest_rows = _read_csv(MANIFEST_PATH)

    assert "isbn13" in fieldnames
    assert "original_citation" in fieldnames

    for row in final_rows:
        for value in row.values():
            assert "E+" not in (value or "")

        isbn13_cell = (row.get("isbn13") or "").strip()
        if isbn13_cell:
            for token in isbn13_cell.split(";"):
                value = token.strip()
                if value:
                    assert re.fullmatch(r"[0-9]{13}", value), f"Bad ISBN-13 format: {value}"
                    assert is_valid_isbn13(value), f"Invalid ISBN-13 check digit: {value}"

        assert (row.get("original_citation") or "").strip() != ""

        assert "\\" not in (row.get("source_html") or "")

    manifest_total = sum(int(row["row_count"] or 0) for row in manifest_rows)
    assert len(final_rows) == manifest_total

    for mrow in manifest_rows:
        assert "\\" not in (mrow.get("local_path") or "")

    assert final_rows == parsed_rows
