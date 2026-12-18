"""Gulmarg Winter Emergency Response engine (self-contained, no KangriNAV import).

Everything here reproduces KangriNAV's rules and constants exported into
``artifacts/meta.json`` by ``build_artifacts.py``; it does not depend on the
parent POLARIS repository, so ``backend/`` can be deployed to Hugging Face
Spaces on its own.

What is rule-based and what is machine-learned
-----------------------------------------------
* Road slowdown and closure: KangriNAV's deterministic class thresholds and speed
  factors (``RoadCondition.from_snow``). These are planning assumptions, not
  measurements.
* Valley-wide outlook: the Storm Lab surrogate (gradient boosting or MLP
  fitted to full KangriNAV runs for the cached forecast), loaded once at startup.
* The 4x4 + snow-chain toggle is a *hypothetical scenario lever* layered on
  the rule-based condition, clearly labelled in every response. It raises
  the closure threshold of low-class (last-cleared) roads by 50 % and assigns
  those roads a 0.45 speed factor once chains are needed. Higher classes
  are unchanged because their closures represent ploughing, which chains do
  not change. These two numbers are assumptions, not fitted or validated.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import pickle
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra as cs_dijkstra

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"

#: Scenario lever for snow chains on low-class roads (assumption, see module docstring).
CHAINS_CLOSURE_MULTIPLIER = 1.5
CHAINS_LOW_SPEED_FACTOR = 0.45
#: Points on each one-lever response curve returned by ``surrogate_trace``.
SURROGATE_CURVE_POINTS = 21
#: Display names for the surrogate's eight output targets (training order).
TARGET_LABELS = {
    "loading_snow_cm": "Fresh snow, heaviest 24 h (cm)",
    "valley_snow_cm": "Snow at the valley floor (cm)",
    "valley_rain_mm": "Rain at the valley floor (mm)",
    "median_effective_min": "Median journey to care (min)",
    "p90_effective_min": "Slowest tenth, journey to care (min)",
    "n_over_2h": "Settlements over 2 h from care",
    "n_over_4h": "Settlements over 4 h from care",
    "n_losing_access": "Settlements losing vehicle access",
}
#: Pins closer than this to a mapped road are treated as "at the road" (no
#: separate walking leg); farther than this the final hop is walked at the
#: over-snow foot speed. KangriNAV's graph has no driveways or building entrances.
APPROACH_WALK_MIN_M = 40.0
#: Hospital-choice scoring. Every mapped Hospital/Clinic is scored on the same
#: road-model travel time the ETA uses, plus two transparent penalties:
#:   score = travel time under current snow
#:         + clinic penalty (a clinic is first aid/stabilisation, not definitive care)
#:         + walk-only penalty (no vehicle access: road class shut or off-road approach)
#: Police posts are excluded: they are not medical facilities.
HOSPITAL_CHOICE_CLINIC_PENALTY_MIN = 12.0
HOSPITAL_CHOICE_WALK_PENALTY_MIN = 45.0
HOSPITAL_CHOICE_TOP_N = 6
MEDICAL_HUB_TYPES = ("Hospital", "Clinic")
LOW_CLASSES = ("tertiary", "unclassified", "residential", "track", "service")
LINK_PARENT = {
    "motorway_link": "motorway", "trunk_link": "trunk", "primary_link": "primary",
    "secondary_link": "secondary", "tertiary_link": "tertiary",
    "living_street": "residential", "road": "unclassified",
}
#: Display names for OSM highway classes.
CLASS_LABELS = {
    "trunk": "National highway (trunk)", "primary": "Primary road",
    "secondary": "Secondary road", "tertiary": "Tertiary road",
    "unclassified": "Unclassified local road", "residential": "Residential street",
    "track": "Track / unpaved way", "service": "Service road", "motorway": "Motorway",
}
#: Reference places the "real situation" view reports for the cached forecast,
#: with no what-if levers. Same places as the Overview presets.
SITUATION_PLACES = (
    {"id": "market", "name": "Gulmarg Market", "note": "Town centre · ~2,650 m",
     "lat": 34.04897, "lng": 74.39212},
    {"id": "gondola", "name": "Gondola Phase 1", "note": "G1 base station",
     "lat": 34.04564, "lng": 74.38463},
    {"id": "tangmarg", "name": "Tangmarg Road Hairpins", "note": "Gulmarg–Tangmarg road",
     "lat": 34.053, "lng": 74.4139},
    {"id": "apharwat", "name": "Apharwat Ridge", "note": "~4,140 m · off the drivable network",
     "lat": 34.02044, "lng": 74.33699},
)
#: WMO weather interpretation codes used in the cached Open-Meteo forecast.
WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    56: "Light freezing drizzle", 57: "Dense freezing drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    66: "Light freezing rain", 67: "Heavy freezing rain",
    71: "Slight snow fall", 73: "Moderate snow fall", 75: "Heavy snow fall",
    77: "Snow grains", 80: "Slight rain showers", 81: "Moderate rain showers",
    82: "Violent rain showers", 85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}
DISCLAIMER = (
    "Simulation only. Travel times are free-flow model estimates from mapped "
    "roads and assumed speeds, with no traffic, ploughing progress or driver "
    "behaviour. They are not a guarantee of response time. Road closures are "
    "KangriNAV planning thresholds, not orders from any road authority. All mapped "
    "facilities are unverified OpenStreetMap records. In an emergency call the "
    "local authorities."
)


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Planar approximation of the squared-degree distance, as KangriNAV uses."""
    return ((a[0] - b[0]) * math.cos(math.radians(b[1]))) ** 2 + (a[1] - b[1]) ** 2


