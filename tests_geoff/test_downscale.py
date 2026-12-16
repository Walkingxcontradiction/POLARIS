"""Tests for elevation downscaling."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.forecast.downscale import (
    dewpoint_from_relative_humidity, downscale_dewpoint, downscale_temperature,
    freezing_level_from_profile, pressure_at_elevation,
    relative_humidity_from_dewpoint, saturation_vapour_pressure_hpa,
)


class TestLapse:
    def test_temperature_falls_at_the_stated_rate(self):
        t = downscale_temperature(np.array([10.0]), 1000.0, 2000.0)
        assert t[0] == pytest.approx(10.0 - gcfg.LAPSE_RATE_C_PER_KM, abs=1e-9)

    def test_descending_warms(self):
        assert downscale_temperature(np.array([0.0]), 2000.0, 1000.0)[0] > 0

    def test_saturated_rate_not_dry_adiabatic(self):
        """Using 9.8 degC/km would overstate cooling during a storm, which is
        exactly when the downscaling is used."""
        assert gcfg.LAPSE_RATE_C_PER_KM < 7.0

    def test_dewpoint_lapses_more_slowly_than_temperature(self):
        assert gcfg.DEWPOINT_LAPSE_C_PER_KM < gcfg.LAPSE_RATE_C_PER_KM


class TestHumidityWithHeight:
    def test_relative_humidity_rises_with_elevation(self):
        """The physically important consequence of differential lapse rates:
        both the cooling and the moistening push the phase calculation
        towards snow aloft."""
        t0, td0, z0 = 10.0, 2.0, 1000.0
        rh = []
        for z in (1000.0, 2000.0, 3000.0, 4000.0):
            t = downscale_temperature(np.array([t0]), z0, z)
            td = np.minimum(downscale_dewpoint(np.array([td0]), z0, z), t)
            rh.append(relative_humidity_from_dewpoint(t, td)[0])
        assert all(b >= a for a, b in zip(rh, rh[1:]))
        assert rh[-1] > rh[0]

    def test_relative_humidity_is_bounded(self):
        rng = np.random.default_rng(0)
        t = rng.uniform(-30, 35, 400)
        td = t - rng.uniform(0, 25, 400)
        rh = relative_humidity_from_dewpoint(t, td)
        assert rh.min() >= 1.0 and rh.max() <= 100.0

    def test_dewpoint_roundtrip(self):
        t = np.linspace(-20, 30, 60)
        for target in (30.0, 60.0, 95.0):
            td = dewpoint_from_relative_humidity(t, np.full(60, target))
            back = relative_humidity_from_dewpoint(t, td)
            assert np.allclose(back, target, atol=0.6)

    def test_saturation_pressure_matches_known_value(self):
        """About 6.11 hPa at 0 degC, a textbook figure."""
        assert saturation_vapour_pressure_hpa(np.array([0.0]))[0] == pytest.approx(
            6.11, abs=0.02
        )


class TestPressure:
    def test_falls_with_elevation(self):
        p = pressure_at_elevation(np.array([0.0, 1000.0, 2000.0, 4000.0]))
        assert np.all(np.diff(p) < 0)

    def test_manali_pressure_is_plausible(self):
        """Around 2,050 m the surface pressure should be near 790 hPa, which
        is what the provider reports for this valley."""
        p = float(pressure_at_elevation(np.array([2050.0]), 1013.25, 0.0, 10.0)[0])
        assert 770 < p < 810, f"{p:.0f} hPa is not plausible for 2,050 m"


class TestFreezingLevel:
    def test_zero_isotherm_above_reference_when_warm(self):
        fl = freezing_level_from_profile(np.array([6.0]), 2000.0)
        assert fl[0] > 2000.0

    def test_below_reference_when_cold(self):
        fl = freezing_level_from_profile(np.array([-6.0]), 2000.0)
        assert fl[0] < 2000.0

    def test_consistent_with_the_lapse_rate(self):
        """At exactly one lapse rate of warmth, the isotherm is 1 km up."""
        fl = freezing_level_from_profile(
            np.array([gcfg.LAPSE_RATE_C_PER_KM]), 2000.0
        )
        assert fl[0] == pytest.approx(3000.0, abs=1.0)
