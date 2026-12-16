r"""Precipitation-phase partitioning.

The directive is explicit: do not confuse rainfall and snowfall merely because
temperatures are low. This module is the answer to that instruction.

Why a temperature threshold is not good enough
----------------------------------------------
The common practice of calling precipitation snow below 0 °C and rain above it
is wrong in both directions. Jennings et al. (2018), analysing 17.8 million
observations across the Northern Hemisphere, found the temperature at which
rain and snow fall with equal frequency averages **1.0 °C** and ranges from
**-0.4 to 2.4 °C** across 95% of stations. Snow routinely falls at +2 °C in dry
air, and rain falls below 0 °C in humid air.

Humidity is the reason. A falling hydrometeor cools towards the wet-bulb
temperature through evaporation, so in dry air a snowflake survives to the
ground at air temperatures well above freezing. Methods incorporating humidity
outperform temperature-only methods substantially: Jennings et al. report a
minimum success rate of 68.7% for the bivariate model against 60.7% for the
univariate one, and a 35.3% improvement when performance is examined against
relative humidity.

This matters acutely in the upper Beas valley, where winter air during a
western disturbance is frequently dry before the front arrives and saturated
behind it, so the rain-snow line moves by hundreds of metres within a single
storm.

Implemented methods
-------------------
``bivariate`` (default)
    Jennings et al. (2018) binary logistic regression in air temperature and
    relative humidity:

    .. math:: p_{snow} = \frac{1}{1 + e^{-10.04 + 1.41 T_a + 0.09 RH}}

``trivariate``
    The same with surface pressure added, which matters at 2,000 to 4,000 m
    where pressure departs substantially from sea level:

    .. math:: p_{snow} = \frac{1}{1 + e^{-12.80 + 1.41 T_a + 0.09 RH + 0.03 P_s}}

``wet_bulb``
    Phase from wet-bulb temperature using Stull's (2011) approximation, a
    physically motivated alternative that needs no fitted coefficients.

``threshold``
    A single air-temperature threshold. Provided **as a baseline to argue
    against**: the forecast view shows what it would have predicted so the
    difference is visible rather than asserted.

Coefficients are those published in Jennings et al. (2018) and reproduced in
Jennings and Molotch (2019), HESS 23, 3765-3786.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.forecast.phase")

PhaseMethod = Literal["bivariate", "trivariate", "wet_bulb", "threshold"]

PHASE_METHODS: dict[str, dict[str, str]] = {
    "bivariate": {
        "name": "Jennings bivariate logistic (temperature and humidity)",
        "citation": (
            "Jennings, K. S., Winchell, T. S., Livneh, B. and Molotch, N. P. "
            "(2018). Spatial variation of the rain-snow temperature threshold "
            "across the Northern Hemisphere. Nature Communications 9, 1148."
        ),
        "equation": "p_snow = 1 / (1 + exp(-10.04 + 1.41*Ta + 0.09*RH))",
        "note": (
            "GEOFF's default. Reported minimum success rate 68.7% against "
            "60.7% for a temperature-only threshold."
        ),
    },
    "trivariate": {
        "name": "Jennings trivariate logistic (adds surface pressure)",
        "citation": "Jennings et al. (2018); coefficients as in Jennings and Molotch (2019).",
        "equation": "p_snow = 1 / (1 + exp(-12.80 + 1.41*Ta + 0.09*RH + 0.03*Ps))",
        "note": (
            "Pressure matters at Himalayan elevations, where surface pressure "
            "is far from the sea-level value the bivariate fit implicitly "
            "averages over."
        ),
    },
    "wet_bulb": {
        "name": "Wet-bulb temperature threshold (Stull 2011 approximation)",
        "citation": (
            "Stull, R. (2011). Wet-bulb temperature from relative humidity and "
            "air temperature. Journal of Applied Meteorology and Climatology 50, 2267-2269."
        ),
        "equation": "snow where Tw <= 1.0 degC, with a linear mixed band",
        "note": (
            "Physically motivated and coefficient-free, included so the "
            "default is not the only option on offer."
        ),
    },
    "threshold": {
        "name": "Single air-temperature threshold (baseline to argue against)",
        "citation": "Common practice in land-surface models; see Jennings et al. (2018) for its weaknesses.",
        "equation": "snow where Ta <= threshold (default 1.0 degC)",
        "note": (
            "Included so GEOFF can show the difference its method makes rather "
            "than assert it. This is the method the directive warns against."
        ),
    },
}


@dataclass
class PhaseResult:
    """Partitioned precipitation with the method and its assumptions recorded."""

    p_snow: np.ndarray
    snowfall_mm_swe: np.ndarray
    rainfall_mm: np.ndarray
    method: str
    inputs_used: list[str] = field(default_factory=list)
    wet_bulb_c: np.ndarray | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def snow_fraction(self) -> float:
        total = float(np.nansum(self.snowfall_mm_swe) + np.nansum(self.rainfall_mm))
        if total <= 0:
            return float("nan")
        return float(np.nansum(self.snowfall_mm_swe) / total)

    def summary(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "method_name": PHASE_METHODS.get(self.method, {}).get("name", self.method),
            "inputs_used": list(self.inputs_used),
            "total_precip_mm": round(
                float(np.nansum(self.snowfall_mm_swe) + np.nansum(self.rainfall_mm)), 2
            ),
            "total_snow_mm_swe": round(float(np.nansum(self.snowfall_mm_swe)), 2),
            "total_rain_mm": round(float(np.nansum(self.rainfall_mm)), 2),
            "snow_fraction": (
                round(self.snow_fraction, 4) if np.isfinite(self.snow_fraction) else None
            ),
            "mean_p_snow_when_precipitating": self.diagnostics.get("mean_p_snow_wet"),
            **{k: v for k, v in self.diagnostics.items() if k != "mean_p_snow_wet"},
        }


def snow_probability_bivariate(
    temperature_c: np.ndarray, relative_humidity_pct: np.ndarray
) -> np.ndarray:
    """Jennings et al. (2018) bivariate logistic probability of snow."""
    c = gcfg.JENNINGS_BIVARIATE
    t = np.asarray(temperature_c, dtype=float)
    rh = np.clip(np.asarray(relative_humidity_pct, dtype=float), 0.0, 100.0)
    z = c["a"] + c["b"] * t + c["c"] * rh
    return 1.0 / (1.0 + np.exp(np.clip(z, -60.0, 60.0)))


def snow_probability_trivariate(
    temperature_c: np.ndarray,
    relative_humidity_pct: np.ndarray,
    surface_pressure_hpa: np.ndarray,
) -> np.ndarray:
    """Jennings et al. (2018) trivariate logistic, adding surface pressure.

    Takes pressure in **hectopascals**, the unit every weather API returns,
    and converts to the **kilopascals** the published coefficient expects.
    Jennings et al. bin surface pressure in kPa throughout. Passing hPa
    straight in makes the pressure term about 30, which saturates the logistic
    and returns zero snow probability at every temperature. That is a real
    failure mode and the conversion below is where GEOFF prevents it.

    The physical consequence of the pressure term is that at Manali's
    roughly 79 kPa the 50% rain-snow threshold sits about 0.5 degC warmer
    than at sea level, which is the direction Jennings et al. report: lower
    pressure, warmer threshold.
    """
    c = gcfg.JENNINGS_TRIVARIATE
    t = np.asarray(temperature_c, dtype=float)
    rh = np.clip(np.asarray(relative_humidity_pct, dtype=float), 0.0, 100.0)
    p_kpa = np.asarray(surface_pressure_hpa, dtype=float) / 10.0
    z = c["a"] + c["b"] * t + c["c"] * rh + c["d"] * p_kpa
    return 1.0 / (1.0 + np.exp(np.clip(z, -60.0, 60.0)))


def threshold_temperature_50pct(
    relative_humidity_pct: float,
    surface_pressure_hpa: float | None = None,
) -> float:
    r"""Air temperature at which snow and rain are equally likely.

    Solving the logistic for p = 0.5 gives z = 0, so

    .. math:: T_{50} = -(a + c\,RH + d\,P_s) / b

    This is the quantity Jennings et al. map across the Northern Hemisphere,
    which makes it the one number in this module that can be checked directly
    against published values. GEOFF's tests do exactly that.
    """
    if surface_pressure_hpa is None:
        c = gcfg.JENNINGS_BIVARIATE
        return -(c["a"] + c["c"] * relative_humidity_pct) / c["b"]
    c = gcfg.JENNINGS_TRIVARIATE
    return -(
        c["a"] + c["c"] * relative_humidity_pct
        + c["d"] * surface_pressure_hpa / 10.0
    ) / c["b"]


def wet_bulb_temperature(
    temperature_c: np.ndarray, relative_humidity_pct: np.ndarray
) -> np.ndarray:
    r"""Wet-bulb temperature by Stull's (2011) empirical approximation.

    .. math::

        T_w = T\arctan(0.151977\sqrt{RH + 8.313659}) + \arctan(T + RH)
              - \arctan(RH - 1.676331) + 0.00391838 RH^{3/2}\arctan(0.023101 RH)
              - 4.686035

    Valid for roughly -20 to +50 °C and 5 to 99% relative humidity at sea-level
    pressure. Outside that envelope it degrades, which matters at the cold, dry
    extremes of a Himalayan winter, so GEOFF reports when inputs fall outside it.
    """
    t = np.asarray(temperature_c, dtype=float)
    rh = np.clip(np.asarray(relative_humidity_pct, dtype=float), 1.0, 100.0)
    return (
        t * np.arctan(0.151977 * np.sqrt(rh + 8.313659))
        + np.arctan(t + rh)
        - np.arctan(rh - 1.676331)
        + 0.00391838 * np.power(rh, 1.5) * np.arctan(0.023101 * rh)
        - 4.686035
    )


def snow_probability_wet_bulb(
    temperature_c: np.ndarray,
    relative_humidity_pct: np.ndarray,
    centre_c: float = 1.0,
    width_c: float = 1.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Snow probability from wet-bulb temperature with a linear mixed band."""
    tw = wet_bulb_temperature(temperature_c, relative_humidity_pct)
    p = np.clip((centre_c + width_c - tw) / (2.0 * width_c), 0.0, 1.0)
    return p, tw


