"""Export GEOFF's Gulmarg road network, DEM and trained Storm Lab surrogate
into self-contained artefacts for the FastAPI backend.

Run once from the repository root (needs the parent POLARIS repo, which has
``geoff/`` and the cached Gulmarg datasets under ``datasets/gulmarg/cache``):

    python backend/build_artifacts.py

Nothing here invents data. The graph is built by GEOFF's own
``build_road_network`` from the cached OSM bundle and Copernicus DEM, the
slope grid uses POLARIS ``terrain_derivatives`` exactly as GEOFF's
``assess_storm_risk`` calls it, and the surrogate is the fitted sklearn
pipeline pickled from ``datasets/gulmarg/cache``.

Two network notions are exported, deliberately separate:

``core``
    GEOFF's routable core: every graph component containing a hospital or
    clinic (as in ``geoff.impact.network.mark_routable_core``). This is what
    GEOFF's accessibility metrics use.

``drivable``
    The core minus track-class edges at or above ``HIGH_TRACK_ELEVATION_M``
    (mean node elevation). In Gulmarg, OSM maps the summer trekking route up
    Apharwat / Kongdori / Mary Shoulder as ``highway=track``, and those tracks
    (3,563 edges) join the resort bowl to the road network. Keeping them as
    "drivable" would let the dispatch router send an ambulance up a summer
    trail to a 4,000 m ridge. Dropping them disconnects exactly the four high
    points (Apharwat, Kongdori, G4, Mary Shoulder) and leaves all 52 mapped
    settlements and all health facilities in the main component, so those
    high points are *off the drivable network* by construction and the API
    switches to a foot approach for them.
"""
from __future__ import annotations

import datetime as dt
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import geoff_config as gcfg  # noqa: E402
from geoff.sources.infrastructure import fetch_infrastructure  # noqa: E402
from geoff.sources.terrain import fetch_terrain  # noqa: E402
from geoff.sources.weather import fetch_forecast  # noqa: E402
from geoff.twin.layers import build_twin_layers  # noqa: E402
from geoff.impact.network import (  # noqa: E402
    build_road_network, mark_routable_core, OVER_SNOW_SPEED_KPH,
)
from geoff.scenarios.lab import (  # noqa: E402
    PARAM_SPECS, TARGETS, FEATURES, LabParams, exact_run, load_surrogate,
    series_fingerprint,
)

AREA_KEY = "gulmarg"
OUT = Path(__file__).resolve().parent / "artifacts"
#: Track-class edges at or above this mean elevation are treated as
#: snow-season non-drivable (see module docstring). Planning assumption.
HIGH_TRACK_ELEVATION_M = 2700.0
#: Snap tolerances for the API, in metres.
DRIVABLE_SNAP_LIMIT_M = 1500.0
#: Assumed snow approach speed for the off-road foot leg, km/h. Same constant
#: GEOFF uses for movement over a closed road (OVER_SNOW_SPEED_KPH).
FOOT_SPEED_KPH = OVER_SNOW_SPEED_KPH
#: High points that must come out as off the drivable network (self-check).
_OFF_ROAD_EXPECTED = {
    "Apharwat ridge": (74.33699, 34.02044),
    "Kongdori (Gondola Phase 2)": (74.36702, 34.03273),
    "Gondola G4": (74.34596, 34.01828),
    "Mary Shoulder": (74.35265, 34.02765),
}


def _nearest(coords: np.ndarray, lon: float, lat: float) -> int:
    d = ((coords[:, 0] - lon) * np.cos(np.radians(lat))) ** 2 + (coords[:, 1] - lat) ** 2
    return int(np.argmin(d))


def _snap_m(coords: np.ndarray, idx: int, lon: float, lat: float) -> float:
    nl, na = coords[idx]
    return float(np.hypot(
        (nl - lon) * 111_320.0 * np.cos(np.radians(na)),
        (na - lat) * 110_540.0,
    ))


