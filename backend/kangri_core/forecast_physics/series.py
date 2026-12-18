"""Storm modification and snowfall estimate for the bundled forecast snapshot.

``modify_series`` is the same lever arithmetic the surrogate was trained on
(``geoff.scenarios.storm._modified_series``): scale precipitation, shift
temperature and dew point (and move the freezing level by the lapse rate),
shift relative humidity, and truncate the window for a shorter storm.
"""
from __future__ import annotations

import copy
from typing import Any

import numpy as np

from .downscale import build_elevation_profile
from .snowfall import forecast_snowfall_profile


class BundledSeries:
    """Read-only view of ``artifacts/forecast.json`` with a ``var`` accessor."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.times = list(payload.get("times") or [])
        self.variables = {k: np.asarray(v, dtype=float) for k, v in (payload.get("variables") or {}).items()}
        self.label = payload.get("label", "forecast snapshot")
        self.fingerprint = payload.get("fingerprint")
        self.requested_elevation_m = payload.get("requested_elevation_m")
        self.model_elevation_m = payload.get("model_elevation_m")
        self.is_stale = bool(payload.get("is_stale", False))
        self.retrieved_at_utc = payload.get("retrieved_at_utc")
        self.provider = payload.get("provider")
        self.period = payload.get("period")

    @property
    def n_hours(self) -> int:
        return len(self.times)

    def var(self, name: str) -> np.ndarray:
        if name in self.variables:
            return self.variables[name]
        return np.full(self.n_hours, np.nan, dtype=float)


def modify_series(series: BundledSeries, params: dict[str, float]) -> BundledSeries:
    """Apply the five lever settings to a copy of the series."""
    s = copy.deepcopy(series)
    precip = float(params.get("precip_multiplier", 1.0) or 1.0)
    temp = float(params.get("temperature_offset_c", 0.0) or 0.0)
    humid = float(params.get("humidity_offset_pct", 0.0) or 0.0)
    duration = float(params.get("duration_multiplier", 1.0) or 1.0)

    if precip != 1.0:
        for k in ("precipitation", "rain", "snowfall", "showers"):
            if k in s.variables:
                s.variables[k] = s.variables[k] * precip
    if temp:
        for k in ("temperature_2m", "dew_point_2m"):
            if k in s.variables:
                s.variables[k] = s.variables[k] + temp
        if "freezing_level_height" in s.variables:
            s.variables["freezing_level_height"] = (
                s.variables["freezing_level_height"] + temp / 6.0 * 1000.0
            )
    if humid and "relative_humidity_2m" in s.variables:
        s.variables["relative_humidity_2m"] = np.clip(s.variables["relative_humidity_2m"] + humid, 1, 100)
    if duration != 1.0 and s.times:
        n = len(s.times)
        k = max(2, int(round(n * duration)))
        s.times = list(s.times[:k])
        for key, arr in list(s.variables.items()):
            a = np.asarray(arr)
            if a.ndim and a.shape[0] == n:
                s.variables[key] = a[:k]
    return s


def storm_snowfall(
    series: BundledSeries,
    params: dict[str, float],
    valley_elevation_m: float,
) -> dict[str, Any]:
    """Downscale a lever-modified storm and read the valley band's snowfall."""
    modified = modify_series(series, params)
    profile = build_elevation_profile(
        modified,
        precipitation_gradient_pct_per_km=float(params.get("orographic_gradient_pct_per_km", 0.0) or 0.0),
    )
    snow = forecast_snowfall_profile(profile, method="bivariate")
    bands = sorted(snow)
    band = min(bands, key=lambda z: abs(z - valley_elevation_m))
    v = snow[band]
    return {
        "loading_snow_cm": float(v.peak_24h_cm),
        "valley_snow_cm": float(v.total_snow_cm),
        "valley_rain_mm": float(v.total_rain_mm),
        "band_elevation_m": float(band),
        "method": "bivariate phase, elevation-band downscaling",
    }