def snow_probability_threshold(
    temperature_c: np.ndarray, threshold_c: float = 1.0
) -> np.ndarray:
    """Hard air-temperature threshold. The baseline GEOFF argues against."""
    return (np.asarray(temperature_c, dtype=float) <= threshold_c).astype(float)


def partition_precipitation(
    precipitation_mm: np.ndarray,
    temperature_c: np.ndarray,
    relative_humidity_pct: np.ndarray | None = None,
    surface_pressure_hpa: np.ndarray | None = None,
    method: PhaseMethod = "bivariate",
    threshold_c: float = 1.0,
) -> PhaseResult:
    """Split precipitation into snow (as water equivalent) and rain.

    Partitioning is *probabilistic rather than binary*: an hour with
    p_snow = 0.6 contributes 60% of its precipitation as snow water equivalent
    and 40% as rain. Over a storm this reproduces the observed mixed-phase
    behaviour near the rain-snow line far better than flipping the whole hour
    to one phase, and it avoids the discontinuity that a hard threshold
    introduces exactly where the uncertainty is greatest.

    Falls back to a less demanding method, with the fallback recorded, when a
    required input is absent. It never silently substitutes a threshold.
    """
    precip = np.asarray(precipitation_mm, dtype=float)
    t = np.asarray(temperature_c, dtype=float)
    inputs = ["precipitation", "temperature_2m"]
    diagnostics: dict[str, Any] = {}
    tw = None

    if method in ("bivariate", "trivariate", "wet_bulb") and relative_humidity_pct is None:
        log.warning(
            "method %r needs relative humidity, which is absent; falling back "
            "to a temperature threshold and recording the fallback", method,
        )
        diagnostics["fallback"] = (
            f"requested {method} but relative humidity was unavailable, so a "
            f"{threshold_c} degC air-temperature threshold was used instead. "
            "This is the weaker method and its result should be treated as "
            "provisional."
        )
        method = "threshold"

    if method == "trivariate" and surface_pressure_hpa is None:
        log.warning("trivariate needs surface pressure; falling back to bivariate")
        diagnostics["fallback"] = (
            "requested trivariate but surface pressure was unavailable, so the "
            "bivariate form was used."
        )
        method = "bivariate"

    if method == "bivariate":
        rh = np.asarray(relative_humidity_pct, dtype=float)
        p_snow = snow_probability_bivariate(t, rh)
        inputs.append("relative_humidity_2m")
    elif method == "trivariate":
        rh = np.asarray(relative_humidity_pct, dtype=float)
        ps = np.asarray(surface_pressure_hpa, dtype=float)
        p_snow = snow_probability_trivariate(t, rh, ps)
        inputs += ["relative_humidity_2m", "surface_pressure"]
    elif method == "wet_bulb":
        rh = np.asarray(relative_humidity_pct, dtype=float)
        p_snow, tw = snow_probability_wet_bulb(t, rh)
        inputs.append("relative_humidity_2m")
        out_of_envelope = float(np.mean((t < -20) | (t > 50) | (rh < 5)))
        if out_of_envelope > 0:
            diagnostics["stull_out_of_envelope_frac"] = round(out_of_envelope, 4)
    elif method == "threshold":
        p_snow = snow_probability_threshold(t, threshold_c)
        diagnostics["threshold_c"] = threshold_c
    else:
        raise ValueError(f"unknown precipitation-phase method {method!r}")

    p_snow = np.clip(np.nan_to_num(p_snow, nan=0.0), 0.0, 1.0)
    snow_swe = precip * p_snow
    rain = precip * (1.0 - p_snow)

    wet = precip > 0.05
    diagnostics["mean_p_snow_wet"] = (
        round(float(np.nanmean(p_snow[wet])), 4) if wet.any() else None
    )
    diagnostics["n_wet_hours"] = int(wet.sum())
    diagnostics["n_mixed_phase_hours"] = int(
        np.sum(wet & (p_snow > 0.05) & (p_snow < 0.95))
    )
    if wet.any():
        diagnostics["mean_temp_when_wet_c"] = round(float(np.nanmean(t[wet])), 2)
        if relative_humidity_pct is not None:
            diagnostics["mean_rh_when_wet_pct"] = round(
                float(np.nanmean(np.asarray(relative_humidity_pct)[wet])), 1
            )

    return PhaseResult(
        p_snow=p_snow, snowfall_mm_swe=snow_swe, rainfall_mm=rain,
        method=method, inputs_used=inputs, wet_bulb_c=tw, diagnostics=diagnostics,
    )


