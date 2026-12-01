"""Stage 7: Books by Language chart, using pandas plotting (offline).

Default: compare distinct edition/volume candidates by source. This is explicitly
provisional because Person 5 has not yet produced the integrated book table.
Final: --books data/final/books.csv --id-column book_id --language-column language
"""
import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from src.api_collection.open_library import ROOT, INTERIM, read_csv, write_csv
from src.api_collection.manifest_audit import (
    AuditError, collect_mit, collect_api, verify_inventory, validate_outputs, require,
)

LABELS = {
    "English": "en eng english", "Arabic": "ar ara arabic", "French": "fr fra fre french",
    "German": "de deu ger german", "Spanish": "es spa spanish", "Italian": "it ita italian",
    "Portuguese": "pt por portuguese", "Russian": "ru rus russian", "Chinese": "zh zho chi chinese",
    "Japanese": "ja jpn japanese", "Korean": "ko kor korean", "Hindi": "hi hin hindi",
    "Dutch": "nl nld dut dutch", "Swedish": "sv swe swedish", "Norwegian": "no nor norwegian",
    "Danish": "da dan danish", "Finnish": "fi fin finnish", "Polish": "pl pol polish",
    "Turkish": "tr tur turkish", "Greek": "el ell gre greek", "Hebrew": "he heb hebrew",
    "Latin": "la lat latin", "Czech": "cs ces cze czech", "Hungarian": "hu hun hungarian",
    "Ukrainian": "uk ukr ukrainian", "Romanian": "ro ron rum romanian", "Thai": "th tha thai",
    "Indonesian": "id ind indonesian", "Vietnamese": "vi vie vietnamese",
    "Persian": "fa fas per persian", "Bengali": "bn ben bengali", "Urdu": "ur urd urdu",
    "Catalan": "ca cat catalan", "Bulgarian": "bg bul bulgarian", "Croatian": "hr hrv croatian",
    "Serbian": "sr srp ser serbian", "Slovak": "sk slk slo slovak", "Malay": "ms msa may malay",
    "Tamil": "ta tam tamil", "Telugu": "te tel telugu",
    "No linguistic content": "zxx",
}
ALIASES = {code: label for label, keys in LABELS.items() for code in keys.split()}
ALIASES["no linguistic content"] = "No linguistic content"
UNKNOWN = {"", "und", "unknown", "undetermined", "none", "null", "n/a", "na", "nan", "not specified"}
MULTIPLE = {"mul", "multiple languages", "multilingual", "multiple / conflicting languages"}
MULTI_LABEL = "Multiple / conflicting languages"
FIELDS = ["language", "source", "distinct_records", "record_unit"]


def normalize_language(value):
    if isinstance(value, dict):
        value = value.get("key") or value.get("code") or value.get("name") or ""
    if value is None:
        return None
    raw = str(value).strip()
    norm = raw.casefold()
    if norm.startswith("/languages/"):
        norm = norm.rsplit("/", 1)[-1]
    if norm in UNKNOWN:
        return None
    if norm in MULTIPLE:
        return MULTI_LABEL
    if norm in ALIASES:
        return ALIASES[norm]
    # Known base language of a regional tag, e.g. en-US.
    if re.fullmatch(r"[a-z]{2,3}[-_][a-z]{2,4}", norm):
        base = re.split(r"[-_]", norm)[0]
        if base in ALIASES:
            return ALIASES[base]
    if re.fullmatch(r"[a-z]{2,3}", norm):
        return f"Code: {norm}"
    # Retain previously unmapped human labels instead of guessing a code's meaning.
    return raw.strip().title()


def language_set(raw):
    if raw is None:
        return set()
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return set()
        if text.startswith(("[", "{", '"')) or text == "null":
            try:
                return language_set(json.loads(text))
            except (ValueError, TypeError):
                pass
        raw = re.split(r"[;,|]", text)
    elif isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        raw = [raw]
    names = set()
    for value in raw:
        if isinstance(value, (list, tuple)):
            names.update(language_set(value))
        else:
            name = normalize_language(value)
            if name:
                names.add(name)
    return names


