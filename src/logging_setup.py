"""Logging with UTC timestamps, written to logs/pipeline.log and the console."""

import logging
import time

from src.settings import ROOT


class UTCFormatter(logging.Formatter):
    converter = time.gmtime


def setup_logging(log_file: str = "logs/pipeline.log") -> logging.Logger:
    path = ROOT / log_file
    path.parent.mkdir(parents=True, exist_ok=True)

    fmt = UTCFormatter(
        "%(asctime)s UTC | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S"
    )

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    for handler in (
        logging.FileHandler(path, mode="w", encoding="utf-8"),
        logging.StreamHandler()
    ):
        handler.setFormatter(fmt)
        root.addHandler(handler)

    return logging.getLogger("pipeline")