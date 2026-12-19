"""Routing engine: controlled experiments, monotonicity, stability, honesty."""
from __future__ import annotations

import math

import numpy as np
import pytest

from engine import SITUATION_PLACES

MARKET = (34.04897, 74.39212)


@pytest.mark.parametrize("place", SITUATION_PLACES, ids=lambda p: p["id"])
def test_eta_never_decreases_with_snow(engine, place):
    prev = -1.0
    for d in range(0, 101, 10):
        eta = engine.simulate(place["lat"], place["lng"], snowfall_cm=float(d))["snow_eta_min"]
        assert eta + 1e-6 >= prev, f"{place['name']} ETA fell at {d} cm"
        prev = eta


def test_snow_never_faster_than_clear(engine):
    for d in (0.0, 15.0, 40.0, 90.0):
        r = engine.simulate(*MARKET, snowfall_cm=d)
        assert r["snow_eta_min"] + 1e-6 >= r["baseline_eta_min"]


def test_small_pin_moves_give_small_eta_changes(engine):
    base = engine.simulate(*MARKET, snowfall_cm=20.0)["snow_eta_min"]
    rng = np.random.default_rng(1)
    for _ in range(10):
        dlat = rng.normal(0, 25) / 110_540.0
        dlng = rng.normal(0, 25) / (111_320.0 * math.cos(math.radians(MARKET[0])))
        v = engine.simulate(MARKET[0] + dlat, MARKET[1] + dlng, snowfall_cm=20.0)["snow_eta_min"]
        assert abs(v - base) < 10.0


def test_route_geometry_connected(engine):
    r = engine.simulate(*MARKET, snowfall_cm=30.0)
    pts = r["route_coords"]
    assert len(pts) >= 2 and len(r["route_legs"]) == len(pts) - 1
    for a, b in zip(pts[:-1], pts[1:]):
        assert abs(a[0] - b[0]) < 0.05 and abs(a[1] - b[1]) < 0.05  # no teleport jumps


def test_closed_classes_are_walked_not_driven(engine):
    r = engine.simulate(*MARKET, snowfall_cm=60.0)
    cond = engine.condition(60.0, False, True)
    for e_name, f in ((c, cond.factor_for(c)) for c in engine.cls_names):
        if engine.closure_cm.get(e_name, 1e9) <= 60.0:
            assert f == 0.0
    if r["eta_mode"] == "mixed_vehicle_and_foot":
        assert "foot" in r["route_legs"]
        assert r["vehicle_accessible"] is False or "vehicle" in r["route_legs"]


def test_sos_destination_is_a_mapped_hospital(engine):
    for d in (0.0, 30.0, 80.0):
        dest = engine.simulate(*MARKET, snowfall_cm=d, destination="hospital")["destination"]
        assert dest["type"] == "Hospital"


def test_outside_study_area_rejected(engine):
    with pytest.raises(ValueError):
        engine.simulate(28.6, 77.2, snowfall_cm=10.0)  # New Delhi


def test_ranking_and_routes_labelled_simulation(engine):
    r = engine.simulate(*MARKET, snowfall_cm=20.0)
    text = (str(r["disclaimer"]) + str(r.get("care_choice"))).lower()
    assert "simulat" in text
    assert "not medical advice" in text or "not operational" in text or "simulation" in text


def test_chains_never_make_a_trip_slower(engine):
    """Chains are a hypothetical lever that can only reopen or keep roads; a
    trip with chains must never be modelled as slower than without."""
    worse = []
    for place in SITUATION_PLACES:
        for d in (5.0, 10.0, 12.0, 15.0, 20.0, 25.0):
            no = engine.simulate(place["lat"], place["lng"], snowfall_cm=d)["snow_eta_min"]
            yes = engine.simulate(place["lat"], place["lng"], snowfall_cm=d, has_chains=True)["snow_eta_min"]
            if yes > no + 1e-6:
                worse.append((place["name"], d, no, yes))
    assert not worse, worse