class GulmargEngine:
    """Loads artifacts once and answers /simulate requests."""

    def __init__(self, artifacts_dir: Path | str = ARTIFACTS):
        self.dir = Path(artifacts_dir)
        t0 = __import__("time").perf_counter()
        meta = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        self.meta = meta
        self.const = meta["constants"]
        self.speeds = {k: float(v) for k, v in self.const["mountain_road_speeds_kph"].items()}
        self.default_speed = float(self.const["default_road_speed_kph"])
        self.closure_cm = {k: float(v) for k, v in self.const["road_closure_snow_cm"].items()}
        self.wfactors = {k: float(v) for k, v in self.const["winter_speed_factors"].items()}
        self.over_snow_kph = float(self.const["over_snow_speed_kph"])
        self.foot_kph = float(self.const["foot_speed_kph"])
        self.area = meta["area"]
        self.w, self.s, self.e, self.n = [float(v) for v in self.area["bbox"]]
        self.ref_elev = float(self.area["reference_elevation_m"])

        gd = np.load(self.dir / "graph_data.npz", allow_pickle=False)
        with (self.dir / "graph_meta.pkl").open("rb") as fh:
            gm = pickle.load(fh)
        self.coords = gd["coords"].astype(np.float64)          # (N, 2) lon, lat
        self.elev = gd["elev"].astype(np.float64)
        self.ea = gd["ea"].astype(np.int32)
        self.eb = gd["eb"].astype(np.int32)
        self.length = gd["length"].astype(np.float64)
        self.base = gd["base"].astype(np.float64)
        self.bridge = gd["bridge"].astype(bool)
        self.core_mask = gd["core_mask"].astype(bool)
        self.drivable_mask = gd["drivable_mask"].astype(bool)
        self.edge_drivable = gd["edge_drivable"].astype(bool)
        self.cls = list(gm["cls"])
        self.names = list(gm["name"])
        self.osm_ids = list(gm["osm_id"])
        self.hubs = list(gm["hubs"])
        self.n_nodes = int(self.coords.shape[0])
        cls_names = sorted(set(self.cls))
        self.cls_names = cls_names
        self.cls_code = np.array([cls_names.index(c) for c in self.cls], dtype=np.int64)
        # edge index arrays for the drivable and core (all-road) graphs
        self.drv_e = np.flatnonzero(self.edge_drivable)
        self.core_e = np.flatnonzero(self.core_mask[self.ea] & self.core_mask[self.eb])
        self._drv_struct = self._build_struct(self.drv_e)
        self._core_struct = self._build_struct(self.core_e)
        self._drv_lut = self._edge_lookup(self._drv_struct)
        self._core_lut = self._edge_lookup(self._core_struct)
        self._clear_veh = self._weights(self._drv_struct, clear=True)
        # Endpoints of every drivable edge, for the point-to-road distance
        # (used to tell "pin beside the road" from "pin up the hillside").
        self._drv_a = self.coords[self.ea[self.drv_e]]
        self._drv_b = self.coords[self.eb[self.drv_e]]

        tp = self.dir / "terrain.npz"
        td = np.load(tp, allow_pickle=False)
        self.terrain_z = td["elevation"].astype(np.float64)
        self.terrain_slope = td["slope_deg"].astype(np.float64)
        self.terrain_bbox = [float(v) for v in td["bbox"]]

        # Optional forecast series and downsampled elevation grid for the
        # dashboard (generated from the same cached datasets as the rest).
        fpath = self.dir / "forecast.json"
        self.forecast_series = json.loads(fpath.read_text(encoding="utf-8")) if fpath.exists() else None
        gpath = self.dir / "elev_grid.json"
        self.elev_grid = json.loads(gpath.read_text(encoding="utf-8")) if gpath.exists() else None

        self.surrogate = None
        sp = self.dir / "surrogate.joblib"
        if sp.exists():
            s = joblib.load(sp)
            candidates = {
                name: {
                    "pipeline": c.get("pipeline"),
                    "kind": c.get("kind") or "",
                    "metrics": c.get("metrics") or {},
                    "mean_r2": c.get("mean_r2"),
                    "score": c.get("score"),
                    "architecture": c.get("architecture") or {},
                }
                for name, c in (s.get("candidates") or {}).items()
                if c.get("pipeline") is not None
            }
            if not candidates:
                candidates = {
                    s.get("family", ""): {
                        "pipeline": s["pipeline"], "kind": "boosted_trees",
                        "metrics": s.get("metrics", {}), "mean_r2": None,
                        "score": None, "architecture": {},
                    }
                }
            self.surrogate = {
                "pipeline": s["pipeline"], "targets": list(s["targets"]),
                "bounds": {k: (float(a), float(b)) for k, (a, b) in s["bounds"].items()},
                "family": s.get("family", ""), "n_samples": s.get("n_samples"),
                "metrics": s.get("metrics", {}),
                "candidates": candidates,
                "features": list(meta["storm_lab"]["features"]),
                "param_specs": meta["storm_lab"]["param_specs"],
                "fingerprint": s.get("fingerprint"),
                "trained_at": s.get("trained_at"),
                # Filled lazily by surrogate_structure() the first time it is asked for.
                "structure": None,
            }
            self.surrogate["mean_r2"] = float(np.mean(
                [m["r2"] for m in self.surrogate["metrics"].values()
                 if m.get("std", 0.0) > 1e-6] or [float("nan")]))
        self.load_seconds = round(__import__("time").perf_counter() - t0, 2)

    # ------------------------------------------------------------------ arrays
    def _build_struct(self, edge_idx: np.ndarray) -> dict[str, Any]:
        a = self.ea[edge_idx].astype(np.int64)
        b = self.eb[edge_idx].astype(np.int64)
        b2 = np.concatenate([b, a]); a2 = np.concatenate([a, b])
        rows = np.concatenate([a, b]); cols = np.concatenate([b, a])
        return {
            "edge_idx": edge_idx, "rows": rows, "cols": cols,
            "length": np.concatenate([self.length[edge_idx]] * 2),
            "base": np.concatenate([self.base[edge_idx]] * 2),
            "cls_code": np.concatenate([self.cls_code[edge_idx]] * 2),
        }

    def _edge_lookup(self, st: dict[str, Any]) -> dict[tuple[int, int], int]:
        """(min node, max node) -> edge index for one graph structure."""
        return {
            (min(int(self.ea[e]), int(self.eb[e])), max(int(self.ea[e]), int(self.eb[e]))): int(e)
            for e in st["edge_idx"]
        }

    def _matrix(self, st: dict[str, Any], data: np.ndarray) -> csr_matrix:
        data = np.where(np.isfinite(data), data, np.inf)
        return csr_matrix((data, (st["rows"], st["cols"])), shape=(self.n_nodes, self.n_nodes))

    def _weights(self, st: dict[str, Any], clear: bool = False,
                 cond: "Condition | None" = None, mode: str = "vehicle") -> np.ndarray:
        if clear:
            return self._matrix(st, st["base"])
        if mode == "length":
            return self._matrix(st, st["length"])
        lut = np.array([cond.factor_for(c) for c in self.cls_names], dtype=float)
        f = lut[st["cls_code"]]
        with np.errstate(divide="ignore", invalid="ignore"):
            open_time = st["base"] / np.where(f > 0, f, 1.0)
            foot = st["length"] / 1000.0 / self.over_snow_kph * 60.0
        if mode == "vehicle":
            data = np.where(f > 0, open_time, np.inf)
        elif mode == "effective":
            data = np.where(f > 0, open_time, foot)
        elif mode == "foot":
            data = foot
        elif mode == "length":
            data = st["length"]
        else:  # pragma: no cover
            raise ValueError(mode)
        return self._matrix(st, data)

    def _dijkstra(self, mat: csr_matrix, source: int,
                  pred: bool = False) -> tuple[np.ndarray, np.ndarray | None]:
        dist, preds = cs_dijkstra(mat, directed=False, indices=[int(source)],
                                  return_predecessors=True)
        return dist[0], (preds[0] if pred else None)

    def _nearest(self, lon: float, lat: float, mask: np.ndarray) -> tuple[int, float]:
        idx = np.flatnonzero(mask)
        c = self.coords[idx]
        d = ((c[:, 0] - lon) * math.cos(math.radians(lat))) ** 2 + (c[:, 1] - lat) ** 2
        j = int(np.argmin(d))
        node = int(idx[j])
        snap = float(np.hypot(
            (self.coords[node, 0] - lon) * 111_320.0 * math.cos(math.radians(lat)),
            (self.coords[node, 1] - lat) * 110_540.0,
        ))
        return node, snap

    def _node_coord(self, node: int) -> list[float]:
        """[lat, lng] of a graph node, rounded for the API."""
        return [round(float(self.coords[node, 1]), 6), round(float(self.coords[node, 0]), 6)]

    def _node_coords(self, path: list[int]) -> list[list[float]]:
        return [self._node_coord(n) for n in path]

    def _road_gap_m(self, lon: float, lat: float) -> float:
        """Distance in metres from a point to the nearest drivable road
        *segment* (not just the nearest node), so a pin on the roadside is
        never mistaken for open country while a drivable road passes beside it."""
        kx = 111_320.0 * math.cos(math.radians(lat))
        ky = 110_540.0
        ax = (self._drv_a[:, 0] - lon) * kx
        ay = (self._drv_a[:, 1] - lat) * ky
        dx = (self._drv_b[:, 0] - self._drv_a[:, 0]) * kx
        dy = (self._drv_b[:, 1] - self._drv_a[:, 1]) * ky
        l2 = dx * dx + dy * dy
        t = np.clip(-(ax * dx + ay * dy) / np.where(l2 > 1e-9, l2, 1.0), 0.0, 1.0)
        d = np.hypot(ax + t * dx, ay + t * dy)
        return float(np.min(d))

    # ----------------------------------------------------------- point terrain
    def point_terrain(self, lon: float, lat: float) -> dict[str, Any]:
        w, s, e, n = self.terrain_bbox
        rows, cols = self.terrain_z.shape
        fx = np.clip((lon - w) / max(e - w, 1e-12) * (cols - 1), 0, cols - 1)
        fy = np.clip((n - lat) / max(n - s, 1e-12) * (rows - 1), 0, rows - 1)
        x0, y0 = int(np.floor(fx)), int(np.floor(fy))
        x1, y1 = min(x0 + 1, cols - 1), min(y0 + 1, rows - 1)
        tx, ty = fx - x0, fy - y0
        z = self.terrain_z
        elev = (z[y0, x0] * (1 - tx) + z[y0, x1] * tx) * (1 - ty) + (z[y1, x0] * (1 - tx) + z[y1, x1] * tx) * ty
        slope = float(self.terrain_slope[int(round(fy)), int(round(fx))])
        return {"elevation_m": round(float(elev), 0), "slope_deg": round(slope, 1)}

    # ------------------------------------------------------------- conditions
    def condition(self, snow_cm: float, has_chains: bool, is_snowing: bool = True) -> "Condition":
        return Condition.from_snow(snow_cm, has_chains, is_snowing, self)

    # --------------------------------------------------------------- surrogate
    def _surrogate_params(self, params: dict[str, Any] | None) -> dict[str, float]:
        """Slider settings resolved against the param specs and clamped to the fitted box."""
        vals: dict[str, float] = {}
        for f in self.surrogate["features"]:
            spec = self.surrogate["param_specs"][f]
            v = (params or {}).get(f, spec["default"])
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = float(spec["default"])
            vals[f] = float(np.clip(v, float(spec["min"]), float(spec["max"])))
        return vals

    def _candidate(self, name: str | None) -> tuple[str, dict[str, Any]]:
        """Resolve a requested candidate by name; unknown names fall back to
        the selected model so a stale client cannot ask for nothing."""
        cands = self.surrogate["candidates"]
        if name and name in cands:
            return name, cands[name]
        fam = self.surrogate["family"]
        if fam in cands:
            return fam, cands[fam]
        k = next(iter(cands))
        return k, cands[k]

    def _surrogate_predict_raw(
        self, vals: dict[str, float], candidate: dict[str, Any] | None = None
    ) -> dict[str, float]:
        """Prediction for already-resolved settings, clipped to the training range."""
        cand = candidate or self._candidate(None)[1]
        x = np.array([[vals[f] for f in self.surrogate["features"]]], dtype=float)
        out = cand["pipeline"].predict(x)[0]
        pred = {}
        for k, raw in zip(self.surrogate["targets"], out):
            lo, hi = self.surrogate["bounds"].get(k, (-np.inf, np.inf))
            pred[k] = float(np.clip(float(raw), lo, hi))
        return pred

    def _candidates_public(self) -> list[dict[str, Any]]:
        """Summary of every fitted candidate: name, kind, held-out scores."""
        fam = self.surrogate["family"]
        out = []
        for name, c in self.surrogate["candidates"].items():
            out.append({
                "name": name,
                "kind": c.get("kind") or ("mlp" if "mlp" in getattr(c["pipeline"], "named_steps", {}) else "boosted_trees"),
                "selected": name == fam,
                "metrics": c.get("metrics") or {},
                "mean_heldout_r2": c.get("mean_r2"),
                "architecture": c.get("architecture") or {},
            })
        # Selected model first, then the runner-up.
        out.sort(key=lambda c: (not c["selected"], c["name"]))
        return out

    def _surrogate_boosting(self):
        """(scaler, per-target tree ensembles) if the fitted pipeline is a
        boosted-tree model with readable internals, else None."""
        pipe = self.surrogate["pipeline"]
        try:
            scale = pipe.named_steps["scale"]
            ests = list(pipe.named_steps["hgb"].estimators_)
        except (AttributeError, KeyError):
            return None
        if not ests or not all(
            hasattr(e, "_predictors") and hasattr(e, "_baseline_prediction") for e in ests
        ):
            return None
        return scale, ests

    def _surrogate_tables(self, ests) -> dict[str, list[tuple]]:
        """Plain-Python node lists for every tree, built once and cached.

        Walking numpy structured scalars in a Python loop is ~50x slower than
        walking these lists, which matters because /surrogate/trace follows
        one path through all 2,400 trees on every slider change.
        """
        cached = self.surrogate.get("tables")
        if cached is not None:
            return cached
        tables: dict[str, list[tuple]] = {}
        for k, est in zip(self.surrogate["targets"], ests):
            per_tree = []
            for it in est._predictors:
                nd = it[0].nodes
                per_tree.append((
                    nd["feature_idx"].tolist(), nd["num_threshold"].tolist(),
                    nd["left"].tolist(), nd["right"].tolist(),
                    nd["is_leaf"].tolist(), nd["value"].tolist(),
                ))
            tables[k] = per_tree
        self.surrogate["tables"] = tables
        return tables

    def surrogate_predict(
        self, params: dict[str, Any] | None, model: str | None = None
    ) -> dict[str, Any] | None:
        if self.surrogate is None:
            return None
        vals = self._surrogate_params(params)
        name, cand = self._candidate(model)
        pred = self._surrogate_predict_raw(vals, cand)
        selected = name == self.surrogate["family"]
        r2 = cand.get("mean_r2")
        return {
            "params": vals,
            "prediction": {k: round(v, 2) for k, v in pred.items()},
            "model": {
                "family": name, "kind": cand.get("kind"),
                "selected": selected,
                "n_samples": self.surrogate["n_samples"],
                "mean_heldout_r2": round(float(r2), 3) if r2 is not None else round(self.surrogate["mean_r2"], 3),
                "default_family": self.surrogate["family"],
                "basis": "surrogate fitted to full KangriNAV runs for the cached 7-day forecast",
            },
            "candidates": self._candidates_public(),
            "note": "Valley-wide outlook from the Storm Lab surrogate; individual route times below use the road graph directly.",
        }

    def _inputs_public(self, scale) -> list[dict[str, Any]]:
        s = self.surrogate
        feats = s["features"]
        inputs = []
        for i, f in enumerate(feats):
            spec = s["param_specs"][f]
            inputs.append({
                "key": f, "label": spec["label"], "unit": spec["unit"],
                "min": float(spec["min"]), "max": float(spec["max"]),
                "step": float(spec["step"]), "default": float(spec["default"]),
                "scaler_mean": round(float(scale.mean_[i]), 4),
                "scaler_scale": round(float(scale.scale_[i]), 4),
            })
        return inputs

    def _head_scores(self, metrics: dict[str, Any]) -> list[dict[str, Any]]:
        s = self.surrogate
        heads = []
        for k in s["targets"]:
            m = (metrics or {}).get(k, {})
            lo, hi = s["bounds"].get(k, (None, None))
            heads.append({
                "key": k,
                "r2": m.get("r2"), "mae": m.get("mae"), "std": m.get("std"),
                "bounds": [float(lo), float(hi)] if lo is not None else None,
            })
        return heads

    def _structure_boosting(self, name: str, cand: dict[str, Any], scale, ests) -> dict[str, Any]:
        s = self.surrogate
        feats = s["features"]
        nf = len(feats)
        metric = cand.get("metrics") or s["metrics"]
        heads = []
        for k, est in zip(s["targets"], ests):
            trees = int(len(est._predictors))
            splits = np.zeros(nf, dtype=int)
            leaves = 0
            depth = 0
            for it in est._predictors:
                nodes = it[0].nodes
                leaf = nodes["is_leaf"].astype(bool)
                leaves += int(leaf.sum())
                depth = max(depth, int(nodes["depth"].max()))
                splits += np.bincount(nodes["feature_idx"][~leaf], minlength=nf)[:nf]
            m = metric.get(k, {})
            lo, hi = s["bounds"].get(k, (None, None))
            heads.append({
                "key": k, "n_trees": trees,
                "leaves": leaves, "n_splits": int(splits.sum()), "depth": depth,
                "splits": {f: int(splits[i]) for i, f in enumerate(feats)},
                "baseline": round(float(est._baseline_prediction.ravel()[0]), 4),
                "r2": m.get("r2"), "mae": m.get("mae"), "std": m.get("std"),
                "bounds": [float(lo), float(hi)] if lo is not None else None,
            })
        trained_at = s.get("trained_at")
        r2 = cand.get("mean_r2")
        return {
            "available": True,
            "kind": "boosted_trees",
            "family": name,
            "selected": name == s["family"],
            "estimator": type(ests[0]).__name__,
            "n_samples": s["n_samples"],
            "mean_heldout_r2": round(float(r2), 3) if r2 is not None else round(s["mean_r2"], 3),
            "fingerprint": s.get("fingerprint"),
            "trained_at_utc": (
                dt.datetime.fromtimestamp(float(trained_at), dt.timezone.utc).isoformat(timespec="seconds")
                if trained_at else None
            ),
            "inputs": self._inputs_public(scale),
            "heads": heads,
            "totals": {
                "heads": len(heads),
                "trees": sum(h["n_trees"] for h in heads),
                "leaves": sum(h["leaves"] for h in heads),
                "splits": sum(h["n_splits"] for h in heads),
            },
            "note": (
                "A gradient-boosted tree ensemble: five levers are standardised and fed to one "
                "head per target, and each head adds the leaf values of its boosted trees to a "
                "baseline. No hidden layers of neurons."
            ),
            "disclaimer": DISCLAIMER,
        }

    def _structure_mlp(self, name: str, cand: dict[str, Any], scale, mlp) -> dict[str, Any]:
        s = self.surrogate
        feats = s["features"]
        targets = s["targets"]
        layers = [{
            "kind": "input", "size": len(feats),
            "labels": [s["param_specs"][f]["label"] for f in feats],
            "keys": list(feats),
        }]
        weights = []
        biases = []
        for li, (W, b) in enumerate(zip(mlp.coefs_, mlp.intercepts_)):
            W = np.asarray(W, dtype=float)
            last = li == len(mlp.coefs_) - 1
            layers.append({
                "kind": "output" if last else "hidden",
                "size": int(W.shape[1]),
                "activation": "linear" if last else mlp.activation,
                "labels": [TARGET_LABELS.get(t, t) for t in targets] if last else None,
                "keys": list(targets) if last else None,
            })
            weights.append({
                "shape": [int(W.shape[0]), int(W.shape[1])],
                # Row-major flat list: [input node][output node]
                "values": [round(float(v), 4) for v in W.reshape(-1)],
                "max_abs": round(float(np.abs(W).max()), 4),
            })
            biases.append([round(float(v), 4) for v in np.asarray(b, dtype=float).reshape(-1)])
        arch = cand.get("architecture") or {}
        trained_at = s.get("trained_at")
        r2 = cand.get("mean_r2")
        n_params = int(sum(w.size for w in mlp.coefs_) + sum(b.size for b in mlp.intercepts_))
        return {
            "available": True,
            "kind": "mlp",
            "family": name,
            "selected": name == s["family"],
            "estimator": type(mlp).__name__,
            "n_samples": s["n_samples"],
            "mean_heldout_r2": round(float(r2), 3) if r2 is not None else None,
            "fingerprint": s.get("fingerprint"),
            "trained_at_utc": (
                dt.datetime.fromtimestamp(float(trained_at), dt.timezone.utc).isoformat(timespec="seconds")
                if trained_at else None
            ),
            "inputs": self._inputs_public(scale),
            "layers": layers,
            "weights": weights,
            "biases": biases,
            "n_weights": n_params,
            "architecture": {
                "hidden_layers": list(mlp.hidden_layer_sizes) if hasattr(mlp.hidden_layer_sizes, "__iter__") else [int(mlp.hidden_layer_sizes)],
                "activation": mlp.activation,
                "output_activation": "identity",
                "optimizer": mlp.solver,
                "alpha": mlp.alpha,
                "learning_rate_init": mlp.learning_rate_init,
                "max_iter": mlp.max_iter,
                "early_stopping": bool(mlp.early_stopping),
                "n_iter": int(getattr(mlp, "n_iter_", arch.get("n_iter", 0)) or 0),
                "n_weights": n_params,
            },
            "heads": self._head_scores(cand.get("metrics") or {}),
            "totals": {
                "layers": len(layers),
                "hidden_layers": len(layers) - 2,
                "neurons": sum(int(l["size"]) for l in layers),
                "weights": n_params,
            },
            "note": (
                "A multilayer perceptron: five standardised levers -> "
                + " -> ".join(str(int(n)) for n in (list(mlp.hidden_layer_sizes) if hasattr(mlp.hidden_layer_sizes, "__iter__") else [mlp.hidden_layer_sizes]))
                + f" ReLU hidden neurons -> {len(targets)} linear outputs. Every connection weight "
                "below is the fitted value; the trace shows each neuron's activation at the current levers."
            ),
            "disclaimer": DISCLAIMER,
        }

    def surrogate_structure(self, model: str | None = None) -> dict[str, Any]:
        """What the fitted surrogate is made of, read from the loaded artifact.

        For a boosted-tree model: the five inputs with their standardiser, and
        per target head the number of trees, leaves, depth and how many splits
        use each lever. For the neural network candidate: its layers, every
        fitted weight and bias, and its held-out scores. `model` picks a
        candidate by name; unknown names fall back to the selected model.
        Cached per candidate after the first call.
        """
        if self.surrogate is None:
            return {"available": False, "reason": "No surrogate model artifact is loaded."}
        s = self.surrogate
        name, cand = self._candidate(model)
        cache = s.setdefault("structures", {})
        if name in cache:
            out = dict(cache[name])
            out["candidates"] = self._candidates_public()
            return out
        pipe = cand["pipeline"]
        try:
            scale = pipe.named_steps["scale"]
        except (AttributeError, KeyError):
            return {
                "available": False,
                "reason": f"The bundled surrogate ({name}) has no readable scaler step.",
            }
        steps = getattr(pipe, "named_steps", {})
        if "mlp" in steps:
            structure = self._structure_mlp(name, cand, scale, steps["mlp"])
        elif "hgb" in steps:
            ests = list(steps["hgb"].estimators_)
            if not ests or not all(
                hasattr(e, "_predictors") and hasattr(e, "_baseline_prediction") for e in ests
            ):
                return {
                    "available": False,
                    "reason": f"The bundled surrogate ({name}) has no readable tree structure to draw.",
                }
            structure = self._structure_boosting(name, cand, scale, ests)
        else:
            return {
                "available": False,
                "reason": f"The bundled surrogate ({name}) has no drawable structure.",
            }
        cache[name] = structure
        out = dict(structure)
        out["candidates"] = self._candidates_public()
        return out

    def _mlp_activations(self, mlp, scale, x: np.ndarray) -> dict[str, Any]:
        """Every neuron's activation at one input row for a fitted MLP."""
        z = np.asarray(scale.transform(x), dtype=float)
        acts = z[0].tolist()
        layers_out = []
        for li, (W, b) in enumerate(zip(mlp.coefs_, mlp.intercepts_)):
            h = z @ np.asarray(W) + np.asarray(b)
            last = li == len(mlp.coefs_) - 1
            if not last:
                h = np.maximum(h, 0.0)  # relu
            layers_out.append([round(float(v), 4) for v in h[0].reshape(-1)])
            z = h
        return {
            "z": {f: round(float(acts[i]), 3) for i, f in enumerate(self.surrogate["features"])},
            "layers": layers_out,
            "n_layers": len(layers_out),
        }

    def surrogate_trace(
        self, params: dict[str, Any] | None, model: str | None = None
    ) -> dict[str, Any] | None:
        """Live state of the fitted surrogate at one slider setting.

        Returns the standardised inputs, the clipped prediction and, for a
        boosted-tree candidate, every tree's leaf value for this setting (the
        leaf values plus each head's baseline are the raw prediction before
        clipping); for the neural network candidate, every neuron's activation
        per layer. Plus a one-lever-at-a-time response curve for every lever
        and target with the other four held at the given settings.
        """
        if self.surrogate is None:
            return None
        s = self.surrogate
        feats = s["features"]
        vals = self._surrogate_params(params)
        x = np.array([[vals[f] for f in feats]], dtype=float)
        name, cand = self._candidate(model)
        pipe = cand["pipeline"]
        pred = self._surrogate_predict_raw(vals, cand)
        out: dict[str, Any] = {
            "params": vals,
            "prediction": {k: round(v, 2) for k, v in pred.items()},
            "model": {
                "family": name, "kind": cand.get("kind"),
                "selected": name == s["family"],
                "default_family": s["family"],
                "mean_heldout_r2": cand.get("mean_r2"),
            },
            "candidates": self._candidates_public(),
            # Same levers, every fitted candidate: lets the panel show the
            # boosted trees and the neural network side by side, live.
            "candidate_predictions": {
                cname: {k: round(v, 2) for k, v in self._surrogate_predict_raw(vals, ccand).items()}
                for cname, ccand in s["candidates"].items()
            },
        }
        steps = getattr(pipe, "named_steps", {})
        if "hgb" in steps:
            scale = steps["scale"]
            ests = list(steps["hgb"].estimators_)
            try:
                xs = scale.transform(x)[0]
                out["z"] = {f: round(float(xs[i]), 3) for i, f in enumerate(feats)}
                tables = self._surrogate_tables(ests)
                contributions: dict[str, list[float]] = {}
                baseline: dict[str, float] = {}
                xsv = xs.tolist()
                for k, est in zip(s["targets"], ests):
                    leaves = []
                    for feat, thr, left, right, leaf, val in tables[k]:
                        i = 0
                        while not leaf[i]:
                            i = left[i] if xsv[feat[i]] <= thr[i] else right[i]
                        leaves.append(round(val[i], 4))
                    contributions[k] = leaves
                    baseline[k] = round(float(est._baseline_prediction.ravel()[0]), 4)
                out["baseline"] = baseline
                out["contributions"] = contributions
                out["tree_counts"] = {k: len(v) for k, v in contributions.items()}
            except Exception as exc:  # internals vary across sklearn builds
                out["internals_error"] = str(exc)
        elif "mlp" in steps:
            try:
                mlp = steps["mlp"]
                out["mlp"] = self._mlp_activations(mlp, steps["scale"], x)
                out["n_layers"] = len(mlp.coefs_) + 1
            except Exception as exc:
                out["internals_error"] = str(exc)
        # All five sweeps go through one predict call: the multi-output
        # wrapper's per-call overhead is about as large as the trees themselves.
        npts = SURROGATE_CURVE_POINTS
        grids: list[tuple[str, np.ndarray]] = []
        blocks = []
        for fi, f in enumerate(feats):
            spec = s["param_specs"][f]
            grid = np.linspace(float(spec["min"]), float(spec["max"]), npts)
            block = np.tile(x, (npts, 1))
            block[:, fi] = grid
            grids.append((f, grid))
            blocks.append(block)
        raw_all = pipe.predict(np.vstack(blocks))
        curves: dict[str, Any] = {}
        for bi, (f, grid) in enumerate(grids):
            raw = raw_all[bi * npts:(bi + 1) * npts]
            ys: dict[str, list[float]] = {}
            for j, k in enumerate(s["targets"]):
                lo, hi = s["bounds"].get(k, (-np.inf, np.inf))
                ys[k] = [round(float(v), 3) for v in np.clip(raw[:, j], lo, hi)]
            curves[f] = {"x": [round(float(v), 4) for v in grid], "y": ys}
        out["curves"] = curves
        out["curve_points"] = npts
        out["note"] = (
            "Each point on a response curve is the fitted surrogate's prediction with one lever "
            "moved and the other four held at these settings, clipped to the range seen in training. "
            + (
                "Leaf values are the raw units of the boosted trees; baseline plus all leaf values is "
                "the prediction before clipping."
                if "hgb" in steps
                else "Neuron activations are the layer-by-layer values for this setting; the last "
                "layer is the raw prediction before clipping."
            )
        )
        return out

    # ------------------------------------------------------------------ route
    def _reconstruct(self, preds: np.ndarray, source: int, target: int) -> list[int]:
        path = [int(target)]
        node = int(target)
        guard = 0
        while node != source:
            node = int(preds[node])
            if node < 0 or guard > self.n_nodes:  # unreachable
                return []
            path.append(node)
            guard += 1
        path.reverse()
        return path

    def _path_len(self, lut: dict[tuple[int, int], int], path: list[int]) -> dict[str, Any]:
        """Length / bridge / class info for a node path in one graph structure."""
        if len(path) < 2:
            return {"length_m": 0.0, "bridges": 0, "classes": []}
        length = 0.0; bridges = 0; classes = []
        for a, b in zip(path[:-1], path[1:]):
            e = lut.get((min(a, b), max(a, b)))
            if e is None:
                continue
            length += float(self.length[e])
            bridges += int(self.bridge[e])
            classes.append(self.cls[e])
        return {"length_m": length, "bridges": bridges, "classes": sorted(set(classes))}

    def _hub_public(self, hub: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
        d = {
            "id": hub["id"], "name": hub["name"], "type": hub["type"],
            "lat": round(float(hub["lat"]), 6), "lng": round(float(hub["lon"]), 6),
            "coordinates": [round(float(hub["lat"]), 6), round(float(hub["lon"]), 6)],
            "elevation_m": round(float(hub["elevation_m"]), 0) if np.isfinite(hub["elevation_m"]) else None,
            "osm_id": hub["osm_id"], "operational_status": hub["operational_status"],
        }
        if extra:
            d.update(extra)
        return d

    # ------------------------------------------------------ delay on the map
    def _coord_dist_m(self, a: list[float], b: list[float]) -> float:
        """Great-circle distance in metres between two [lat, lng] points."""
        lat1, lng1 = math.radians(float(a[0])), math.radians(float(a[1]))
        lat2, lng2 = math.radians(float(b[0])), math.radians(float(b[1]))
        h = (math.sin((lat2 - lat1) / 2.0) ** 2
             + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2.0) ** 2)
        return 2.0 * 6_371_000.0 * math.asin(min(1.0, math.sqrt(h)))

    def _edge_delay(self, e: int, cond: "Condition") -> dict[str, Any]:
        """Visible per-segment delay for one road edge: clear time, snow time,
        added minutes and the speed it is driven (or walked) at."""
        cls = self.cls[e]
        f = cond.factor_for(cls)
        base_min = float(self.base[e])
        length_m = float(self.length[e])
        if f > 0:
            leg = "vehicle"
            snow_min = base_min / f
        else:
            leg = "foot"
            snow_min = length_m / 1000.0 / self.over_snow_kph * 60.0
        cleared_class = LINK_PARENT.get(cls, cls)
        return {
            "leg": leg,
            "road_class": cls,
            "road_class_label": CLASS_LABELS.get(cls, cls),
            "length_m": round(length_m, 1),
            "base_min": round(base_min, 3),
            "snow_min": round(snow_min, 3),
            "added_min": round(snow_min - base_min, 3),
            "multiplier": round(snow_min / base_min, 2) if base_min > 1e-9 else None,
            "speed_clear_kph": round((length_m / 1000.0) / (base_min / 60.0), 1) if base_min > 1e-9 else None,
            "speed_snow_kph": round((length_m / 1000.0) / (snow_min / 60.0), 1) if snow_min > 1e-9 else None,
            "factor": round(float(f), 2),
            "closed": bool(f <= 0),
            "closure_threshold_cm": self.closure_cm.get(cleared_class),
        }

    def _delay_segments(self, coords: list[list[float]], legs: list[str],
                        path: list[int], cond: "Condition",
                        approach_min: float | None = None,
                        approach_m: float | None = None,
                        trail_charge_m: float | None = None) -> dict[str, Any]:
        """Per-segment breakdown along a drawn route (one entry per
        route_coords segment, keyed by index ``i``), plus a by-road-class
        summary. Segment i joins route_coords[i] -> route_coords[i + 1].
        The final walked approach uses the same charged walk time and
        distance as the ETA (``approach_min`` / ``approach_m``) so the
        segment sums match the headline time; off-road trail segments are
        scaled to the modelled trail length ``trail_charge_m``."""
        n_path = max(0, len(path) - 1)
        segs: list[dict[str, Any]] = []
        trail_walk_min = 0.0
        trail_len_m = 0.0
        trail_coord_m = 0.0
        trail_scale = 1.0
        if trail_charge_m is not None and trail_charge_m > 0:
            for i, leg in enumerate(legs):
                if i + 1 < len(coords) and i >= n_path and leg != "approach":
                    trail_coord_m += self._coord_dist_m(coords[i], coords[i + 1])
            if trail_coord_m > 1e-6:
                trail_scale = float(trail_charge_m) / trail_coord_m
        for i, leg in enumerate(legs):
            if i + 1 >= len(coords):
                break
            seg = None
            if i < n_path:
                a, b = path[i], path[i + 1]
                e = self._drv_lut.get((min(a, b), max(a, b)))
                if e is not None:
                    seg = self._edge_delay(e, cond)
            if seg is None:
                # Walked part that is not a drivable edge: off-road trail or
                # the final hop from the mapped road to the pin.
                coord_m = self._coord_dist_m(coords[i], coords[i + 1])
                if leg == "approach" and approach_min is not None:
                    # The ETA charges one walk time for the whole off-road
                    # approach (trail + final hop to the pin); trail segments
                    # are already in segs, so the final hop gets the rest.
                    length_m = max(0.0, float(approach_m) - trail_len_m) if approach_m is not None else coord_m
                    walk_min = max(0.0, float(approach_min) - trail_walk_min)
                else:
                    length_m = coord_m * (trail_scale if (i >= n_path and leg != "approach") else 1.0)
                    walk_min = length_m / 1000.0 / self.foot_kph * 60.0
                    if leg != "approach" and i >= n_path:
                        trail_walk_min += walk_min
                        trail_len_m += length_m
                seg = {
                    "leg": "approach" if leg == "approach" else "foot",
                    "road_class": "approach" if leg == "approach" else "trail",
                    "road_class_label": ("Walk from road to pin" if leg == "approach" else "Mapped trail (walked)"),
                    "length_m": round(length_m, 1),
                    "base_min": round(walk_min, 3),
                    "snow_min": round(walk_min, 3),
                    "added_min": 0.0,
                    "multiplier": 1.0,
                    "speed_clear_kph": round(self.foot_kph, 1),
                    "speed_snow_kph": round(self.foot_kph, 1),
                    "factor": 1.0,
                    "closed": False,
                    "closure_threshold_cm": None,
                }
            seg["i"] = i
            segs.append(seg)

        agg: dict[str, dict[str, Any]] = {}
        for s in segs:
            k = s["road_class"]
            a = agg.get(k)
            if a is None:
                a = agg[k] = {
                    "road_class": k, "road_class_label": s["road_class_label"],
                    "leg": s["leg"], "closed": s["closed"],
                    "length_m": 0.0, "base_min": 0.0, "snow_min": 0.0,
                    "added_min": 0.0, "segments": 0,
                    "closure_threshold_cm": s["closure_threshold_cm"],
                }
            a["length_m"] += float(s["length_m"])
            a["base_min"] += float(s["base_min"])
            a["snow_min"] += float(s["snow_min"])
            a["added_min"] += float(s["added_min"])
            a["segments"] += 1
        by_class = []
        for a in agg.values():
            km = a["length_m"] / 1000.0
            a["length_m"] = round(a["length_m"], 1)
            a["length_km"] = round(km, 2)
            a["base_min"] = round(a["base_min"], 1)
            a["snow_min"] = round(a["snow_min"], 1)
            a["added_min"] = round(a["added_min"], 1)
            a["multiplier"] = round(a["snow_min"] / a["base_min"], 2) if a["base_min"] > 1e-9 else None
            a["speed_clear_kph"] = round(km / (a["base_min"] / 60.0), 1) if a["base_min"] > 1e-9 else None
            a["speed_snow_kph"] = round(km / (a["snow_min"] / 60.0), 1) if a["snow_min"] > 1e-9 else None
            by_class.append(a)
        by_class.sort(key=lambda x: (-x["added_min"], -x["snow_min"]))
        total_base = sum(float(s["base_min"]) for s in segs)
        total_snow = sum(float(s["snow_min"]) for s in segs)
        return {
            "segments": segs,
            "summary": {
                "length_km": round(sum(float(s["length_m"]) for s in segs) / 1000.0, 2),
                "base_min": round(total_base, 1),
                "snow_min": round(total_snow, 1),
                "added_min": round(total_snow - total_base, 1),
                "multiplier": round(total_snow / total_base, 2) if total_base > 1e-9 else None,
                "by_class": by_class,
            },
        }

    def _assemble_route(self, path: list[int], cond: "Condition", core_path: list[int],
                        off_road: bool, end_lat: float, end_lng: float,
                        approach_min: float | None = None,
                        approach_m: float | None = None,
                        trail_charge_m: float | None = None) -> dict[str, Any]:
        """Build coords, legs and per-segment delay for a hub -> pin route."""
        legs: list[str] = []
        vehicle_m = 0.0
        foot_m = 0.0
        for a_, b_ in zip(path[:-1], path[1:]):
            e = self._drv_lut.get((min(a_, b_), max(a_, b_)))
            closed_edge = e is not None and cond.factor_for(self.cls[e]) <= 0
            legs.append("foot" if closed_edge else "vehicle")
            if e is not None:
                if closed_edge:
                    foot_m += float(self.length[e])
                else:
                    vehicle_m += float(self.length[e])
        closed_on_path = "foot" in legs
        plen = self._path_len(self._drv_lut, path)
        coords = self._node_coords(path)

        def append_pin() -> None:
            if not coords:
                coords.append([end_lat, end_lng])
                return
            last = coords[-1]
            if abs(last[0] - end_lat) > 1e-5 or abs(last[1] - end_lng) > 1e-5:
                legs.append("approach")
                coords.append([end_lat, end_lng])

        if off_road:
            for node in core_path:
                c = self._node_coord(node)
                if coords and coords[-1] == c:
                    continue
                legs.append("foot")
                coords.append(c)
        append_pin()
        delay = self._delay_segments(coords, legs, path, cond,
                                     approach_min=approach_min, approach_m=approach_m,
                                     trail_charge_m=trail_charge_m)
        return {
            "route_coords": coords,
            "route_legs": legs,
            "closed_on_path": closed_on_path,
            "vehicle_on_route_m": round(vehicle_m, 1),
            "foot_on_route_m": round(foot_m, 1),
            "distance_km": round(plen["length_m"] / 1000.0, 2),
            "road_classes": plen["classes"],
            "bridges": int(plen["bridges"]),
            "delay_segments": delay["segments"],
            "route_delay": delay["summary"],
        }

    def simulate(self, lat: float, lng: float, snowfall_cm: float | None = None,
                 has_chains: bool = False, storm_params: dict[str, Any] | None = None,
                 is_snowing: bool | None = None) -> dict[str, Any]:
        pad = 0.02
        if not (self.w - pad <= lng <= self.e + pad and self.s - pad <= lat <= self.n + pad):
            raise ValueError(
                f"({lat:.4f}, {lng:.4f}) is outside the Gulmarg study area "
                f"[{self.s}, {self.w}] to [{self.n}, {self.e}] (lat, lng)."
            )
        terr = self.point_terrain(lng, lat)
        surro = self.surrogate_predict(storm_params)
        if snowfall_cm is None:
            if surro is None:
                raise ValueError("snowfall_cm is required (no surrogate model is loaded)")
            snowfall_cm = surro["prediction"]["loading_snow_cm"]
            snow_basis = "surrogate prediction of fresh snow in the heaviest 24 h (Storm Lab baseline forecast)"
        else:
            snow_basis = "user-set lying snow depth (what-if scenario)"
        snow_cm = float(max(0.0, snowfall_cm))
        snowing = (snow_cm >= 1.0) if is_snowing is None else bool(is_snowing)
        cond = self.condition(snow_cm, bool(has_chains), snowing)

        # ---- where did the user click? -----------------------------------
        # Off the drivable network (e.g. Apharwat / Kongdori bowl) the drivable
        # node is the road head: the vehicle leg ends there and a foot approach
        # continues over the core graph (which includes the high summer tracks).
        drv_node, snap_drv = self._nearest(lng, lat, self.drivable_mask)
        core_node, snap_core = self._nearest(lng, lat, self.core_mask)
        # Measured to the nearest drivable road *segment*, not just the nearest
        # node, so a pin beside a road is never treated as open country.
        gap_m = self._road_gap_m(lng, lat)
        off_road = gap_m > float(self.meta["graph"]["drivable_snap_limit_m"])
        target_node = drv_node

        w_veh = self._weights(self._drv_struct, cond=cond, mode="vehicle")
        w_eff = self._weights(self._drv_struct, cond=cond, mode="effective")
        dist_veh, _ = self._dijkstra(w_veh, target_node)
        dist_eff, pred_eff = self._dijkstra(w_eff, target_node, pred=True)
        dist_clear = self._dijkstra(self._clear_veh, target_node)[0]

        # ---- pick the assigned unit ---------------------------------------
        best, best_t = None, float("inf")
        for h in self.hubs:
            hn = int(h["drivable_node"])
            if not self.drivable_mask[hn]:
                continue
            t = float(dist_eff[hn])
            if t < best_t:
                best, best_t = h, t
        if best is None or not math.isfinite(best_t):
            raise ValueError("No mapped emergency hub can reach this point on the drivable network.")
        hub = best
        hub_node = int(hub["drivable_node"])
        snow_eta = float(dist_eff[hub_node])
        vehicle_eta = float(dist_veh[hub_node])
        baseline_eta = float(dist_clear[hub_node])

        # _reconstruct walks toward the Dijkstra source (the clicked point),
        # so reverse it: the dispatch route runs hub -> clicked point.
        hub_path = self._reconstruct(pred_eff, target_node, hub_node)[::-1]
        hub_path_len = self._path_len(self._drv_lut, hub_path)
        route_coords = self._node_coords(hub_path)

        # Per-edge classification along the routed road path: open classes are
        # driven, closed classes are walked. This lets the map draw the drive
        # and the walking leg separately instead of styling the whole route as
        # a footpath.
        hub_path_legs: list[str] = []
        vehicle_on_route_m = 0.0
        foot_on_route_m = 0.0
        for a_, b_ in zip(hub_path[:-1], hub_path[1:]):
            e = self._drv_lut.get((min(a_, b_), max(a_, b_)))
            closed_edge = e is not None and cond.factor_for(self.cls[e]) <= 0
            hub_path_legs.append("foot" if closed_edge else "vehicle")
            if e is not None:
                if closed_edge:
                    foot_on_route_m += float(self.length[e])
                else:
                    vehicle_on_route_m += float(self.length[e])
        route_legs = list(hub_path_legs)
        closed_on_path = "foot" in hub_path_legs
        eta_mode = "mixed_vehicle_and_foot" if closed_on_path else "vehicle"

        drive_km = round(hub_path_len["length_m"] / 1000.0, 2)
        end_lat, end_lng = round(float(lat), 6), round(float(lng), 6)

        def _append_pin() -> None:
            """Final hop from the mapped network to the pin itself."""
            if not route_coords:
                route_coords.append([end_lat, end_lng])
                return
            last = route_coords[-1]
            if abs(last[0] - end_lat) > 1e-5 or abs(last[1] - end_lng) > 1e-5:
                route_legs.append("approach")
                route_coords.append([end_lat, end_lng])

        # The last metres from the mapped road to the pin. KangriNAV's road graph
        # has no driveways, forecourts or building entrances, so when the pin
        # is more than a few metres off the carriageway the hop is walked at
        # the over-snow foot speed instead of being drawn as a free beeline.
        approach_m = 0.0 if off_road or gap_m <= APPROACH_WALK_MIN_M else float(gap_m)
        foot_total_m = 0.0
        off_info = None
        core_path: list[int] = []
        approach_added_min = 0.0
        if off_road:
            # ---- off-road: road head -> foot approach (KangriNAV trail network) ---
            # Foot route over the full core graph (includes the high summer
            # tracks), chosen by length rather than travel time.
            if core_node != drv_node:
                w_len = self._weights(self._core_struct, mode="length")
                d_len, pred_len = self._dijkstra(w_len, drv_node, pred=True)
                if np.isfinite(d_len[core_node]):
                    core_path = self._reconstruct(pred_len, drv_node, core_node)[::-1]
            foot_path_m = 0.0
            if len(core_path) >= 2:
                for a_, b_ in zip(core_path[:-1], core_path[1:]):
                    e = self._core_lut.get((min(a_, b_), max(a_, b_)))
                    if e is not None:
                        foot_path_m += float(self.length[e])
            foot_total_m = foot_path_m + snap_core
            foot_min = foot_total_m / 1000.0 / self.foot_kph * 60.0
            approach_added_min = foot_min
            snow_eta += foot_min
            baseline_eta += foot_min
            # route_coords: hub -> ... -> road head, then the foot trail, then the point
            for node in core_path:
                c = self._node_coord(node)
                if route_coords and route_coords[-1] == c:
                    continue
                route_legs.append("foot")
                route_coords.append(c)
            _append_pin()
            e_along = [float(self.elev[i]) for i in ([drv_node] + core_path[1:]) if np.isfinite(self.elev[i])]
            gain = float(sum(max(0.0, b - a) for a, b in zip(e_along[:-1], e_along[1:]))) if len(e_along) > 1 else 0.0
            off_info = {
                "reason": (
                    f"The clicked point is {gap_m / 1000.0:.2f} km from the nearest drivable road "
                    f"(foot-approach limit {float(self.meta['graph']['drivable_snap_limit_m']):.0f} m). "
                    "High summer tracks here are excluded from the drivable network."
                ),
                "road_head": {
                    "lat": round(float(self.coords[drv_node, 1]), 6),
                    "lng": round(float(self.coords[drv_node, 0]), 6),
                    "elevation_m": round(float(self.elev[drv_node]), 0) if np.isfinite(self.elev[drv_node]) else None,
                },
                "distance_from_drivable_road_m": round(float(gap_m), 0),
                "nearest_trail_distance_m": round(float(snap_core), 0),
                "foot_approach_m": round(float(foot_total_m), 0),
                "foot_approach_min": round(float(foot_min), 1),
                "elevation_gain_on_approach_m": round(float(gain), 0),
                "assumed_foot_speed_kph": self.foot_kph,
                "rescue_mode": "foot_approach_from_road_head",
                "assigned_unit_note": (
                    "No Ski Patrol base is mapped in OpenStreetMap for this area, so no ski-patrol unit "
                    "is assigned. The approach is modelled as a foot party leaving the nearest drivable "
                    "road head at the assumed snow speed, not as a helicopter or ski lift."
                ),
                "caveat": (
                    "The foot route follows mapped OpenStreetMap tracks and trails only. Ski runs, "
                    "informal boot-packs and lift access are not in the graph, so the walking approach "
                    "can be much longer than local knowledge would suggest. Planning estimate only."
                ),
                "vehicle_accessible": False,
            }
            drive_km = round(drive_km, 2)
            hub_snap_m = round(float(hub.get("drivable_snap_m", 0.0)), 0)
        else:
            if approach_m > 0.0:
                walk_min = approach_m / 1000.0 / self.foot_kph * 60.0
                approach_added_min = walk_min
                snow_eta += walk_min
                baseline_eta += walk_min
            _append_pin()
            hub_snap_m = round(float(hub.get("drivable_snap_m", 0.0)), 0)
        approach_km = round((snap_core if off_road else approach_m) / 1000.0, 2)
        foot_km_total = round((foot_on_route_m + (foot_total_m if off_road else approach_m)) / 1000.0, 2)

        delay = float(snow_eta - baseline_eta)
        mult = float(snow_eta / baseline_eta) if baseline_eta > 1e-9 else float("nan")
        risk = _risk_level(snow_eta, eta_mode, baseline_eta, snow_cm)

        # ---- visible delay along the dispatch route ------------------------
        approach_charge_m = (foot_total_m if off_road else approach_m)
        hub_delay = self._delay_segments(
            route_coords, route_legs, hub_path, cond,
            approach_min=approach_added_min, approach_m=approach_charge_m,
            trail_charge_m=(foot_total_m - float((off_info or {}).get("nearest_trail_distance_m", 0.0))) if off_road else None,
        )

        # ---- which medical facility is the better choice? ------------------
        # Scored on the same distance fields the dispatch ETA uses (no
        # surrogate, no extra model): travel time under current snow plus a
        # clinic penalty and a walk-only penalty. Police excluded.
        care_options: list[dict[str, Any]] = []
        care_nodes: dict[str, int] = {}
        for h in self.hubs:
            if str(h.get("type")) not in MEDICAL_HUB_TYPES:
                continue
            hn = int(h["drivable_node"])
            if not bool(self.drivable_mask[hn]):
                continue
            t_eff = float(dist_eff[hn])
            if not math.isfinite(t_eff):
                continue
            t_veh = float(dist_veh[hn])
            t_clr = float(dist_clear[hn])
            eta_min = t_eff + approach_added_min
            base_min = t_clr + approach_added_min
            veh_min = (t_veh + approach_added_min) if math.isfinite(t_veh) else None
            vehicle_ok = bool(veh_min is not None and not off_road)
            capability_penalty = 0.0 if h["type"] == "Hospital" else HOSPITAL_CHOICE_CLINIC_PENALTY_MIN
            walk_penalty = 0.0 if vehicle_ok else HOSPITAL_CHOICE_WALK_PENALTY_MIN
            score = eta_min + capability_penalty + walk_penalty
            pid = str(h["id"])
            care_nodes[pid] = hn
            care_options.append({
                "hub": self._hub_public(h),
                "type": h["type"],
                "capability": (
                    "Hospital — definitive emergency care"
                    if h["type"] == "Hospital"
                    else "Clinic — first aid / stabilisation"
                ),
                "snow_eta_min": round(eta_min, 1),
                "clear_eta_min": round(base_min, 1),
                "vehicle_eta_min": round(veh_min, 1) if veh_min is not None else None,
                "delay_min": round(eta_min - base_min, 1),
                "delay_multiplier": round(eta_min / base_min, 2) if base_min > 1e-9 else None,
                "score": round(score, 1),
                "penalty": {
                    "capability_min": round(capability_penalty, 1),
                    "walk_only_min": round(walk_penalty, 1),
                    "total_min": round(capability_penalty + walk_penalty, 1),
                },
                "vehicle_accessible": vehicle_ok,
                "eta_mode": "vehicle" if vehicle_ok else "mixed_vehicle_and_foot",
            })
        care_options.sort(key=lambda o: (
            o["score"], o["snow_eta_min"],
            0 if o["type"] == "Hospital" else 1, o["hub"]["name"],
        ))
        care_options = care_options[:HOSPITAL_CHOICE_TOP_N]
        for i, o in enumerate(care_options):
            o["rank"] = i + 1
            o["recommended"] = i == 0
        if care_options:
            top = care_options[0]
            for o in care_options:
                if o is top:
                    parts = [f"Lowest score ({o['score']}): {o['snow_eta_min']} min travel under this snow"]
                else:
                    parts = [
                        f"+{round(o['score'] - top['score'], 1)} score vs recommended: "
                        f"{o['snow_eta_min']} min travel (+{round(o['snow_eta_min'] - top['snow_eta_min'], 1)} min)"
                    ]
                if o["penalty"]["capability_min"] > 0:
                    parts.append(f"+{o['penalty']['capability_min']:.0f} min clinic, not a hospital")
                if o["penalty"]["walk_only_min"] > 0:
                    parts.append(f"+{o['penalty']['walk_only_min']:.0f} min no vehicle access (walk only)")
                o["why"] = " · ".join(parts)
            o["recommended"] = False
            top["recommended"] = True

        nearest_hospital = next(
            (o for o in care_options if o["type"] == "Hospital" and o["vehicle_accessible"]), None
        ) or next((o for o in care_options if o["type"] == "Hospital"), None)

        recommended_care = care_options[0] if care_options else None
        care_route = None
        if recommended_care is not None:
            rec_id = str(recommended_care["hub"]["id"])
            rec_node = care_nodes.get(rec_id)
            if rec_node is not None:
                if int(rec_node) == hub_node:
                    care_route = {
                        "hub": recommended_care["hub"],
                        "route_coords": route_coords,
                        "route_legs": route_legs,
                        "closed_on_path": closed_on_path,
                        "vehicle_on_route_m": round(vehicle_on_route_m, 1),
                        "foot_on_route_m": round(foot_on_route_m, 1),
                        "distance_km": round(drive_km + (foot_total_m if off_road else approach_m) / 1000.0, 2),
                        "road_classes": hub_path_len["classes"],
                        "bridges": int(hub_path_len["bridges"]),
                        "delay_segments": hub_delay["segments"],
                        "route_delay": hub_delay["summary"],
                    }
                else:
                    care_path = self._reconstruct(pred_eff, target_node, rec_node)[::-1]
                    if len(care_path) >= 1:
                        asm = self._assemble_route(
                            care_path, cond, core_path if off_road else [], off_road,
                            end_lat, end_lng,
                            approach_min=approach_added_min, approach_m=approach_charge_m,
                            trail_charge_m=(foot_total_m - float((off_info or {}).get("nearest_trail_distance_m", 0.0))) if off_road else None,
                        )
                        care_route = {"hub": recommended_care["hub"], **asm}

        # ---- advisory text ---------------------------------------------------
        closed_labels = [CLASS_LABELS.get(c, c) for c in sorted(cond.closed)]
        route_classes = hub_path_len["classes"]
        route_closed = [CLASS_LABELS.get(c, c) for c in route_classes if cond.factor_for(c) <= 0]
        warnings: list[str] = []
        if closed_on_path:
            if off_road:
                warnings.append(
                    "The road toward the road head is on a road class shut at this snow depth ("
                    + ", ".join(route_closed) + "), so that stretch is walked: "
                    f"{foot_on_route_m / 1000.0:.1f} km at {self.over_snow_kph:.0f} km/h, before the foot "
                    "approach from the road head.")
            else:
                warnings.append(
                    "Part of this route is on a road class shut at this snow depth ("
                    + ", ".join(route_closed) + "). Vehicle access is lost for "
                    f"{foot_on_route_m / 1000.0:.1f} km of the {drive_km:.1f} km route, modelled as on foot at "
                    f"{self.over_snow_kph:.0f} km/h.")
        if not off_road and not closed_on_path:
            open_on_route = [c for c in route_classes if cond.factor_for(c) > 0 and cond.factor_for(c) < 0.999]
            slows = ", ".join(f"{CLASS_LABELS.get(c, c)} {cond.factor_for(c):.2f}x" for c in open_on_route)
            if slows:
                warnings.append("Open but slowed by lying snow: " + slows + ".")
        if cond.closed and not route_closed:
            warnings.append("Road classes shut in this scenario: " + ", ".join(closed_labels) + ". Your route stays on open classes.")
        if snow_cm >= 100.0:
            warnings.append(
                f"Extreme snow depth scenario ({snow_cm:.0f} cm lying snow): every road class is modelled "
                "as overwhelmed and response is on foot or not possible by vehicle. This is a what-if "
                "stress scenario, not a forecast."
            )
        if hub_path_len["bridges"] > 0 and not off_road:
            warnings.append(f"Route crosses {hub_path_len['bridges']} mapped bridge(s); bridge condition is not monitored by this simulator.")
        if approach_m > 40.0 and not off_road:
            # Only claim the road stretch is driven when the road classes on
            # the route are actually open at this snow depth.
            tail = (
                ""
                if closed_on_path
                else " The route up to the road is driven as normal."
            )
            warnings.append(
                f"The pin is {approach_m:.0f} m from the nearest mapped road, so the last stretch is walked "
                f"at {self.foot_kph:.0f} km/h.{tail}"
            )
        if off_road:
            warnings.append(off_info["reason"])

        advice = _advice(snow_cm, has_chains, cond, eta_mode, off_road, terr, closed_on_path, self, approach_m)
        if hub.get("osm_kind") == "police":
            warnings.append("The fastest mapped responder is a police post, which is not a medical facility.")

        payload = {
            "request": {
                "lat": round(float(lat), 6), "lng": round(float(lng), 6),
                "snowfall_cm": round(snow_cm, 2), "has_chains": bool(has_chains),
                "snowfall_basis": snow_basis,
            },
            "baseline_eta_min": round(baseline_eta, 1),
            "snow_eta_min": round(snow_eta, 1),
            "delay_min": round(delay, 1),
            "delay_multiplier": round(mult, 2) if math.isfinite(mult) else None,
            "eta_mode": eta_mode,
            "snow_vehicle_eta_min": round(vehicle_eta, 1) if math.isfinite(vehicle_eta) and not off_road else None,
            "vehicle_accessible": bool((not off_road) and (not closed_on_path)),
            "nearest_hub": self._hub_public(hub, {
                "road_distance_km": drive_km,
                "snap_distance_m": hub_snap_m,
                "assigned_as": "fastest mapped responder under these conditions" + (" (road head for foot approach)" if off_road else ""),
            }),
            "route_coords": route_coords,
            # One entry per route_coords segment: "vehicle" (driven on an open
            # road class), "foot" (closed road class or off-road trail walked)
            # or "approach" (final walk from the mapped network to the pin).
            "route_legs": route_legs,
            "route_summary": {
                "distance_km": round(drive_km + (foot_total_m if off_road else approach_m) / 1000.0, 2),
                "driven_km": drive_km,
                "vehicle_km": round(vehicle_on_route_m / 1000.0, 2),
                "walk_closed_km": round(foot_on_route_m / 1000.0, 2),
                "approach_km": approach_km,
                "foot_km": foot_km_total,
                "snap_distance_m": round(float(snap_drv), 0),
                "off_road_distance_m": round(float(gap_m), 0),
                "road_classes": route_classes,
                "bridges_crossed": int(hub_path_len["bridges"]),
            },
            "citizen_impact": {
                "risk_level": risk,
                "road_status": (
                    "off_road" if off_road else
                    ("closed_to_vehicles" if closed_on_path else ("slowed" if snow_cm >= 1.0 else "clear"))
                ),
                "road_status_text": _status_text(
                    off_road, closed_on_path, snow_cm, eta_mode, approach_m,
                    whole_route_closed=bool(hub_path_legs) and foot_on_route_m >= 0.995 * float(hub_path_len["length_m"]),
                ),
                "blockage_warnings": warnings,
                "safety_advice": advice,
                "elevation_m": terr["elevation_m"],
                "slope_deg": terr["slope_deg"],
            },
            "off_road_rescue": bool(off_road),
            "off_road_details": off_info,
            # Visible traffic/delay model: one entry per route_coords segment
            # (route_delay_segments[i] joins route_coords[i] -> [i + 1]).
            "route_delay_segments": hub_delay["segments"],
            "route_delay": hub_delay["summary"],
            "delay_model": {
                "method": (
                    "Each road segment on the route: clear-weather free-flow time is divided by the "
                    "winter speed factor for its OSM road class; a class at or above its closure "
                    "threshold is walked at the over-snow speed instead. Added minutes are summed "
                    "along the route."
                ),
                "is_live_traffic": False,
                "note": (
                    "Modelled delay, not live traffic: no congestion, queuing, parked vehicles or "
                    "ploughing progress are observed or simulated."
                ),
            },
            # Hospital-choice algorithm: every mapped medical facility ranked on
            # its own snow route from this pin.
            "care_options": care_options,
            "recommended_care": recommended_care,
            "nearest_hospital": nearest_hospital,
            "care_route": care_route,
            "care_choice": {
                "method": (
                    "Every mapped Hospital and Clinic is routed from this pin on the snow road model "
                    "and scored: score = travel time under current snow + "
                    f"{HOSPITAL_CHOICE_CLINIC_PENALTY_MIN:.0f} min if a Clinic (first aid, not definitive "
                    f"care) + {HOSPITAL_CHOICE_WALK_PENALTY_MIN:.0f} min if there is no vehicle access "
                    "(road class shut or off-road foot approach). Lowest score is recommended. Police "
                    "posts are excluded. Ties prefer the shorter travel time, then a Hospital."
                ),
                "clinic_penalty_min": HOSPITAL_CHOICE_CLINIC_PENALTY_MIN,
                "walk_only_penalty_min": HOSPITAL_CHOICE_WALK_PENALTY_MIN,
                "top_n": HOSPITAL_CHOICE_TOP_N,
                "excluded_types": ["Police"],
                "caveat": (
                    "Facility records are unverified OpenStreetMap entries: open, staffed and equipped "
                    "status is not confirmed. Simulation ranking only, not medical advice."
                ),
            },
            "conditions": {
                "snowfall_cm": round(snow_cm, 2),
                "snowing": bool(snowing),
                "regime": cond.name,
                "closed_classes": sorted(cond.closed),
                "speed_factors": {c: round(cond.factor_for(c), 2) for c in self.cls_names if c in cond.factors or c in cond.closed},
                "chains": {
                    "enabled": bool(has_chains),
                    "applied": bool(cond.chains_reopened),
                    "reopened_classes": list(cond.chains_reopened),
                    "rule": (
                        f"Simulated scenario lever (an assumption, not validated): on low-class roads "
                        f"({', '.join(LOW_CLASSES)}) snow chains raise the closure threshold by "
                        f"{int((CHAINS_CLOSURE_MULTIPLIER - 1) * 100)}% and give a {CHAINS_LOW_SPEED_FACTOR:.2f}x speed factor. "
                        "Higher classes are unchanged because their closure represents ploughing."
                    ),
                },
                "assumptions": [
                    "Closure thresholds and speed factors are KangriNAV planning assumptions, not published road-authority criteria.",
                    "Travel times are free-flow: no traffic, turn restrictions, one-way streets or ploughing progress.",
                    f"Movement over a closed road is on foot at {self.over_snow_kph:.0f} km/h (KangriNAV's over-snow speed).",
                ],
            },
            "valley_context": surro,
            "model_quality": self.model_quality(),
            "disclaimer": DISCLAIMER,
        }
        return payload

    def terrain_grid_public(self) -> dict[str, Any]:
        """Downsampled Copernicus DEM grid (metres) keyed by the study bbox."""
        if not self.elev_grid:
            return {"available": False}
        return {"available": True, **self.elev_grid}

    def forecast_public(self) -> dict[str, Any]:
        """The cached Open-Meteo forecast snapshot as a compact hourly series,
        plus a daily summary and a snowline derived from the forecast's
        freezing level. This is a cached external forecast product, not an
        observation and not live data."""
        f = self.forecast_series
        if not f:
            return {"available": False}
        times = list(f.get("times") or [])
        v = f.get("variables") or {}
        n = len(times)
        if n == 0:
            return {"available": False}

        def arr(key: str) -> list[Any]:
            a = list(v.get(key) or [])
            return a + [None] * max(0, n - len(a))

        temp = arr("temperature_2m")
        snow = arr("snowfall")
        prec = arr("precipitation")
        sdep = arr("snow_depth")
        flev = arr("freezing_level_height")
        wind = arr("wind_speed_10m")
        gust = arr("wind_gusts_10m")
        cloud = arr("cloud_cover")
        code = arr("weather_code")

        import datetime as _dt
        now_s = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:00")
        idx = 0
        for i, t in enumerate(times):
            if t <= now_s:
                idx = i
            else:
                break
        in_window = times[0] <= now_s <= times[-1]

        def _num(x: Any) -> float | None:
            try:
                return None if x is None else float(x)
            except (TypeError, ValueError):
                return None

        def wmo_text(c: Any) -> str:
            try:
                c = int(c)
            except (TypeError, ValueError):
                return "Unknown"
            return WMO_CODES.get(c, "Unknown")

        cur_t = _num(temp[idx])
        cur_fl = _num(flev[idx])
        # Surface rain/snow line: the forecast freezing level, or a 6.5 K/km
        # lapse estimate from the reference elevation if it is missing.
        if cur_fl is not None and math.isfinite(cur_fl):
            snowline = cur_fl
            snowline_basis = "forecast freezing-level height at the current hour"
        elif cur_t is not None:
            snowline = self.ref_elev + (cur_t - 0.5) / 6.5 * 1000.0
            snowline_basis = "6.5 K/km lapse estimate from the reference elevation"
        else:
            snowline = float("nan")
            snowline_basis = "not available"
        max_elev = float(np.nanmax(self.terrain_z))
        min_elev = float(np.nanmin(self.terrain_z))

        # Daily summary from the hourly series.
        days: dict[str, dict[str, Any]] = {}
        for i, t in enumerate(times):
            d = t[:10]
            row = days.setdefault(d, {"date": d, "snowfall_cm": 0.0, "precip_mm": 0.0,
                                      "tmin_c": None, "tmax_c": None, "wind_max_kph": None,
                                      "freezing_level_max_m": None, "code_midday": None})
            if snow[i] is not None:
                row["snowfall_cm"] += float(snow[i])
            if prec[i] is not None:
                row["precip_mm"] += float(prec[i])
            if temp[i] is not None:
                row["tmin_c"] = temp[i] if row["tmin_c"] is None else min(row["tmin_c"], temp[i])
                row["tmax_c"] = temp[i] if row["tmax_c"] is None else max(row["tmax_c"], temp[i])
            if wind[i] is not None:
                kph = float(wind[i]) * 3.6
                row["wind_max_kph"] = kph if row["wind_max_kph"] is None else max(row["wind_max_kph"], kph)
            if flev[i] is not None:
                row["freezing_level_max_m"] = flev[i] if row["freezing_level_max_m"] is None else max(row["freezing_level_max_m"], flev[i])
            if i % 24 == 12:
                row["code_midday"] = code[i]
        daily = []
        for d in sorted(days):
            r = days[d]
            daily.append({
                "date": r["date"],
                "snowfall_cm": round(r["snowfall_cm"], 2),
                "precip_mm": round(r["precip_mm"], 2),
                "tmin_c": None if r["tmin_c"] is None else round(r["tmin_c"], 1),
                "tmax_c": None if r["tmax_c"] is None else round(r["tmax_c"], 1),
                "wind_max_kph": None if r["wind_max_kph"] is None else round(r["wind_max_kph"], 1),
                "freezing_level_max_m": None if r["freezing_level_max_m"] is None else round(r["freezing_level_max_m"], 0),
                "weather": wmo_text(r["code_midday"] if r["code_midday"] is not None else 0),
            })

        def _sum_window(key_arr: list[Any], start: int, hours: int) -> float:
            vals = [x for x in key_arr[start:start + hours] if x is not None]
            return round(float(sum(vals)), 2)

        # Hourly series as compact parallel arrays.
        return {
            "available": True,
            "provider": f.get("provider", "Open-Meteo"),
            "label": f.get("label", ""),
            "fingerprint": f.get("fingerprint"),
            "is_stale": bool(f.get("is_stale", False)),
            "period": f.get("period") or f"{times[0]} to {times[-1]}",
            "requested_elevation_m": f.get("requested_elevation_m", self.ref_elev),
            "model_elevation_m": f.get("model_elevation_m"),
            "retrieved_at_utc": f.get("retrieved_at_utc"),
            "timezone": f.get("timezone", "UTC"),
            "times": times,
            "now_index": idx,
            "now": now_s + ":00Z",
            "now_in_window": in_window,
            "current": {
                "time": times[idx],
                "temperature_c": cur_t,
                "snowfall_cm": _num(snow[idx]),
                "precipitation_mm": _num(prec[idx]),
                "snow_depth_m": _num(sdep[idx]),
                "freezing_level_m": cur_fl,
                "wind_kph": None if _num(wind[idx]) is None else round(float(wind[idx]) * 3.6, 1),
                "wind_gust_kph": None if _num(gust[idx]) is None else round(float(gust[idx]) * 3.6, 1),
                "cloud_pct": _num(cloud[idx]),
                "weather_code": code[idx],
                "weather": wmo_text(code[idx]),
            },
            "snowline_m": None if not math.isfinite(snowline) else round(float(snowline), 0),
            "snowline_basis": snowline_basis,
            "snow_possible": bool(math.isfinite(snowline) and snowline < max_elev),
            "max_elevation_m": round(max_elev, 1),
            "min_elevation_m": round(min_elev, 1),
            "reference_elevation_m": self.ref_elev,
            "next_24h_snowfall_cm": _sum_window(snow, idx, 24),
            "next_48h_snowfall_cm": _sum_window(snow, idx, 48),
            "daily": daily,
            "hourly": {
                "temperature_c": temp,
                "snowfall_cm": snow,
                "precipitation_mm": prec,
                "snow_depth_m": sdep,
                "freezing_level_m": flev,
                "wind_kph": [None if w is None else round(float(w) * 3.6, 1) for w in wind],
                "cloud_pct": cloud,
                "weather_code": code,
            },
            "units": f.get("units") or {},
            "note": (
                "Cached external forecast product from Open-Meteo for Gulmarg town "
                f"({int(round(self.ref_elev))} m). A forecast, not an observation; valid "
                f"only for the cached period {f.get('period') or times[0] + ' to ' + times[-1]}."
            ),
        }

    def situation_public(self) -> dict[str, Any]:
        """The cached forecast as issued, run through the road model with no
        what-if levers: the forecast's own snow depth and snowline, the road
        classes open or shut at that depth, each reference place's route and
        ETA, and the surrogate's valley-wide outlook for the unmodified
        forecast.

        Every input is the cached external forecast product (a forecast, not
        an observation and not live data). Route times are the same free-flow
        simulation estimates as /simulate, with chains off and no sliders."""
        f = self.forecast_public()
        if not f or not f.get("available"):
            return {"available": False,
                    "reason": "No cached forecast snapshot is bundled with this backend."}
        cur = f.get("current") or {}
        depth_m = cur.get("snow_depth_m")
        if depth_m is None:
            return {"available": False,
                    "reason": "The cached forecast has no snow depth for its current hour."}
        lying_cm = round(max(0.0, float(depth_m) * 100.0), 1)
        snow_hour = cur.get("snowfall_cm")
        snowing = bool(snow_hour is not None and float(snow_hour) > 0)
        cond = self.condition(lying_cm, False, snowing)

        road_classes = []
        for c in sorted(self.closure_cm, key=lambda k: (-self.closure_cm[k], k)):
            if c not in self.cls_names:
                continue
            factor = cond.factor_for(c)
            road_classes.append({
                "class": c,
                "label": CLASS_LABELS.get(c, c),
                "closes_at_cm": round(float(self.closure_cm[c]), 0),
                "closed": bool(factor <= 0.0),
                "factor": round(float(factor), 2),
            })

        places = []
        for p in SITUATION_PLACES:
            try:
                res = self.simulate(lat=p["lat"], lng=p["lng"], snowfall_cm=lying_cm,
                                    is_snowing=snowing)
            except ValueError as exc:
                places.append({**p, "error": str(exc)})
                continue
            places.append({
                "id": p["id"], "name": p["name"], "note": p["note"],
                "lat": p["lat"], "lng": p["lng"],
                "baseline_eta_min": res["baseline_eta_min"],
                "snow_eta_min": res["snow_eta_min"],
                "delay_min": res["delay_min"],
                "delay_multiplier": res["delay_multiplier"],
                "eta_mode": res["eta_mode"],
                "vehicle_accessible": res["vehicle_accessible"],
                "nearest_hub": res["nearest_hub"],
                "recommended_care": res.get("recommended_care"),
                "nearest_hospital": res.get("nearest_hospital"),
                "care_options": res.get("care_options", []),
                "care_route": res.get("care_route"),
                "road_delay": res.get("road_delay"),
                "off_road_rescue": res["off_road_rescue"],
                "road_head": (res.get("off_road_details") or {}).get("road_head"),
                "route_summary": res["route_summary"],
                # Geometry for the map on the Real situation tab: the same
                # per-leg route the Overview draws for this pin at this depth.
                "route_coords": res["route_coords"],
                "route_legs": res["route_legs"],
                "citizen_impact": {
                    k: res["citizen_impact"][k]
                    for k in ("risk_level", "road_status", "road_status_text", "elevation_m")
                },
            })

        return {
            "available": True,
            "forecast": {
                "provider": f.get("provider"), "label": f.get("label"),
                "fingerprint": f.get("fingerprint"), "is_stale": f.get("is_stale"),
                "period": f.get("period"), "retrieved_at_utc": f.get("retrieved_at_utc"),
                "timezone": f.get("timezone"), "now": f.get("now"),
                "now_in_window": f.get("now_in_window"), "current": cur,
                "snowline_m": f.get("snowline_m"), "snowline_basis": f.get("snowline_basis"),
                "snow_possible": f.get("snow_possible"),
                "min_elevation_m": f.get("min_elevation_m"),
                "max_elevation_m": f.get("max_elevation_m"),
                "reference_elevation_m": f.get("reference_elevation_m"),
                "next_24h_snowfall_cm": f.get("next_24h_snowfall_cm"),
                "next_48h_snowfall_cm": f.get("next_48h_snowfall_cm"),
            },
            "lying_snow_cm": lying_cm,
            "snowing": snowing,
            "regime": cond.name,
            "snow_basis": "the forecast's modelled snow depth at Gulmarg town — not a measured depth",
            "road_classes": road_classes,
            "places": places,
            "outlook": self.surrogate_predict(None),
            "note": (
                "The forecast as issued, with every Snow Lab lever at its default. Lying snow is "
                "the cached forecast's snow depth at Gulmarg town; routes and ETAs come from the "
                "road graph at that depth. The valley-wide figures are the fitted surrogate's "
                "prediction for the same unmodified forecast."
            ),
            "disclaimer": DISCLAIMER,
        }

    def model_quality(self) -> dict[str, Any]:
        return {
            "graph": self.meta["graph"],
            "terrain": {
                "source": self.meta["terrain"]["source"],
                "shape": self.meta["terrain"]["shape"],
                "slope_method": self.meta["terrain"]["slope_method"],
            },
            "forecast": self.meta.get("forecast"),
            "storm_lab_surrogate": (self.meta.get("storm_lab") or {}).get("surrogate"),
            "infrastructure": {
                "source": self.meta["infrastructure"]["source"],
                "retrieved_at_utc": self.meta["infrastructure"]["retrieved_at_utc"],
                "note": self.meta["infrastructure"]["note"],
            },
            "generated_at_utc": self.meta["generated_at_utc"],
        }

    def hubs_public(self) -> list[dict[str, Any]]:
        return [self._hub_public(h) for h in self.hubs]

    def meta_public(self) -> dict[str, Any]:
        return {
            "area": self.area,
            "graph": self.meta["graph"],
            "terrain": self.meta["terrain"],
            "forecast": self.meta.get("forecast"),
            "hubs": self.hubs_public(),
            "storm_lab": {
                "param_specs": self.meta["storm_lab"]["param_specs"],
                "targets": self.meta["storm_lab"]["targets"],
                "surrogate": self.surrogate and {
                    "family": self.surrogate["family"], "n_samples": self.surrogate["n_samples"],
                    "mean_heldout_r2": round(self.surrogate["mean_r2"], 3),
                    "metrics": self.surrogate["metrics"], "bounds": self.surrogate["bounds"],
                    "candidates": self._candidates_public(),
                },
            },
            "disclaimer": DISCLAIMER,
        }


