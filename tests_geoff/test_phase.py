"""Tests for precipitation-phase partitioning.

These check the implementation against values published in Jennings et al.
(2018) rather than against itself. A test that only confirms the code does
what the code does would not have caught the pressure-unit error that these
tests do catch.
"""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.forecast.phase import (
    compare_methods,
    partition_precipitation,
    snow_probability_bivariate,
    snow_probability_threshold,
    snow_probability_trivariate,
    threshold_temperature_50pct,
    wet_bulb_temperature,
)

V = gcfg.JENNINGS_VALIDATION


class TestPublishedThresholds:
    def test_threshold_at_precipitating_humidity_matches_published_range(self):
        """At humidities where precipitation actually occurs, the 50% threshold
        must fall inside the -0.4 to 2.4 degC range spanning 95% of stations."""
        lo, hi = V["threshold_95pct_range_c"]
        for rh in (80.0, 85.0, 90.0, 95.0, 100.0):
            t = threshold_temperature_50pct(rh)
            assert lo <= t <= hi, f"RH {rh}% gives {t:.2f} degC, outside {lo}..{hi}"

    def test_threshold_near_published_mean_at_saturation(self):
        """Near saturation the threshold should approach the published 1.0 degC
        mean. Station climatologies are dominated by humid precipitating air,
        so this is the comparable case."""
        t = threshold_temperature_50pct(95.0)
        assert abs(t - V["mean_threshold_c"]) < 0.5

    def test_pressure_lowers_threshold_at_published_sign_and_order(self):
        """Jennings et al. report the 50% threshold falling about 0.3 degC per
        10 kPa increase in surface pressure. GEOFF must reproduce the sign and
        order of magnitude. It reproduces -0.21, weaker than -0.3; this is a
        recorded discrepancy between the pooled regression coefficient and the
        binned observational estimate, not a bug to tune away."""
        t_low = threshold_temperature_50pct(85.0, 700.0)    # 70 kPa
        t_high = threshold_temperature_50pct(85.0, 1000.0)  # 100 kPa
        per_10kpa = (t_high - t_low) / 3.0
        assert per_10kpa < 0, "threshold must fall as pressure rises"
        assert 0.1 < abs(per_10kpa) < 0.5, (
            f"{per_10kpa:.3f} degC/10kPa is not the right order against the "
            f"published {V['threshold_change_per_10kpa_c']}"
        )

    def test_threshold_decreases_monotonically_across_published_bins(self):
        bins = sorted(V["threshold_by_pressure_bin_c"])
        got = [
            threshold_temperature_50pct(85.0, ((lo + hi) / 2.0) * 10.0)
            for lo, hi in bins
        ]
        assert got == sorted(got, reverse=True), (
            "threshold must fall monotonically as the pressure bin rises"
        )


class TestPressureUnits:
    def test_trivariate_does_not_saturate_on_hectopascal_input(self):
        """The regression test for the unit bug. Feeding hPa to a coefficient
        fitted in kPa drives the logistic to zero snow everywhere. If this
        test fails, the conversion has been removed."""
        t = np.array([-5.0, -2.0, 0.0, 2.0])
        rh = np.full(4, 90.0)
        ps = np.full(4, 790.0)      # hPa, a realistic Manali surface pressure
        p = snow_probability_trivariate(t, rh, ps)
        assert p[0] > 0.9, f"should be near-certain snow at -5 degC, got {p[0]:.3f}"
        assert p.max() - p.min() > 0.5, "probability must vary with temperature"

    def test_trivariate_tracks_bivariate_at_sea_level(self):
        """At sea level the two fits should give similar answers, since the
        bivariate fit implicitly averages over pressure."""
        t = np.linspace(-5, 5, 50)
        rh = np.full(50, 85.0)
        bi = snow_probability_bivariate(t, rh)
        tri = snow_probability_trivariate(t, rh, np.full(50, 1013.25))
        assert np.max(np.abs(bi - tri)) < 0.2

    def test_lower_pressure_gives_more_snow(self):
        t = np.full(10, 1.5)
        rh = np.full(10, 85.0)
        high_alt = snow_probability_trivariate(t, rh, np.full(10, 700.0))
        sea = snow_probability_trivariate(t, rh, np.full(10, 1013.0))
        assert high_alt[0] > sea[0]


class TestHumidityEffect:
    def test_dry_air_allows_snow_above_freezing(self):
        """The central point of using humidity at all: in dry air snow reaches
        the ground well above 0 degC, which a temperature threshold misses."""
        t = np.array([2.0])
        dry = snow_probability_bivariate(t, np.array([40.0]))
        humid = snow_probability_bivariate(t, np.array([98.0]))
        assert dry[0] > 0.5, f"dry air at +2 degC should favour snow, got {dry[0]:.3f}"
        assert humid[0] < 0.5, f"saturated air at +2 degC should favour rain, got {humid[0]:.3f}"

    def test_probability_monotonic_in_temperature_and_humidity(self):
        t = np.linspace(-10, 10, 100)
        p = snow_probability_bivariate(t, np.full(100, 85.0))
        assert np.all(np.diff(p) <= 1e-12), "p(snow) must fall as temperature rises"
        rh = np.linspace(20, 100, 100)
        p2 = snow_probability_bivariate(np.full(100, 1.0), rh)
        assert np.all(np.diff(p2) <= 1e-12), "p(snow) must fall as humidity rises"


