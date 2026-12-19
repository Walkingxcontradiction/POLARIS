"""KangriNAV scientific validation experiments against independent public data.

Run from ``backend/``:

    python validation/run_validation.py            # all experiments (network needed for E1-E3)
    python validation/run_validation.py --offline  # only the experiments that need no network

Every downloaded input is cached under ``validation/data/`` so a run can be
reproduced and audited; delete that folder to re-fetch. Results go to
``validation/results/experiments.json``. A source that cannot be reached marks
its experiment BLOCKED; it is never replaced by synthetic data.

Experiments
-----------
E1  Forecast temperature skill by lead time: Open-Meteo previous-runs archive at
    Srinagar airport vs VISR METAR observations (Iowa Environmental Mesonet).
E2  Forecast precipitation-occurrence skill (POD/FAR/F1) at Srinagar airport.
E3  Forecast snow-on-ground vs MODIS Terra/Aqua NDSI snow cover at Gulmarg town
    (NASA GIBS). Presence only: satellite snow cover is not snow depth.
E4  DEM check: bundled Copernicus GLO-30 vs SRTM 30 m (OpenTopoData), and slope
    recomputed independently with Horn's method.
E5  Surrogate fidelity on fresh Latin-hypercube storms never used in training,
    against the full road-network model, with a mean-predictor baseline.
E6  Routing experiments: ETA monotonic in snow depth, stability under small
    pin moves, SOS destination type, closed classes never driven.
E7  Snow physics plausibility: phase partition, snow-to-liquid ratio and
    lever monotonicity.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import sys
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import numpy as np

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))

DATA = HERE / "data"
RESULTS = HERE / "results"
UA = {"User-Agent": "KangriNAV-validation/1.0 (research reproducibility script)"}

GULMARG = (34.04897, 74.39212, 2650.0)      # lat, lng, elevation (Gulmarg Market)
VISR = (33.987, 74.774, 1655.0)             # Srinagar airport (AIP)
WINTERS = [("2025-11-01", "2026-03-31"), ("2026-11-01", "2026-12-17")]


# --------------------------------------------------------------------- helpers
def fetch(url: str, cache_name: str, *, binary: bool = False, timeout: float = 60.0) -> Any:
    """GET with an on-disk cache so every input is kept as evidence."""
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / cache_name
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes() if binary else path.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers=UA)
    last: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed public hosts
                body = r.read()
            path.write_bytes(body)
            return body if binary else body.decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise ConnectionError(f"{type(last).__name__}: {last}")


def metrics_continuous(f: np.ndarray, o: np.ndarray) -> dict[str, Any]:
    m = np.isfinite(f) & np.isfinite(o)
    f, o = f[m], o[m]
    if len(f) < 3:
        return {"n": int(len(f))}
    e = f - o
    return {
        "n": int(len(f)),
        "mae": round(float(np.mean(np.abs(e))), 3),
        "rmse": round(float(np.sqrt(np.mean(e * e))), 3),
        "bias": round(float(np.mean(e)), 3),
        "corr": round(float(np.corrcoef(f, o)[0, 1]), 3),
    }


def metrics_categorical(fc: np.ndarray, ob: np.ndarray) -> dict[str, Any]:
    fc, ob = fc.astype(bool), ob.astype(bool)
    hits = int(np.sum(fc & ob)); fa = int(np.sum(fc & ~ob))
    miss = int(np.sum(~fc & ob)); cn = int(np.sum(~fc & ~ob))
    pod = hits / (hits + miss) if hits + miss else None
    far = fa / (hits + fa) if hits + fa else None
    prec = hits / (hits + fa) if hits + fa else None
    f1 = (2 * prec * pod / (prec + pod)) if (prec and pod) else None
    csi = hits / (hits + miss + fa) if hits + miss + fa else None
    n = hits + fa + miss + cn
    # Heidke skill score: accuracy relative to random chance.
    exp = ((hits + miss) * (hits + fa) + (cn + miss) * (cn + fa)) / n if n else 0
    hss = (hits + cn - exp) / (n - exp) if n and n != exp else None
    r = lambda x: None if x is None else round(float(x), 3)  # noqa: E731
    return {"n": n, "hits": hits, "false_alarms": fa, "misses": miss, "correct_negatives": cn,
            "accuracy": r((hits + cn) / n if n else None), "pod": r(pod), "far": r(far),
            "precision": r(prec), "recall": r(pod), "f1": r(f1), "csi": r(csi), "hss": r(hss),
            "base_rate_observed": r((hits + miss) / n if n else None)}


def daterange(a: str, b: str):
    d = dt.date.fromisoformat(a)
    e = dt.date.fromisoformat(b)
    while d <= e:
        yield d
        d += dt.timedelta(days=1)


# ------------------------------------------------------------- observations
def visr_metar(start: str, end: str) -> list[dict[str, Any]]:
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end) + dt.timedelta(days=1)
    q = urllib.parse.urlencode([
        ("station", "VISR"), ("network", "IN__ASOS"), ("data", "tmpf"), ("data", "wxcodes"),
        ("data", "p01m"), ("year1", a.year), ("month1", a.month), ("day1", a.day),
        ("year2", b.year), ("month2", b.month), ("day2", b.day), ("tz", "Etc/UTC"),
        ("format", "onlycomma"), ("missing", "M"), ("trace", "T"),
    ])
    text = fetch("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?" + q,
                 f"iem_visr_{start}_{end}.csv")
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            t = dt.datetime.strptime(r["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        tf = r.get("tmpf")
        rows.append({
            "time": t,
            "temp_c": (float(tf) - 32.0) * 5.0 / 9.0 if tf not in (None, "", "M") else float("nan"),
            "wx": (r.get("wxcodes") or "").strip() if r.get("wxcodes") not in ("M",) else "",
        })
    return rows


PRECIP_CODES = ("RA", "SN", "DZ", "SG", "PL", "GR", "GS", "SH", "TS")


def is_precip(wx: str) -> bool:
    if not wx:
        return False
    tokens = wx.replace("+", " ").replace("-", " ").split()
    # VC (in the vicinity) is not precipitation at the station.
    return any(any(c in t for c in PRECIP_CODES) and not t.startswith("VC") for t in tokens)


# ================================================================== experiments
def e1_e2_forecast_skill() -> list[dict[str, Any]]:
    leads = [1, 2, 3, 5]
    temp_vars = ["temperature_2m"] + [f"temperature_2m_previous_day{d}" for d in leads]
    prec_vars = ["precipitation"] + [f"precipitation_previous_day{d}" for d in leads]
    obs: list[dict[str, Any]] = []
    fc: dict[str, dict[str, float]] = {}
    for a, b in WINTERS:
        obs += visr_metar(a, b)
        q = urllib.parse.urlencode({
            "latitude": VISR[0], "longitude": VISR[1], "elevation": VISR[2],
            "hourly": ",".join(temp_vars + prec_vars), "start_date": a, "end_date": b, "timezone": "UTC",
        })
        js = json.loads(fetch("https://previous-runs-api.open-meteo.com/v1/forecast?" + q, f"om_prevruns_visr_{a}_{b}.json"))
        h = js["hourly"]
        for i, t in enumerate(h["time"]):
            fc[t] = {k: (h[k][i] if h.get(k) and h[k][i] is not None else float("nan")) for k in temp_vars + prec_vars}

    # Match each METAR to the forecast at the nearest hour (METARs at hh:30 -> round down/up).
    pairs = []
    for r in obs:
        t = r["time"]
        key = (t.replace(minute=0) + (dt.timedelta(hours=1) if t.minute >= 30 else dt.timedelta())).strftime("%Y-%m-%dT%H:00")
        if key in fc:
            pairs.append((r, fc[key]))
    n_obs = len(obs)

    by_lead = {}
    for d in [0] + leads:
        k = "temperature_2m" if d == 0 else f"temperature_2m_previous_day{d}"
        f = np.array([p[1][k] for p in pairs], dtype=float)
        o = np.array([p[0]["temp_c"] for p in pairs], dtype=float)
        by_lead[f"day{d}"] = metrics_continuous(f, o)
    e1 = {
        "id": "E1", "name": "Forecast 2 m temperature skill by lead time (Srinagar airport)",
        "status": "PARTIAL",
        "independent_data": ["VISR METAR archive (Iowa Environmental Mesonet)", "Open-Meteo previous-runs archive"],
        "period": WINTERS, "n_metar_reports": n_obs, "n_matched": len(pairs),
        "metrics_by_lead_day": by_lead,
        "method": "Hourly Open-Meteo best-match forecast issued d days before the valid time, at the airport "
                  "coordinates and elevation, vs the METAR temperature at the nearest hour. Temporally "
                  "independent: no model in KangriNAV was fitted to these observations.",
        "limitations": [
            "Validated at Srinagar airport (1,655 m, valley floor, ~35 km from Gulmarg), not at Gulmarg (2,650 m).",
            "No public routine observation station exists at Gulmarg, so Gulmarg forecast skill remains UNVERIFIED.",
            "METAR temperatures are whole degrees C (quantisation error up to 0.5 C).",
        ],
    }

    events = {}
    for d in [1, 2, 3]:
        k = f"precipitation_previous_day{d}"
        f = np.array([p[1][k] for p in pairs], dtype=float)
        o = np.array([is_precip(p[0]["wx"]) for p in pairs])
        m = np.isfinite(f)
        events[f"day{d}"] = metrics_categorical(f[m] >= 0.1, o[m])
    e2 = {
        "id": "E2", "name": "Forecast precipitation occurrence (hourly, >= 0.1 mm) vs METAR present weather",
        "status": "PARTIAL", "independent_data": ["VISR METAR present-weather codes"],
        "metrics_by_lead_day": events,
        "method": "Event = forecast hourly precipitation >= 0.1 mm; observed event = METAR present-weather "
                  "group with RA/SN/DZ/SG/PL/GR/GS/SH/TS at the station (VC excluded).",
        "limitations": [
            "Point occurrence at the airport, not snowfall amount at Gulmarg.",
            "METAR present weather is an instantaneous report; hourly accumulation is not observed.",
        ],
    }
    return [e1, e2]


def _modis_pixel(sensor: str, day: dt.date, lat: float, lng: float) -> dict[str, Any]:
    """NDSI value at a point from a GIBS 500 m tile (level 7, 2.25 deg tiles, 512 px)."""
    from PIL import Image

    deg = 2.25
    col = int((lng + 180.0) // deg)
    row = int((90.0 - lat) // deg)
    px = 512 / deg
    x = int(((lng + 180.0) - col * deg) * px)
    y = int(((90.0 - lat) - row * deg) * px)
    layer = f"MODIS_{sensor}_NDSI_Snow_Cover"
    url = (f"https://gibs.earthdata.nasa.gov/wmts/epsg4326/best/{layer}/default/"
           f"{day.isoformat()}/500m/7/{row}/{col}.png")
    raw = fetch(url, f"gibs/{layer}_{day.isoformat()}_{row}_{col}.png", binary=True)
    im = Image.open(io.BytesIO(raw))
    if im.mode != "P":
        return {"class": "unreadable"}
    vals = [im.getpixel((x + dx, y + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
    snow = [v for v in vals if 1 <= v <= 100]
    clear = [v for v in vals if v == 0]
    if len(snow) + len(clear) < 5:  # mostly cloud / night / missing
        return {"class": "obscured", "indices": vals}
    return {"class": "snow" if len(snow) > len(clear) else "no_snow",
            "ndsi_median": float(np.median(snow)) if snow else 0.0, "indices": vals}


def e3_snow_cover() -> dict[str, Any]:
    (DATA / "gibs").mkdir(parents=True, exist_ok=True)
    lat, lng, elev = GULMARG
    model: dict[str, float] = {}
    for a, b in WINTERS:
        q = urllib.parse.urlencode({"latitude": lat, "longitude": lng, "elevation": elev,
                                    "hourly": "snow_depth", "start_date": a, "end_date": b, "timezone": "UTC"})
        js = json.loads(fetch("https://historical-forecast-api.open-meteo.com/v1/forecast?" + q,
                              f"om_histfc_gulmarg_snowdepth_{a}_{b}.json"))
        for t, v in zip(js["hourly"]["time"], js["hourly"]["snow_depth"]):
            if t.endswith("T06:00") and v is not None:   # ~11:30 IST, between Terra and Aqua overpasses
                model[t[:10]] = float(v)
    rows = []
    errors = 0
    for a, b in WINTERS:
        for d in daterange(a, b):
            if d.isoformat() not in model:
                continue
            sat = None
            for sensor in ("Terra", "Aqua"):
                try:
                    r = _modis_pixel(sensor, d, lat, lng)
                except Exception:  # noqa: BLE001 - one missing tile is not a failed experiment
                    errors += 1
                    continue
                if r["class"] in ("snow", "no_snow"):
                    sat = {**r, "sensor": sensor}
                    break
            if sat:
                rows.append({"date": d.isoformat(), "modis": sat["class"], "sensor": sat["sensor"],
                             "model_depth_m": model[d.isoformat()]})
    if not rows:
        raise ConnectionError(f"no clear-sky MODIS days retrieved ({errors} tile errors)")
    ob = np.array([r["modis"] == "snow" for r in rows])
    out = {}
    for thr in (0.01, 0.05):
        fc = np.array([r["model_depth_m"] >= thr for r in rows])
        out[f"forecast_depth_ge_{int(thr * 100)}cm"] = metrics_categorical(fc, ob)
    (RESULTS).mkdir(parents=True, exist_ok=True)
    (RESULTS / "e3_snow_cover_days.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return {
        "id": "E3", "name": "Forecast snow on ground vs MODIS satellite snow cover at Gulmarg town",
        "status": "PARTIAL",
        "independent_data": ["NASA GIBS MODIS Terra/Aqua NDSI Snow Cover (MOD10A1/MYD10A1, 500 m)",
                             "Open-Meteo historical-forecast archive (snow_depth, 06 UTC)"],
        "n_clear_sky_days": len(rows), "tile_errors": errors,
        "metrics": out,
        "method": "3x3 pixel window (~1.5 km) centred on Gulmarg Market; snow if most clear pixels have "
                  "NDSI > 0, cloud/night/missing pixels excluded; days with no clear view on either sensor "
                  "dropped. Forecast snow present if modelled depth >= threshold.",
        "limitations": [
            "Satellite snow cover is presence, not depth; depth accuracy remains UNVERIFIED.",
            "Cloud-free days are biased toward fair weather, so storm days are under-sampled.",
            "Forest canopy around Gulmarg can hide snow from MODIS (false 'no snow').",
            "The colour-to-NDSI decoding relies on GIBS's published palette (index 0 no snow, 1-100 NDSI, 106 cloud).",
        ],
    }


def e4_terrain(engine) -> dict[str, Any]:
    rng = np.random.default_rng(20261219)
    w, s, e, n = engine.terrain_bbox
    pts = np.column_stack([rng.uniform(s + 0.005, n - 0.005, 90), rng.uniform(w + 0.005, e - 0.005, 90)])
    pts = np.vstack([pts, [[GULMARG[0], GULMARG[1]]]])
    locs = "|".join(f"{a:.5f},{b:.5f}" for a, b in pts)
    js = json.loads(fetch("https://api.opentopodata.org/v1/srtm30m?locations=" + locs, "opentopodata_srtm30m_91pts.json"))
    srtm = np.array([r.get("elevation") if r.get("elevation") is not None else np.nan for r in js["results"]], dtype=float)
    ours = np.array([engine.point_terrain(b, a)["elevation_m"] for a, b in pts], dtype=float)
    cmp = metrics_continuous(ours, srtm)
    # Independent slope recomputation (Horn 1981) from the bundled DEM.
    z = engine.terrain_z
    rows, cols = z.shape
    lat_mid = math.radians((s + n) / 2)
    dx = (e - w) / (cols - 1) * 111_320.0 * math.cos(lat_mid)
    dy = (n - s) / (rows - 1) * 110_540.0
    zp = np.pad(z, 1, mode="edge")
    a_, b_, c_ = zp[:-2, :-2], zp[:-2, 1:-1], zp[:-2, 2:]
    d_, f_ = zp[1:-1, :-2], zp[1:-1, 2:]
    g_, h_, i_ = zp[2:, :-2], zp[2:, 1:-1], zp[2:, 2:]
    gx = ((c_ + 2 * f_ + i_) - (a_ + 2 * d_ + g_)) / (8 * dx)
    gy = ((g_ + 2 * h_ + i_) - (a_ + 2 * b_ + c_)) / (8 * dy)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    inner = (slice(2, -2), slice(2, -2))
    sd = slope[inner] - engine.terrain_slope[inner]
    old_slope = np.load(BACKEND / "artifacts" / "terrain.npz")["slope_deg"].astype(float)
    old_sd = old_slope[inner] - slope[inner]
    return {
        "id": "E4", "name": "DEM elevation vs SRTM 30 m and independent slope recomputation",
        "status": "PASS" if cmp.get("mae", 99) < 25 and abs(float(np.median(sd))) < 1.0 else "PARTIAL",
        "independent_data": ["SRTM 30 m via OpenTopoData (independent radar DEM, 2000)"],
        "grid": {"shape": [rows, cols], "cell_m": [round(dx, 1), round(dy, 1)], "crs": "EPSG:4326 (WGS84 lon/lat)"},
        "elevation_vs_srtm": cmp,
        "gulmarg_market": {"bundled_m": float(ours[-1]), "srtm_m": float(srtm[-1])},
        "slope_recompute": {
            "engine_vs_independent_horn_median_diff_deg": round(float(np.median(sd)), 3),
            "engine_vs_independent_horn_p95_abs_diff_deg": round(float(np.percentile(np.abs(sd), 95)), 3),
            "bundled_30m_square_layer_median_overstatement_deg": round(float(np.median(old_sd)), 3),
            "bundled_30m_square_layer_p95_overstatement_deg": round(float(np.percentile(old_sd, 95)), 3),
            "cells_crossing_30deg_threshold_due_to_bug": int(np.sum((old_slope[inner] >= 30) != (slope[inner] >= 30))),
            "note": "Self-consistency check of the slope the engine serves (independent re-implementation), plus "
                    "the size of the defect in the bundled 30 m-square slope layer. Not an independent slope measurement.",
        },
        "limitations": [
            "Both DEMs are surface models of terrain; neither shows snowpack.",
            "Cell size is ~30 m east-west x ~40 m north-south; slopes on short road edges are unresolved (stated in graph warnings).",
            "No field survey: elevations are cross-checked against another dataset, not ground truth.",
        ],
    }


def e5_surrogate(engine) -> dict[str, Any]:
    from kangri_core.network_model import valley_run

    s = engine.surrogate
    feats = s["features"]
    specs = s["param_specs"]
    rng = np.random.default_rng(777)  # a seed and design never used in training
    n = 30
    u = (rng.permutation(n)[:, None] + rng.random((n, len(feats)))) / n
    for j in range(len(feats)):
        u[:, j] = u[rng.permutation(n), j]
    targets = [t for t in s["targets"] if t != "n_over_4h"]
    y_net, y_sur = {t: [] for t in targets}, {t: [] for t in targets}
    t_net = t_sur = 0.0
    for i in range(n):
        p = {f: float(specs[f]["min"] + u[i, j] * (specs[f]["max"] - specs[f]["min"])) for j, f in enumerate(feats)}
        t0 = time.perf_counter(); net = valley_run(engine, p); t_net += time.perf_counter() - t0
        t0 = time.perf_counter(); sur = engine.surrogate_predict(p); t_sur += time.perf_counter() - t0
        if not net.get("available"):
            continue
        for t in targets:
            if t in net["prediction"] and t in sur["prediction"]:
                y_net[t].append(float(net["prediction"][t])); y_sur[t].append(float(sur["prediction"][t]))
    per = {}
    for t in targets:
        a, b = np.array(y_net[t]), np.array(y_sur[t])
        if len(a) < 3:
            continue
        ss = float(np.sum((a - a.mean()) ** 2))
        r2 = 1 - float(np.sum((a - b) ** 2)) / ss if ss > 1e-9 else None
        base_mae = float(np.mean(np.abs(a - a.mean())))
        per[t] = {"mae": round(float(np.mean(np.abs(a - b))), 3), "r2": None if r2 is None else round(r2, 3),
                  "mean_predictor_mae": round(base_mae, 3), "range": [round(float(a.min()), 2), round(float(a.max()), 2)]}
    r2s = [v["r2"] for v in per.values() if v["r2"] is not None]
    beats = all(v["mae"] <= v["mean_predictor_mae"] for v in per.values())
    return {
        "id": "E5", "name": "Surrogate fidelity vs the full road-network model on 30 fresh storms",
        "status": "PASS" if (r2s and min(r2s) > 0.8 and beats) else "PARTIAL",
        "per_target": per,
        "runtime": {"network_ms_mean": round(t_net / n * 1000, 1), "surrogate_ms_mean": round(t_sur / n * 1000, 2),
                    "speedup": round(t_net / max(t_sur, 1e-9), 1)},
        "method": "Latin hypercube over the five lever ranges (seed 777, not the training design). Each storm is "
                  "run through the full road-network model and the selected surrogate; R2 and MAE are surrogate "
                  "vs network. Baseline = predicting the mean of these network runs.",
        "limitations": [
            "This measures emulator fidelity to KangriNAV's own physics model, not accuracy against real storms.",
            "Inside the training box only; inputs outside it are rejected by the API (pydantic bounds = training bounds).",
        ],
    }


def e6_routing(engine) -> dict[str, Any]:
    from engine import SITUATION_PLACES

    depths = list(range(0, 101, 5))
    mono_viol = []
    series = {}
    for p in SITUATION_PLACES:
        prev = -1.0
        row = []
        for d in depths:
            r = engine.simulate(p["lat"], p["lng"], snowfall_cm=float(d))
            eta = float(r["snow_eta_min"])
            row.append(round(eta, 1))
            if eta + 1e-6 < prev:
                mono_viol.append({"place": p["name"], "depth_cm": d, "eta": eta, "prev": prev})
            prev = eta
        series[p["name"]] = row
    # Stability: moving the pin by ~30 m should not change the ETA by more than the walk time added.
    rng = np.random.default_rng(5)
    jumps = []
    for p in SITUATION_PLACES:
        base = engine.simulate(p["lat"], p["lng"], snowfall_cm=20.0)["snow_eta_min"]
        for _ in range(6):
            dlat = rng.normal(0, 30) / 110_540.0
            dlng = rng.normal(0, 30) / (111_320.0 * math.cos(math.radians(p["lat"])))
            v = engine.simulate(p["lat"] + dlat, p["lng"] + dlng, snowfall_cm=20.0)["snow_eta_min"]
            jumps.append(abs(v - base))
    jumps_a = np.array(jumps)
    # SOS destination type, and snow never makes a trip faster than clear roads.
    sos_ok, sos_total, faster = 0, 0, []
    for p in SITUATION_PLACES:
        for d in (0.0, 30.0, 60.0):
            r = engine.simulate(p["lat"], p["lng"], snowfall_cm=d, destination="hospital")
            dest = r.get("destination") or {}
            sos_total += 1
            if str(dest.get("type") or (dest.get("hub") or {}).get("type")) == "Hospital":
                sos_ok += 1
            if float(dest.get("snow_eta_min", 0)) + 1e-6 < float(dest.get("clear_eta_min", 0)):
                faster.append({"place": p["name"], "depth_cm": d})
    status = "PASS" if (not mono_viol and not faster and float(np.percentile(jumps_a, 95)) < 15
                        and sos_ok == sos_total) else "PARTIAL"
    return {
        "id": "E6", "name": "Routing behaviour under controlled snow depths and pin moves",
        "status": status,
        "eta_vs_depth_min": {"depths_cm": depths, "series": series, "monotonic_violations": mono_viol},
        "pin_jitter_30m": {"n": int(len(jumps_a)), "median_abs_change_min": round(float(np.median(jumps_a)), 2),
                           "p95_abs_change_min": round(float(np.percentile(jumps_a, 95)), 2),
                           "max_abs_change_min": round(float(jumps_a.max()), 2)},
        "sos_destination_is_hospital": f"{sos_ok}/{sos_total}",
        "snow_faster_than_clear": faster,
        "limitations": [
            "Checks internal consistency of the simulation; no observed travel times exist to compare against.",
            "Large jitter changes can be correct where a 30 m move crosses to another road or ridge side.",
        ],
    }


def e7_physics() -> dict[str, Any]:
    from kangri_core.forecast_physics import phase as ph
    from kangri_core.forecast_physics import snowfall as sf

    T = np.linspace(-20, 10, 61)
    slr = sf.snow_to_liquid_ratio(T)
    checks = {}
    checks["slr_within_physical_3_to_30"] = bool(np.all((slr >= 3) & (slr <= 30)))
    checks["slr_wet_snow_near_0C_below_cold_snow"] = bool(sf.snow_to_liquid_ratio(np.array([0.0]))[0] < sf.snow_to_liquid_ratio(np.array([-12.0]))[0])
    p = ph.snow_probability_bivariate(T, np.full_like(T, 80.0))
    checks["p_snow_decreasing_with_temperature"] = bool(np.all(np.diff(p) <= 1e-12))
    checks["p_snow_near_1_at_minus10C"] = bool(p[np.argmin(np.abs(T + 10))] > 0.95)
    checks["p_snow_near_0_at_plus8C"] = bool(p[np.argmin(np.abs(T - 8))] < 0.05)
    p_dry = ph.snow_probability_bivariate(np.array([2.0]), np.array([50.0]))[0]
    p_wet = ph.snow_probability_bivariate(np.array([2.0]), np.array([95.0]))[0]
    checks["dry_air_favours_snow_at_plus2C"] = bool(p_dry > p_wet)
    return {
        "id": "E7", "name": "Snow physics plausibility (phase partition and snow-to-liquid ratio)",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
        "method": "Jennings et al. (2018, Nat. Commun. 9:1148) bivariate logistic for phase; temperature-dependent SLR clipped to its bounds.",
        "limitations": ["Plausibility only: no Gulmarg snowfall or snow-depth observations exist to fit or score against."],
    }


EXPERIMENTS_ONLINE: list[tuple[str, Callable[..., Any]]] = [
    ("E1_E2", e1_e2_forecast_skill), ("E3", e3_snow_cover),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="skip experiments that need the network")
    ap.add_argument("--only", default="", help="comma-separated experiment ids, e.g. E3,E5")
    args = ap.parse_args()
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}
    RESULTS.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS / "experiments.json"
    prior = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {"experiments": []}
    results = {r["id"]: r for r in prior.get("experiments", [])}

    def want(i: str) -> bool:
        return not only or any(x in i for x in only)

    def run(eid: str, fn: Callable[[], Any], online: bool) -> None:
        if not want(eid):
            return
        if online and args.offline:
            return
        t0 = time.perf_counter()
        try:
            res = fn()
            for r in (res if isinstance(res, list) else [res]):
                r["elapsed_s"] = round(time.perf_counter() - t0, 1)
                r["run_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                results[r["id"]] = r
                print(f"{r['id']}: {r['status']}")
        except ConnectionError as exc:
            for i in eid.split("_"):
                results[i] = {"id": i, "status": "BLOCKED", "reason": str(exc)[:300]}
                print(f"{i}: BLOCKED ({exc})")
        except Exception as exc:  # noqa: BLE001 - record the failure, never hide it
            for i in eid.split("_"):
                results[i] = {"id": i, "status": "FAIL", "error": f"{type(exc).__name__}: {exc}",
                              "traceback": traceback.format_exc()[-1500:]}
                print(f"{i}: FAIL ({exc})")

    for eid, fn in EXPERIMENTS_ONLINE:
        run(eid, fn, True)
    engine = None
    if want("E4") or want("E5") or want("E6"):
        from engine import GulmargEngine
        import os
        os.environ.setdefault("KANGRI_LIVE_WEATHER", "0")
        engine = GulmargEngine()
    if engine is not None:
        run("E4", lambda: e4_terrain(engine), True)
        run("E5", lambda: e5_surrogate(engine), False)
        run("E6", lambda: e6_routing(engine), False)
    run("E7", e7_physics, False)

    payload = {"generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "experiments": sorted(results.values(), key=lambda r: r["id"])}
    out_path.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    print("wrote", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