def build_graph(area, bundle, terrain):
    """Build node/edge arrays, the core mask and the drivable mask."""
    import networkx as nx

    layers = build_twin_layers(bundle, terrain, study_bbox=area.bbox)
    facilities = [p for p in layers.points if p["kind"] in ("hospital", "clinic")]
    police = [p for p in layers.points if p["kind"] == "police"]

    net = build_road_network(bundle, terrain)
    mark_routable_core(net, facilities)
    core_nodes = set(net.core_nodes)

    node_ids = sorted(net.node_coords)
    index = {n: i for i, n in enumerate(node_ids)}
    coord = {n: net.node_coords[n] for n in node_ids}
    coords = np.array([[coord[n][0], coord[n][1]] for n in node_ids], dtype=np.float64)
    elev = np.array([float(net.node_elev.get(n, np.nan)) for n in node_ids], dtype=np.float64)

    ea, eb, length, base, cls, name, osm_id, bridge, tunnel, grad = [], [], [], [], [], [], [], [], [], []
    for a, b, d in net.graph.edges(data=True):
        ea.append(index[a]); eb.append(index[b])
        length.append(float(d["length_m"])); base.append(float(d["base_time_min"]))
        cls.append(str(d["road_class"]))
        name.append(str(d.get("name", "") or "")); osm_id.append(str(d.get("osm_id", "") or ""))
        bridge.append(bool(d.get("is_bridge", False))); tunnel.append(bool(d.get("is_tunnel", False)))
        g = d.get("gradient_pct")
        grad.append(float("nan") if g is None else float(g))
    ea = np.asarray(ea, np.int32); eb = np.asarray(eb, np.int32)
    length = np.asarray(length, np.float64); base = np.asarray(base, np.float64)
    grad = np.asarray(grad, np.float64)

    # ---- drivable network: core minus high-elevation tracks -----------------
    keep = np.ones(len(ea), dtype=bool)
    for i in range(len(ea)):
        if cls[i] == "track":
            z = 0.5 * (elev[ea[i]] + elev[eb[i]])
            if np.isfinite(z) and z >= HIGH_TRACK_ELEVATION_M:
                keep[i] = False
    core_idx_set = {index[n] for n in core_nodes}
    g_drv = nx.Graph()
    g_drv.add_nodes_from(index.values())
    for i in np.flatnonzero(keep):
        a, b = int(ea[i]), int(eb[i])
        if a in core_idx_set and b in core_idx_set:
            g_drv.add_edge(a, b, length_m=length[i])
    fac_core = set()
    for f in facilities:
        n = net.nearest_node(f["position"][0], f["position"][1])
        if n is not None and n in core_nodes:
            fac_core.add(index[n])
    comps = [c for c in nx.connected_components(g_drv) if c & fac_core]
    main = max(comps, key=len) if comps else set()
    drivable_mask = np.zeros(len(node_ids), dtype=bool)
    drivable_mask[list(main)] = True
    drivable_mask &= np.array([n in core_nodes for n in node_ids], dtype=bool)
    edge_drivable = np.array(
        [keep[i] and drivable_mask[ea[i]] and drivable_mask[eb[i]] for i in range(len(ea))],
        dtype=bool,
    )
    core_mask = np.array([n in core_nodes for n in node_ids], dtype=bool)

    # ---- hubs: every mapped health facility plus mapped police --------------
    hubs = []
    for p, kind in [(f, "health") for f in facilities] + [(p, "police") for p in police]:
        lon, lat = float(p["position"][0]), float(p["position"][1])
        ni = _nearest(coords, lon, lat)
        drv_idx = np.flatnonzero(drivable_mask)
        di = int(drv_idx[_nearest(coords[drv_idx], lon, lat)])
        tags = p.get("tags") or {}
        osm_kind = p.get("kind", "")
        if osm_kind == "police":
            htype = "Police"
        elif osm_kind == "hospital":
            htype = "Hospital"
        else:
            desc = str(tags.get("description", "") or "")
            htype = desc if desc else "Clinic"
        hubs.append({
            "id": f"hub-{len(hubs):02d}",
            "name": p.get("name") or f"Unnamed {osm_kind}",
            "type": htype,
            "osm_kind": osm_kind,
            "group": kind,
            "lon": lon, "lat": lat,
            "elevation_m": float(p.get("elevation_m", float("nan"))),
            "node": int(ni), "drivable_node": int(di),
            "snap_m": round(_snap_m(coords, ni, lon, lat), 1),
            "drivable_snap_m": round(_snap_m(coords, di, lon, lat), 1),
            "osm_id": p.get("osm_id", ""),
            "description": str(tags.get("description", "") or ""),
            "operator": str(tags.get("operator", "") or ""),
            "operational_status": "unverified (OSM record)",
        })
    return {
        "layers": layers, "net": net, "node_ids": np.asarray(node_ids, np.int64),
        "coords": coords, "elev": elev, "ea": ea, "eb": eb, "length": length,
        "base": base, "cls": cls, "name": name, "osm_id": osm_id,
        "bridge": np.asarray(bridge, bool), "tunnel": np.asarray(tunnel, bool),
        "grad": grad, "core_mask": core_mask, "drivable_mask": drivable_mask,
        "edge_drivable": edge_drivable, "hubs": hubs,
    }, facilities, layers


