"""Scenario management module: reproducible storm records and comparison."""
from __future__ import annotations

import datetime as dt
import threading
from collections import OrderedDict
from typing import Any

from engine import STRESS_BAND_DEFAULTS
from .cache import canonical_key

#: Targets carried through scenario comparison (the constant head is excluded).
COMPARE_TARGETS = (
    "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
    "median_effective_min", "p90_effective_min", "n_over_2h", "n_losing_access",
)


class ScenarioStore:
    """Bounded in-memory store of scenario records.

    A scenario record is the canonical lever settings, design-box band, sample
    size and seed plus the outputs they produced. Re-posting the same inputs
    yields the same id and the same outputs (the surrogate and the seeded
    sampler are deterministic), so any result KangriLAB shows can be
    reproduced from its record.
    """

    def __init__(self, engine: Any, snow: Any, maxsize: int = 64) -> None:
        self.engine = engine
        self.snow = snow
        self.maxsize = int(maxsize)
        self._records: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._lock = threading.Lock()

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
        return "scn-" + canonical_key(spec)[:12]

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
        with self._lock:
            self._records[sid] = record
            self._records.move_to_end(sid)
            while len(self._records) > self.maxsize:
                self._records.popitem(last=False)
        return record

    def _run(self, spec: dict[str, Any], sid: str, name: str | None) -> dict[str, Any]:
        outlook = self.snow.predict(spec["storm_params"], model=spec["model"])
        stress = self.snow.stress(
            spec["storm_params"], band=spec["band"], n=spec["n"], seed=spec["seed"], model=spec["model"],
        )
        return {
            "id": sid,
            "name": (name or "").strip()[:80] or f"Scenario {sid[-6:]}",
            "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "spec": spec,
            "outlook": {"prediction": outlook["prediction"], "model": outlook["model"], "params": outlook["params"]},
            "stress": stress,
            "reproduce": (
                "POST /v1/scenarios with the same storm_params, band, n, seed and model returns this id "
                "and identical outputs."
            ),
        }

    def get(self, scenario_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._records.get(scenario_id)
            if rec is not None:
                self._records.move_to_end(scenario_id)
                return rec
        return None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            recs = list(self._records.values())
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
            rec = self.get(str(item["scenario_id"]))
            if rec is None:
                raise KeyError(f"Unknown scenario id: {item['scenario_id']}")
            return rec["outlook"]["prediction"], rec["outlook"]["params"], rec["id"]
        spec = self.canonical(
            item.get("storm_params"), item.get("band"),
            item.get("n", 800), item.get("seed", 7), item.get("model"),
        )
        out = self.snow.predict(spec["storm_params"], model=spec["model"])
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
                "Deltas are b minus a on the surrogate's outlook heads, from the same fitted model. "
                "Not a forecast and not a significance test."
            ),
        }
