"""The 2 figures owned by Member 3, drawn with pandas plotting and saved by the pipeline."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.cleaning import config as C


# raw column -> its cleaned counterpart when cleaning created a new column instead of overwriting it
PAIRS = {"page_count_raw": "page_count", "languages_raw": "language_code", "language_raw": "language_code"}


def missing_before_after(frames: dict, path=None):
    """frames = {source: (raw_df, clean_df)} -> 3 horizontal-bar panels (share of missing cells, %)."""
    C.FIGURES.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, len(frames), figsize=(6 * len(frames), 8))
    for ax, (name, (raw, clean)) in zip(axes, frames.items()):
        cols = [c for c in raw.columns if c in clean.columns or PAIRS.get(c) in clean.columns]
        after = {c: clean[PAIRS[c] if PAIRS.get(c) in clean.columns else c].isna().mean() * 100 for c in cols}
        data = pd.DataFrame({"before cleaning": raw[cols].isna().mean() * 100, "after cleaning": pd.Series(after)})
        data = data.sort_values("after cleaning")
        data.plot.barh(ax=ax, width=0.8, color=["#9aa5b1", "#1f77b4"])
        ax.set_title(f"{name} (raw n={len(raw)}, clean n={len(clean)})")
        ax.set_xlabel("Missing values (% of rows)")
        ax.set_ylabel("")
        ax.set_xlim(0, 100)
        ax.tick_params(axis="y", labelsize=7)
    fig.suptitle("Share of missing values per column, before vs after cleaning")
    fig.tight_layout()
    path = path or C.FIGURES / "missing_values_before_after.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def page_count_before_after(raw_pages: pd.Series, clean_pages: pd.Series, path=None):
    """Main numeric column = Google Books page count: raw (0 = hidden missing) vs cleaned."""
    C.FIGURES.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    bins = list(range(0, 1400, 50))
    raw_pages.dropna().plot.hist(ax=axes[0], bins=bins, color="#9aa5b1", edgecolor="white")
    axes[0].set_title(f"Before: {int((raw_pages == 0).sum())} of {int(raw_pages.notna().sum())} values are 0")
    clean_pages.dropna().plot.hist(ax=axes[1], bins=bins, color="#1f77b4", edgecolor="white")
    axes[1].set_title(f"After: 0 -> missing (n={int(clean_pages.notna().sum())})")
    for ax in axes:
        ax.set_xlabel("Page count (pages)")
    axes[0].set_ylabel("Number of Google Books candidates")
    fig.suptitle("Google Books page count before and after cleaning")
    fig.tight_layout()
    path = path or C.FIGURES / "page_count_before_after.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path
