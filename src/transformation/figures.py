"""Pandas publication-year histogram derived from transformed books, not typed counts."""
import argparse
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

def valid_years(books):
    years = pd.to_numeric(books["publication_year"], errors="coerce")
    # Invalid/missing dates and fractional years must not enter decade bins.
    years = years[years.notna() & (years % 1 == 0)]
    if "date_status" in books:
        years = years[books.loc[years.index, "date_status"] == "valid"]
    return years.astype(int)


def plot_year_histogram(books, destination, *, final=False):
    years = valid_years(books)
    if years.empty:
        raise ValueError("No valid publication years to plot")
    lo, hi = int(years.min()) // 10 * 10, int(years.max()) // 10 * 10 + 10
    bins = list(range(lo, hi + 1, 10))
    fig, ax = plt.subplots(figsize=(10, 5.8), constrained_layout=True)
    years.plot.hist(ax=ax, bins=bins, color="#2563a0", edgecolor="white", alpha=.95)
    ax.set_title("Publication year distribution" + (" — final books" if final else " — transformed API records"), fontsize=15, weight="bold")
    ax.set_xlabel("Publication year (10-year bins)")
    ax.set_ylabel("Number of books" if final else "Number of source records")
    ax.set_xticks(bins)
    ax.grid(axis="y", alpha=.2)
    ax.set_axisbelow(True)
    ax.text(.99, .97, f"Valid years: {len(years)} / {len(books)}", transform=ax.transAxes,
            ha="right", va="top", color="#374151", fontsize=10)
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=180)
    plt.close(fig)
    counts = pd.cut(years, bins=bins, right=False, include_lowest=True).value_counts(sort=False)
    return [{"year_from": int(k.left), "year_to": int(k.right)-1, "records": int(v)} for k,v in counts.items()]


def generate_final_histogram(books_path, reports_path=None):
    """Generate the publishable histogram once Person 5 supplies final books."""
    from src.transformation.config import REPORTS
    reports_path = Path(reports_path) if reports_path else REPORTS
    books = pd.read_csv(books_path, dtype=str, encoding="utf-8-sig")
    if "book_id" not in books or books["book_id"].isna().any() or books["book_id"].str.strip().eq("").any():
        raise ValueError("Final books must contain a nonempty book_id for every row")
    if books["book_id"].duplicated().any():
        raise ValueError("Final books must have unique book_id values")
    bins = plot_year_histogram(books, reports_path / "figures/publication_year_histogram_final.png", final=True)
    pd.DataFrame(bins).to_csv(reports_path / "publication_year_histogram_final_counts.csv", index=False)
    years = valid_years(books)
    assert sum(b["records"] for b in bins) == len(years)
    top = max(bins, key=lambda b: b["records"])
    note = ("# Publication year — final integrated books\n\n"
            f"{len(years)} of {len(books)} distinct books have valid publication years "
            f"({years.min()}–{years.max()}); the most populated decade is "
            f"{top['year_from']}–{top['year_to']} ({top['records']} books). "
            "Partial dates contribute their observed year only; missing or invalid years are excluded.\n")
    (reports_path / "publication_year_histogram_final_notes.md").write_text(note, encoding="utf-8")
    return bins


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate publication-year chart from final integrated books")
    parser.add_argument("--books", required=True, help="Path to the final integrated books CSV")
    args = parser.parse_args()
    generate_final_histogram(args.books)
    print("Saved final publication-year histogram, counts and notes.")
