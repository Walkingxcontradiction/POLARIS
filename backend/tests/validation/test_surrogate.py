"""Surrogate: fidelity on unseen storms, domain enforcement, no routing role."""
from __future__ import annotations

import numpy as np

from kangri_core.network_model import valley_run


def test_surrogate_tracks_road_network_on_fresh_storms(engine):
    s = engine.surrogate
    rng = np.random.default_rng(4242)  # not the training design
    feats = s["features"]
    net, sur = [], []
    for _ in range(10):
        p = {f: float(rng.uniform(s["param_specs"][f]["min"], s["param_specs"][f]["max"])) for f in feats}
        n = valley_run(engine, p)
        assert n["available"]
        net.append(n["prediction"]["loading_snow_cm"])
        sur.append(engine.surrogate_predict(p)["prediction"]["loading_snow_cm"])
    net, sur = np.array(net), np.array(sur)
    mae = float(np.mean(np.abs(net - sur)))
    baseline = float(np.mean(np.abs(net - net.mean())))
    assert mae < baseline * 0.5, (mae, baseline)


def test_inputs_clamped_to_training_box(engine):
    v = engine._surrogate_params({"precip_multiplier": 99.0, "temperature_offset_c": -99.0})
    assert v["precip_multiplier"] == engine.surrogate["param_specs"]["precip_multiplier"]["max"]
    assert v["temperature_offset_c"] == engine.surrogate["param_specs"]["temperature_offset_c"]["min"]


def test_api_rejects_out_of_domain_levers(client):
    r = client.post("/v1/outlook", json={"storm_params": {"precip_multiplier": 5.0}},
                    headers={"X-Kangri-Audience": "research"})
    assert r.status_code == 422


def test_predictions_clipped_to_training_range(engine):
    p = engine.surrogate_predict({"precip_multiplier": 3.0, "temperature_offset_c": -8.0})
    for k, v in p["prediction"].items():
        lo, hi = engine.surrogate["bounds"][k]
        assert lo - 0.005 <= v <= hi + 0.005  # payload values are rounded to 2 dp


def test_simulate_route_does_not_depend_on_surrogate(engine):
    # With an explicit depth, the route comes from the road graph alone.
    a = engine.simulate(34.04897, 74.39212, snowfall_cm=25.0, storm_params={"precip_multiplier": 0.3})
    b = engine.simulate(34.04897, 74.39212, snowfall_cm=25.0, storm_params={"precip_multiplier": 3.0})
    assert a["route_coords"] == b["route_coords"] and a["snow_eta_min"] == b["snow_eta_min"]