def category(languages):
    if not languages:
        return "Unknown"
    if MULTI_LABEL in languages or len(languages) > 1:
        return MULTI_LABEL
    return next(iter(languages))


def distinct_counts(rows, id_column, language_column):
    """One bar-category assignment per distinct record ID, even when rows repeat."""
    entities = defaultdict(set)
    for row in rows:
        if id_column not in row or language_column not in row:
            raise ValueError(f"Missing required columns: {id_column}, {language_column}")
        identifier = str(row[id_column] or "").strip()
        if not identifier:
            raise ValueError(f"Empty record identifier in {id_column}")
        entities[identifier].update(language_set(row[language_column]))
    counts = Counter(category(values) for values in entities.values())
    assert sum(counts.values()) == len(entities)
    return counts, len(entities)


def candidate_distribution(ol, gb):
    edition_rows = [r for r in ol if r["record_level"] == "edition"]
    work_rows = [r for r in ol if r["record_level"] == "work_search"]
    if len(edition_rows) + len(work_rows) != len(ol):
        raise ValueError("Unexpected Open Library record level")
    ol_counts, ol_distinct = distinct_counts(edition_rows, "edition_key", "languages_raw")
    gb_counts, gb_distinct = distinct_counts(gb, "volume_id", "language_raw")
    counts = {"Open Library": ol_counts, "Google Books": gb_counts}
    stats = {"open_library_candidate_rows": len(ol), "open_library_edition_rows": len(edition_rows),
             "open_library_work_search_rows_excluded": len(work_rows), "open_library_distinct_editions": ol_distinct,
             "google_books_candidate_rows": len(gb), "google_books_distinct_volumes": gb_distinct,
             "open_library_repeated_edition_occurrences": len(edition_rows)-ol_distinct,
             "google_books_repeated_volume_occurrences": len(gb)-gb_distinct}
    return counts, stats


def language_order(counts):
    all_names = set().union(*(set(c) for c in counts.values()))
    # Decreasing total with a deterministic lexical tie-break; display unknowns explicitly.
    return sorted(all_names, key=lambda name: (-sum(c.get(name, 0) for c in counts.values()), name))


def metric_rows(counts, final=False):
    units = {"Open Library": "distinct edition candidates",
             "Google Books": "distinct volume candidates", "Final books": "distinct book IDs"}
    return [{"language": name, "source": source, "distinct_records": values.get(name, 0),
             "record_unit": units[source]} for name in language_order(counts) for source, values in counts.items()]


