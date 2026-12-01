import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.api_collection.prepare_queries import read_csv

OUT = Path("data/interim/api_collection")
FIGURES = Path("reports/figures")
NAMES = {
    "en": "English", "eng": "English", "english": "English",
    "de": "German", "deu": "German", "ger": "German",
    "it": "Italian", "ita": "Italian",
    "es": "Spanish", "spa": "Spanish",
    "fr": "French", "fra": "French", "fre": "French",
    "ar": "Arabic", "ara": "Arabic",
    "ru": "Russian", "rus": "Russian",
}


def languages(raw):
    if not raw.strip():
        return set()
    if raw.startswith("["):
        values = json.loads(raw)
    else:
        values = raw.split(";")

    result = set()
    for value in values:
        if isinstance(value, dict):
            value = value.get("key", "")
        code = str(value).split("/")[-1].strip().lower()
        if code in ("", "und", "unknown", "none", "null"):
            continue
        result.add(NAMES.get(code, code))
    return result


def count_books(rows, id_column, language_column):
    # Count each edition/volume only once, even if several queries found it.
    books = {}
    for row in rows:
        book_id = row[id_column]
        if book_id not in books:
            books[book_id] = set()
        books[book_id].update(languages(row[language_column]))

    counts = {}
    for values in books.values():
        if not values:
            name = "Unknown"
        elif len(values) > 1:
            name = "Multiple languages"
        else:
            name = list(values)[0]
        counts[name] = counts.get(name, 0) + 1
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--books", help="Optional final integrated books CSV")
    parser.add_argument("--language-column", default="language_code")
    args = parser.parse_args()

    if args.books:
        books = read_csv(Path(args.books))
        counts = {"Final books": count_books(books, "book_id", args.language_column)}
        title = "Books by Language"
        filename = "books_by_language"
        note = "Counts are based on distinct integrated book IDs."
    else:
        ol = read_csv(OUT / "open_library_candidates.csv")
        gb = read_csv(OUT / "google_books_candidates.csv")
        editions = []
        for row in ol:
            if row["record_level"] == "edition":
                editions.append(row)
        counts = {
            "Open Library": count_books(editions, "edition_key", "languages_raw"),
            "Google Books": count_books(gb, "volume_id", "language_raw"),
        }
        title = "Books by Language - API Candidates"
        filename = "books_by_language_api_candidates"
        note = "Pre-integration counts: distinct Open Library editions and Google Books volumes are counted separately."

    data = pd.DataFrame(counts).fillna(0).astype(int)
    data["Total"] = data.sum(axis=1)
    data = data.sort_values("Total", ascending=False).drop(columns="Total")

    ax = data.plot(kind="bar", figsize=(9, 5), color=["#3478B8", "#E6A141"],
                   rot=0, title=title)
    ax.set_xlabel("Language")
    ax.set_ylabel("Number of distinct records")
    plt.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.savefig(FIGURES / (filename + ".png"), dpi=200)
    plt.close()

    # Notes use the actual counts rather than fixed numbers.
    notes = "# Books by Language\n\n" + note + "\n\n"
    for source in data.columns:
        total = data[source].sum()
        if total:
            language = data[source].idxmax()
            count = data.loc[language, source]
            notes += f"- {source}: {language} is most common ({count}/{total}).\n"
    Path("reports", filename + "_notes.md").write_text(notes, encoding="utf-8")
    print(data)
    print("Saved:", FIGURES / (filename + ".png"))


if __name__ == "__main__":
    main()
