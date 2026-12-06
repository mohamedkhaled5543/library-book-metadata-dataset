# Person 1 — MIT Collection: how to run

Run every command from the project root.

## Online scraper (only when you intend to scrape)

```bash
python -m src.mit_collection.scraper
```

- Reads `data/course_sources.csv`.
- If a course page is already cached in `data/raw/mit_pages/`, its SHA-256 is checked against `data/MANIFEST.csv`. A cached page is **never** re-downloaded and causes **no** network request.
- robots.txt is fetched **only** for hosts that still have uncached pages. Each such host is contacted once: the response is saved to `data/raw/robots/<host>.txt`, logged in `ROBOTS_LOG.csv`, and the same bytes are used to decide whether the page may be fetched (every redirect hop is still checked, and errors other than 404 fail closed).
- If every page is cached, the run prints `[ROBOTS SKIPPED]` and makes no requests.

## Offline pipeline (use this to reproduce results)

```bash
python -m src.mit_collection.scraper --offline
python -m src.mit_collection.parser
```

1. `scraper --offline` verifies the 12 cached HTML snapshots against `data/MANIFEST.csv` and makes no network requests. Every network entry point (`get_robots_parser`, `is_allowed`, `_fetch_with_robots`, `snapshot_robots`) raises `OfflineModeError` in this mode. A missing page is reported as `[OFFLINE MISSING]` and not downloaded. If any page is missing or fails verification, the command exits with status 1, so a `&&` chain stops before parsing.
2. `parser` reads only the local HTML files. It has never used the network. It writes `data/interim/mit_collection/mit_reading_items_parsed.csv`, `data/final/mit_reading_items.csv`, `reports/mit_manual_review.csv` and the `row_count` values in `data/MANIFEST.csv`.

Do **not** use the plain `scraper` command (without `--offline`) as the offline pipeline. Its job is online scraping.

## Tests

```bash
python -m pytest -q
```

All scraper tests use fake HTTP responses; none need network access.

## robots.txt hashing

See `data/README.md` → *robots.txt evidence* for the difference between the original bytes, which are hashed, and the normalized text, which is used only for parsing.
