"""Road network integrity."""
from __future__ import annotations

import numpy as np

from kangri_core.weather import haversine_km


def test_no_self_loops_duplicates_or_bad_weights(engine):
    assert not np.any(engine.ea == engine.eb)
    pairs = np.stack([np.minimum(engine.ea, engine.eb), np.maximum(engine.ea, engine.eb)], 1)
    assert len(np.unique(pairs, axis=0)) == len(pairs)
    assert np.all(engine.length > 0) and np.all(np.isfinite(engine.base)) and np.all(engine.base > 0)


def test_edge_length_never_shorter_than_straight_line(engine):
    idx = np.linspace(0, len(engine.ea) - 1, 2000).astype(int)
    for i in idx:
        a, b = engine.ea[i], engine.eb[i]
        d = haversine_km(engine.coords[a, 1], engine.coords[a, 0], engine.coords[b, 1], engine.coords[b, 0]) * 1000
        assert engine.length[i] >= d * 0.98


def test_clear_road_speeds_within_mountain_table(engine):
    kph = engine.length / 1000.0 / (engine.base / 60.0)
    assert kph.max() <= max(engine.speeds.values()) + 0.5
    assert kph.min() > 1.0


def test_connectivity_warning_reflects_loaded_graph(engine):
    c = engine.meta["graph"]["connectivity_checked_at_load"]
    assert c["drivable"]["components"] >= 1
    stale = [w for w in engine.meta["graph"]["warnings"] if "52 disconnected" in w]
    assert not stale


def test_every_hub_on_drivable_graph(engine):
    assert all(engine.drivable_mask[int(h["drivable_node"])] for h in engine.hubs)


def test_closure_thresholds_ordered_by_road_class(engine):
    c = engine.closure_cm
    assert c["motorway"] >= c["trunk"] >= c["primary"] >= c["secondary"] >= c["tertiary"] >= c["track"]
