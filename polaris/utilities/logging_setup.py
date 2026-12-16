"""Structured logging for POLARIS.

Logs go to stderr and, when a run is active, to outputs/runs/<run_id>/run.log
so that every experiment leaves an auditable trace.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_CONFIGURED = False
_FMT = "%(asctime)s | %(levelname)-7s | %(name)-34s | %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


def configure_logging(level: int | str = "INFO", logfile: Path | None = None) -> None:
    global _CONFIGURED
    root = logging.getLogger("polaris")
    root.handlers.clear()
    root.setLevel(level)
    root.propagate = False

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(logging.Formatter(_FMT, _DATEFMT))
    root.addHandler(stream)

    if logfile is not None:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(logfile, encoding="utf-8")
        fh.setFormatter(logging.Formatter(_FMT, _DATEFMT))
        root.addHandler(fh)

    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    if not _CONFIGURED:
        configure_logging()
    if not name.startswith("polaris"):
        name = f"polaris.{name}"
    return logging.getLogger(name)
