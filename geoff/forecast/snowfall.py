r"""Snowfall estimation.

Converts partitioned snow water equivalent into snow depth, resolves it across
elevation, and attaches an uncertainty estimate.

Snow-to-liquid ratio
--------------------
The widely used 10:1 rule is a poor assumption in mountain terrain. Observed
SLR ranges from roughly 6:1 in wet snow near 0 °C to above 20:1 in cold dry
snow, so using a fixed ratio can be wrong by a factor of two in depth, which
is precisely the quantity that determines whether a road closes.

GEOFF uses a temperature-dependent ratio following the widely applied
empirical relationship in which SLR increases as temperature falls, peaking in
the dendritic growth zone near -15 °C and decreasing again in very cold air
where crystal habit changes:

.. math::
    SLR(T) = \begin{cases}
      \text{low}, & T > 0 \\
      \text{rising to a maximum near } -15^\circ C \\
      \text{declining below } -20^\circ C
    \end{cases}

The curve is clipped to ``SLR_BOUNDS`` and is explicitly an empirical
parameterisation, not a microphysical model.

Uncertainty
-----------
Three sources are propagated and reported separately rather than merged into
one misleading number: phase-method uncertainty from the spread across
partitioning schemes, SLR uncertainty from the ratio bounds, and the
precipitation uncertainty of the driving forecast, which GEOFF cannot reduce
and does not pretend to.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from .downscale import ElevationProfile
from .phase import PHASE_METHODS, PhaseResult, compare_methods, partition_precipitation

log = get_logger("geoff.forecast.snowfall")


def snow_to_liquid_ratio(temperature_c: np.ndarray) -> np.ndarray:
    """Temperature-dependent snow-to-liquid ratio.

    Piecewise-linear through control points that reproduce the observed shape:
    low ratios in wet snow near and above freezing, a maximum in the dendritic
    growth zone near -15 °C, and a decline in very cold air.
    """
    t = np.asarray(temperature_c, dtype=float)
    control_t = np.array([5.0, 0.0, -2.0, -5.0, -10.0, -15.0, -20.0, -30.0, -40.0])
    control_slr = np.array([6.0, 7.0, 9.0, 12.0, 16.0, 20.0, 18.0, 13.0, 10.0])
    # np.interp needs ascending x, so reverse both
    slr = np.interp(t, control_t[::-1], control_slr[::-1])
    lo, hi = gcfg.SLR_BOUNDS
    return np.clip(slr, lo, hi)


@dataclass
class SnowfallForecast:
    """Snowfall estimate at one elevation, with its provenance and uncertainty."""

    elevation_m: float
    times: list[str] = field(default_factory=list)
    snow_swe_mm: np.ndarray = field(default_factory=lambda: np.zeros(0))
    snow_depth_cm: np.ndarray = field(default_factory=lambda: np.zeros(0))
    rain_mm: np.ndarray = field(default_factory=lambda: np.zeros(0))
    p_snow: np.ndarray = field(default_factory=lambda: np.zeros(0))
    temperature_c: np.ndarray = field(default_factory=lambda: np.zeros(0))
    slr: np.ndarray = field(default_factory=lambda: np.zeros(0))
    method: str = "bivariate"
    provider_snowfall_cm: np.ndarray | None = None
    uncertainty: dict[str, Any] = field(default_factory=dict)
    label: str = "GEOFF-GENERATED ESTIMATE"

    @property
    def total_snow_cm(self) -> float:
        return float(np.nansum(self.snow_depth_cm))

    @property
    def total_swe_mm(self) -> float:
        return float(np.nansum(self.snow_swe_mm))

    @property
    def total_rain_mm(self) -> float:
        return float(np.nansum(self.rain_mm))

    @property
    def provider_total_cm(self) -> float | None:
        if self.provider_snowfall_cm is None:
            return None
        return float(np.nansum(self.provider_snowfall_cm))

    def daily_totals_cm(self) -> np.ndarray:
        n = (len(self.snow_depth_cm) // 24) * 24
        if n == 0:
            return np.zeros(0)
        return self.snow_depth_cm[:n].reshape(-1, 24).sum(axis=1)

    @property
    def peak_24h_cm(self) -> float:
        d = self.daily_totals_cm()
        return float(d.max()) if d.size else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "elevation_m": self.elevation_m,
            "label": self.label,
            "method": self.method,
            "total_snow_cm": round(self.total_snow_cm, 1),
            "total_swe_mm": round(self.total_swe_mm, 1),
            "total_rain_mm": round(self.total_rain_mm, 1),
            "peak_24h_cm": round(self.peak_24h_cm, 1),
            "mean_slr": round(float(np.nanmean(self.slr)), 1) if self.slr.size else None,
            "provider_total_cm": (
                round(self.provider_total_cm, 1)
                if self.provider_total_cm is not None else None
            ),
            "snow_hours": int(np.sum(self.snow_swe_mm > 0.05)),
            **self.uncertainty,
        }


def estimate_snowfall(
    precipitation_mm: np.ndarray,
    temperature_c: np.ndarray,
    relative_humidity_pct: np.ndarray,
    elevation_m: float,
    times: Sequence[str] | None = None,
    surface_pressure_hpa: np.ndarray | None = None,
    method: str = "bivariate",
    provider_snowfall_cm: np.ndarray | None = None,
) -> SnowfallForecast:
    """Estimate snowfall depth at one elevation from downscaled meteorology."""
    phase: PhaseResult = partition_precipitation(
        precipitation_mm, temperature_c, relative_humidity_pct,
        surface_pressure_hpa, method=method,
    )
    slr = snow_to_liquid_ratio(temperature_c)
    depth_cm = phase.snowfall_mm_swe * slr / 10.0     # mm SWE * ratio -> mm -> cm

    unc = _uncertainty(
        precipitation_mm, temperature_c, relative_humidity_pct,
        surface_pressure_hpa, phase, slr,
    )

    fc = SnowfallForecast(
        elevation_m=float(elevation_m),
        times=list(times or []),
        snow_swe_mm=phase.snowfall_mm_swe,
        snow_depth_cm=depth_cm,
        rain_mm=phase.rainfall_mm,
        p_snow=phase.p_snow,
        temperature_c=np.asarray(temperature_c, dtype=float),
        slr=slr,
        method=method,
        provider_snowfall_cm=provider_snowfall_cm,
        uncertainty=unc,
        label=(
            "GEOFF-GENERATED ESTIMATE, derived by elevation downscaling and "
            "independent phase partitioning of an external forecast"
        ),
    )
    return fc


def _uncertainty(
    precip: np.ndarray, temp: np.ndarray, rh: np.ndarray,
    pres: np.ndarray | None, phase: PhaseResult, slr: np.ndarray,
) -> dict[str, Any]:
    """Separate the uncertainty sources instead of merging them."""
    out: dict[str, Any] = {}

    cmp = compare_methods(precip, temp, rh, pres)
    out["phase_method_spread_mm_swe"] = cmp["snow_swe_spread_mm"]
    out["phase_method_spread_pct"] = cmp["spread_pct_of_max"]

    # SLR uncertainty is an envelope AROUND the temperature-dependent curve,
    # not a sweep of the full global range. Sweeping 6:1 to 25:1 regardless of
    # temperature would quote a 25:1 upper bound for snow falling at +2 degC,
    # which does not occur; the temperature is known and must constrain the
    # bound. The factors come from the observed scatter about a
    # temperature-conditioned SLR relationship.
    f_lo, f_hi = gcfg.SLR_UNCERTAINTY_FACTOR
    g_lo, g_hi = gcfg.SLR_BOUNDS
    slr_lo = np.clip(slr * f_lo, g_lo, g_hi)
    slr_hi = np.clip(slr * f_hi, g_lo, g_hi)

    base_cm = float(np.nansum(phase.snowfall_mm_swe * slr / 10.0))
    lo_cm = float(np.nansum(phase.snowfall_mm_swe * slr_lo / 10.0))
    hi_cm = float(np.nansum(phase.snowfall_mm_swe * slr_hi / 10.0))
    out["slr_range_total_cm"] = [round(lo_cm, 1), round(hi_cm, 1)]
    out["slr_uncertainty_cm"] = round(hi_cm - lo_cm, 1)
    out["slr_envelope_factor"] = [f_lo, f_hi]

    # Combined envelope: phase spread moves the water equivalent, the SLR
    # envelope moves the depth for a given water equivalent. Combined
    # multiplicatively at the extremes, which is conservative but not absurd.
    swe_total = float(np.nansum(phase.snowfall_mm_swe))
    half_spread = cmp["snow_swe_spread_mm"] / 2.0
    swe_lo = max(0.0, swe_total - half_spread)
    swe_hi = swe_total + half_spread
    mean_slr_lo = float(np.nanmean(slr_lo)) if slr_lo.size else g_lo
    mean_slr_hi = float(np.nanmean(slr_hi)) if slr_hi.size else g_hi
    out["plausible_total_cm"] = [
        round(swe_lo * mean_slr_lo / 10.0, 1),
        round(swe_hi * mean_slr_hi / 10.0, 1),
    ]
    out["central_total_cm"] = round(base_cm, 1)
    out["uncertainty_note"] = (
        "Two sources are reported separately rather than merged. Phase spread "
        "is the disagreement between partitioning methods on identical "
        "inputs. The SLR range is an envelope around the "
        "temperature-dependent ratio, not a sweep of its global bounds, "
        "because the temperature is known. Neither includes the "
        "precipitation uncertainty of the driving forecast, which GEOFF "
        "cannot quantify from a single deterministic run and does not "
        "pretend to; that is very likely the largest term of the three."
    )
    return out


def forecast_snowfall_profile(
    profile: ElevationProfile,
    method: str = "bivariate",
    provider_series=None,
) -> dict[float, SnowfallForecast]:
    """Run the snowfall estimate for every elevation band in a profile."""
    out: dict[float, SnowfallForecast] = {}
    provider_snow = (
        provider_series.var("snowfall") if provider_series is not None else None
    )
    for i, z in enumerate(profile.bands_m):
        out[float(z)] = estimate_snowfall(
            precipitation_mm=profile.precipitation_mm[i],
            temperature_c=profile.temperature_c[i],
            relative_humidity_pct=profile.relative_humidity_pct[i],
            elevation_m=float(z),
            times=profile.times,
            surface_pressure_hpa=(
                profile.pressure_hpa[i] if profile.pressure_hpa is not None else None
            ),
            method=method,
            provider_snowfall_cm=provider_snow if i == 0 else None,
        )
    log.info(
        "snowfall profile: %d bands, %.0f m -> %.1f cm, %.0f m -> %.1f cm",
        len(out), profile.bands_m[0], out[float(profile.bands_m[0])].total_snow_cm,
        profile.bands_m[-1], out[float(profile.bands_m[-1])].total_snow_cm,
    )
    return out


def snowline_elevation(
    profile: ElevationProfile, forecasts: dict[float, SnowfallForecast],
    threshold_p: float = 0.5,
) -> dict[str, Any]:
    """Estimate the rain-snow transition elevation over the forecast period.

    Reported as a band rather than a line, because the transition is gradual
    and quoting a single altitude would overstate the precision available.
    """
    bands = sorted(forecasts)
    mean_p = []
    for z in bands:
        f = forecasts[z]
        wet = f.snow_swe_mm + f.rain_mm > 0.05
        mean_p.append(float(np.nanmean(f.p_snow[wet])) if wet.any() else np.nan)
    mean_p_arr = np.array(mean_p)
    finite = np.isfinite(mean_p_arr)
    if not finite.any():
        return {"snowline_m": None, "note": "no precipitation in the period"}

    bz = np.array(bands)[finite]
    bp = mean_p_arr[finite]
    if bp.max() < threshold_p:
        return {
            "snowline_m": None,
            "above_highest_band": True,
            "note": (
                f"snow probability stays below {threshold_p:.0%} even at "
                f"{bz.max():.0f} m, so precipitation is predominantly rain "
                "throughout the profile"
            ),
        }
    if bp.min() >= threshold_p:
        return {
            "snowline_m": float(bz.min()),
            "below_lowest_band": True,
            "note": (
                f"snow probability exceeds {threshold_p:.0%} at every band "
                f"including {bz.min():.0f} m, so snow is expected to the "
                "valley floor"
            ),
        }
    idx = int(np.argmax(bp >= threshold_p))
    z_hi, p_hi = bz[idx], bp[idx]
    z_lo, p_lo = bz[idx - 1], bp[idx - 1]
    frac = (threshold_p - p_lo) / max(p_hi - p_lo, 1e-9)
    snowline = float(z_lo + frac * (z_hi - z_lo))

    # the band over which p_snow moves from 20% to 80%
    def _cross(level: float) -> float | None:
        if bp.max() < level or bp.min() > level:
            return None
        j = int(np.argmax(bp >= level))
        if j == 0:
            return float(bz[0])
        f = (level - bp[j - 1]) / max(bp[j] - bp[j - 1], 1e-9)
        return float(bz[j - 1] + f * (bz[j] - bz[j - 1]))

    return {
        "snowline_m": round(snowline, 0),
        "transition_band_m": [_cross(0.2), _cross(0.8)],
        "note": (
            "The rain-snow transition is gradual. The transition band is where "
            "snow probability moves from 20% to 80%; quoting a single altitude "
            "would overstate the precision of the method."
        ),
    }


def spatial_snowfall_field(
    terrain_elevation: np.ndarray,
    forecasts: dict[float, SnowfallForecast],
    aggregate: str = "total",
) -> np.ndarray:
    """Map elevation-band snowfall onto the terrain to make a spatial field.

    This is interpolation across the elevation dimension only: every cell at a
    given elevation receives the same value regardless of its aspect, slope or
    position in the valley. The resulting field therefore shows the orographic
    signal and nothing else, which is honest about what the method can resolve.
    """
    bands = np.array(sorted(forecasts))
    if aggregate == "total":
        vals = np.array([forecasts[z].total_snow_cm for z in bands])
    elif aggregate == "peak_24h":
        vals = np.array([forecasts[z].peak_24h_cm for z in bands])
    elif aggregate == "swe":
        vals = np.array([forecasts[z].total_swe_mm for z in bands])
    else:
        raise ValueError(f"unknown aggregate {aggregate!r}")
    z = np.asarray(terrain_elevation, dtype=float)
    return np.interp(z, bands, vals, left=vals[0], right=vals[-1])


def compare_with_provider(series, forecast: SnowfallForecast) -> dict[str, Any]:
    """Contrast GEOFF's snowfall estimate with the provider's own.

    The two differ for reasons worth separating, and the directive requires
    the distinction between an external forecast product and a
    GEOFF-generated estimate to be visible rather than implied.

    The provider's implied snow-to-liquid ratio is computed against the
    **snow portion** of precipitation, not total precipitation. Dividing by
    total precipitation during a mixed event counts the rain as if it had
    fallen as snow and produces an implied ratio near 3:1, which is not a
    ratio any snow has. Open-Meteo reports rain separately, so the snow water
    equivalent is recoverable as precipitation minus rain.
    """
    precip = float(np.nansum(series.var("precipitation")))
    rain = float(np.nansum(series.var("rain")))
    showers = float(np.nansum(series.var("showers")))
    showers = 0.0 if not np.isfinite(showers) else showers
    prov_depth_cm = float(np.nansum(series.var("snowfall")))
    # precipitation = rain + showers + snow water equivalent
    prov_swe = max(precip - rain - showers, 0.0)

    prov_slr = (prov_depth_cm * 10.0 / prov_swe) if prov_swe > 0.1 else None
    geoff_slr = float(np.nanmean(forecast.slr)) if forecast.slr.size else None

    # A derived ratio outside physical bounds means the provider's published
    # variables do not close the water budget, not that the snow is strange.
    # Reporting the number anyway would be presenting an artefact as a fact.
    g_lo, g_hi = gcfg.SLR_BOUNDS
    slr_reconcilable = prov_slr is not None and (g_lo * 0.8) <= prov_slr <= (g_hi * 1.2)
    budget_note = None
    if prov_slr is not None and not slr_reconcilable:
        budget_note = (
            f"The provider's published fields do not close: {precip:.1f} mm "
            f"precipitation less {rain:.1f} mm rain and {showers:.1f} mm "
            f"showers leaves {prov_swe:.1f} mm for snow, which against "
            f"{prov_depth_cm:.1f} cm of reported depth implies "
            f"{prov_slr:.1f}:1, outside the physical range "
            f"{g_lo:.0f}:1 to {g_hi:.0f}:1. GEOFF therefore does not quote "
            "an implied provider ratio for this period. The likely cause is "
            "that the depth and precipitation fields come from different "
            "post-processing steps of the provider's model chain."
        )
        prov_slr = None

    out: dict[str, Any] = {
        "provider_depth_cm": round(prov_depth_cm, 1),
        "provider_swe_mm": round(prov_swe, 1),
        "provider_rain_mm": round(rain, 1),
        "provider_implied_slr": round(prov_slr, 1) if prov_slr else None,
        "geoff_depth_cm": round(forecast.total_snow_cm, 1),
        "geoff_swe_mm": round(forecast.total_swe_mm, 1),
        "geoff_rain_mm": round(forecast.total_rain_mm, 1),
        "geoff_mean_slr": round(geoff_slr, 1) if geoff_slr else None,
        "provider_label": series.label,
        "geoff_label": forecast.label,
        "provider_showers_mm": round(showers, 1),
        "provider_budget_closes": slr_reconcilable,
    }
    if budget_note:
        out["provider_budget_note"] = budget_note

    reasons: list[str] = []
    if prov_slr and geoff_slr and abs(prov_slr - geoff_slr) > 1.5:
        reasons.append(
            f"Snow-to-liquid ratio: the provider implies about {prov_slr:.1f}:1 "
            f"while GEOFF uses {geoff_slr:.1f}:1 from the forecast temperature. "
            "Many NWP post-processing chains apply a fixed ratio near 7:1; "
            "GEOFF varies it with temperature, which changes depth without "
            "changing water equivalent."
        )
    if abs(prov_swe - forecast.total_swe_mm) > 2.0:
        reasons.append(
            f"Precipitation phase: the provider assigns {prov_swe:.1f} mm of "
            f"water equivalent to snow, GEOFF assigns "
            f"{forecast.total_swe_mm:.1f} mm, from an independent "
            "humidity-aware partition at this elevation."
        )
    if forecast.elevation_m and series.requested_elevation_m:
        dz = forecast.elevation_m - series.requested_elevation_m
        if abs(dz) > 100:
            reasons.append(
                f"Elevation: the provider figure is for "
                f"{series.requested_elevation_m:.0f} m, GEOFF's for "
                f"{forecast.elevation_m:.0f} m, a difference of {dz:+.0f} m."
            )
    out["differences"] = reasons or [
        "The two agree closely for this period."
    ]
    out["interpretation"] = (
        "Neither figure is a measurement. The provider's is an external "
        "forecast product; GEOFF's is an estimate derived from it. Where they "
        "disagree, the reasons above say why, and the disagreement is a "
        "better guide to the real uncertainty than either number alone."
    )
    return out
