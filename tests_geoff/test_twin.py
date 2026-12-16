"""Tests for terrain encoding, surface rendering and twin layers."""
from __future__ import annotations

import numpy as np
import pytest

from geoff.twin.terrain_mesh import (
    DEFAULT_VERTICAL_STEP_M, decode_terrain_rgb, elevation_decoder,
    encode_terrain_rgb, hillshade, multi_hillshade, valley_depth,
)


def _dem(seed=0, shape=(64, 80)):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:shape[0], 0:shape[1]]
    return (2000 + 1200 * np.sin(x / 11.0) + 900 * np.cos(y / 9.0)
            + rng.normal(0, 18, shape))


class TestEncoding:
    def test_round_trip_within_the_quantisation_step(self):
        z = _dem()
        back = decode_terrain_rgb(encode_terrain_rgb(z))
        assert np.abs(back - z).max() <= DEFAULT_VERTICAL_STEP_M / 2 + 1e-9

    def test_finer_step_is_more_accurate(self):
        z = _dem()
        coarse = np.abs(decode_terrain_rgb(encode_terrain_rgb(z, 2.0), 2.0) - z).max()
        fine = np.abs(decode_terrain_rgb(encode_terrain_rgb(z, 0.1), 0.1) - z).max()
        assert fine < coarse

    def test_decoder_matches_the_encoder(self):
        """A decoder that disagrees with the encoder scales the whole
        landscape by a constant and produces mountains of the wrong height
        that still look entirely plausible."""
        for step in (0.1, 1.0, 2.0):
            d = elevation_decoder(step)
            assert d["rScaler"] == pytest.approx(65536.0 * step)
            assert d["gScaler"] == pytest.approx(256.0 * step)
            assert d["bScaler"] == pytest.approx(step)
            assert d["offset"] == -10000.0

    def test_nan_cells_do_not_tear_the_mesh(self):
        """A NaN would decode to a spike of several kilometres. The filled
        cells must land on the grid median, and nothing may fall outside
        the range of the real data."""
        z = _dem()
        lo, hi = np.nanmin(z), np.nanmax(z)
        z[5:9, 5:9] = np.nan
        # the same statistic the encoder uses: the median of what remains
        med = float(np.nanmedian(z))
        back = decode_terrain_rgb(encode_terrain_rgb(z))
        assert np.isfinite(back).all()
        assert back[5:9, 5:9] == pytest.approx(med, abs=1.0)
        assert back.min() >= lo - 1.0 and back.max() <= hi + 1.0

    def test_output_is_uint8_rgb(self):
        rgb = encode_terrain_rgb(_dem())
        assert rgb.dtype == np.uint8 and rgb.shape[2] == 3


class TestShading:
    def test_hillshade_is_bounded(self):
        hs = hillshade(_dem(), 30.0)
        assert hs.min() >= 0.0 and hs.max() <= 1.0

    def test_flat_ground_is_uniform_and_finite(self):
        """Aspect is undefined on flat ground. Left unguarded the NaN
        propagates and a flat valley floor renders as a hole."""
        hs = hillshade(np.full((20, 20), 1500.0), 30.0)
        assert np.isfinite(hs).all()
        assert hs.std() < 1e-9
        assert hs.mean() > 0.5

    def test_a_flat_patch_inside_terrain_is_not_a_hole(self):
        z = _dem()
        z[20:30, 20:30] = 2000.0
        hs = multi_hillshade(z, 30.0)
        assert np.isfinite(hs).all()

    def test_lit_and_shaded_slopes_differ(self):
        y, x = np.mgrid[0:40, 0:40]
        hs = hillshade(1000 + 20.0 * x, 30.0, 315.0, 45.0)
        hs2 = hillshade(1000 - 20.0 * x, 30.0, 315.0, 45.0)
        assert abs(hs.mean() - hs2.mean()) > 0.05

    def test_multi_azimuth_spans_the_full_range(self):
        """A weighted mean of four sources spans only about 0.19 to 0.75
        unstretched, which renders as washed-out relief."""
        hs = multi_hillshade(_dem(), 30.0)
        assert hs.min() < 0.05 and hs.max() > 0.95

    def test_smoothing_suppresses_quantisation_terracing(self):
        """A DEM quantised to 1 m produces contour-following bands that look
        like landforms and are not."""
        z = np.round(_dem())
        rough = multi_hillshade(z, 30.0, smooth_px=0.0)
        smooth = multi_hillshade(z, 30.0, smooth_px=1.2)
        assert np.abs(np.diff(smooth, axis=1)).mean() < \
               np.abs(np.diff(rough, axis=1)).mean()

    def test_valleys_are_occluded_more_than_ridges(self):
        y, x = np.mgrid[0:60, 0:60]
        v = 2000 + 400 * np.abs(x - 30) / 30.0        # a V-shaped valley
        occ = valley_depth(v, radius_px=8.0)
        assert occ[30, 30] > occ[30, 2]

    def test_occlusion_is_bounded(self):
        occ = valley_depth(_dem())
        assert occ.min() >= 0.0 and occ.max() <= 1.0


