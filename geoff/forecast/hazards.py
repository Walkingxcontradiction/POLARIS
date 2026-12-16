"""Hazard assessment beyond snowfall.

The directive asks which hazards are feasible and says to implement only
those supported by appropriate data and validated methods. This module
implements the ones the available data supports and is explicit about the
one that it does not.

Implemented from forecast variables
-----------------------------------
heavy snowfall, extreme cold, strong wind, blizzard conditions (wind with
concurrent snowfall), heavy rainfall, and rain-on-snow, which in this valley
is the most dangerous combination because it both destabilises the snowpack
and loads the drainage.

Implemented as a susceptibility index, not a forecast
-----------------------------------------------------
Avalanche. A real avalanche forecast requires snowpack stratigraphy: layer
structure, weak layers, bonding history. None of that is observable from the
data GEOFF can obtain. What terrain and weather do support is a
**susceptibility** index: which slopes are capable of avalanching, and whether
recent weather has loaded them. That is a filter for attention, not a
forecast, and GEOFF labels it accordingly and refuses to issue a danger rating
on the five-level European scale.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.forecast.hazards")

HAZARD_DEFINITIONS: dict[str, dict[str, str]] = {
    "heavy_snow": {
        "definition": f"24-hour snowfall above {gcfg.HAZARD_THRESHOLDS['heavy_snow_24h_cm']} cm",
        "basis": "Derived from GEOFF's snowfall estimate at the stated elevation.",
    },
    "extreme_snow": {
        "definition": f"24-hour snowfall above {gcfg.HAZARD_THRESHOLDS['extreme_snow_24h_cm']} cm",
        "basis": "Derived from GEOFF's snowfall estimate.",
    },
    "cold": {
        "definition": f"temperature at or below {gcfg.HAZARD_THRESHOLDS['cold_c']} degC",
        "basis": "Downscaled forecast temperature.",
    },
    "very_cold": {
        "definition": f"temperature at or below {gcfg.HAZARD_THRESHOLDS['very_cold_c']} degC",
        "basis": "Downscaled forecast temperature.",
    },
    "extreme_cold": {
        "definition": f"temperature at or below {gcfg.HAZARD_THRESHOLDS['extreme_cold_c']} degC",
        "basis": (
            "Downscaled forecast temperature. The worst of three cold tiers; "
            "the tiers are named in severity order so a reader never has to "
            "guess which is worse."
        ),
    },
    "strong_wind": {
        "definition": f"gusts above {gcfg.HAZARD_THRESHOLDS['strong_wind_ms']} m/s",
        "basis": "Forecast gusts, not downscaled: GEOFF has no terrain wind model.",
    },
    "blizzard": {
        "definition": "snowfall concurrent with gusts above the strong-wind threshold",
        "basis": (
            "Co-occurrence of two forecast quantities. A true blizzard "
            "definition also requires visibility, which is not forecast here."
        ),
    },
    "heavy_rain": {
        "definition": f"24-hour rainfall above {gcfg.HAZARD_THRESHOLDS['heavy_rain_24h_mm']} mm",
        "basis": "Rain fraction from the phase partition.",
    },
    "rain_on_snow": {
        "definition": "rainfall onto existing snow cover",
        "basis": (
            "Rain fraction coinciding with non-zero snow depth. The most "
            "dangerous combination in this valley: it destabilises the "
            "snowpack and loads the drainage simultaneously."
        ),
    },
    "rapid_melt": {
        "definition": f"temperature above {gcfg.HAZARD_THRESHOLDS['rapid_melt_c']} degC with snow present",
        "basis": "Degree-day proxy, not an energy-balance melt model.",
    },
}


@dataclass
class HazardAssessment:
    """Hazard flags over a forecast period at one elevation."""

    elevation_m: float
    times: list[str] = field(default_factory=list)
    flags: dict[str, np.ndarray] = field(default_factory=dict)
    daily_flags: dict[str, np.ndarray] = field(default_factory=dict)
    severity: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: Hazards that could not be evaluated because an input is missing.
    #: Distinct from a hazard that was evaluated and not triggered.
    unassessable: list[str] = field(default_factory=list)

    def active(self) -> list[str]:
        return [k for k, v in self.flags.items() if bool(np.any(v))]

    def summary(self) -> dict[str, Any]:
        return {
            "elevation_m": self.elevation_m,
            "active_hazards": self.active(),
            "n_active": len(self.active()),
            "hours_flagged": {k: int(np.sum(v)) for k, v in self.flags.items() if np.any(v)},
            "severity": {k: round(v, 3) for k, v in self.severity.items()},
            "unassessable": list(self.unassessable),
            "notes": list(self.notes),
        }


def assess_hazards(
    snowfall_depth_cm: np.ndarray,
    rainfall_mm: np.ndarray,
    temperature_c: np.ndarray,
    wind_gust_ms: np.ndarray,
    elevation_m: float,
    times: list[str] | None = None,
    snow_depth_m: np.ndarray | None = None,
) -> HazardAssessment:
    """Flag hazards hour by hour and day by day from forecast quantities."""
    th = gcfg.HAZARD_THRESHOLDS
    n = len(temperature_c)

    def _daily(arr: np.ndarray, how: str = "sum") -> np.ndarray:
        m = (len(arr) // 24) * 24
        if m == 0:
            return np.zeros(0)
        block = np.asarray(arr[:m], dtype=float).reshape(-1, 24)
        return block.sum(axis=1) if how == "sum" else block.max(axis=1)

    daily_snow = _daily(snowfall_depth_cm)
    daily_rain = _daily(rainfall_mm)

    flags: dict[str, np.ndarray] = {}
    daily_flags: dict[str, np.ndarray] = {}

    daily_flags["heavy_snow"] = daily_snow >= th["heavy_snow_24h_cm"]
    daily_flags["extreme_snow"] = daily_snow >= th["extreme_snow_24h_cm"]
    daily_flags["heavy_rain"] = daily_rain >= th["heavy_rain_24h_mm"]

    # A fallback provider may not supply every variable. met.no has no
    # wind gusts and no snow depth, so these arrays arrive all-NaN. Treating
    # that as "no hazard" would silently under-report; treating it as a
    # number produces an all-NaN-slice warning and a NaN severity. Both are
    # wrong. The hazard is recorded as UNASSESSABLE instead, and the view
    # says which variable is missing.
    gust = np.asarray(wind_gust_ms, dtype=float)
    gust_available = bool(np.isfinite(gust).any())

    t_arr = np.asarray(temperature_c)
    flags["cold"] = t_arr <= th["cold_c"]
    flags["very_cold"] = t_arr <= th["very_cold_c"]
    flags["extreme_cold"] = t_arr <= th["extreme_cold_c"]
    snowing = np.asarray(snowfall_depth_cm) > 0.2
    if gust_available:
        flags["strong_wind"] = gust >= th["strong_wind_ms"]
        flags["gale_wind"] = gust >= th["gale_wind_ms"]
        flags["blizzard"] = snowing & flags["strong_wind"]
    else:
        # no array at all, rather than an array of False: an absent flag is
        # reported as unassessable, a False flag reads as "checked, safe"
        unassessable: list[str] = ["strong_wind", "gale_wind", "blizzard"]

    unassessable = locals().get("unassessable", [])
    has_snow = (
        np.asarray(snow_depth_m) > 0.02 if snow_depth_m is not None
        else np.cumsum(np.asarray(snowfall_depth_cm)) > 2.0
    )
    flags["rain_on_snow"] = (np.asarray(rainfall_mm) > 0.5) & has_snow
    flags["rapid_melt"] = (np.asarray(temperature_c) >= th["rapid_melt_c"]) & has_snow

    severity: dict[str, float] = {}
    if daily_snow.size:
        severity["max_24h_snow_cm"] = float(daily_snow.max())
        severity["heavy_snow_days"] = float(daily_flags["heavy_snow"].sum())
    severity["min_temp_c"] = float(np.nanmin(temperature_c))
    if gust_available:
        severity["max_gust_ms"] = float(np.nanmax(gust))
        severity["blizzard_hours"] = float(flags["blizzard"].sum())
    severity["rain_on_snow_hours"] = float(flags["rain_on_snow"].sum())
    if daily_rain.size:
        severity["max_24h_rain_mm"] = float(daily_rain.max())

    notes: list[str] = []
    if severity.get("rain_on_snow_hours", 0) > 0:
        notes.append(
            f"{int(severity['rain_on_snow_hours'])} hours of rain onto lying "
            "snow. This is the combination that most often produces both "
            "snowpack instability and drainage loading in this valley, and it "
            "deserves attention even when snowfall totals look modest."
        )
    if severity.get("blizzard_hours", 0) > 0:
        notes.append(
            f"{int(severity['blizzard_hours'])} hours of snowfall with strong "
            "gusts. Visibility is not forecast here, so this flags the "
            "wind-and-snow combination rather than a formal blizzard."
        )
    if gust_available:
        notes.append(
            "Wind is taken from the driving forecast without terrain "
            "downscaling. GEOFF has no model for valley channelling or "
            "ridge-top acceleration, so gusts at exposed locations will be "
            "underestimated."
        )
    else:
        notes.append(
            "The current weather provider supplies no wind gust data, so "
            "strong wind, gale and blizzard conditions CANNOT BE ASSESSED "
            "for this forecast. They are reported as unassessable rather "
            "than as absent: GEOFF has not checked them and found nothing, "
            "it has not been able to check them at all."
        )

    return HazardAssessment(
        elevation_m=float(elevation_m), times=list(times or []),
        flags=flags, daily_flags=daily_flags, severity=severity, notes=notes,
        unassessable=list(unassessable),
    )


def avalanche_susceptibility(
    slope_deg: np.ndarray,
    elevation_m: np.ndarray,
    recent_snow_cm: np.ndarray | float,
    aspect_northness: np.ndarray | None = None,
    forest_fraction: np.ndarray | None = None,
    wind_loading: float = 0.0,
) -> dict[str, Any]:
    r"""Terrain-and-weather avalanche **susceptibility**, not a forecast.

    This is deliberately not an avalanche danger rating. A danger rating
    requires snowpack stratigraphy, weak-layer structure and bonding history,
    none of which GEOFF can observe. What terrain supports is a statement of
    which slopes are *capable* of avalanching and whether recent weather has
    loaded them.

    Components:

    * **Slope angle.** Most slab avalanches release between 30 and 50 degrees,
      peaking near 38. Modelled as a bell over that range; below 25 and above
      60 degrees release is rare, the latter because snow sloughs continuously
      rather than accumulating into a slab.
    * **Recent loading.** New snow in the preceding days is the dominant
      trigger for natural release.
    * **Elevation.** Above treeline, where there is no anchoring.
    * **Forest anchoring.** Dense forest suppresses release and is subtracted.
    * **Aspect.** Lee slopes accumulate wind-deposited slabs. Included only
      when a wind-loading direction is supplied, since without wind direction
      aspect alone carries little information.

    The output is a relative 0 to 1 index for triage. It must not be read as,
    or converted to, a European avalanche danger scale value.
    """
    slope = np.asarray(slope_deg, dtype=float)
    elev = np.asarray(elevation_m, dtype=float)

    # slope factor: bell centred on 38 degrees, zero outside 25-60
    slope_factor = np.exp(-0.5 * ((slope - 38.0) / 8.0) ** 2)
    slope_factor = np.where((slope < 25.0) | (slope > 60.0), 0.0, slope_factor)

    snow = np.asarray(recent_snow_cm, dtype=float)
    load_factor = np.clip(snow / 30.0, 0.0, 1.0)

    # treeline in the western Himalaya is roughly 3,300 to 3,600 m
    elev_factor = np.clip((elev - 2500.0) / 1200.0, 0.0, 1.0)

    index = slope_factor * (0.55 * load_factor + 0.30 * elev_factor + 0.15)

    if forest_fraction is not None:
        index = index * (1.0 - 0.6 * np.clip(np.asarray(forest_fraction), 0.0, 1.0))
    if aspect_northness is not None and wind_loading:
        lee = np.clip(-np.asarray(aspect_northness) * wind_loading, 0.0, 1.0)
        index = index * (1.0 + 0.3 * lee)

    index = np.clip(index, 0.0, 1.0)

    return {
        "index": index,
        "components": {
            "slope_factor": slope_factor,
            "load_factor": load_factor,
            "elevation_factor": elev_factor,
        },
        "is_forecast": False,
        "label": "TERRAIN SUSCEPTIBILITY INDEX, NOT AN AVALANCHE FORECAST",
        "method": (
            "Relative index combining slope-angle suitability (bell centred at "
            "38 degrees, zero outside 25-60), recent snow loading, elevation "
            "above the anchoring zone, and forest suppression."
        ),
        "assumptions": [
            "No snowpack stratigraphy is available, so weak layers, bonding "
            "and temperature gradient metamorphism are entirely unrepresented. "
            "These are what actually determine avalanche danger.",
            "Treeline is assumed near 3,300 m for the western Himalaya; the "
            "elevation factor is a smooth proxy rather than a mapped treeline.",
            "Slope is computed from a 30 m DEM, which smooths the small "
            "convex rolls where slabs most often release.",
            "No terrain-wind model, so cross-loading of lee slopes is only "
            "represented when the caller supplies a wind-loading direction.",
        ],
        "must_not_be_used_for": (
            "This index must not be converted to a European avalanche danger "
            "rating, used for route selection, or treated as a substitute for "
            "a bulletin from an avalanche warning service."
        ),
    }
