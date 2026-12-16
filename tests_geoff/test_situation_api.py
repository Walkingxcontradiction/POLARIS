"""Tests for the dashboard backend's /situation snapshot (no network needed).

``/situation`` runs the cached forecast exactly as issued through the road
model with no what-if levers. These tests load ``backend/engine.py`` and the
artifacts bundled next to it directly, so they check the deployed logic rather
than the GEOFF package.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
PLACE_IDS = ["market", "gondola", "tangmarg", "apharwat"]


@pytest.fixture(scope="module")
def engine_mod():
    spec = importlib.util.spec_from_file_location("gulmarg_backend_engine", BACKEND / "engine.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine(engine_mod):
    return engine_mod.GulmargEngine(BACKEND / "artifacts")


@pytest.fixture(scope="module")
def situation(engine):
    out = engine.situation_public()
    if not out.get("available"):
        pytest.skip(out.get("reason", "no cached forecast snapshot bundled"))
    return out


def test_situation_is_the_forecast_as_issued(situation):
    f = situation["forecast"]
    for key in ("provider", "label", "fingerprint", "retrieved_at_utc", "current",
                "snowline_m", "period"):
        assert key in f
    assert "cached" in (f.get("label") or "").lower()
    # Lying snow is the forecast's own snow depth, not a lever or a measurement.
    depth_m = f["current"]["snow_depth_m"]
    assert situation["lying_snow_cm"] == pytest.approx(round(max(0.0, depth_m * 100.0), 1))
    assert situation["snowing"] is (f["current"]["snowfall_cm"] > 0)
    assert "not a measured depth" in situation["snow_basis"]
    assert "Simulation only" in situation["disclaimer"]
    assert "no levers" in situation["note"].lower() or "lever at its default" in situation["note"].lower()


def test_road_classes_follow_closure_thresholds(engine, situation):
    lying = situation["lying_snow_cm"]
    classes = situation["road_classes"]
    assert classes, "expected the road-class table"
    thresholds = [c["closes_at_cm"] for c in classes]
    assert thresholds == sorted(thresholds, reverse=True)
    for rc in classes:
        assert rc["label"]
        if lying >= rc["closes_at_cm"]:
            assert rc["closed"] is True
            assert rc["factor"] == 0
        else:
            assert rc["closed"] is False
            assert 0 < rc["factor"] <= 1
            if lying >= 1.0:
                assert rc["factor"] < 1


def test_every_place_is_simulated_at_the_forecast_depth(engine, situation):
    lying = situation["lying_snow_cm"]
    places = situation["places"]
    assert [p["id"] for p in places] == PLACE_IDS
    for p in places:
        assert "error" not in p
        assert p["snow_eta_min"] >= p["baseline_eta_min"] > 0
        assert p["nearest_hub"]["name"]
        assert p["citizen_impact"]["road_status_text"]
        assert p["citizen_impact"]["risk_level"] in ("low", "moderate", "high", "critical")
        expected = engine.simulate(
            lat=p["lat"], lng=p["lng"], snowfall_cm=lying, has_chains=False,
            is_snowing=situation["snowing"],
        )
        assert p["snow_eta_min"] == expected["snow_eta_min"]
        assert p["baseline_eta_min"] == expected["baseline_eta_min"]
        assert p["eta_mode"] == expected["eta_mode"]
        assert p["route_summary"] == expected["route_summary"]
        # Map geometry: the same per-leg route the Overview draws for this pin.
        assert p["route_coords"] == expected["route_coords"]
        assert p["route_legs"] == expected["route_legs"]
        assert len(p["route_coords"]) >= 2
        assert len(p["route_coords"]) == len(p["route_legs"]) + 1
        assert set(p["route_legs"]) <= {"vehicle", "foot", "approach"}
        first = p["route_coords"][0]
        assert -90 <= first[0] <= 90 and -180 <= first[1] <= 180


def test_only_the_off_road_place_has_a_road_head(situation):
    heads = {p["id"]: p["road_head"] for p in situation["places"]}
    assert heads["apharwat"] is not None
    assert {"lat", "lng", "elevation_m"} <= set(heads["apharwat"])
    for pid in ("market", "gondola", "tangmarg"):
        assert heads[pid] is None


def test_off_road_place_is_the_only_one_reported_off_road(situation):
    off_road = [p for p in situation["places"] if p["off_road_rescue"]]
    assert [p["id"] for p in off_road] == ["apharwat"]
    # Pins beside a road must never be reported as off the mapped network.
    for p in situation["places"]:
        status = p["citizen_impact"]["road_status_text"]
        assert status
        if p["id"] == "apharwat":
            assert "off the drivable road network" in status.lower()
        else:
            assert p["off_road_rescue"] is False
            assert "off the drivable road network" not in status.lower()
            assert p["route_summary"]["off_road_distance_m"] >= 0


def test_outlook_is_the_unmodified_forecast(engine, situation):
    outlook = situation["outlook"]
    assert outlook is not None
    specs = engine.surrogate["param_specs"]
    for feature, spec in specs.items():
        assert outlook["params"][feature] == pytest.approx(float(spec["default"]))
    assert outlook["prediction"] == engine.surrogate_predict(None)["prediction"]
    assert outlook["model"]["n_samples"] == engine.surrogate["n_samples"]
    assert 0.5 < outlook["model"]["mean_heldout_r2"] <= 1.0
    assert "n_over_2h" in outlook["prediction"]
    assert "n_losing_access" in outlook["prediction"]


def test_missing_forecast_is_reported_not_guessed(engine):
    saved = engine.forecast_series
    try:
        engine.forecast_series = None
        out = engine.situation_public()
        assert out["available"] is False
        assert out["reason"]
    finally:
        engine.forecast_series = saved
