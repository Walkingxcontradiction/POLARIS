"""Tests for snowfall estimation and its uncertainty."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.forecast.snowfall import (
    estimate_snowfall, snow_to_liquid_ratio, spatial_snowfall_field,
)


class TestSnowToLiquidRatio:
    def test_peaks_in_the_dendritic_growth_zone(self):
        """Observed SLR peaks near -15 degC, where dendrites grow most
        readily and pack least densely."""
        temps = np.arange(-40, 6, 1.0)
        slr = snow_to_liquid_ratio(temps)
        assert temps[int(np.argmax(slr))] == pytest.approx(-15.0, abs=2.0)

    def test_wet_snow_near_freezing_is_dense(self):
        assert snow_to_liquid_ratio(np.array([0.0]))[0] < 9.0

    def test_very_cold_air_is_less_fluffy_than_the_peak(self):
        assert (snow_to_liquid_ratio(np.array([-35.0]))[0]
                < snow_to_liquid_ratio(np.array([-15.0]))[0])

    def test_never_leaves_physical_bounds(self):
        slr = snow_to_liquid_ratio(np.linspace(-60, 25, 500))
        lo, hi = gcfg.SLR_BOUNDS
        assert slr.min() >= lo and slr.max() <= hi

    def test_a_fixed_ten_to_one_would_be_wrong_by_a_lot(self):
        """The reason the curve exists: a fixed ratio is wrong by about a
        factor of two across the temperature range of a single storm."""
        warm = snow_to_liquid_ratio(np.array([0.0]))[0]
        cold = snow_to_liquid_ratio(np.array([-15.0]))[0]
        assert cold / warm > 2.0


class TestEstimate:
    def _mk(self, n=96, t0=2.0, t1=-8.0, precip=1.0, rh=90.0):
        return estimate_snowfall(
            np.full(n, precip), np.linspace(t0, t1, n), np.full(n, rh),
            elevation_m=2500.0,
        )

    def test_depth_exceeds_water_equivalent(self):
        f = self._mk()
        assert f.total_snow_cm > f.total_swe_mm / 10.0

    def test_colder_gives_more_depth_for_the_same_water(self):
        """Both temperatures are well below the rain-snow threshold, so all
        precipitation is snow in each case and the water equivalents match.
        Only the depth differs, which is the point: the snow-to-liquid ratio
        changes the depth without changing the water. (Choosing -1 degC for
        the warm case would fail this, correctly: at -1 degC with 90%
        humidity a real fraction of the precipitation is still rain.)"""
        warm = estimate_snowfall(np.full(48, 1.0), np.full(48, -5.0),
                                 np.full(48, 90.0), 2000.0)
        cold = estimate_snowfall(np.full(48, 1.0), np.full(48, -15.0),
                                 np.full(48, 90.0), 2000.0)
        assert cold.total_swe_mm == pytest.approx(warm.total_swe_mm, rel=0.01)
        assert cold.total_snow_cm > warm.total_snow_cm * 1.4

    def test_uncertainty_brackets_the_central_estimate(self):
        f = self._mk()
        lo, hi = f.uncertainty["plausible_total_cm"]
        assert lo <= f.total_snow_cm <= hi

    def test_uncertainty_is_conditioned_on_temperature(self):
        """A full sweep of the global SLR bounds would quote a 25:1 upper
        bound for snow falling at +2 degC. The envelope must be narrower
        than that."""
        f = estimate_snowfall(np.full(48, 1.0), np.full(48, 0.5),
                              np.full(48, 92.0), 1800.0)
        lo, hi = f.uncertainty["plausible_total_cm"]
        swe = f.total_swe_mm
        assert hi < swe * gcfg.SLR_BOUNDS[1] / 10.0, (
            "the upper bound still uses the global maximum ratio"
        )

    def test_peak_24h_never_exceeds_the_total(self):
        f = self._mk(n=240)
        assert f.peak_24h_cm <= f.total_snow_cm + 1e-9

    def test_label_states_it_is_derived(self):
        f = self._mk()
        assert "ESTIMATE" in f.label.upper()

    def test_no_precipitation_gives_no_snow(self):
        f = estimate_snowfall(np.zeros(48), np.full(48, -10.0),
                              np.full(48, 90.0), 3000.0)
        assert f.total_snow_cm == 0.0


class TestSpatialField:
    def test_interpolates_between_bands_only(self):
        """The field varies with elevation and nothing else, which is an
        honest statement of what the forecast can resolve."""
        fcs = {
            1500.0: estimate_snowfall(np.full(24, 1.0), np.full(24, 2.0),
                                      np.full(24, 90.0), 1500.0),
            3500.0: estimate_snowfall(np.full(24, 1.0), np.full(24, -12.0),
                                      np.full(24, 90.0), 3500.0),
        }
        dem = np.array([[1500.0, 2500.0], [3500.0, 3500.0]])
        field = spatial_snowfall_field(dem, fcs)
        assert field[0, 0] < field[1, 0]
        # identical elevations must give identical values
        assert field[1, 0] == field[1, 1]

    def test_clamps_outside_the_band_range(self):
        fcs = {
            2000.0: estimate_snowfall(np.full(24, 1.0), np.full(24, 0.0),
                                      np.full(24, 90.0), 2000.0),
            3000.0: estimate_snowfall(np.full(24, 1.0), np.full(24, -6.0),
                                      np.full(24, 90.0), 3000.0),
        }
        field = spatial_snowfall_field(np.array([[500.0, 6000.0]]), fcs)
        assert np.isfinite(field).all()