def compare_methods(
    precipitation_mm: np.ndarray,
    temperature_c: np.ndarray,
    relative_humidity_pct: np.ndarray,
    surface_pressure_hpa: np.ndarray | None = None,
) -> dict[str, Any]:
    """Run every available method on the same inputs and contrast them.

    This is how GEOFF demonstrates rather than asserts that phase method
    matters. The spread between methods on the same storm is an honest
    statement of method uncertainty, and it is usually larger than users expect.
    """
    results: dict[str, PhaseResult] = {}
    for m in ("bivariate", "trivariate", "wet_bulb", "threshold"):
        if m == "trivariate" and surface_pressure_hpa is None:
            continue
        results[m] = partition_precipitation(
            precipitation_mm, temperature_c, relative_humidity_pct,
            surface_pressure_hpa, method=m,
        )
    rows = []
    for m, r in results.items():
        rows.append({
            "method": m,
            "name": PHASE_METHODS[m]["name"],
            "snow_mm_swe": round(float(np.nansum(r.snowfall_mm_swe)), 2),
            "rain_mm": round(float(np.nansum(r.rainfall_mm)), 2),
            "snow_fraction": (
                round(r.snow_fraction, 4) if np.isfinite(r.snow_fraction) else None
            ),
            "mixed_phase_hours": r.diagnostics.get("n_mixed_phase_hours"),
        })
    snows = [r["snow_mm_swe"] for r in rows]
    spread = (max(snows) - min(snows)) if snows else 0.0
    base = next((r for r in rows if r["method"] == "threshold"), None)
    bivar = next((r for r in rows if r["method"] == "bivariate"), None)
    return {
        "rows": rows,
        "snow_swe_spread_mm": round(spread, 2),
        "spread_pct_of_max": (
            round(100.0 * spread / max(snows), 1) if snows and max(snows) > 0 else None
        ),
        "bivariate_vs_threshold_mm": (
            round(bivar["snow_mm_swe"] - base["snow_mm_swe"], 2)
            if base and bivar else None
        ),
        "interpretation": (
            "The spread between methods on identical inputs is method "
            "uncertainty. Where it is large, the choice of partitioning scheme "
            "matters more than the precipitation forecast itself, and a single "
            "snowfall number should not be quoted without it."
        ),
    }
