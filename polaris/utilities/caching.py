"""Disk caching for expensive acquisition and preprocessing operations.

Keys are content hashes of the call signature, so a cache hit is only possible
when the inputs are byte-identical. Cached payloads record the POLARIS version
that wrote them and are ignored across version changes.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import shutil
import time
from functools import wraps
from pathlib import Path
from typing import Any, Callable

import config
from .logging_setup import get_logger

log = get_logger("utilities.caching")
_CACHE_FORMAT_VERSION = 2


def _stable_repr(obj: Any) -> str:
    """Deterministic string for hashing arbitrary call arguments."""
    try:
        return json.dumps(obj, sort_keys=True, default=str)
    except TypeError:
        return repr(obj)


def cache_key(namespace: str, *args: Any, **kwargs: Any) -> str:
    payload = _stable_repr({"a": args, "k": kwargs})
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"{namespace}__{digest}"


def cache_path(key: str) -> Path:
    return config.CACHE_DIR / f"{key}.pkl"


def disk_cache(namespace: str, enabled: bool = True) -> Callable:
    """Memoise a function's return value on disk.

    The wrapped function gains a ``force_refresh`` keyword that bypasses any
    existing entry, which matters for acquisition code where the operator may
    want to re-hit a live provider.
    """

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args: Any, force_refresh: bool = False, **kwargs: Any):
            if not enabled:
                return fn(*args, **kwargs)
            key = cache_key(namespace, *args, **kwargs)
            path = cache_path(key)
            if path.exists() and not force_refresh:
                try:
                    with path.open("rb") as fh:
                        blob = pickle.load(fh)
                    if blob.get("format") == _CACHE_FORMAT_VERSION:
                        log.debug("cache hit %s", key)
                        return blob["value"]
                    log.info("cache format mismatch, recomputing %s", key)
                except Exception as exc:  # corrupt entry must never be fatal
                    log.warning("cache read failed for %s (%s); recomputing", key, exc)
            value = fn(*args, **kwargs)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                with tmp.open("wb") as fh:
                    pickle.dump(
                        {
                            "format": _CACHE_FORMAT_VERSION,
                            "namespace": namespace,
                            "written_at": time.time(),
                            "value": value,
                        },
                        fh,
                        protocol=pickle.HIGHEST_PROTOCOL,
                    )
                tmp.replace(path)
            except Exception as exc:
                log.warning("cache write failed for %s (%s)", key, exc)
            return value

        wrapper.__polaris_cache_namespace__ = namespace  # type: ignore[attr-defined]
        return wrapper

    return decorator


def clear_cache(namespace: str | None = None) -> int:
    """Delete cache entries. Returns the number of files removed."""
    if not config.CACHE_DIR.exists():
        return 0
    removed = 0
    for p in config.CACHE_DIR.glob("*.pkl"):
        if namespace is None or p.name.startswith(f"{namespace}__"):
            p.unlink(missing_ok=True)
            removed += 1
    return removed


def cache_stats() -> dict[str, Any]:
    if not config.CACHE_DIR.exists():
        return {"n_entries": 0, "total_mb": 0.0, "namespaces": {}}
    entries = list(config.CACHE_DIR.glob("*.pkl"))
    namespaces: dict[str, int] = {}
    total = 0
    for p in entries:
        total += p.stat().st_size
        ns = p.name.split("__", 1)[0]
        namespaces[ns] = namespaces.get(ns, 0) + 1
    return {
        "n_entries": len(entries),
        "total_mb": round(total / 1e6, 2),
        "namespaces": namespaces,
        "path": str(config.CACHE_DIR),
    }


def cache_dir_size_mb() -> float:
    return cache_stats()["total_mb"]


def nuke_cache_dir() -> None:
    if config.CACHE_DIR.exists():
        shutil.rmtree(config.CACHE_DIR)
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
