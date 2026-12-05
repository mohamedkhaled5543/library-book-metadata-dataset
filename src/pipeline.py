"""One-command offline pipeline:  python -m src.pipeline

Runs every stage from the saved raw data (no downloads), then validates and draws the figures.
Exit code 0 = every stage ran and every validation check passed.
"""
import hashlib
import logging
import subprocess
import sys
import time

import pandas as pd

from src.logging_setup import setup_logging
from src.settings import ROOT, load_config

log = logging.getLogger("pipeline")


def run_module(label, module, *args):
    """Run `python -m module args` and copy its output into the pipeline log."""
    cmd = [sys.executable, "-m", module, *args]
    log.info("START %s: %s", label, " ".join(cmd[1:]))
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stdout + proc.stderr).splitlines():
        if line.strip():
            log.info("  | %s", line.rstrip())
    if proc.returncode != 0:
        log.error("FAILED %s (exit code %d)", label, proc.returncode)
        raise SystemExit(f"stage failed: {label}")
    log.info("DONE  %s (%.1fs)", label, time.time() - t0)


def check_raw_hashes(cfg):
    """Raw is sacred: every file in the manifest must still match its sha256."""
    manifest = pd.read_csv(ROOT / cfg["paths"]["raw_manifest"], dtype=str, encoding="utf-8-sig")
    bad = [r["file"] for _, r in manifest.iterrows()
           if not (ROOT / r["file"]).exists()
           or hashlib.sha256((ROOT / r["file"]).read_bytes()).hexdigest() != r["sha256"]]
    if bad:
        log.error("raw files differ from the manifest: %s", bad[:5])
        raise SystemExit("raw data does not match MANIFEST.csv")
    log.info("raw check OK: %d files match their sha256", len(manifest))


def main():
    cfg = load_config()
    setup_logging(cfg["paths"]["log_file"])
    log.info("pipeline started (offline, as_of_utc_date=%s)", cfg["as_of_utc_date"])

    check_raw_hashes(cfg)

    # 1-2 Collection from the saved raw data (cached pages / cached API responses only)
    run_module("MIT scraper (cache only)", "src.mit_collection.scraper", "--offline")
    run_module("MIT citation parser", "src.mit_collection.parser")
    run_module("API query plan", "src.api_collection.prepare_queries")
    run_module("Open Library (cache only)", "src.api_collection.open_library", "--offline")
    run_module("Google Books (cache only)", "src.api_collection.google_books", "--offline")

    # 3-5 Cleaning, transformation, integration
    run_module("Cleaning", "src.cleaning.run_cleaning")
    run_module("Transformation", "src.transformation.run_transformation", "--as-of", cfg["as_of_utc_date"])
    run_module("Integration", "src.integration.run_integration")

    # 6 Publish the final tables, build the data dictionary, then validate
    run_module("Final tables", "src.publish_final")
    run_module("Data dictionary", "src.data_dictionary")
    run_module("Validation", "src.validate")

    # 7 Figures and reports
    run_module("Figure: publication year (final books)", "src.transformation.figures",
               "--books", f"{cfg['paths']['final']}/books.csv")
    run_module("Figure: books by language", "src.api_collection.language_chart")
    run_module("Figure: top subjects", "src.subjects_figure")
    run_module("Source evaluation report", "src.api_collection.source_evaluation")
    run_module("API issues report", "src.api_collection.api_issues")
    run_module("Visualization notes", "src.visualization_notes")
    run_module("README", "src.generate_report")
    log.info("pipeline finished OK")

if __name__ == "__main__":
    main()
