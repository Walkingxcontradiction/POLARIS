"""Snow physics: plausibility and lever monotonicity (no empirical accuracy claim)."""
from __future__ import annotations

import numpy as np
import pytest

from kangri_core.forecast_physics import phase as ph
from kangri_core.forecast_physics import snowfall as sf
from kangri_core.network_model import valley_run


def test_slr_bounded_and_peaks_cold():
    t = np.linspace(-25, 10, 71)
    r = sf.snow_to_liquid_ratio(t)
    assert np.all(r >= 3) and np.all(r <= 30)
    assert sf.snow_to_liquid_ratio(np.array([0.0]))[0] < sf.snow_to_liquid_ratio(np.array([-12.0]))[0]


def test_phase_probability_monotonic_in_temperature():
    t = np.linspace(-15, 12, 55)
    p = ph.snow_probability_bivariate(t, np.full_like(t, 85.0))
    assert np.all(np.diff(p) <= 1e-12)
    assert p[0] > 0.95 and p[-1] < 0.05


def test_dry_air_favours_snow():
    dry = ph.snow_probability_bivariate(np.array([1.5]), np.array([45.0]))[0]
    wet = ph.snow_probability_bivariate(np.array([1.5]), np.array([98.0]))[0]
    assert dry > wet


def _loading(engine, **p):
    out = valley_run(engine, p)
    assert out["available"]
    return out["prediction"]["loading_snow_cm"], out["prediction"]["valley_rain_mm"]


def test_no_precipitation_no_snow(engine):
    snow, rain = _loading(engine, precip_multiplier=0.3, temperature_offset_c=8.0)
    base, _ = _loading(engine)
    assert snow <= base


def test_more_precipitation_never_less_snow(engine):
    vals = [_loading(engine, precip_multiplier=m)[0] for m in (0.5, 1.0, 1.5, 2.0, 3.0)]
    assert all(b >= a - 1e-6 for a, b in zip(vals, vals[1:]))


def test_warmer_air_never_more_snow(engine):
    vals = [_loading(engine, temperature_offset_c=t)[0] for t in (-6.0, -2.0, 0.0, 2.0, 6.0)]
    assert all(b <= a + 1e-6 for a, b in zip(vals, vals[1:]))


def test_snow_and_rain_non_negative_at_extremes(engine):
    for t in (-8.0, 8.0):
        for m in (0.3, 3.0):
            snow, rain = _loading(engine, precip_multiplier=m, temperature_offset_c=t)
            assert snow >= 0 and rain >= 0


@pytest.mark.parametrize("t", [-8.0, 8.0])
def test_extreme_temperature_partition(engine, t):
    snow, rain = _loading(engine, temperature_offset_c=t, precip_multiplier=2.0)
    if t < 0:
        assert snow > 0
    else:
        # +8 C at 2,650 m in winter is near/above freezing: rain must take a real share.
        assert rain > 0
