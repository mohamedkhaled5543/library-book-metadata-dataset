
"""One-command offline pipeline.

Run every stage:
    python -m src.pipeline

List available stages:
    python -m src.pipeline --list

Run one stage:
    python -m src.pipeline --stage cleaning

Run one stage and all following stages:
    python -m src.pipeline --from-stage cleaning

Exit code 0 = every executed stage completed successfully.
"""

import argparse
import hashlib
import logging
import subprocess
import sys
import time

import pandas as pd

from src.logging_setup import setup_logging
from src.settings import ROOT, load_config


log = logging.getLogger("pipeline")


STAGES = [
    ("scraper", "MIT scraper (cache only)",
     "src.mit_collection.scraper", ["--offline"]),

    ("parser", "MIT citation parser",
     "src.mit_collection.parser", []),

    ("query_plan", "API query plan",
     "src.api_collection.prepare_queries", []),

    ("open_library", "Open Library (cache only)",
     "src.api_collection.open_library", ["--offline"]),

    ("google_books", "Google Books (cache only)",
     "src.api_collection.google_books", ["--offline"]),

    ("cleaning", "Cleaning",
     "src.cleaning.run_cleaning", []),

    ("transformation", "Transformation",
     "src.transformation.run_transformation", ["--as-of", "{as_of}"]),

    ("integration", "Integration",
     "src.integration.run_integration", []),

    ("final", "Final tables",
     "src.publish_final", []),

    ("dictionary", "Data dictionary",
     "src.data_dictionary", []),

    ("validation", "Validation",
     "src.validate", []),

    ("fig_year", "Figure: publication year (final books)",
     "src.transformation.figures", ["--books", "{final}/books.csv"]),

    ("fig_language", "Figure: books by language (final books)",
     "src.api_collection.language_chart",
     ["--books", "{final}/books.csv", "--language-column", "language"]),

    ("fig_subjects", "Figure: top subjects",
     "src.subjects_figure", []),

    ("source_eval", "Source evaluation report",
     "src.api_collection.source_evaluation", []),

    ("api_issues", "API issues report",
     "src.api_collection.api_issues", []),

    ("viz_notes", "Visualization notes",
     "src.visualization_notes", []),

    ("readme", "README",
     "src.generate_report", []),
]


def run_module(label, module, *args):
    """Run a Python module and copy its output into the pipeline log."""

    cmd = [sys.executable, "-m", module, *args]

    log.info("START %s: %s", label, " ".join(cmd[1:]))

    t0 = time.time()

    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    for line in (proc.stdout + proc.stderr).splitlines():
        if line.strip():
            log.info("  | %s", line.rstrip())

    if proc.returncode != 0:
        log.error(
            "FAILED %s (exit code %d)",
            label,
            proc.returncode,
        )
        raise SystemExit(f"stage failed: {label}")

    log.info("DONE %s (%.1fs)", label, time.time() - t0)


def check_raw_hashes(cfg):
    """Verify that every raw file matches its SHA256 manifest entry."""

    manifest = pd.read_csv(
        ROOT / cfg["paths"]["raw_manifest"],
        dtype=str,
        encoding="utf-8-sig",
    )

    bad = [
        row["file"]
        for _, row in manifest.iterrows()
        if not (ROOT / row["file"]).exists()
        or hashlib.sha256(
            (ROOT / row["file"]).read_bytes()
        ).hexdigest() != row["sha256"]
    ]

    if bad:
        log.error("Raw files differ from manifest: %s", bad[:5])
        raise SystemExit("raw data does not match MANIFEST.csv")

    log.info(
        "raw check OK: %d files match their sha256",
        len(manifest),
    )


def main():
    parser = argparse.ArgumentParser(
        description="Offline pipeline (all stages by default)."
    )

    group = parser.add_mutually_exclusive_group()

    group.add_argument(
        "--stage",
        help="run only one stage (see --list)",
    )

    group.add_argument(
        "--from-stage",
        dest="from_stage",
        help="run this stage and every stage after it",
    )

    parser.add_argument(
        "--list",
        action="store_true",
        help="list available stages and exit",
    )

    args = parser.parse_args()

    names = [stage[0] for stage in STAGES]

    if args.list:
        print("\n".join(names))
        return

    for chosen in (args.stage, args.from_stage):
        if chosen and chosen not in names:
            raise SystemExit(
                f"unknown stage '{chosen}'. "
                f"Choose from: {', '.join(names)}"
            )

    cfg = load_config()

    setup_logging(cfg["paths"]["log_file"])

    log.info(
        "pipeline started (offline, as_of_utc_date=%s, stage=%s, from=%s)",
        cfg["as_of_utc_date"],
        args.stage or "all",
        args.from_stage or "-",
    )

    # Always verify raw files before executing any stage.
    check_raw_hashes(cfg)

    started = args.from_stage is None

    for name, label, module, extra in STAGES:

        if args.stage and name != args.stage:
            continue

        if args.from_stage and name == args.from_stage:
            started = True

        if not started:
            continue

        formatted_args = [
            arg.format(
                as_of=cfg["as_of_utc_date"],
                final=cfg["paths"]["final"],
            )
            for arg in extra
        ]

        run_module(label, module, *formatted_args)

    log.info("pipeline finished OK")


if __name__ == "__main__":
    main()
