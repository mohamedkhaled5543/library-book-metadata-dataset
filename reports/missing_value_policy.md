# Missing-Value Policy

1. **Never impute bibliographic facts.** Title, author, year, ISBN, publisher, language, subjects and categories are facts about a real book. Guessing them (mean, mode, "most common year") would invent data, so missing stays missing (`NaN`).
2. **Make hidden missing visible.** Empty-like tokens (`''`, `[]`, `{}`, `nan`) and Google Books `pageCount = 0` are converted to `NaN`, and each conversion is logged in `reports/cleaning_changelog.csv`.
3. **A missing ISBN does not delete a row.** The row is kept and flagged `needs_title_match` (MIT books: 5); Member 5 matches it by normalised title + author, and reports the confidence.
4. **A missing year stays missing** (3 MIT rows). The decision for each is documented in `reports/mit_manual_review.csv`.
5. **Implausible values become `NaN`, not a guess:** year outside 1450..current year; page count > 5000; ISBN failing its check digit (the row stays, the ISBN is not used).
6. **Drop a row only for a stated reason** (written in `reject_reason`): exact duplicate, same record returned twice for two queries, title too different from what was asked (< 0.6), or manual review = reject.
7. **Missing in an optional field is not a reason to drop** (e.g. 82 of 137 Google candidates have no subtitle).
8. **Report the share of missing per column before and after** (figure `missing_values_before_after.png`).