def _risk_level(snow_eta_min: float, eta_mode: str, baseline_eta_min: float,
                snow_cm: float = 0.0) -> str:
    """Risk bands aligned with KangriNAV's TTES bands (15, 30, 60, 120, 240 min).

    Lying snow at or above 100 cm is classed critical on its own: at that
    depth even the ploughed high-class roads are modelled as overwhelmed.
    """
    if snow_eta_min > 120.0 or snow_cm >= 100.0:
        return "critical"
    if snow_eta_min > 60.0 or eta_mode != "vehicle":
        return "high"
    if snow_eta_min > 30.0:
        return "moderate"
    return "low"


def _status_text(off_road: bool, closed_on_path: bool, snow_cm: float, eta_mode: str,
                 approach_m: float = 0.0, whole_route_closed: bool = False) -> str:
    if off_road:
        if closed_on_path:
            return (
                "Pin is off the drivable road network, and the road toward the road head is closed at this "
                "snow depth: that stretch is walked, then a foot approach continues from the road head."
            )
        return "Pin is off the drivable road network: drive to the road head, then approach on foot."
    if closed_on_path:
        if whole_route_closed:
            return (
                "Pin is beside the road, but at this snow depth the whole road route to it is on a road "
                "class closed to vehicles: no vehicle route, so it is walked."
            )
        return (
            "Pin is beside the road, but part of the route is on a road class closed at this snow depth: "
            "no continuous vehicle route."
        )
    if snow_cm < 1.0:
        if approach_m > 40.0:
            return f"Road open; no snow effect applied. The last {approach_m:.0f} m from the road to the pin is walked."
        return "Road open; no snow effect applied."
    if approach_m > 40.0:
        return (
            "Road open to vehicles and slowed by lying snow; "
            f"the last {approach_m:.0f} m from the road to the pin is walked."
        )
    return "Road open to vehicles but slowed by lying snow."


