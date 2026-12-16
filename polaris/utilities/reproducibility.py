"""Reproducibility: seeding, hashing, environment capture, run manifests."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import numpy as np

import config
from .logging_setup import get_logger, configure_logging

log = get_logger("utilities.reproducibility")

_TRACKED_PACKAGES = (
    "numpy", "pandas", "scipy", "sklearn", "networkx", "xgboost", "lightgbm",
    "torch", "rasterio", "xarray", "rioxarray", "geopandas", "shapely",
    "pystac_client", "planetary_computer", "streamlit", "plotly", "pydeck",
    "folium", "mlflow", "pyarrow",
)


def seed_everything(seed: int | None = None) -> int:
    """Seed Python, NumPy and, if present, torch. Returns the seed used."""
    seed = config.RANDOM_SEED if seed is None else int(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed % (2**32 - 1))
    try:
        import torch  # noqa: PLC0415

        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        torch.use_deterministic_algorithms(True, warn_only=True)
    except Exception:
        pass
    return seed


def hash_object(obj: Any, length: int = 16) -> str:
    """Stable content hash of a JSON-serialisable object."""
    payload = json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:length]


def hash_file(path: Path, length: int = 16) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:length]


def _package_versions() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in _TRACKED_PACKAGES:
        try:
            mod = __import__(name)
            out[name] = getattr(mod, "__version__", "unknown")
        except Exception:
            out[name] = "not installed"
    return out


def _git_commit() -> str | None:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=config.ROOT, capture_output=True, text=True, timeout=5, check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip() or None
    except Exception:
        pass
    return None


def environment_fingerprint() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "packages": _package_versions(),
        "git_commit": _git_commit(),
        "polaris_version": _polaris_version(),
    }


def _polaris_version() -> str:
    try:
        import polaris  # noqa: PLC0415

        return polaris.__version__
    except Exception:
        return "unknown"


@dataclass
class RunManifest:
    """Everything needed to re-execute an experiment and get the same numbers."""

    run_id: str
    experiment_name: str
    region_key: str
    event_key: str
    seed: int = config.RANDOM_SEED
    started_at_utc: str = field(
        default_factory=lambda: _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    )
    finished_at_utc: str | None = None
    duration_s: float | None = None
    experiment_config: dict[str, Any] = field(default_factory=dict)
    runtime_config: dict[str, Any] = field(default_factory=config.runtime_summary)
    environment: dict[str, Any] = field(default_factory=environment_fingerprint)
    data_mode: str = config.DATA_MODE
    notes: list[str] = field(default_factory=list)
    artefacts: dict[str, str] = field(default_factory=dict)
    status: str = "running"

    @property
    def directory(self) -> Path:
        d = config.RUNS_DIR / self.run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def config_hash(self) -> str:
        return hash_object(
            {
                "experiment": self.experiment_config,
                "runtime": self.runtime_config,
                "region": self.region_key,
                "event": self.event_key,
                "seed": self.seed,
            }
        )

    def attach_logfile(self) -> None:
        configure_logging(logfile=self.directory / "run.log")

    def note(self, msg: str) -> None:
        log.info("[%s] %s", self.run_id, msg)
        self.notes.append(msg)

    def register_artefact(self, name: str, path: Path) -> None:
        self.artefacts[name] = str(Path(path).relative_to(config.ROOT)) if _under_root(path) else str(path)

    def finish(self, status: str = "complete") -> "RunManifest":
        self.status = status
        end = _dt.datetime.now(_dt.timezone.utc)
        self.finished_at_utc = end.isoformat(timespec="seconds")
        start = _dt.datetime.fromisoformat(self.started_at_utc)
        self.duration_s = round((end - start).total_seconds(), 2)
        return self

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["config_hash"] = self.config_hash
        return d

    def save(self) -> Path:
        path = self.directory / "manifest.json"
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> dict[str, Any]:
        return json.loads(Path(path).read_text(encoding="utf-8"))


def _under_root(path: Path) -> bool:
    try:
        Path(path).resolve().relative_to(config.ROOT.resolve())
        return True
    except Exception:
        return False


def new_run_id(prefix: str = "run") -> str:
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}_{stamp}"


def list_runs() -> list[dict[str, Any]]:
    """Discover completed runs for the Research Laboratory page."""
    runs: list[dict[str, Any]] = []
    if not config.RUNS_DIR.exists():
        return runs
    for d in sorted(config.RUNS_DIR.iterdir(), reverse=True):
        mf = d / "manifest.json"
        if mf.exists():
            try:
                runs.append(json.loads(mf.read_text(encoding="utf-8")))
            except Exception as exc:
                log.warning("unreadable manifest %s: %s", mf, exc)
    return runs
