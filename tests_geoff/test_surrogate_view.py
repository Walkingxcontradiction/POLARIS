"""Tests for the Snow Lab's model-view endpoints (/surrogate and /surrogate/trace).

These read the bundled artifact through ``backend/engine.py`` the same way the
deployed API does: the structure must describe the fitted model (not a
hard-coded sketch), the leaf values must add up to the real raw prediction,
and the response curves must agree with the model's own predict.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"


@pytest.fixture(scope="module")
def engine_mod():
    spec = importlib.util.spec_from_file_location("gulmarg_backend_engine_sv", BACKEND / "engine.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine(engine_mod):
    return engine_mod.GulmargEngine(BACKEND / "artifacts")


@pytest.fixture(scope="module")
def structure(engine):
    out = engine.surrogate_structure()
    if not out.get("available"):
        pytest.skip(out.get("reason", "no boosted-tree surrogate bundled"))
    assert out["kind"] == "boosted_trees"
    return out


def _raw(engine, params: dict) -> dict[str, float]:
    """Unclipped prediction straight from the fitted pipeline."""
    feats = engine.surrogate["features"]
    x = np.array([[params[f] for f in feats]], dtype=float)
    out = engine.surrogate["pipeline"].predict(x)[0]
    return {k: float(v) for k, v in zip(engine.surrogate["targets"], out)}


def test_structure_describes_the_fitted_model(engine, structure):
    meta = engine.meta["storm_lab"]
    s = engine.surrogate
    assert structure["family"] == s["family"]
    assert structure["n_samples"] == s["n_samples"]
    assert structure["estimator"] == "HistGradientBoostingRegressor"
    # Inputs come from the Storm Lab features, in the order the model sees them.
    assert [i["key"] for i in structure["inputs"]] == list(meta["features"])
    for i in structure["inputs"]:
        assert i["min"] < i["max"]
        assert i["min"] <= i["default"] <= i["max"]
        assert i["scaler_scale"] > 0
    # One head per target, with real tree counts and split counts.
    assert [h["key"] for h in structure["heads"]] == list(meta["targets"])
    for h in structure["heads"]:
        assert h["n_trees"] == 300
        # Every boosted tree has two children per split: internal = leaves - 1.
        assert h["n_splits"] == h["leaves"] - h["n_trees"]
        assert sum(h["splits"].values()) == h["n_splits"]
        assert set(h["splits"]) == set(meta["features"])
        assert h["r2"] == pytest.approx(engine.surrogate["metrics"][h["key"]]["r2"])
    heads = {h["key"]: h for h in structure["heads"]}
    # The constant target's head never splits.
    assert heads["n_over_4h"]["n_splits"] == 0
    assert heads["n_over_4h"]["depth"] == 0
    # The primary head splits on every lever, temperature most of all.
    assert all(v > 0 for v in heads["loading_snow_cm"]["splits"].values())
    hottest = max(heads["loading_snow_cm"]["splits"], key=heads["loading_snow_cm"]["splits"].get)
    assert hottest == "temperature_offset_c"
    totals = structure["totals"]
    assert totals["heads"] == len(meta["targets"])
    assert totals["trees"] == 300 * totals["heads"]
    assert "not a neural network" in structure["note"]
    assert "Simulation only" in structure["disclaimer"]


def test_standardised_inputs_use_the_fitted_scaler(engine, structure):
    trace = engine.surrogate_trace({"precip_multiplier": 1.5, "temperature_offset_c": -2.0})
    for i in structure["inputs"]:
        v = trace["params"][i["key"]]
        expect = (v - i["scaler_mean"]) / i["scaler_scale"]
        assert trace["z"][i["key"]] == pytest.approx(expect, abs=2e-3)
    # Settings outside the fitted box are clamped, as in surrogate_predict.
    clamped = engine.surrogate_trace({"precip_multiplier": 99.0})
    assert clamped["params"]["precip_multiplier"] == 3.0


def test_trace_predictions_match_the_outlook(engine):
    for params in (None, {"precip_multiplier": 2.0}, {"temperature_offset_c": 3.0, "duration_multiplier": 1.5}):
        look = engine.surrogate_predict(params)
        trace = engine.surrogate_trace(params)
        assert trace["prediction"] == look["prediction"]
        assert trace["params"] == look["params"]


def test_tree_leaves_add_up_to_the_raw_prediction(engine, structure):
    trace = engine.surrogate_trace(None)
    raw = _raw(engine, trace["params"])
    bounds = engine.surrogate["bounds"]
    for head in structure["heads"]:
        k = head["key"]
        leaves = trace["contributions"][k]
        assert trace["tree_counts"][k] == head["n_trees"] == len(leaves)
        total = trace["baseline"][k] + sum(leaves)
        # Rounding each leaf to 4 dp over 300 trees stays well inside 0.05.
        assert total == pytest.approx(raw[k], abs=0.05)
        # The displayed prediction is that sum clipped to the training range.
        lo, hi = bounds[k]
        assert trace["prediction"][k] == pytest.approx(min(max(raw[k], lo), hi), abs=0.011)
    # The constant head contributes nothing.
    assert set(trace["contributions"]["n_over_4h"]) == {0.0}


def test_response_curves_sweep_each_lever(engine, structure):
    params = {"precip_multiplier": 1.5, "temperature_offset_c": -1.0}
    trace = engine.surrogate_trace(params)
    specs = engine.meta["storm_lab"]["param_specs"]
    bounds = engine.surrogate["bounds"]
    feats = engine.surrogate["features"]
    npts = trace["curve_points"]
    assert set(trace["curves"]) == set(feats)
    for f, curve in trace["curves"].items():
        xs = curve["x"]
        assert len(xs) == npts
        assert xs[0] == pytest.approx(specs[f]["min"], abs=1e-3)
        assert xs[-1] == pytest.approx(specs[f]["max"], abs=1e-3)
        assert set(curve["y"]) == set(engine.surrogate["targets"])
        for k, ys in curve["y"].items():
            assert len(ys) == npts
            lo, hi = bounds[k]
            assert min(ys) >= lo - 1e-3 and max(ys) <= hi + 1e-3
    # Spot-check endpoints against the pipeline itself: sweeping precipitation
    # to its max with everything else held is just a prediction at that setting.
    p_hi = {**trace["params"], "precip_multiplier": specs["precip_multiplier"]["max"]}
    raw_hi = _raw(engine, p_hi)
    for k in ("loading_snow_cm", "median_effective_min"):
        lo, hi = bounds[k]
        expect = min(max(raw_hi[k], lo), hi)
        assert trace["curves"]["precip_multiplier"]["y"][k][-1] == pytest.approx(expect, abs=0.011)
    # Directions: more precipitation means more fresh snow; a warmer column means less.
    snow = trace["curves"]["precip_multiplier"]["y"]["loading_snow_cm"]
    assert snow[-1] > snow[0]
    warm = trace["curves"]["temperature_offset_c"]["y"]["loading_snow_cm"]
    assert warm[0] > warm[-1]
    # When the current setting sits exactly on the grid, the curve passes through it.
    at_edge = engine.surrogate_trace({"precip_multiplier": specs["precip_multiplier"]["max"]})
    edge = at_edge["curves"]["precip_multiplier"]["y"]["loading_snow_cm"][-1]
    assert edge == pytest.approx(at_edge["prediction"]["loading_snow_cm"], abs=0.011)
    assert "clipped to the range seen in training" in trace["note"]
