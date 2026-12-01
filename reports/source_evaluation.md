# Source Evaluation — Library Book Metadata Dataset

## Scope and methodology
The evaluation is generated offline from verified primary snapshots, MIT reading items, the query plan and both API outputs. Reliability means origin and provenance; readability means ingestion structure; cleanliness describes observed defects before downstream cleaning; longevity means expected maintainability and reproducibility, not a guarantee of future availability.

| Source | Primary snapshots | Data unit | Observed coverage |
|---|---:|---|---|
| MIT OpenCourseWare | 12 | Course page / reading item | 12 courses, 93 reading items |
| Open Library | 194 | Edition/work/search/author response | 63/65 queries with candidates (96.9%); 69 candidate rows |
| Google Books | 71 | Search response page | 64/65 queries with candidates (98.5%); 137 candidate rows |

A candidate row is an API search/lookup result, not a validated unique book or confirmed reading-list match. Counts across sources must not be added as a final book count.

## 1. MIT OpenCourseWare

- **Reliability:** Official MIT course reading lists establish course-to-reading provenance. 12 saved course pages and 93 extracted reading items passed the primary snapshot audit; a citation is not necessarily complete or error-free.
- **Readability:** Human-oriented HTML containing free-text citations and multiple page layouts; the original strings and page references are retained. Requires parsing, rather than direct tabular ingestion.
- **Cleanliness:** 27 reading items lack ISBNs, including 5 book rows; 3 lack a year and 3 cells contain multiple ISBNs. Edition text and mixed articles require downstream review.
- **Longevity:** Institutionally maintained educational publication with stable course archives, but layouts and URLs may change. Cached HTML and recorded URLs support offline reproduction; review scraping rules before future updates.
- **Decision:** Use as the authoritative source for course-reading relationships, not as the sole bibliographic metadata source.

Observed reading types: 68 book rows, 25 article rows; 7 review flags. Supporting robots.txt evidence has 3 line-ending difference(s) and 0 other original-hash difference(s), recorded separately in the auxiliary inventory without changing the original files. All primary MIT HTML snapshots were verified.

Official documentation: [https://ocw.mit.edu/about/](https://ocw.mit.edu/about/) · [https://ocw.mit.edu/pages/get-started/](https://ocw.mit.edu/pages/get-started/)

## 2. Open Library

- **Reliability:** Internet Archive's editable public catalog supplies work, edition and author identifiers. 63/65 queries returned candidates; 76 author keys had names. Editable metadata can be incomplete or inconsistent.
- **Readability:** Structured JSON is machine-readable, but editions, works and authors are separate linked records. Redirects and author references require extra requests; caching avoids redundant lookups.
- **Cleanliness:** 6/69 candidate rows lack language metadata; 3 lack subjects and 0 have neither raw date nor first-publication-year. Search results are work-level candidates, not guaranteed edition matches.
- **Longevity:** Established open catalog with documented APIs and data exports. API schemas, endpoints, rate limits and records may change; retain dated snapshots and SHA256, and follow access guidance.
- **Decision:** Use as a complementary source for edition/work relationships, author identities, subjects and language; review missing or competing records.

Observed candidate levels: 59 edition rows and 10 work-search rows. 106 author links lead to 76 unique keys; the implementation avoids 30 duplicate author lookups. HTTP 404 responses recorded: 1.

Official documentation: [https://openlibrary.org/about](https://openlibrary.org/about) · [https://openlibrary.org/help/faq/about](https://openlibrary.org/help/faq/about) · [https://openlibrary.org/developers/api](https://openlibrary.org/developers/api) · [https://openlibrary.org/dev/docs/api/books](https://openlibrary.org/dev/docs/api/books) · [https://openlibrary.org/dev/docs/api/authors](https://openlibrary.org/dev/docs/api/authors)

## 3. Google Books

- **Reliability:** Documented Google Books metadata API complements the other sources. 64/65 queries returned candidates. Publisher/catalog records and region-dependent availability may differ; returned search candidates are not confirmed matches.
- **Readability:** Structured JSON pages with nested volumeInfo, industryIdentifiers, categories, accessInfo and saleInfo. Pagination is necessary; the collector retains actual returned items and source URLs.
- **Cleanliness:** 0/137 candidates lack an identifier list; 34 lack categories, 0 lack language, and raw publication dates have variable precision. 1 repeated volume occurrence(s) are reconciled while keeping every raw page.
- **Longevity:** Documented v1 API, but identification, quotas, metadata availability, access conditions and region restrictions may change. Verified cache and offline re-runs mitigate future network failures.
- **Decision:** Use as a second bibliographic source, retaining all candidates and identifier-match evidence for later integration review.

Observed pagination: 70 pages, 138 returned item occurrences, 137 retained candidates after within-query volume-ID deduplication. Queries with multiple pages: 2. Non-success HTTP responses retained: 1.

Identifier evidence:

| Status | Candidate rows |
|---|---:|
| `requested_isbn_present` | 79 |
| `returned_isbn_differs` | 2 |
| `returned_isbn_missing` | 36 |
| `title_review` | 20 |

Raw date string shapes (not validated date precision):

| Shape | Candidate rows |
|---|---:|
| `day_shape` | 34 |
| `missing` | 2 |
| `year_shape` | 101 |

Official documentation: [https://developers.google.com/books/docs/v1/using](https://developers.google.com/books/docs/v1/using) · [https://developers.google.com/books/docs/v1/reference/volumes/list](https://developers.google.com/books/docs/v1/reference/volumes/list) · [https://developers.google.com/books/docs/v1/reference/volumes](https://developers.google.com/books/docs/v1/reference/volumes)

## Cross-source coverage and decision

| API candidate coverage | Unique queries |
|---|---:|
| Both APIs | 62 |
| Open Library only | 1 |
| Google Books only | 2 |
| Neither API | 0 |
| At least one API | 65/65 |

The three sources are complementary: MIT establishes course-reading evidence; Open Library provides linked bibliographic entities; Google Books supplies additional volume metadata and search candidates. The integration lead must still validate ISBNs, edition distinctions and title/author matching; availability must be interpreted in its source and geographic context.

## Reproducibility and limitations
- Primary raw snapshots are dated and SHA256-verified in `data/raw/MANIFEST.csv`. Source-specific manifests and unsuccessful responses are preserved.
- All evaluated counts derive from local files; this report performs zero network calls.
- A missing value or empty array is counted as missing; no value is imputed here. Date shapes are descriptive only; actual parsing and precision assignment belong to the transformation stage.
- Search candidates and parent-publication ISBNs for articles need downstream review. We do not claim that every query with candidates is a confirmed match.
- The catalog and its availability can change; the saved snapshot is the reproducible project observation.