class TestClipping:
    def test_geometry_is_cut_at_the_boundary(self):
        from geoff.twin.layers import _clip_to_bbox

        bbox = (0.0, 0.0, 1.0, 1.0)
        line = [(-0.5, 0.5), (0.5, 0.5), (1.5, 0.5)]
        pieces = _clip_to_bbox(line, bbox)
        assert len(pieces) == 1
        xs = [p[0] for p in pieces[0]]
        assert min(xs) >= -1e-6 and max(xs) <= 1.0 + 1e-6

    def test_a_line_leaving_and_returning_gives_two_pieces(self):
        from geoff.twin.layers import _clip_to_bbox

        line = [(0.2, 0.5), (0.4, 1.5), (0.6, 0.5)]
        assert len(_clip_to_bbox(line, (0.0, 0.0, 1.0, 1.0))) == 2

    def test_a_fully_inside_line_is_untouched(self):
        from geoff.twin.layers import _clip_to_bbox

        line = [(0.2, 0.2), (0.5, 0.5), (0.8, 0.8)]
        pieces = _clip_to_bbox(line, (0.0, 0.0, 1.0, 1.0))
        assert len(pieces) == 1 and len(pieces[0]) == 3

    def test_a_fully_outside_line_disappears(self):
        from geoff.twin.layers import _clip_to_bbox

        assert _clip_to_bbox([(5.0, 5.0), (6.0, 6.0)],
                             (0.0, 0.0, 1.0, 1.0)) == []


class TestLabelThinning:
    def test_labels_are_capped_and_separated(self):
        from geoff.twin.layers import _dedupe_labels

        pts = [{"name": f"p{i}", "kind": "settlement", "priority": 2,
                "population": None, "position": [77.0 + i * 0.0001, 32.2, 0]}
               for i in range(60)]
        _dedupe_labels(pts)
        assert sum(1 for p in pts if p["label_visible"]) == 1

    def test_only_meaningful_kinds_are_labelled(self):
        from geoff.twin.layers import _dedupe_labels

        pts = [{"name": "peak", "kind": "peak", "priority": 5,
                "population": None, "position": [77.0, 32.2, 0]},
               {"name": "hosp", "kind": "hospital", "priority": 1,
                "population": None, "position": [77.2, 32.4, 0]}]
        _dedupe_labels(pts)
        by = {p["name"]: p["label_visible"] for p in pts}
        assert by["hosp"] and not by["peak"]

    def test_hard_cap_holds(self):
        from geoff.twin.layers import _dedupe_labels

        pts = [{"name": f"s{i}", "kind": "settlement", "priority": 2,
                "population": None, "position": [77.0 + i * 0.05, 32.2, 0]}
               for i in range(80)]
        _dedupe_labels(pts, max_labels=20)
        assert sum(1 for p in pts if p["label_visible"]) <= 20
