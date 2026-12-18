"""Scenario management module: reproducible storm records and comparison.

A scenario record stores the canonical lever settings, design-box band, sample
size and seed plus the outputs they produced. Re-posting the same inputs yields
the same id and the same outputs (the models and the seeded sampler are
deterministic), so any result KangriLAB shows can be reproduced from its record.

Persistence, stated plainly
---------------------------
Two layers exist and are labelled separately in every response:

* ``instance`` - the in-memory record of the serverless instance that created
  it. A cold instance does not have it.
* ``durable_kv`` - an optional Upstash/Vercel-KV compatible REST store configured
  with ``KANGRI_STORE_URL`` + ``KANGRI_STORE_TOKEN`` (or the standard
  ``KV_REST_API_URL`` / ``KV_REST_API_TOKEN`` variables). When configured,
  records survive cold starts and are read back from the store.

If no durable store is configured, a cold instance can still rebuild the same
record from the id: the id is a compressed encoding of the canonical spec
(``scn-`` + base64url(zlib(spec))). That is deterministic **recomputation**, not
persistent storage: the record's custom name and original creation time are not
recoverable and the response says so with ``retrieval: "recomputed_from_id"``.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import threading
import urllib.request
import zlib
from collections import OrderedDict
from typing import Any

from engine import STRESS_BAND_DEFAULTS
from .cache import canonical_key

#: The constant output head: pruned from every stored scenario payload so a
#: scenario response never carries it (same rule as KangriCore._prune_hidden).
_HIDDEN_KEY = "n_over_4h"


def _prune_hidden(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _prune_hidden(v) for k, v in obj.items() if k != _HIDDEN_KEY}
    if isinstance(obj, list):
        return [_prune_hidden(v) for v in obj]
    return obj


#: Targets carried through scenario comparison (the constant head is excluded).
COMPARE_TARGETS = (
    "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
    "median_effective_min", "p90_effective_min", "n_over_2h", "n_losing_access",
)


class DurableKV:
    """Minimal Upstash-Redis-REST-compatible key/value client.

    Enabled only when both a URL and a token are present in the environment.
    Any network or protocol error is recorded and the store degrades to the
    in-memory layer rather than failing the request.
    """

    def __init__(self) -> None:
        self.url = (os.environ.get("KANGRI_STORE_URL") or os.environ.get("KV_REST_API_URL") or "").rstrip("/")
        self.token = os.environ.get("KANGRI_STORE_TOKEN") or os.environ.get("KV_REST_API_TOKEN") or ""
        self.last_error: str | None = None
        self._degraded = False

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token)

    @property
    def healthy(self) -> bool:
        return self.configured and not self._degraded

    def _cmd(self, *args: Any) -> Any:
        if not self.configured:
            raise RuntimeError("durable store is not configured")
        req = urllib.request.Request(
            self.url,
            data=json.dumps(list(args)).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8") or "{}")
        except Exception as exc:  # noqa: BLE001 - network failures must degrade, not crash
            self._degraded = True
            self.last_error = f"{type(exc).__name__}: {exc}"
            raise
        if isinstance(data, dict) and data.get("error"):
            self._degraded = True
            self.last_error = str(data["error"])
            raise RuntimeError(self.last_error)
        return data.get("result") if isinstance(data, dict) else data

    def set(self, key: str, value: str) -> None:
        self._cmd("SET", key, value)

    def get(self, key: str) -> str | None:
        res = self._cmd("GET", key)
        return res if isinstance(res, str) else None

    def sadd(self, key: str, member: str) -> None:
        self._cmd("SADD", key, member)

    def smembers(self, key: str) -> list[str]:
        res = self._cmd("SMEMBERS", key)
        if isinstance(res, list):
            return [str(x) for x in res]
        return []


class ScenarioStore:
    """Reproducible scenario records with an in-memory layer and optional durable KV."""

    INDEX_KEY = "kangri:scenario:index"
    PREFIX = "kangri:scenario:"

    def __init__(self, engine: Any, snow: Any, maxsize: int = 64, kv: DurableKV | None = None) -> None:
        self.engine = engine
        self.snow = snow
        self.maxsize = int(maxsize)
        self._records: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self.kv = kv if kv is not None else DurableKV()

    # ---- persistence status -----------------------------------------------
    def persistence(self) -> dict[str, Any]:
        durable = self.kv.healthy
        return {
            "backend": "durable_kv" if durable else "instance",
            "durable": durable,
            "configured": self.kv.configured,
            "degraded": bool(self.kv.configured and self._degraded()),
            "error": self.kv.last_error,
            "note": (
                "Records are stored in the configured durable key/value store and survive cold starts."
                if durable else (
                    "No durable store is configured: records live in this serverless instance's memory. "
                    "A cold instance can still rebuild a record from its id (deterministic recomputation, "
                    "labelled recomputed_from_id); a custom name and original timestamp are not recoverable."
                )
            ),
        }

    def _degraded(self) -> bool:
        return bool(self.kv.last_error)

    # ---- canonical spec -------------------------------------------------
    def canonical(
        self,
        storm_params: dict[str, Any] | None = None,
        band: dict[str, Any] | None = None,
        n: int = 800,
        seed: int = 7,
        model: str | None = None,
    ) -> dict[str, Any]:
        s = self.engine.surrogate
        if s is None:
            raise LookupError("No surrogate model artifact is loaded.")
        params = self.engine._surrogate_params(storm_params)
        b: dict[str, float] = {}
        want = dict(STRESS_BAND_DEFAULTS)
        for k, v in (band or {}).items():
            if k in want:
                try:
                    want[k] = max(0.0, float(v))
                except (TypeError, ValueError):
                    pass
        for f in s["features"]:
            spec = s["param_specs"][f]
            smin, smax = float(spec["min"]), float(spec["max"])
            b[f] = round(min(want[f], max(0.0, smax - smin)), 4)
        name = model if model in s["candidates"] else s["family"]
        return {
            "storm_params": {f: round(float(params[f]), 4) for f in s["features"]},
            "band": b,
            "n": int(max(200, min(20000, int(n)))),
            "seed": int(seed),
            "model": name,
        }

    @staticmethod
    def scenario_id(spec: dict[str, Any]) -> str:
        """Deterministic, self-describing id: ``scn-`` + base64url(zlib(canonical spec))."""
        raw = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
        enc = base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii").rstrip("=")
        return "scn-" + enc

    @staticmethod
    def spec_from_id(scenario_id: str) -> dict[str, Any] | None:
        """Decode a self-describing id back to its canonical spec (or None)."""
        if not isinstance(scenario_id, str) or not scenario_id.startswith("scn-"):
            return None
        body = scenario_id[4:]
        if not body or len(body) > 4096:
            return None
        try:
            pad = "=" * (-len(body) % 4)
            raw = zlib.decompress(base64.urlsafe_b64decode(body + pad))
            spec = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001 - malformed ids are simply unknown
            return None
        if not isinstance(spec, dict):
            return None
        for key in ("storm_params", "band", "n", "seed", "model"):
            if key not in spec:
                return None
        return spec

    # ---- durable helpers --------------------------------------------------
    def _durable_put(self, record: dict[str, Any]) -> bool:
        if not self.kv.healthy:
            return False
        try:
            self.kv.set(self.PREFIX + record["id"], json.dumps(record))
            self.kv.sadd(self.INDEX_KEY, record["id"])
            return True
        except Exception:  # noqa: BLE001 - degraded mode recorded by the client
            return False

    def _durable_get(self, sid: str) -> dict[str, Any] | None:
        if not self.kv.healthy:
            return None
        try:
            raw = self.kv.get(self.PREFIX + sid)
        except Exception:  # noqa: BLE001
            return None
        if not raw:
            return None
        try:
            rec = json.loads(raw)
        except Exception:  # noqa: BLE001
            return None
        return rec if isinstance(rec, dict) and rec.get("id") == sid else None

    # ---- create / read --------------------------------------------------
    def create(
        self,
        storm_params: dict[str, Any] | None = None,
        name: str | None = None,
        band: dict[str, Any] | None = None,
        n: int = 800,
        seed: int = 7,
        model: str | None = None,
    ) -> dict[str, Any]:
        spec = self.canonical(storm_params, band, n, seed, model)
        sid = self.scenario_id(spec)
        record = self._run(spec, sid, name)
        stored_durable = self._durable_put(record)
        record["persistence"] = {
            "backend": "durable_kv" if stored_durable else "instance",
            "durable": stored_durable,
            "retrieval": "computed",
            "storage": "durable_kv" if stored_durable else "instance_memory",
        }
        with self._lock:
            self._records[sid] = record
            self._records.move_to_end(sid)
            while len(self._records) > self.maxsize:
                self._records.popitem(last=False)
        return record

    def _run(self, spec: dict[str, Any], sid: str, name: str | None) -> dict[str, Any]:
        outlook = _prune_hidden(self.snow.outlook(spec["storm_params"], model=spec["model"]))
        stress = _prune_hidden(self.snow.stress(
            spec["storm_params"], band=spec["band"], n=spec["n"], seed=spec["seed"], model=spec["model"],
        ))
        return {
            "id": sid,
            "name": (name or "").strip()[:80] or f"Scenario {sid[-6:]}",
            "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "spec": spec,
            "outlook": {
                "prediction": outlook["prediction"],
                "model": outlook["model"],
                "params": outlook["params"],
                "method": outlook.get("method"),
                "method_label": outlook.get("method_label"),
                "fallback": outlook.get("fallback"),
                "surrogate": outlook.get("surrogate"),
                "comparison": outlook.get("comparison"),
            },
            "stress": stress,
            "reproduce": (
                "POST /v1/scenarios with the same storm_params, band, n, seed and model returns this id "
                "and identical outputs. The id also encodes this canonical spec, so GET /v1/scenarios/{id} "
                "rebuilds the record even on a cold instance (labelled recomputed_from_id)."
            ),
        }

    def get(self, scenario_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._records.get(scenario_id)
            if rec is not None:
                self._records.move_to_end(scenario_id)
                out = dict(rec)
                out["persistence"] = {
                    **(out.get("persistence") or {}),
                    "retrieval": "instance_memory",
                }
                return out
        rec = self._durable_get(scenario_id)
        if rec is not None:
            rec["persistence"] = {
                "backend": "durable_kv", "durable": True,
                "retrieval": "durable_store", "storage": "durable_kv",
            }
            with self._lock:
                self._records[scenario_id] = rec
                self._records.move_to_end(scenario_id)
                while len(self._records) > self.maxsize:
                    self._records.popitem(last=False)
            return dict(rec)
        spec = self.spec_from_id(scenario_id)
        if spec is None:
            return None
        try:
            rec = self._run(spec, scenario_id, None)
        except Exception:  # noqa: BLE001 - invalid encoded specs are simply unknown
            return None
        rec["persistence"] = {
            "backend": "instance",
            "durable": False,
            "retrieval": "recomputed_from_id",
            "storage": "none",
            "note": (
                "This record was not found in memory or a durable store. It was rebuilt deterministically "
                "from the canonical spec encoded in its id; a custom name and original creation time are "
                "not recoverable. This is recomputation, not persistent storage."
            ),
        }
        rec["recomputed_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        return rec

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            recs = list(self._records.values())
        ids = [r["id"] for r in recs]
        if self.kv.healthy:
            try:
                for sid in self.kv.smembers(self.INDEX_KEY):
                    if sid not in ids and self.spec_from_id(sid) is not None:
                        rec = self._durable_get(sid)
                        if rec is not None:
                            recs.append(rec)
                            ids.append(sid)
            except Exception:  # noqa: BLE001 - listing never fails the request
                pass
        out = []
        for r in recs:
            pred = r["outlook"]["prediction"]
            rel = (r["stress"].get("reliability") or {}).get("states") or []
            out.append({
                "id": r["id"], "name": r["name"], "created_at_utc": r["created_at_utc"],
                "spec": r["spec"],
                "prediction": {k: pred.get(k) for k in COMPARE_TARGETS if k in pred},
                "reliability": [
                    {"id": s["id"], "p_fail": s["p_fail"], "beta": s["beta"]} for s in rel
                ],
            })
        return out

    # ---- compare --------------------------------------------------------
    def _outlook_for(self, item: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
        """Resolve one side of a comparison: a stored scenario id or a spec."""
        if isinstance(item, str):
            item = {"scenario_id": item}
        if not isinstance(item, dict):
            item = {}
        if item.get("scenario_id"):
            sid = str(item["scenario_id"])
            rec = self.get(sid)
            if rec is None:
                raise KeyError(f"Unknown scenario id: {item['scenario_id']}")
            return rec["outlook"]["prediction"], rec["outlook"]["params"], rec["id"]
        spec = self.canonical(
            item.get("storm_params"), item.get("band"),
            item.get("n", 800), item.get("seed", 7), item.get("model"),
        )
        out = self.snow.outlook(spec["storm_params"], model=spec["model"])
        return out["prediction"], out["params"], self.scenario_id(spec)

    def compare(self, a: dict[str, Any] | str, b: dict[str, Any] | str) -> dict[str, Any]:
        pa, pra, ida = self._outlook_for(a)
        pb, prb, idb = self._outlook_for(b)
        targets: dict[str, Any] = {}
        for k in COMPARE_TARGETS:
            if k not in pa and k not in pb:
                continue
            va, vb = pa.get(k), pb.get(k)
            delta = pct = None
            try:
                delta = round(float(vb) - float(va), 2)
                if abs(float(va)) > 1e-9:
                    pct = round(100.0 * (float(vb) - float(va)) / abs(float(va)), 1)
            except (TypeError, ValueError):
                pass
            targets[k] = {"a": va, "b": vb, "delta": delta, "pct": pct}
        return {
            "available": True,
            "a": {"id": ida, "params": pra},
            "b": {"id": idb, "params": prb},
            "targets": targets,
            "note": (
                "Deltas are b minus a on the valley-wide outlook heads from the full road-network model "
                "(surrogate fallback labelled if used). Not a forecast and not a significance test."
            ),
        }
