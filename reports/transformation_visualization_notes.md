# Visualization notes — Member 4

## Publication year histogram
File: `reports/figures/publication_year_histogram.png`

The distribution includes 191 of 192 transformed source records with a valid publication year, spanning 1957–2023. The most populated decade bin is 1990–1999 (62 records). Partial dates contribute their observed year only; invented anchor days/months are not interpreted as real precision.

This is a source-record histogram before cross-source integration, not a count of unique global books. Work-search records use their first publication year (identified by date_basis). Regenerate with the integrated books table after Person 5 finishes: `python -m src.transformation.figures --books data/final/books.csv` (use the actual final books path).
