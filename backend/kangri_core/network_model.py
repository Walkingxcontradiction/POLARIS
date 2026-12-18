"""Full road-network valley run (no surrogate).

This is the model the surrogate was fitted to approximate. For a lever-designed
storm it:

1. modifies the bundled forecast snapshot with the five Storm Lab levers,
2. downscales it over elevation bands and partitions precipitation phase
   (vendored forecast physics),
3. reads the fresh-snow load at the reference elevation band,
4. converts that load into per-road-class speed factors and closures using the
   same ``Condition.from_snow`` rule as ``/v1/simulate``,
5. runs a multi-source Dijkstra from every mapped health facility over the
   drivable road graph (edge weights: vehicle time where open, walking pace
   over snow where a class is closed), and
6. reads effective travel time and vehicle reachability for each mapped
   settlement.

Every number is a model output under stated assumptions; none is an
observation, a live road condition or a weather forecast.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse.csgraph import dijkstra as cs_dijkstra

from . import forecast_physics

#: Snap tolerance for settlements, metres (same limit /simulate uses for pins).
SNAP_LIMIT_M = 1500.0


def load_reference(artifacts_dir: Path) -> dict[str, Any] | None:
    p = Path(artifacts_dir) / "settlements.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _multi_source(engine: Any, mat: Any, sources: list[int]) -> np.ndarray:
    """Minimum travel time from any facility node to every node."""
    out = cs_dijkstra(mat, directed=False, indices=sources, min_only=True)
    return np.asarray(out, dtype=float)


def valley_run(
    engine: Any,
    storm_params: dict[str, Any] | None,
    *,
    has_chains: bool = False,
) -> dict[str, Any]:
    """Run the full graph-based valley accessibility model for one storm."""
    t0 = time.perf_counter()
    ref = load_reference(engine.dir)
    forecast = getattr(engine, "forecast_series", None)
    if ref is None:
        return {"available": False, "reason": "Settlement reference data is not bundled with this backend."}
    if not forecast or not forecast.get("times") or not forecast.get("variables"):
        return {"available": False, "reason": "No bundled forecast snapshot to drive the snowfall model."}

    params = engine._surrogate_params(storm_params)
    series = forecast_physics.BundledSeries(forecast)
    snow = forecast_physics.storm_snowfall(series, params, float(engine.ref_elev))
    loading = float(snow["loading_snow_cm"])
    snowing = loading >= 1.0
    cond = engine.condition(loading, has_chains, snowing)

    facilities = [h for h in engine.hubs if str(h.get("group")) == "health" and engine.drivable_mask[int(h["drivable_node"])]]
    sources = sorted({int(h["drivable_node"]) for h in facilities})
    if not sources:
        return {"available": False, "reason": "No mapped health facility is on the drivable road graph."}

    w_veh = engine._weights(engine._drv_struct, cond=cond, mode="vehicle")
    w_eff = engine._weights(engine._drv_struct, cond=cond, mode="effective")
    t_route = time.perf_counter()
    dist_veh = _multi_source(engine, w_veh, sources)
    dist_eff = _multi_source(engine, w_eff, sources)
    route_s = time.perf_counter() - t_route

    places = []
    eff_times: list[float] = []
    losing = 0
    for s in ref.get("settlements", []):
        lon, lat = float(s["lon"]), float(s["lat"])
        node, snap = engine._nearest(lon, lat, engine.drivable_mask)
        t_eff = float(dist_eff[node]) if snap <= SNAP_LIMIT_M else float("inf")
        t_veh = float(dist_veh[node]) if snap <= SNAP_LIMIT_M else float("inf")
        if not math.isfinite(t_eff):
            status = "no drivable route to a health facility in these conditions"
        elif not math.isfinite(t_veh):
            status = "vehicle access lost; reachable on foot or over snow"
        else:
            status = "vehicle route open"
        vehicle_reachable = math.isfinite(t_veh)
        if not vehicle_reachable:
            losing += 1
        if math.isfinite(t_eff):
            eff_times.append(t_eff)
        places.append({
            "name": s.get("name"),
            "lon": round(lon, 6), "lat": round(lat, 6),
            "elevation_m": s.get("elevation_m"),
            "effective_min": round(t_eff, 2) if math.isfinite(t_eff) else None,
            "vehicle_reachable": vehicle_reachable,
            "snap_m": round(snap, 1),
            "status": status,
        })

    arr = np.asarray(eff_times, dtype=float)
    n = len(places)
    # ---- segment-level summary (edge counts and closed length by class) ----
    drv_e = engine.drv_e
    closed_by_class: dict[str, dict[str, Any]] = {}
    for c in engine.cls_names:
        closed_by_class[c] = {"open_edges": 0, "closed_edges": 0, "closed_length_km": 0.0, "factor": round(float(cond.factor_for(c)), 2)}
    for e in drv_e:
        c = engine.cls[e]
        rec = closed_by_class[c]
        if cond.factor_for(c) <= 0:
            rec["closed_edges"] += 1
            rec["closed_length_km"] += float(engine.length[e]) / 1000.0
        else:
            rec["open_edges"] += 1
    for rec in closed_by_class.values():
        rec["closed_length_km"] = round(rec["closed_length_km"], 1)

    return {
        "available": True,
        "method": "road_network",
        "method_label": "Full road-network run over mapped settlements and health facilities (no surrogate)",
        "model": "kangrinav-graph-conditions",
        "params": params,
        "has_chains": bool(has_chains),
        "snow_basis": {
            "source": "bundled forecast snapshot, modified by the five lever settings",
            "forecast_fingerprint": forecast.get("fingerprint"),
            "forecast_period": forecast.get("period"),
            "meaning": "fresh snow in the heaviest 24 h at the reference elevation band",
            "band_elevation_m": snow["band_elevation_m"],
            "reference_elevation_m": float(engine.ref_elev),
            "snowfall_method": snow["method"],
        },
        "prediction": {
            "loading_snow_cm": round(loading, 2),
            "valley_snow_cm": round(float(snow["valley_snow_cm"]), 2),
            "valley_rain_mm": round(float(snow["valley_rain_mm"]), 2),
            "median_effective_min": round(float(np.median(arr)), 2) if arr.size else 0.0,
            "p90_effective_min": round(float(np.percentile(arr, 90)), 2) if arr.size else 0.0,
            "n_over_2h": int((arr > 120).sum()) if arr.size else 0,
            "n_losing_access": int(losing),
            "n_settlements": n,
            "n_reachable_effective": int(arr.size),
            "n_facilities": len(sources),
        },
        "regime": cond.name,
        "road_classes": [
            {"class": c, "label": c.replace("_", " "), **rec}
            for c, rec in sorted(closed_by_class.items(), key=lambda kv: (-kv[1]["closed_edges"], kv[0]))
            if rec["open_edges"] or rec["closed_edges"]
        ],
        "places": places,
        "execution": {
            "routing_ms": round(route_s * 1000.0, 1),
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "nodes": int(engine.n_nodes),
            "drivable_edges": int(engine.drv_e.size),
            "algorithm": "multi-source Dijkstra (scipy csgraph, min_only) from health-facility nodes over the drivable graph",
            "edge_weight": "base_time/factor where the road class is open; walking pace (3 km/h) over snow where it is closed",
        },
        "assumptions": [
            "Per-road-class winter speed factors and closure thresholds are KangriNAV planning assumptions, not observed road conditions or road-authority orders.",
            "ETAs are free-flow model estimates with no traffic, ploughing progress or driver behaviour.",
            "Snowfall is a model estimate from the cached forecast snapshot; it is not a weather forecast issued by an authority and it is not an observation.",
            "Mapped settlements and health facilities are unverified OpenStreetMap records.",
        ],
    }