class TestWetBulb:
    def test_equals_air_temperature_at_saturation(self):
        for tv in (-5.0, 0.0, 5.0, 15.0):
            tw = wet_bulb_temperature(np.array([tv]), np.array([100.0]))[0]
            assert abs(tw - tv) < 0.6, f"Tw {tw:.2f} should equal Ta {tv} at RH 100%"

    def test_depression_increases_as_air_dries(self):
        t = np.full(4, 10.0)
        tw = wet_bulb_temperature(t, np.array([100.0, 80.0, 60.0, 40.0]))
        assert np.all(np.diff(tw) < 0), "wet-bulb depression must grow as RH falls"

    def test_never_exceeds_air_temperature(self):
        rng = np.random.default_rng(1)
        t = rng.uniform(-15, 30, 500)
        rh = rng.uniform(10, 100, 500)
        assert np.all(wet_bulb_temperature(t, rh) <= t + 0.7)


class TestPartition:
    def test_mass_is_conserved(self):
        rng = np.random.default_rng(2)
        precip = np.abs(rng.normal(2.0, 1.5, 200))
        r = partition_precipitation(
            precip, rng.uniform(-8, 6, 200), rng.uniform(40, 100, 200)
        )
        total = r.snowfall_mm_swe + r.rainfall_mm
        assert np.allclose(total, precip), "snow + rain must equal precipitation"

    def test_mixed_phase_hours_exist_near_the_threshold(self):
        """A hard threshold produces zero mixed-phase hours. A probabilistic
        partition must produce some, or it is a threshold in disguise."""
        n = 100
        r = partition_precipitation(
            np.full(n, 1.0), np.linspace(-3, 4, n), np.full(n, 85.0)
        )
        assert r.diagnostics["n_mixed_phase_hours"] > 10

    def test_threshold_method_produces_no_mixed_phase(self):
        n = 100
        r = partition_precipitation(
            np.full(n, 1.0), np.linspace(-3, 4, n), np.full(n, 85.0),
            method="threshold",
        )
        assert r.diagnostics["n_mixed_phase_hours"] == 0

    def test_missing_humidity_falls_back_and_records_it(self):
        """A silent fallback to a weaker method would be a scientific
        integrity failure. It must be recorded."""
        r = partition_precipitation(
            np.full(10, 1.0), np.full(10, -2.0), None, method="bivariate"
        )
        assert r.method == "threshold"
        assert "fallback" in r.diagnostics
        assert "relative humidity" in r.diagnostics["fallback"]

    def test_missing_pressure_falls_back_to_bivariate(self):
        r = partition_precipitation(
            np.full(10, 1.0), np.full(10, -2.0), np.full(10, 85.0),
            None, method="trivariate",
        )
        assert r.method == "bivariate"
        assert "fallback" in r.diagnostics

    def test_unknown_method_raises(self):
        with pytest.raises(ValueError, match="unknown precipitation-phase"):
            partition_precipitation(
                np.ones(5), np.zeros(5), np.full(5, 85.0), method="guesswork"
            )

    def test_zero_precipitation_gives_zero_of_both(self):
        r = partition_precipitation(np.zeros(10), np.full(10, -5.0), np.full(10, 90.0))
        assert r.snowfall_mm_swe.sum() == 0
        assert r.rainfall_mm.sum() == 0
        assert np.isnan(r.snow_fraction)


class TestMethodComparison:
    def test_methods_disagree_but_not_absurdly(self):
        """Honest method uncertainty is a spread of a few tens of percent. A
        spread near 100% means one method has collapsed, which is what the
        pressure-unit bug produced."""
        n = 72
        rng = np.random.default_rng(3)
        c = compare_methods(
            np.abs(rng.normal(1.5, 1.0, n)), np.linspace(3, -4, n),
            np.full(n, 88.0), np.full(n, 790.0),
        )
        assert len(c["rows"]) == 4
        assert 0 < c["spread_pct_of_max"] < 60, (
            f"spread {c['spread_pct_of_max']}% suggests a collapsed method"
        )

    def test_threshold_baseline_is_included_for_contrast(self):
        n = 50
        c = compare_methods(
            np.ones(n), np.linspace(2, -2, n), np.full(n, 85.0), np.full(n, 790.0)
        )
        assert any(r["method"] == "threshold" for r in c["rows"])
        assert c["bivariate_vs_threshold_mm"] is not None
