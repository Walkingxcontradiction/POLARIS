"""Build the validation table and reference points from the bundled forecast.

Run from the repository root (needs the parent POLARIS repo, like
``build_artifacts.py``):

    python backend/build_reference_data.py

Outputs, all written into ``backend/artifacts``:

``validation_table.json``
    The 131 full road-network runs the shipped surrogate was fitted to
    (120 Latin-hypercube lever settings at seed 7 plus the baseline and the
    ten one-lever box corners), recomputed here from the **bundled** forecast
    snapshot ``artifacts/forecast.json`` — never from a live fetch, whose
    values would drift. Each row holds the five lever inputs and the eight
    road-network targets. Targets are model outputs, not observations.

``settlements.json``
    The mapped settlements and health facilities the road-network model
    routes from/to, with positions copied from the cached OSM bundle.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import geoff_config as gcfg  # noqa: E402
from geoff.scenarios.lab import (  # noqa: E402
    FEATURES, PARAM_SPECS, TARGETS, LabParams, _run_once, _sample_params,
)
from geoff.sources.infrastructure import fetch_infrastructure  # noqa: E402
from geoff.sources.terrain import fetch_terrain  # noqa: E402

from backend.build_artifacts import AREA_KEY, build_graph  # noqa: E402

OUT = Path(__file__).resolve().parent / "artifacts"


class BundledSeries:
    """The forecast snapshot bundled in ``artifacts/forecast.json``.

    Only the attributes the forecast physics reads are provided. Building the
    series from the artifact (not a fetch) is what makes the table stable.
    """

    def __init__(self, payload: dict) -> None:
        self.times = list(payload["times"])
        self.variables = {k: np.asarray(v, dtype=float) for k, v in payload["variables"].items()}
        self.label = payload.get("label", "")
        self.fingerprint = payload.get("fingerprint")
        self.requested_elevation_m = payload.get("requested_elevation_m")
        self.model_elevation_m = payload.get("model_elevation_m")
        self.is_stale = bool(payload.get("is_stale", False))
        self.retrieved_at_utc = payload.get("retrieved_at_utc")

    @property
    def n_hours(self) -> int:
        return len(self.times)

    def var(self, name: str) -> np.ndarray:
        if name in self.variables:
            return self.variables[name]
        return np.full(self.n_hours, np.nan, dtype=float)


def main() -> None:
    t0 = time.time()
    area = gcfg.STUDY_AREAS[AREA_KEY]
    bundle = fetch_infrastructure(AREA_KEY)
    terrain = fetch_terrain(AREA_KEY)
    if isinstance(terrain, tuple):
        terrain = terrain[0]
    if bundle is None or terrain is None:
        sys.exit("Gulmarg infrastructure/terrain cache is missing")
    g, facilities, layers = build_graph(area, bundle, terrain)
    settlements = [p for p in layers.points if p["kind"] == "settlement"]
    health = [p for p in layers.points if p["kind"] in ("hospital", "clinic")]

    forecast = json.loads((OUT / "forecast.json").read_text(encoding="utf-8"))
    series = BundledSeries(forecast)
    ctx = {
        "area": area.key,
        "forecast_fingerprint": forecast.get("fingerprint"),
        "forecast_period": forecast.get("period"),
        "forecast_provider": forecast.get("provider"),
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "seed": 7,
        "n_samples": 120,
        "design": "Latin hypercube over the five Storm Lab levers plus baseline and ten one-lever box corners",
        "samples_attempted": 0,
        "samples_skipped": 0,
        "features": list(FEATURES),
        "targets": list(TARGETS),
        "param_specs": PARAM_SPECS,
        "note": (
            "Targets are outputs of the full road-network model (forecast downscaling, snowfall "
            "phase and multi-source road routing over mapped settlements and health facilities), "
            "not observations. This table is the surrogate's training design."
        ),
    }

    pts = _sample_params(120, seed=7)
    ctx["samples_attempted"] = len(pts)
    rows = []
    for i, p in enumerate(pts):
        try:
            s = _run_once(series, p, g["net"], settlements, health,
                          valley_elevation_m=float(area.reference_elevation_m))
        except Exception as exc:  # one bad corner must not lose the set
            ctx["samples_skipped"] += 1
            print(f"skip {i}: {exc}")
            continue
        rows.append({"x": [round(float(getattr(p, f)), 6) for f in FEATURES],
                     "y": {k: round(float(s[k]), 5) for k in TARGETS}})
        if i % 20 == 0:
            print(f"{i + 1}/{len(pts)} runs  ({time.time() - t0:.0f}s)")

    payload = {
        **ctx,
        "n_rows": len(rows),
        "rows": rows,
        "baseline": {"x": [round(float(v), 6) for v in LabParams().as_vector()],
                     "y": rows[0]["y"] if rows else None},
        "elapsed_s": round(time.time() - t0, 1),
    }
    (OUT / "validation_table.json").write_text(json.dumps(payload), encoding="utf-8")
    print(f"validation_table.json: {len(rows)} rows, {payload['elapsed_s']}s")

    ref = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": "OpenStreetMap via the cached Gulmarg bundle (unverified records)",
        "reference_elevation_m": float(area.reference_elevation_m),
        "settlements": [
            {"name": s.get("name") or "unnamed", "lon": round(float(s["position"][0]), 6),
             "lat": round(float(s["position"][1]), 6), "elevation_m": s.get("elevation_m")}
            for s in settlements
        ],
        "health_facilities": [
            {"name": f.get("name") or "unnamed", "kind": f.get("kind"),
             "lon": round(float(f["position"][0]), 6), "lat": round(float(f["position"][1]), 6)}
            for f in health
        ],
    }
    (OUT / "settlements.json").write_text(json.dumps(ref), encoding="utf-8")
    print(f"settlements.json: {len(ref['settlements'])} settlements, {len(ref['health_facilities'])} health facilities")


if __name__ == "__main__":
    main()
