"""Validation and uncertainty report for the Snow Lab surrogate.

What this pipeline can honestly do
----------------------------------
The surrogate is an emulator of the full road-network model: it was fitted to
131 exact road-network runs over a Latin-hypercube design of the five storm
levers. That training table is bundled as ``artifacts/validation_table.json``
and is recomputed from the **bundled** forecast snapshot.

This module runs a fixed 5-fold cross-validation over those 131 runs for the
two fitted candidates, a constant baseline and a ridge-regression baseline,
and reports per-target MAE, RMSE, R2, bias, error quantiles and errors by
snow-load stratum. It also reports empirical 80% residual intervals and a
classification of uncertainty sources.

What it cannot do
-----------------
No independent Gulmarg observation series (snow-depth stakes, station snow
records, satellite snow-cover retrievals, reanalysis comparison) is bundled in
this deployment. These scores therefore measure how well the emulator
reproduces the road-network model **inside its design box**. They are not
forecast skill and they are not validation against observations. The report
states that explicitly rather than implying otherwise.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

#: Targets shown to readers. ``n_over_4h`` is a constant head and is pruned from
#: every API response, so it is excluded from the mean scores.
SCORED_TARGETS = (
    "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
    "median_effective_min", "p90_effective_min", "n_over_2h", "n_losing_access",
)
HIDDEN_TARGETS = ("n_over_4h",)
FEATURES = (
    "precip_multiplier", "temperature_offset_c", "humidity_offset_pct",
    "duration_multiplier", "orographic_gradient_pct_per_km",
)
TARGET_LABELS = {
    "loading_snow_cm": "Fresh snow, heaviest 24 h (cm)",
    "valley_snow_cm": "Snow at the valley floor (cm)",
    "valley_rain_mm": "Rain at the valley floor (mm)",
    "median_effective_min": "Median journey to care (min)",
    "p90_effective_min": "Slowest tenth (min)",
    "n_over_2h": "Settlements over 2 h from care",
    "n_losing_access": "Settlements losing vehicle access",
}

N_FOLDS = 5
SEED = 7

MODEL_SPECS = (
    ("constant", "Constant baseline (training-fold mean)", "baseline"),
    ("ridge", "Linear ridge regression (standardised levers)", "baseline"),
    ("mlp", "Neural network (MLP 64-32, same configuration as shipped candidate)", "candidate"),
    ("boosted", "Gradient-boosted trees (same configuration as selected candidate)", "candidate"),
)


def _make_model(kind: str):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.multioutput import MultiOutputRegressor
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    if kind == "ridge":
        return Pipeline([("scale", StandardScaler()), ("ridge", Ridge(alpha=1.0))])
    if kind == "mlp":
        return Pipeline([
            ("scale", StandardScaler()),
            ("mlp", MLPRegressor(
                hidden_layer_sizes=(64, 32), activation="relu", alpha=1e-4,
                learning_rate_init=3e-3, max_iter=3000, early_stopping=True,
                n_iter_no_change=40, validation_fraction=0.15, random_state=SEED,
            )),
        ])
    if kind == "boosted":
        return Pipeline([
            ("scale", StandardScaler()),
            ("hgb", MultiOutputRegressor(HistGradientBoostingRegressor(
                max_iter=300, learning_rate=0.08, max_leaf_nodes=15,
                min_samples_leaf=4, l2_regularization=1e-3, random_state=SEED,
            ))),
        ])
    raise KeyError(kind)


def _metrics(truth: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    err = pred - truth
    denom = float(np.sum((truth - truth.mean()) ** 2))
    ss_res = float(np.sum(err ** 2))
    r2 = 1.0 - ss_res / denom if denom > 1e-9 else 0.0
    return {
        "r2": round(r2, 3),
        "mae": round(float(np.mean(np.abs(err))), 3),
        "rmse": round(float(np.sqrt(np.mean(err ** 2))), 3),
        "bias": round(float(np.mean(err)), 3),
        "err_p10": round(float(np.percentile(err, 10)), 3),
        "err_p50": round(float(np.percentile(err, 50)), 3),
        "err_p90": round(float(np.percentile(err, 90)), 3),
        "n": int(truth.size),
    }


def _summary(per_target: dict[str, dict[str, float]]) -> dict[str, float]:
    rows = [m for t, m in per_target.items() if t in SCORED_TARGETS]
    return {
        "mean_r2": round(float(np.mean([m["r2"] for m in rows])), 3),
        "mean_mae": round(float(np.mean([m["mae"] for m in rows])), 3),
        "mean_rmse": round(float(np.mean([m["rmse"] for m in rows])), 3),
        "mean_abs_bias": round(float(np.mean([abs(m["bias"]) for m in rows])), 3),
        "n_targets": len(rows),
    }


def run_validation(artifacts_dir: Path, n_folds: int = N_FOLDS) -> dict[str, Any]:
    """Compute (or fail clearly on) the cross-validation report."""
    t0 = time.perf_counter()
    p = Path(artifacts_dir) / "validation_table.json"
    if not p.exists():
        return {
            "available": False,
            "reason": "validation_table.json is not bundled with this backend; run backend/build_reference_data.py against the cached study data.",
        }
    table = json.loads(p.read_text(encoding="utf-8"))
    rows = table.get("rows") or []
    if len(rows) < 20:
        return {"available": False, "reason": "The validation table has too few rows to cross-validate."}

    feats = list(table.get("features") or FEATURES)
    x = np.asarray([[r["x"][feats.index(f)] for f in feats] for r in rows], dtype=float)
    targets = list(table.get("targets") or [])
    y_all = np.asarray([[r["y"].get(t, 0.0) for t in targets] for r in rows], dtype=float)
    scored_idx = [targets.index(t) for t in SCORED_TARGETS if t in targets]
    y = y_all[:, scored_idx]
    scored_targets = [targets[i] for i in scored_idx]

    from sklearn.model_selection import KFold

    kf = KFold(n_splits=int(n_folds), shuffle=True, random_state=SEED)
    oof: dict[str, np.ndarray] = {k: np.zeros_like(y) for k, _, _ in MODEL_SPECS}
    for k, _, _ in MODEL_SPECS:
        if k == "constant":
            continue
        for tr, te in kf.split(x):
            m = _make_model(k)
            m.fit(x[tr], y[tr])
            oof[k][te] = m.predict(x[te])
    for tr, te in kf.split(x):
        oof["constant"][te] = np.repeat(y[tr].mean(axis=0, keepdims=True), len(te), axis=0)

    models = []
    for k, label, role in MODEL_SPECS:
        pred = oof[k]
        per = {t: _metrics(y[:, j], pred[:, j]) for j, t in enumerate(scored_targets)}
        models.append({
            "id": k, "label": label, "role": role,
            "overall": _summary(per),
            "per_target": per,
        })

    # Empirical 80% prediction interval from the selected candidate's out-of-fold residuals.
    sel = oof["boosted"]
    intervals = {}
    for j, t in enumerate(scored_targets):
        err = sel[:, j] - y[:, j]
        intervals[t] = [round(float(np.percentile(err, 10)), 2), round(float(np.percentile(err, 90)), 2)]

    # Errors by snow-load stratum (terciles of the road-network fresh-snow target).
    load_j = scored_targets.index("loading_snow_cm")
    cuts = np.percentile(y[:, load_j], [33.3, 66.7])
    strata = []
    for name, lo, hi in (("light", -np.inf, cuts[0]), ("moderate", cuts[0], cuts[1]), ("heavy", cuts[1], np.inf)):
        mask = (y[:, load_j] > lo) & (y[:, load_j] <= hi)
        if not mask.any():
            continue
        row: dict[str, Any] = {"stratum": name, "loading_range_cm": [None if not np.isfinite(lo) else round(float(lo), 1), None if not np.isfinite(hi) else round(float(hi), 1)], "n": int(mask.sum())}
        for t in ("loading_snow_cm", "median_effective_min", "n_losing_access"):
            j = scored_targets.index(t)
            row[f"mae_{t}"] = round(float(np.mean(np.abs(sel[mask, j] - y[mask, j]))), 3)
        strata.append(row)

    boosted_overall = next(m["overall"] for m in models if m["id"] == "boosted")
    ridge_overall = next(m["overall"] for m in models if m["id"] == "ridge")
    const_overall = next(m["overall"] for m in models if m["id"] == "constant")

    report = {
        "available": True,
        "title": "Snow Lab surrogate: cross-validation against the full road-network model",
        "dataset": {
            "name": "Surrogate training design (full road-network runs)",
            "n_rows": len(rows),
            "features": feats,
            "targets": scored_targets,
            "excluded_constant_targets": [t for t in HIDDEN_TARGETS if t in targets],
            "design": table.get("design"),
            "seed": table.get("seed"),
            "forecast_fingerprint": table.get("forecast_fingerprint"),
            "forecast_period": table.get("forecast_period"),
            "generated_at_utc": table.get("generated_at_utc"),
            "provenance": (
                "Outputs of the full road-network model (forecast downscaling, precipitation phase, "
                "snow-to-liquid ratio and multi-source Dijkstra routing over mapped settlements and "
                "health facilities) at 131 lever settings. This is the surrogate's training design, "
                "not observational data."
            ),
            "generated_by": "backend/build_reference_data.py",
        },
        "observational_validation": {
            "available": False,
            "status": "not claimed",
            "reason": (
                "No independent snow-depth or road-accessibility observation series for Gulmarg is "
                "bundled with this deployment. These scores compare the surrogate with the full "
                "road-network model inside its design box; they are not forecast skill and are not "
                "validation against observations."
            ),
            "what_would_close_it": [
                "Independent snow-depth observations (field stakes or station records) separated in time from the forecast window.",
                "Satellite snow-cover or snow-water-equivalent retrievals (e.g. MODIS, NASA GPM products) compared on matched dates and elevations.",
                "A reanalysis comparison (e.g. ERA5) reported with its own limitations, since reanalysis is a model product, not an observation.",
                "Road-status or travel-time observations for the accessibility layer, which this deployment does not hold.",
            ],
            "sources_considered": [
                {"name": "NOAA GHCN-Daily", "note": "Stations exist in the region but the cached study notes record precipitation only, ending in 1970; not usable to validate the current forecast window."},
                {"name": "NASA GPM / MODIS / ERA5 / Copernicus", "note": "Candidate independent datasets identified in the task brief; none is downloaded or bundled here, so no metrics are claimed."},
            ],
        },
        "method": {
            "scheme": f"{int(n_folds)}-fold cross-validation over the {len(rows)} design runs (shuffled, random_state={SEED})",
            "n_folds": int(n_folds),
            "note": (
                "Held-out points lie inside the lever design box. The scores measure emulator "
                "interpolation error against the road-network model; the road-network model's own "
                "assumptions (closure thresholds, speed factors, forecast input) are not validated here."
            ),
            "targets_excluded": "One constant output head (a count that never varies across the design) is excluded and is never exposed by the API.",
        },
        "models": models,
        "headline": {
            "best_model": "boosted",
            "boosted_beats_constant": bool(boosted_overall["mean_mae"] < const_overall["mean_mae"]),
            "boosted_beats_ridge": bool(boosted_overall["mean_mae"] < ridge_overall["mean_mae"]),
            "mean_mae_boosted": boosted_overall["mean_mae"],
            "mean_mae_ridge": ridge_overall["mean_mae"],
            "mean_mae_constant": const_overall["mean_mae"],
            "datasets_compared": "surrogate candidates and baselines against the full road-network model",
            "independent_observations": False,
        },
        "uncertainty": {
            "intervals_80pct_selected": intervals,
            "interval_note": "Signed out-of-fold residual 10th-90th percentiles (selected boosted model): add to a prediction for an empirical 80% interval over the design box.",
            "taxonomy": [
                {"type": "model_form", "available": True,
                 "label": "Model-form (candidate disagreement)",
                 "evidence": "Outlook reports the spread between the boosted-tree and neural-network candidates; they are two different fitted families on the same runs."},
                {"type": "emulator_residual", "available": True,
                 "label": "Emulator error against the road-network model",
                 "evidence": "Out-of-fold residual quantiles in this report and the full-network-vs-surrogate delta reported with each outlook."},
                {"type": "scenario", "available": True,
                 "label": "Scenario (lever variation)",
                 "evidence": "The stress bench samples lever ranges you choose; its probabilities are over the fitted design box, not weather probabilities."},
                {"type": "input_data", "available": False,
                 "label": "Input-data (forecast) uncertainty",
                 "reason": "A single cached forecast product drives the model; no forecast ensemble members are bundled, so this is not quantified."},
                {"type": "measurement", "available": False,
                 "label": "Measurement uncertainty",
                 "reason": "No observations are bundled, so observation error cannot be estimated."},
            ],
        },
        "error_distribution_selected": {
            t: {k: v for k, v in next(m["per_target"][t] for m in models if m["id"] == "boosted").items()
                if k in ("mae", "rmse", "bias", "err_p10", "err_p50", "err_p90", "n")}
            for t in scored_targets
        },
        "by_loading_stratum": strata,
        "limitations": [
            "Cross-validation scores are emulator fidelity to the road-network model, not accuracy against real snow or real travel times.",
            "The 131 design points are not a probability sample of weather; scores say nothing about how likely any lever setting is.",
            "n_losing_access is a discrete count whose out-of-fold error can be several settlements; read it with the residual interval.",
            "The road-network model uses planning thresholds for road-class closures and speed factors; these are assumptions, not observed closures.",
        ],
        "elapsed_s": round(time.perf_counter() - t0, 1),
    }
    return report