def render_figure(counts, path, final=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd

    order = language_order(counts)
    if not order:
        raise ValueError("No records available to plot")
    frame = pd.DataFrame({source: [values.get(name, 0) for name in order] for source, values in counts.items()},
                         index=order)
    frame.index.name = "Language"
    width = max(8, min(18, 1.0 * len(order) + 3))
    fig, ax = plt.subplots(figsize=(width, 5.8), constrained_layout=True)
    colors = ["#2367A1", "#E08B39"] if not final else ["#2367A1"]
    frame.plot(kind="bar", ax=ax, color=colors, width=0.76, edgecolor="white", linewidth=0.5, legend=not final)
    ax.set_title("Books by Language" if final else "Books by Language — API Collection Candidates",
                 fontsize=16, fontweight="bold", pad=16)
    ax.set_xlabel("Language")
    ax.set_ylabel("Distinct books (book IDs)" if final else "Distinct edition / volume candidate records")
    ax.tick_params(axis="x", labelrotation=25)
    for tick in ax.get_xticklabels():
        tick.set_horizontalalignment("right")
    ax.grid(axis="y", alpha=0.22)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_ylim(0, max(1, float(frame.to_numpy().max()) * 1.17 + 0.5))
    for container in ax.containers:
        labels = [str(int(bar.get_height())) if bar.get_height() else "" for bar in container]
        ax.bar_label(container, labels=labels, padding=3, fontsize=9)
    if not final:
        ax.legend(loc="upper right", frameon=False, title="Source")
        fig.set_constrained_layout_pads(h_pad=0.12, w_pad=0.12)
        ax.annotate("Pre-integration: distinct source records; OL work-level hits excluded.",
                    xy=(0, 1.015), xycoords="axes fraction", fontsize=9, color="#555555")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return frame


def dominant(values):
    if not values:
        return "No records"
    name, n = sorted(values.items(), key=lambda pair: (-pair[1], pair[0]))[0]
    total = sum(values.values())
    return f"{name} is the largest category ({n}/{total}, {100*n/total:.1f}%)."


def run_collection(root):
    records = collect_mit(root) + collect_api(root, "Open Library") + collect_api(root, "Google Books")
    verify_inventory(root, records)
    validate_outputs(root, records)
    base = root / INTERIM
    ol = read_csv(base / "open_library_candidates.csv")
    gb = read_csv(base / "google_books_candidates.csv")
    eval_summary = json.loads((root / "reports/source_evaluation_summary.json").read_text(encoding="utf-8"))
    require(eval_summary["open_library"]["candidate_rows"] == len(ol) and
            eval_summary["google_books"]["candidate_rows"] == len(gb), "Source evaluation does not match candidate rows")
    return candidate_distribution(ol, gb)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--books", type=Path, help="Final integrated books CSV (optional; not available during collection)")
    parser.add_argument("--id-column", default="book_id")
    parser.add_argument("--language-column", default="language")
    args = parser.parse_args()
    final = args.books is not None
    try:
        if final:
            path = args.books if args.books.is_absolute() else ROOT / args.books
            books = read_csv(path)
            values, n = distinct_counts(books, args.id_column, args.language_column)
            counts = {"Final books": values}
            stats = {"final_input_rows": len(books), "distinct_book_ids": n, "input_file": str(args.books)}
        else:
            counts, stats = run_collection(ROOT)
        require(sum(sum(c.values()) for c in counts.values()) > 0, "No records to chart")
        name = "books_by_language" if final else "books_by_language_api_candidates"
        fig = ROOT / "reports/figures" / f"{name}.png"
        render_figure(counts, fig, final=final)
        write_csv(ROOT / "reports" / f"{name}_counts.csv", FIELDS, metric_rows(counts, final=final))
    except (AuditError, OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"INCOMPLETE: {exc}")
    except ImportError:
        raise SystemExit("Install pandas and matplotlib in the current Python environment, then rerun.")
    notes = ["# Books by Language — " + ("final books" if final else "API collection"), ""]
    if final:
        notes += [f"Each distinct ID in the final book table is counted exactly once ({stats['distinct_book_ids']} books)."]
    else:
        notes += ["Provisional pre-integration figure. Open Library edition IDs and Google Books volume IDs are counted separately, never summed as unique integrated books. Work-level Open Library search hits are excluded because their language lists span editions.",
                  f"Excluded {stats['open_library_work_search_rows_excluded']} Open Library work-search candidate rows.",
                  f"Collapsed {stats['open_library_repeated_edition_occurrences']} repeated edition occurrences and {stats['google_books_repeated_volume_occurrences']} repeated volume occurrences only for chart counting."]
    notes += ["", "Missing language is displayed as Unknown; multiple or conflicting source language values are grouped into one category. Recognized 2/3-letter language aliases are normalized; any unrecognized code is retained as a labeled code.", "",
              "## Figure finding"]
    notes += [f"- {source}: {dominant(values)}" for source, values in counts.items()]
    if not final:
        notes += ["", "When the integrated books table is ready, rerun with --books and the actual ID/language column names to generate the final assignment figure. Do not treat this pre-integration distribution as the final book population."]
    (ROOT / "reports" / f"{name}_notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
    summary = {"status": "PASS", "mode": "final_books" if final else "api_collection_candidates", **stats,
               "language_counts": {source: dict(sorted(values.items())) for source, values in counts.items()},
               "figure": fig.relative_to(ROOT).as_posix(), "network_requests": 0}
    (ROOT / "reports" / f"{name}_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("PASS: book/edition/volume language counts reconciled and pandas bar chart saved")


if __name__ == "__main__":
    main()
