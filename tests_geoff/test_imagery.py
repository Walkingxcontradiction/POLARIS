"""Tests for the satellite imagery helpers (no network access needed)."""
from __future__ import annotations

import numpy as np
import pytest

from geoff.sources import imagery


class TestTileMath:
    def test_resolution_halves_per_zoom(self):
        r15 = imagery.tile_resolution_m(32.2, 15)
        r16 = imagery.tile_resolution_m(32.2, 16)
        assert r15 == pytest.approx(2 * r16)
        # 156543.03 * cos(32.2) / 2^15 ≈ 4.05 m
        assert 3.5 < r15 < 4.6

    def test_lon_to_tile_x_endpoints(self):
        assert imagery._lon_to_tile_x(-180, 0) == pytest.approx(0.0)
        assert imagery._lon_to_tile_x(180, 0) == pytest.approx(1.0)
        assert imagery._lon_to_tile_x(0, 1) == pytest.approx(1.0)

    def test_tiles_for_bbox_covers_the_box(self):
        bbox = (76.95, 32.10, 77.40, 32.45)
        xs, ys, n = imagery.tiles_for_bbox(bbox, 13)
        assert n == len(xs) * len(ys)
        assert n > 0
        # the tile range must contain every corner
        for lon in (bbox[0], bbox[2]):
            assert xs.start <= imagery._lon_to_tile_x(lon, 13) <= xs.stop
        # y grows southward: north edge has the smaller tile y
        assert imagery._lat_to_tile_y(bbox[3], 13) < imagery._lat_to_tile_y(bbox[1], 13)

    def test_tile_count_grows_about_fourfold_per_zoom(self):
        bbox = (76.95, 32.10, 77.40, 32.45)
        _, _, n13 = imagery.tiles_for_bbox(bbox, 13)
        _, _, n14 = imagery.tiles_for_bbox(bbox, 14)
        assert 3.0 < n14 / n13 < 5.0

    def test_choose_zoom_respects_the_cap(self):
        bbox = (76.95, 32.10, 77.40, 32.45)
        z, n = imagery.choose_zoom(bbox, preferred=18, max_tiles=60)
        assert n <= 60
        assert z < 18
        # one zoom higher would exceed the cap, or we are at the ceiling
        if z < 18:
            _, _, n_up = imagery.tiles_for_bbox(bbox, z + 1)
            assert n_up > 60

    def test_choose_zoom_keeps_preferred_when_it_fits(self):
        small = imagery.landmark_bbox(77.19, 32.23, 1.0)
        z, n = imagery.choose_zoom(small, preferred=17, max_tiles=200)
        assert z == 17
        assert n <= 200

    def test_choose_zoom_has_a_floor(self):
        z, _ = imagery.choose_zoom((-180, -85, 180, 85), preferred=10, max_tiles=1)
        assert z == 6


class TestCropWindow:
    def test_window_falls_inside_the_tile_grid(self):
        bbox = (76.95, 32.10, 77.40, 32.45)
        ox, oy, w, h, tx0, ty0 = imagery._crop_window(bbox, 13)
        assert 0 <= ox < imagery.TILE_PX
        assert 0 <= oy < imagery.TILE_PX
        assert w > 0 and h > 0
        assert tx0 >= 0 and ty0 >= 0

    def test_window_width_matches_ground_resolution(self):
        bbox = (76.95, 32.10, 77.40, 32.45)
        _, _, w, h, _, _ = imagery._crop_window(bbox, 14)
        res = imagery.tile_resolution_m(32.275, 14)
        span_x_m = (bbox[2] - bbox[0]) * 111_320.0 * np.cos(np.radians(32.275))
        assert w == pytest.approx(span_x_m / res, rel=0.05)


class TestLandmarkBbox:
    def test_box_is_roughly_square_in_metres(self):
        lon, lat, span = 77.19, 32.23, 4.0
        w, s, e, n = imagery.landmark_bbox(lon, lat, span)
        x_m = (e - w) * 111_320.0 * np.cos(np.radians(lat))
        y_m = (n - s) * 110_540.0
        assert x_m == pytest.approx(span * 1000, rel=0.02)
        assert y_m == pytest.approx(span * 1000, rel=0.02)
        assert (w + e) / 2 == pytest.approx(lon)
        assert (s + n) / 2 == pytest.approx(lat)


class TestResample:
    def test_identity_grid_preserves_the_image(self):
        rgb = np.random.default_rng(0).integers(
            0, 255, size=(64, 80, 3), dtype=np.uint8
        )
        bbox = (77.0, 32.2, 77.1, 32.3)
        out = imagery.resample_to_grid(rgb, bbox, bbox, (64, 80))
        assert out.shape == (64, 80, 3)
        # INTER_AREA on an exact size match is near-identity
        assert np.abs(out.astype(int) - rgb.astype(int)).mean() < 2.0

    def test_crop_of_a_larger_box_matches_the_subregion(self):
        rgb = np.zeros((40, 40, 3), dtype=np.uint8)
        rgb[:20, :20] = 200            # north-west quadrant only
        big = (77.0, 32.0, 77.4, 32.4)
        nw = (77.0, 32.2, 77.2, 32.4)
        out = imagery.resample_to_grid(rgb, big, nw, (20, 20))
        assert out.shape == (20, 20, 3)
        assert out.mean() == pytest.approx(200, abs=10)

    def test_non_overlapping_boxes_give_zeros_not_an_error(self):
        rgb = np.full((10, 10, 3), 100, dtype=np.uint8)
        out = imagery.resample_to_grid(rgb, (0.0, 0.0, 1.0, 1.0),
                                       (5.0, 5.0, 6.0, 6.0), (8, 8))
        assert out.shape == (8, 8, 3)
        assert out.max() == 0


class TestPruneTiles:
    def test_prune_removes_tiles_but_keeps_the_mosaic(self, tmp_path, monkeypatch):
        """The mosaic is the cache; tiles are scaffolding. A glob that also
        matched the mosaic deleted it right after writing and forced a
        refetch of every tile on each visit."""
        import geoff_config as gcfg

        monkeypatch.setattr(gcfg, "GEOFF_CACHE", tmp_path)
        d = tmp_path / "imagery"
        d.mkdir()
        tile = d / "13_4567_3456.jpg"
        mosaic_jpg = d / "mosaic_76p95000_32p10000_77p40000_32p45000_z13.jpg"
        mosaic_json = mosaic_jpg.with_suffix(".json")
        for p in (tile, mosaic_jpg, mosaic_json):
            p.write_bytes(b"x")

        removed = imagery._prune_tiles()

        assert removed == 1
        assert not tile.exists()
        assert mosaic_jpg.exists()
        assert mosaic_json.exists()


class TestBasemap:
    def test_attribution_names_the_source(self):
        assert "Esri" in imagery.ATTRIBUTION
        assert "contributors" in imagery.ATTRIBUTION

    def test_summary_rounds_resolution(self):
        bm = imagery.Basemap(
            rgb=np.zeros((4, 5, 3), dtype=np.uint8),
            bbox=(0, 0, 1, 1), zoom=12, resolution_m=19.234, n_tiles=9,
        )
        s = bm.summary()
        assert s["shape"] == [4, 5, 3]
        assert s["resolution_m"] == 19.2
        assert s["n_tiles"] == 9
