"""Verify raw files and combine the three source manifests."""
import hashlib
from pathlib import Path

from src.api_collection.prepare_queries import read_csv, write_csv

SOURCES = {
    "MIT": "data/MANIFEST.csv",
    "Open Library": "data/raw/open_library/MANIFEST.csv",
    "Google Books": "data/raw/google_books/MANIFEST.csv",
}

FIELDS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes",
          "source", "request_kind", "http_status", "cacheable", "source_manifest"]


def verify_hash(filename, expected_hash):
    path = Path(filename)
    if not path.is_file():
        raise ValueError("Missing raw file: " + filename)

    # SHA256 must be calculated from the original file bytes.
    actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_hash != expected_hash.lower():
        raise ValueError("SHA256 mismatch: " + filename)
    return actual_hash


def main():
    records = []
    seen = set()

    for source, manifest in SOURCES.items():
        rows = read_csv(Path(manifest))
        if not rows:
            raise ValueError("Empty manifest: " + manifest)

        for row in rows:
            if source == "MIT":
                filename = row["local_path"]
                count = row["row_count"]
                kind = "reading_page"
                cacheable = "yes"
            else:
                filename = row["file"]
                count = row["rows"]
                kind = row["request_kind"]
                cacheable = row["cacheable"]

            filename = filename.replace("\\", "/")
            if filename in seen:
                raise ValueError("Duplicate raw file: " + filename)
            seen.add(filename)
            actual_hash = verify_hash(filename, row["sha256"])

            records.append({
                "file": filename,
                "source_url": row["source_url"],
                "retrieved_at_utc": row["retrieved_at_utc"],
                "sha256": actual_hash,
                "rows": count,
                "notes": row["notes"],
                "source": source,
                "request_kind": kind,
                "http_status": row["http_status"],
                "cacheable": cacheable,
                "source_manifest": manifest,
            })
        print(source, ":", len(rows), "hashes verified")

    # Make sure no primary snapshot is missing from the manifest.
    for folder in ["mit_pages", "open_library", "google_books"]:
        for path in (Path("data/raw") / folder).rglob("*"):
            if path.is_file() and path.name != "MANIFEST.csv":
                if path.as_posix() not in seen:
                    raise ValueError("Unlisted snapshot: " + path.as_posix())

    write_csv(Path("data/raw/MANIFEST.csv"), FIELDS, records)
    print("PASS:", len(records), "raw snapshots verified")
    print("Saved: data/raw/MANIFEST.csv")


if __name__ == "__main__":
    main()
