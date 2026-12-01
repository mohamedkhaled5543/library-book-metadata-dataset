# Source Evaluation

## Overview

| Source | Raw snapshots | Reading items or candidates |
|---|---:|---:|
| MIT OpenCourseWare | 12 | 93 |
| Open Library | 194 | 69 |
| Google Books | 71 | 137 |

## 1. MIT OpenCourseWare

- **Reliability:** Official university reading lists from 12 courses. They provide evidence of which books and articles were assigned.
- **Readability:** HTML pages contain free-text citations that need parsing.
- **Cleanliness:** 27 readings have no ISBN and 3 have no year. Citation formats and editions vary.
- **Longevity:** Course archives support reproducibility, but page URLs or layouts can change. Saved HTML reduces dependence on the live site.
- **Reason for use:** Provides the original course-reading relationships.

Source: https://ocw.mit.edu/

## 2. Open Library

- **Reliability:** An editable public book catalog. It returned candidates for 63 of 65 queries. Metadata can be incomplete.
- **Readability:** JSON responses contain edition, work and author references. Redirects and author lookups require extra requests.
- **Cleanliness:** 6 candidates lack language information and 3 lack subjects.
- **Longevity:** Documented API and saved JSON support reuse, although endpoints and metadata may change.
- **Reason for use:** Provides book editions, authors, subjects and identifiers.

Source: https://openlibrary.org/developers/api

## 3. Google Books

- **Reliability:** A documented bibliographic API. It returned candidates for 64 of 65 queries. Search results are not confirmed matches.
- **Readability:** JSON contains nested identifiers, categories and author lists. Results require pagination.
- **Cleanliness:** 34 candidates lack categories and 2 lack publication dates. Date formats vary.
- **Longevity:** API quotas and metadata availability may change. Local snapshots allow offline reproduction.
- **Reason for use:** Provides complementary metadata including language, publication dates, categories and availability.

Source: https://developers.google.com/books/docs/v1/using

## Conclusion

The three sources complement each other. MIT provides reading lists; Open Library and Google Books enrich the book metadata. Candidates still need cleaning and matching before integration. Raw snapshots and SHA256 hashes are preserved for reproducibility.
