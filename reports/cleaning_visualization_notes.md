# Visualization Notes — Member 3 (Profiling & Cleaning)

Generated automatically by `python -m src.cleaning.run_cleaning` from the pipeline outputs.

## Figure 1: Share of missing values per column, before vs after cleaning (`reports/figures/missing_values_before_after.png`)
- **Finding:** Converting disguised missing tokens (`{}`, `[]`, and `pageCount = 0`) into explicit `NaN` values increased measured missingness for Open Library `availability_raw` from 0.0% to 36.8% and for Google Books `page_count_raw`/`page_count` from 1.5% to 44.4%, giving an honest view of data completeness. No bibliographic facts (title, author, year, ISBN) were imputed, so MIT reading-item missingness remained unchanged across all 93 rows.

## Figure 2: Google Books page count before and after cleaning (`reports/figures/page_count_before_after.png`)
- **Finding:** In the raw Google Books data, 56 of 135 non-null `page_count_raw` values were `0` (Google's placeholder for unknown page count), creating a misleading spike at zero and pulling the raw median down to 274 pages. After replacing placeholder zeros with `NaN` and removing rejected candidates, the cleaned distribution (n=69) is centered around a realistic textbook median of 488 pages (range 95–1313 pages).
