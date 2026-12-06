"""Figure: top 15 subjects (horizontal bars), drawn with pandas from data/final/books_categories.csv."""
import logging

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.settings import ROOT, load_config

log = logging.getLogger("subjects_figure")


def top_subjects(cats: pd.DataFrame, n: int) -> pd.DataFrame:
    """Number of distinct books per subject/category label (case-insensitive)."""
    df = cats[cats.category.str.strip() != ""].copy()
    df["label_key"] = df.category.str.lower().str.strip()
    counts = (df.groupby("label_key")
              .agg(books=("book_key", "nunique"), subject=("category", "first"))
              .reset_index(drop=True))
    return counts.sort_values(["books", "subject"], ascending=[False, True]).head(n)


def main(cfg=None):
    cfg = cfg or load_config()
    n = cfg["validation"]["top_n_subjects"]
    cats = pd.read_csv(ROOT / cfg["paths"]["final"] / "books_categories.csv", dtype=str, encoding="utf-8-sig").fillna("")
    top = top_subjects(cats, n)

    fig_dir = ROOT / cfg["paths"]["figures"]
    fig_dir.mkdir(parents=True, exist_ok=True)
    top.to_csv(ROOT / cfg["paths"]["reports"] / "top_subjects_counts.csv", index=False, encoding="utf-8-sig")

    ax = top.sort_values("books").plot.barh(x="subject", y="books", legend=False, figsize=(9, 6), color="#3b6ea5")
    ax.set_title(f"Top {n} subjects among {cats.book_key.nunique()} books with a subject")
    ax.set_xlabel("Number of books")
    ax.set_ylabel("Subject")
    plt.tight_layout()
    out = fig_dir / "top15_subjects.png"
    plt.savefig(out, dpi=150)
    plt.close()
    log.info("wrote %s", out.relative_to(ROOT).as_posix())
    return top


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(main())