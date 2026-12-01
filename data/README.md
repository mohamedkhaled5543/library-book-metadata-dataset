# Data directory notes (Person 1 — MIT Collection)

## Authoritative MIT output

| File | Rows | Status |
|---|---|---|
| `data/final/mit_reading_items.csv` | **93** | **Authoritative Person 1 deliverable.** Use this file when presenting or evaluating the MIT results. |
| `data/raw/reading_items/mit_reading_items_parsed.csv` | 93 | Parser working copy. Its content is identical to the final file and is written by the same run of `src.mit_collection.parser`. |
| `data/raw/reading_items/mit_citation_candidates.csv` | 84 | **Old exploratory artifact, not the latest result.** Kept for history only. |
| `reports/archive/*.csv` | — | Backups made before earlier fixes. They are not submission data. |

The 93-row total matches the sum of `row_count` in `data/MANIFEST.csv` and the summary printed by the parser.

### About `mit_citation_candidates.csv` (84 rows)

- **Origin:** an early candidate-extraction step written before the current parser. No code in the repository creates or reads this file now. It arrived in the repository already generated, in commit `14369b6`, and no generating script exists in git history. The deleted project README described it as an "earlier 84-row intermediate candidate export retained for historical reference".
- **Schema:** it has only 9 columns (`original_citation`, `item_type`, `publication_year_candidate`, `isbn_raw`, …). It has no `author`, `title`, `edition_text`, `isbn13`, `review_status` or `review_notes`, so it cannot replace the final file.
- **How it differs from the 93-row output.** Rows are compared by course and whitespace-normalized `original_citation`. `element_index` is not a usable key because the old extraction numbered elements differently.
  - 83 citations are identical in both files.
  - 1 old row (6.854j-fall-2008) merged the section heading "Network flows" into the Ahuja/Magnanti/Orlin citation. The current parser keeps only the citation.
  - The current parser recovers 9 citations the old extraction missed: 6.006-spring-2008 (+1), 6.046j-fall-2005 (+2), 6.854j-fall-2008 (+2 new, plus the corrected Ahuja row), and 6.046j-spring-2012 (+4 from its additional bibliography list).
  - Per course: 6.006-spring-2008 3→4, 6.046j-fall-2005 28→30, 6.046j-spring-2012 14→18, 6.854j-fall-2008 15→17. All other courses are unchanged.
- The file is intentionally **not** edited, renamed or deleted, so the historical record stays intact.

## robots.txt evidence (`data/raw/robots/`)

### Original bytes and normalized text

| | What it is | Used for |
|---|---|---|
| **Original content** | The exact bytes of the HTTP response (`response.content`), written with `write_bytes`, so there is no decoding and no newline translation on any OS. | Stored as `<host>.txt`. Its SHA-256 is what `ROBOTS_LOG.csv` records (`scraper.original_sha256`). |
| **Normalized text** | The bytes decoded as UTF-8 and split into lines with `str.splitlines()`, so CRLF, LF and CR are treated the same (`scraper.robots_rule_lines`). | Only for feeding `RobotFileParser`. It is never written to disk and never hashed. |

As a result, the original-file hash changes if the server's line endings change, which is correct for provenance, while the parsed rules do not. `.gitattributes` marks `data/raw/**` as `-text`, so git also stores these files byte-for-byte.

### Historical mismatch in the committed `ROBOTS_LOG.csv`

The six log rows from 2026-11-27 record `8230d86e…dde195`. The three committed `<host>.txt` files are identical and hash to `bc14953e…37a9f6`.

- `8230d86e…` is exactly the SHA-256 of the committed files with every `\n` turned into `\r\n`.
- Cause: the old `snapshot_robots` wrote `response.text` with `Path.write_text()`. On Windows, text mode turns `\n` into `\r\n`, and the hash was then taken of that translated file, not of the server's bytes. The repository had no `.gitattributes` at that commit, so git normalized the files back to LF when they were committed.
- Inference, not verified against the live server: the server most likely sent LF (64 bytes), so `bc14953e…` is most likely the true original hash. This could not be confirmed offline.
- The log is left unchanged as a historical record. New snapshots made by the fixed scraper record the hash of the original bytes. The regression test `test_committed_robots_snapshots_match_documented_hashes` pins both values.
