import pandas as pd
from pathlib import Path

def main():
    folder = Path("data/interim/api_collection")

    ol = pd.read_csv(folder / "open_library_candidates.csv", dtype=str, keep_default_na=False)
    gb = pd.read_csv(folder / "google_books_candidates.csv", dtype=str, keep_default_na=False)

    ol.insert(0, "source", "Open Library")
    gb.insert(0, "source", "Google Books")

    data = pd.concat([ol, gb], ignore_index=True).fillna("")
    data.insert(0, "source_candidate_id", data["source"] + "::" + data["candidate_id"])

    output = Path("data/final/library&google data.csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(output, index=False, encoding="utf-8-sig")

    print("Open Library:", len(ol))
    print("Google Books:", len(gb))
    print("Total:", len(data))
    print("Saved:", output)

if __name__ == "__main__":
    main()