def main():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    area = gcfg.STUDY_AREAS[AREA_KEY]
    bundle = fetch_infrastructure(AREA_KEY)
    terrain = fetch_terrain(AREA_KEY)
    if bundle is None or terrain is None:
        sys.exit("Gulmarg infrastructure/terrain cache is missing; run the fetches first")
    g, facilities, layers = build_graph(area, bundle, terrain)
    coords, elev = g["coords"], g["elev"]

    # ---- self-checks -------------------------------------------------------
    drv_idx = np.flatnonzero(g["drivable_mask"])
    for label, (lon, lat) in _OFF_ROAD_EXPECTED.items():
        d = _snap_m(coords, drv_idx[_nearest(coords[drv_idx], lon, lat)], lon, lat)
        assert d > DRIVABLE_SNAP_LIMIT_M, f"{label} should be off the drivable network, snap={d:.0f} m"
    for label, (lon, lat) in {"Gulmarg Market": (74.39212, 34.04897),
                              "Tangmarg": (74.4228, 34.0583),
                              "Gondola Phase 1": (74.38463, 34.04564)}.items():
        d = _snap_m(coords, drv_idx[_nearest(coords[drv_idx], lon, lat)], lon, lat)
        assert d <= DRIVABLE_SNAP_LIMIT_M, f"{label} should be on the drivable network, snap={d:.0f} m"
    n_sett = sum(1 for p in layers.points if p["kind"] == "settlement")
    n_fac = sum(1 for p in layers.points if p["kind"] in ("hospital", "clinic"))
    print(f"nodes {len(coords)}, edges {len(g['ea'])}, drivable nodes {int(g['drivable_mask'].sum())}, "
          f"drivable edges {int(g['edge_drivable'].sum())}, hubs {len(g['hubs'])}, "
          f"settlements {n_sett}, health facilities {n_fac}")

    # ---- terrain + slope (POLARIS Horn derivatives, as GEOFF uses 30 m) -----
    z = np.asarray(terrain.elevation, dtype=np.float32)
    from engine import horn_slope_deg  # true per-axis cell size, not a 30 m square
    slope = np.asarray(horn_slope_deg(z.astype(float), [float(v) for v in terrain.bbox]), dtype=np.float32)
    np.savez_compressed(
        OUT / "terrain.npz", elevation=z, slope_deg=slope,
        bbox=np.asarray(terrain.bbox, dtype=np.float64),
        grid_shape=np.asarray(z.shape, dtype=np.int32),
    )

    # ---- graph -------------------------------------------------------------
    np.savez_compressed(
        OUT / "graph_data.npz",
        node_ids=g["node_ids"], coords=coords, elev=elev,
        ea=g["ea"], eb=g["eb"], length=g["length"], base=g["base"],
        grad=g["grad"], core_mask=g["core_mask"], drivable_mask=g["drivable_mask"],
        edge_drivable=g["edge_drivable"], bridge=g["bridge"], tunnel=g["tunnel"],
    )
    structural = {
        "cls": g["cls"], "name": g["name"], "osm_id": g["osm_id"], "hubs": g["hubs"],
    }
    with (OUT / "graph_meta.pkl").open("wb") as fh:
        pickle.dump(structural, fh, protocol=pickle.HIGHEST_PROTOCOL)

    # ---- forecast + surrogate -----------------------------------------------
    series = fetch_forecast(lon=area.centre[0], lat=area.centre[1],
                            elevation_m=float(area.reference_elevation_m),
                            forecast_days=7, area=area)
    fp = series_fingerprint(series) if series is not None else None
    surrogate = load_surrogate(AREA_KEY, fp) if fp else None
    surro_block = None
    if surrogate is not None:
        import joblib
        joblib.dump({
            "pipeline": surrogate._model, "targets": list(surrogate.targets),
            "bounds": {k: list(v) for k, v in surrogate.bounds.items()},
            "family": surrogate.family, "fingerprint": surrogate.fingerprint,
            "n_samples": surrogate.n_samples, "metrics": surrogate.metrics,
            "trained_at": surrogate.trained_at,
            # Both fitted candidates travel with the artifact so the neural
            # network can be run live next to the boosted trees.
            "candidates": {
                name: {
                    "pipeline": c["pipeline"],
                    "kind": c.get("kind"),
                    "metrics": c.get("metrics"),
                    "mean_r2": c.get("mean_r2"),
                    "score": c.get("score"),
                    "architecture": c.get("architecture"),
                }
                for name, c in (getattr(surrogate, "candidates", None) or {}).items()
            },
        }, OUT / "surrogate.joblib", compress=3)
        surro_block = {
            "family": surrogate.family, "n_samples": surrogate.n_samples,
            "fingerprint": surrogate.fingerprint, "metrics": surrogate.metrics,
            "bounds": {k: [float(a), float(b)] for k, (a, b) in surrogate.bounds.items()},
            "trained_at_utc": dt.datetime.fromtimestamp(surrogate.trained_at, dt.timezone.utc).isoformat(timespec="seconds"),
        }
        if series is not None:
            base = exact_run(series, LabParams(), g["net"],
                             [p for p in layers.points if p["kind"] == "settlement"],
                             facilities,
                             valley_elevation_m=float(area.reference_elevation_m))
            surro_block["baseline_exact_run"] = {k: round(float(v), 3) for k, v in base.items()}
            surro_block["baseline_prediction"] = {k: round(float(v), 3) for k, v in surrogate.predict(LabParams()).items()}

    meta = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "area": {"key": area.key, "name": area.name, "admin": area.admin,
                 "bbox": list(area.bbox), "centre": list(area.centre),
                 "reference_elevation_m": float(area.reference_elevation_m)},
        "graph": {
            "nodes": int(len(coords)), "edges": int(len(g["ea"])),
            "core_nodes": int(g["core_mask"].sum()),
            "drivable_nodes": int(g["drivable_mask"].sum()),
            "drivable_edges": int(g["edge_drivable"].sum()),
            "total_length_km": round(float(g["length"].sum()) / 1000.0, 1),
            "high_track_elevation_m": HIGH_TRACK_ELEVATION_M,
            "drivable_snap_limit_m": DRIVABLE_SNAP_LIMIT_M,
            "warnings": list(g["net"].warnings),
        },
        "terrain": {
            "shape": [int(z.shape[0]), int(z.shape[1])], "bbox": list(terrain.bbox),
            "stats": {k: round(float(v), 1) for k, v in terrain.stats().items()},
            "source": "Copernicus DEM GLO-30 via Microsoft Planetary Computer",
            "tiles": list(getattr(terrain, "tile_ids", []) or []),
            "slope_method": "Horn (1981) finite differences with true per-axis cell size (engine.horn_slope_deg)",
        },
        "infrastructure": {
            "source": "OpenStreetMap via Overpass",
            "mirror_used": bundle.mirror_used,
            "retrieved_at_utc": bundle.retrieved_at_utc,
            "counts": dict(bundle.counts),
            "n_hubs": len(g["hubs"]),
            "note": "All mapped features are unverified OSM records. No fire station and no Ski Patrol base are mapped in this bbox.",
        },
        "constants": {
            "mountain_road_speeds_kph": dict(gcfg.MOUNTAIN_ROAD_SPEEDS_KPH),
            "default_road_speed_kph": gcfg.DEFAULT_ROAD_SPEED_KPH,
            "winter_speed_factors": dict(gcfg.WINTER_SPEED_FACTORS),
            "road_closure_snow_cm": dict(gcfg.ROAD_CLOSURE_SNOW_CM),
            "over_snow_speed_kph": OVER_SNOW_SPEED_KPH,
            "foot_speed_kph": FOOT_SPEED_KPH,
            "ttes_critical_min": gcfg.TTES_CRITICAL_MIN,
            "ttes_bands_min": list(gcfg.TTES_BANDS_MIN),
        },
        "forecast": None if series is None else {
            "provider": "Open-Meteo (national NWP models), at Gulmarg town 2,650 m",
            "label": series.label, "fingerprint": fp, "is_stale": bool(series.is_stale),
            "hours": int(series.n_hours),
            "period": f"{series.times[0]} to {series.times[-1]}" if series.times else "",
            "requested_elevation_m": series.requested_elevation_m,
        },
        "storm_lab": {
            "param_specs": {k: {kk: vv for kk, vv in v.items() if kk in (
                "label", "slider_label", "unit", "min", "max", "step", "default", "help")}
                for k, v in PARAM_SPECS.items()},
            "features": list(FEATURES), "targets": list(TARGETS),
            "surrogate": surro_block,
        },
        "provenance": {
            "terrain_steps": _provenance_steps(terrain),
            "infrastructure_steps": _provenance_steps(bundle),
        },
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")

    # ---- compact forecast series + downsampled elevation grid for the UI ----
    # The forecast snapshot is the cached external product behind `series`
    # (Open-Meteo, same fingerprint as the surrogate). Stored separately from
    # meta.json so /forecast can serve it without bloating /meta.
    fc_path = None
    if fp:
        cand = gcfg.area_cache_dir(AREA_KEY) / f"forecast_{fp}.json"
        if cand.exists():
            fc_path = cand
    if fc_path is not None:
        raw = json.loads(fc_path.read_text(encoding="utf-8"))
        h = raw.get("payload", {}).get("hourly", {})
        keys = ["temperature_2m", "relative_humidity_2m", "precipitation", "rain", "snowfall",
                "snow_depth", "cloud_cover", "wind_speed_10m", "wind_gusts_10m",
                "wind_direction_10m", "freezing_level_height", "weather_code"]
        fvars = {}
        for k in keys:
            vals = h.get(k) or []
            if k in ("weather_code", "wind_direction_10m"):
                fvars[k] = [int(round(v)) if v is not None else None for v in vals]
            else:
                fvars[k] = [round(float(v), 3) if v is not None else None for v in vals]
        (OUT / "forecast.json").write_text(json.dumps({
            "provider": meta["forecast"]["provider"], "label": meta["forecast"]["label"],
            "fingerprint": fp, "is_stale": bool(meta["forecast"]["is_stale"]),
            "period": meta["forecast"]["period"],
            "requested_elevation_m": meta["forecast"]["requested_elevation_m"],
            "model_elevation_m": raw.get("payload", {}).get("elevation"),
            "timezone": "UTC", "times": list(h.get("time") or []),
            "variables": fvars, "units": h.get("hourly_units", {}),
        }, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    zs = z[::8, ::8]
    (OUT / "elev_grid.json").write_text(json.dumps({
        "bbox": [float(v) for v in terrain.bbox], "rows": int(zs.shape[0]), "cols": int(zs.shape[1]),
        "step": 8, "source_rows": int(z.shape[0]), "source_cols": int(z.shape[1]),
        "min_m": round(float(np.nanmin(z)), 1), "max_m": round(float(np.nanmax(z)), 1),
        "elevations": np.round(zs, 0).astype(int).tolist(),
    }, separators=(",", ":")), encoding="utf-8")
    print("artifacts written to", OUT, "in %.1fs" % (time.time() - t0))
    for p in sorted(OUT.iterdir()):
        print(f"  {p.name:28s} {p.stat().st_size / 1e6:6.2f} MB")


def _provenance_steps(obj):
    prov = getattr(obj, "provenance", None)
    if prov is None:
        return {}
    d = prov.to_dict() if hasattr(prov, "to_dict") else {}
    return {"limitations": d.get("limitations", []), "steps": d.get("steps", [])}


if __name__ == "__main__":
    main()