def _advice(snow_cm: float, has_chains: bool, cond: "Condition", eta_mode: str, off_road: bool,
            terr: dict[str, Any], closed_on_path: bool, eng: GulmargEngine,
            approach_m: float = 0.0) -> list[str]:
    out: list[str] = []
    if off_road:
        out.append(
            "This pin is outside the drivable road network (more than "
            f"{float(eng.meta['graph']['drivable_snap_limit_m']):.0f} m from the nearest mapped road). "
            "Do not attempt to drive to it. A foot/ski-patrol ground approach from the nearest road head is "
            "modelled; no Ski Patrol base is mapped, so contact J&K Police / district control for an actual rescue.")
        if terr["slope_deg"] >= 30.0:
            out.append(
                f"The terrain at this point slopes about {terr['slope_deg']:.0f}°. This simulator does not "
                "assess avalanche probability; consult the official avalanche bulletin and local guides.")
        out.append(f"Approach only with winter equipment and company; assumed snow travel speed {eng.foot_kph:.0f} km/h.")
    if closed_on_path:
        out.append(
            "At this snow depth the vehicle cannot drive the whole route to this point: part of the mapped road "
            "is modelled as shut, so that stretch is on foot. Stay where you are if it is safe, keep warm, "
            "and call for help rather than walking a long route in deep snow.")
    if approach_m > 40.0 and not off_road:
        out.append(
            f"The pin is about {approach_m:.0f} m from the nearest mapped road (driveways and building "
            f"entrances are not in OpenStreetMap here), so the last stretch is modelled on foot at "
            f"{eng.foot_kph:.0f} km/h. This is a short approach from the road, not an off-road location.")
    if snow_cm >= 10.0 and not has_chains:
        out.append("Carry and fit snow chains or 4x4 equipment before travel; do not drive on snow without them.")
    if snow_cm >= 10.0 and has_chains and eta_mode != "vehicle":
        if cond.closed:
            out.append(
                "Chains are selected, but they only offset closures on low-class roads up to 1.5x their "
                "threshold. The closure on this route is on a class that ploughing governs or the depth "
                "is beyond that window, so the foot leg remains.")
        else:
            out.append(
                "Chains are selected and have reopened the low-class roads in the model, but this route "
                "is off the drivable network, so a foot approach still applies.")
    if eta_mode == "vehicle" and snow_cm >= 1.0:
        out.append("Allow extra time, keep headlights on, and check road status with the district administration before setting out.")
    if snow_cm >= 100.0:
        out.append(
            "At 100 cm or more of lying snow, do not travel by road at all. Shelter in place, keep warm "
            "and contact the district control room; road and avalanche conditions are beyond this model."
        )
    if snow_cm < 1.0:
        out.append("No snow effect is modelled at this depth. Standard mountain-road care applies.")
    out.append("Simulation estimate only; in a real emergency call the local authorities.")
    return out


