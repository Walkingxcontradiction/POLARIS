"""Grid, CRS, raster and vector operations."""
from __future__ import annotations

import numpy as np
import pytest

import config
from polaris.geospatial import (
    RasterProduct, build_grid, resample_to_grid, terrain_derivatives,
    points_to_cell_counts, lines_to_cell_length_km,
)
from polaris.geospatial.raster_ops import fill_missing
from polaris.utilities.geometry import gini, haversine_km, normalise_unit


def test_grid_geometry_is_consistent(small_grid):
    g = small_grid
    assert g.n_cells == g.n_rows * g.n_cols
    assert g.cell_ids.shape == g.shape
    assert g.lon.shape == g.shape
    # row 0 is the north edge
    assert g.lat[0, 0] > g.lat[-1, 0]


def test_cell_id_roundtrip(small_grid):
    g = small_grid
    ids = np.array([0, 5, g.n_cells - 1])
    r, c = g.cell_id_to_rowcol(ids)
    assert np.array_equal(g.rowcol_to_cell_id(r, c), ids)


def test_lonlat_lookup_and_outside_detection(small_grid):
    g = small_grid
    lon, lat = float(g.lon[3, 4]), float(g.lat[3, 4])
    r, c = g.lonlat_to_rowcol(np.array([lon]), np.array([lat]))
    assert (int(r[0]), int(c[0])) == (3, 4)
    r2, c2 = g.lonlat_to_rowcol(np.array([0.0]), np.array([0.0]))
    assert r2[0] == -1 and c2[0] == -1


def test_flatten_unflatten_roundtrip(small_grid):
    g = small_grid
    a = np.random.RandomState(0).rand(*g.shape)
    assert np.allclose(g.unflatten(g.flatten(a)), a)


def test_flatten_rejects_wrong_shape(small_grid):
    with pytest.raises(ValueError):
        small_grid.flatten(np.zeros((3, 3)))


def test_spatial_blocks_are_contiguous(small_grid):
    g = small_grid
    blocks = g.spatial_blocks(4)
    assert blocks.shape == g.shape
    # cells in one block must form a contiguous rectangle
    for b in np.unique(blocks)[:5]:
        rr, cc = np.where(blocks == b)
        assert rr.max() - rr.min() < 4
        assert cc.max() - cc.min() < 4


def test_grid_resolution_is_capped(small_grid):
    region = config.REGIONS["tx_triangle"]
    g = build_grid(region.key, region.bbox, region.projected_crs, 100.0, max_cells=5000)
    assert g.n_cells <= 5000
    assert g.resolution_m > 100.0


def test_resample_flags_upsampling(small_grid):
    g = small_grid
    coarse = np.random.RandomState(1).rand(4, 4)
    prod = RasterProduct("coarse", coarse, g.bbox_lonlat, "EPSG:4326",
                         source_resolution_m=60000.0)
    vals, rec = resample_to_grid(prod, g, "mean")
    assert vals.shape == g.shape
    assert rec.extra["upsampled"] is True
    assert any("coarser than the analysis grid" in l for l in rec.limitations)


def test_resample_records_aggregation_statistic(small_grid):
    g = small_grid
    fine = np.random.RandomState(2).rand(200, 200)
    prod = RasterProduct("fine", fine, g.bbox_lonlat, "EPSG:4326",
                         source_resolution_m=500.0)
    vals, rec = resample_to_grid(prod, g, "max")
    assert rec.extra["aggregation_stat"] == "max"
    assert rec.extra["upsampled"] is False


def test_fill_missing_reports_interpolated_fraction():
    a = np.random.RandomState(3).rand(20, 20)
    a[5:10, 5:10] = np.nan
    filled, report = fill_missing(a)
    assert np.isfinite(filled).all()
    assert report["interpolated_frac"] == pytest.approx(25 / 400, abs=1e-6)


def test_fill_missing_refuses_when_almost_everything_is_missing():
    a = np.full((20, 20), np.nan)
    a[0, 0] = 1.0
    filled, report = fill_missing(a, min_valid_frac=0.1)
    assert report["interpolated_frac"] == 0.0
    assert "threshold" in report["note"]
    assert not np.isfinite(filled).all()


def test_terrain_derivatives_on_known_plane():
    """A plane rising 10 m per 100 m eastward: slope 5.71 deg, aspect due west."""
    res = 100.0
    z = np.tile(np.arange(10, dtype=float) * 10.0, (10, 1))
    d = terrain_derivatives(z, res)
    expected_slope = np.degrees(np.arctan(10.0 / 100.0))
    assert d["slope_deg"][5, 5] == pytest.approx(expected_slope, abs=0.05)
    # the surface rises east, so water runs west: aspect 270 degrees
    assert d["aspect_deg"][5, 5] == pytest.approx(270.0, abs=1.0)
    # westward aspect means eastness is negative and northness near zero
    assert d["eastness"][5, 5] < 0
    assert abs(d["northness"][5, 5]) < 1e-6


def test_terrain_aspect_for_northward_rise():
    """A plane rising northward drains south: aspect 180 degrees."""
    res = 100.0
    # row 0 is the north edge, so elevation must fall with row index
    z = np.tile((np.arange(10, dtype=float)[::-1] * 10.0)[:, None], (1, 10))
    d = terrain_derivatives(z, res)
    assert d["aspect_deg"][5, 5] == pytest.approx(180.0, abs=1.0)
    assert d["northness"][5, 5] < 0


def test_terrain_flat_surface_has_zero_slope():
    d = terrain_derivatives(np.full((10, 10), 42.0), 100.0)
    assert np.allclose(d["slope_deg"], 0.0)


def test_point_counts_match_input(small_grid):
    g = small_grid
    lon = [float(g.lon[2, 2]), float(g.lon[2, 2]), float(g.lon[4, 4])]
    lat = [float(g.lat[2, 2]), float(g.lat[2, 2]), float(g.lat[4, 4])]
    counts = points_to_cell_counts(g, lon, lat)
    assert counts[2, 2] == 2
    assert counts[4, 4] == 1
    assert counts.sum() == 3


def test_line_length_matches_haversine(small_grid):
    g = small_grid
    a = (float(g.lon[1, 1]), float(g.lat[1, 1]))
    b = (float(g.lon[8, 8]), float(g.lat[8, 8]))
    total = lines_to_cell_length_km(g, [[a, b]]).sum()
    straight = haversine_km(a[0], a[1], b[0], b[1])
    assert total == pytest.approx(float(straight), rel=0.05)


def test_normalise_unit_handles_constant_array():
    assert np.allclose(normalise_unit(np.full(5, 3.0)), 0.0)


def test_gini_bounds():
    assert gini(np.ones(10)) == pytest.approx(0.0, abs=1e-9)
    assert gini(np.array([0.0, 0.0, 0.0, 1.0])) > 0.5
