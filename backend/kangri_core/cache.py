"""Small in-process TTL + LRU cache for deterministic Core computations.

KangriNAV and KangriLAB both hit the same deterministic endpoints with the same
inputs (e.g. every citizen loads /v1/situation; every LAB page load asks for the
same stress design while dragging stops). Caching the computed JSON keyed by
the canonical request (never by anything user-identifying) cuts duplicate work
within a warm server instance. Purely an optimisation: a miss recomputes.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from typing import Any


def canonical_key(parts: Any) -> str:
    """Stable hash of JSON-serialisable request parts."""
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:40]


class TTLCache:
    def __init__(self, maxsize: int = 96, ttl_s: float = 300.0) -> None:
        self.maxsize = int(maxsize)
        self.ttl_s = float(ttl_s)
        self._data: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> tuple[bool, Any]:
        now = time.monotonic()
        with self._lock:
            item = self._data.get(key)
            if item is None or now - item[0] > self.ttl_s:
                if item is not None:
                    self._data.pop(key, None)
                self.misses += 1
                return False, None
            self._data.move_to_end(key)
            self.hits += 1
            return True, item[1]

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"entries": len(self._data), "maxsize": self.maxsize, "hits": self.hits, "misses": self.misses}