class Condition:
    """KangriNAV's RoadCondition.from_snow plus the labelled chains scenario lever."""

    def __init__(self, name: str, factors: dict[str, float], closed: set[str], snow_depth_cm: float,
                 basis: str, eng: GulmargEngine):
        self.name = name; self.factors = factors; self.closed = closed
        self.snow_depth_cm = snow_depth_cm; self.basis = basis; self.eng = eng
        self.chains_reopened: list[str] = []

    def factor_for(self, road_class: str) -> float:
        cls = LINK_PARENT.get(road_class, road_class)
        if cls in self.closed:
            return 0.0
        return float(self.factors.get(cls, 1.0))

    def decision(self) -> dict[str, Any]:
        return {"name": self.name, "closed": sorted(self.closed),
                "factors": dict(self.factors), "snow_cm": self.snow_depth_cm}

    @classmethod
    def from_snow(cls, snow_depth_cm: float, has_chains: bool, is_snowing: bool,
                  eng: GulmargEngine) -> "Condition":
        # Base rule: KangriNAV's RoadCondition.from_snow, reproduced exactly.
        factors: dict[str, float] = {}
        closed: set[str] = set()
        for road_class, threshold in eng.closure_cm.items():
            if snow_depth_cm >= threshold:
                closed.add(road_class)
                continue
            ratio = snow_depth_cm / max(threshold, 1e-6)
            if snow_depth_cm < 1.0:
                f = eng.wfactors["clear"] if not is_snowing else 0.9
            elif ratio < 0.3:
                f = eng.wfactors["light_snow"]
            elif ratio < 0.7:
                f = eng.wfactors["heavy_snow"]
            else:
                f = eng.wfactors["ice"]
            factors[road_class] = f
        # Chains scenario lever: ONLY classes that the base rule closes, are
        # not ploughed first (LOW_CLASSES), and are within the multiplier
        # window are reopened, at the assumed CHAINS_LOW_SPEED_FACTOR. Roads
        # that were already open keep their base factor, so enabling chains
        # never makes a low-snow road look better than KangriNAV's base rule.
        reopened: list[str] = []
        if has_chains:
            for road_class in LOW_CLASSES:
                threshold = eng.closure_cm.get(road_class)
                if threshold is None or road_class not in closed:
                    continue
                if snow_depth_cm < threshold * CHAINS_CLOSURE_MULTIPLIER:
                    closed.discard(road_class)
                    factors[road_class] = CHAINS_LOW_SPEED_FACTOR
                    reopened.append(road_class)
        name = ("clear" if snow_depth_cm < 1 else
                "light snow" if snow_depth_cm < 10 else
                "heavy snow" if snow_depth_cm < 25 else
                "severe snow" if snow_depth_cm < 100 else "extreme snow")
        cond = cls(
            name=name, factors=factors, closed=closed, snow_depth_cm=float(snow_depth_cm),
            basis=(
                f"{snow_depth_cm:.0f} cm lying snow. Closure thresholds are per road class and are "
                "KangriNAV planning assumptions, not published criteria from any road authority."
                + (f" Snow chains lever reopened: {', '.join(sorted(reopened))} (assumed multipliers)."
                   if reopened else
                   (" Snow chains selected but no low-class road is in the window where they help." if has_chains else ""))
            ),
            eng=eng,
        )
        cond.chains_reopened = sorted(reopened)
        return cond
