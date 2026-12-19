"""Terrain: DEM integrity, alignment, slope with true cell size, boundary handling."""
from __future__ import annotations

import numpy as np

from engine import horn_slope_deg


def test_dem_complete_and_in_plausible_range(engine):
    z = engine.terrain_z
    assert np.isfinite(z).all()
    assert 1400 < z.min() < 1700 and 4000 < z.max() < 4500  # Jhelum floor to Apharwat


def test_dem_bbox_matches_study_area(engine):
    assert engine.terrain_bbox == [engine.w, engine.s, engine.e, engine.n]


def test_graph_nodes_agree_with_dem(engine):
    idx = np.linspace(0, engine.n_nodes - 1, 300).astype(int)
    diff = [abs(engine.point_terrain(*engine.coords[i])["elevation_m"] - engine.elev[i]) for i in idx]
    assert np.percentile(diff, 95) < 5.0  # same raster: sub-metre except interpolation


def test_slope_uses_true_anisotropic_cell_size(engine):
    # A plane rising 100 m per km to the north must read atan(0.1) = 5.71 deg.
    rows, cols = 50, 50
    bbox = [74.0, 34.0, 74.02, 34.02]
    lat = np.linspace(34.02, 34.0, rows)[:, None] * np.ones((1, cols))
    z = (lat - 34.0) * 110_540.0 * 0.1
    s = horn_slope_deg(z, bbox)
    assert abs(float(np.median(s)) - np.degrees(np.arctan(0.1))) < 0.05


def test_engine_slope_is_recomputed_not_the_30m_square_layer(engine):
    assert "true cell size" in engine.meta["terrain"]["slope_method"]
    assert 0 <= engine.terrain_slope.min() and engine.terrain_slope.max() < 80


def test_point_outside_dem_is_flagged(engine):
    out = engine.point_terrain(engine.e + 0.01, engine.n + 0.01)
    assert out.get("outside_dem") is True
    inside = engine.point_terrain(74.39212, 34.04897)
    assert "outside_dem" not in inside
    assert 2550 < inside["elevation_m"] < 2750  # Gulmarg Market ~2,650 m
