r"""Population and infrastructure exposure to forecast hazards.

The honest problem with population here
---------------------------------------
Three of the 132 settlements in the study area carry a population tag in
OpenStreetMap. GEOFF therefore cannot state how many people a storm affects,
and it does not pretend to. What it can do is:

* report counts of **settlements** exposed, which is exact;
* report known population where it exists, labelled as a **lower bound**;
* report exposure by elevation band, which is where the hazard actually
  varies, and which needs no population data at all.

A single estimated figure for "people affected" would be the most quoted
number GEOFF produced and the least defensible. WorldPop gridded population
would supply one, and the Data Observatory lists it as an available dataset
requiring manual download, so the gap is identified rather than papered over.

Visitors
--------
The directive asks to distinguish residents from visitors where the data
permits. It does not permit: there is no visitor-occupancy data for Manali
in any source GEOFF can reach. What exists is the count of accommodation
features in OSM, 207 of them, which bounds *where* visitors concentrate
without saying how many. GEOFF reports that distribution and says plainly
that it is a proxy for location, not a headcount.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.impact.exposure")


@dataclass
class ExposureResult:
    """What is exposed to a hazard, counted rather than estimated."""

    hazard: str
    by_elevation_band: list[dict[str, Any]] = field(default_factory=list)
    exposed_settlements: list[dict[str, Any]] = field(default_factory=list)
    exposed_facilities: list[dict[str, Any]] = field(default_factory=list)
    accommodation_distribution: list[dict[str, Any]] = field(default_factory=list)
    known_population_lower_bound: int = 0
    settlements_without_population: int = 0
    caveats: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "hazard": self.hazard,
            "settlements_exposed": len(self.exposed_settlements),
            "facilities_exposed": len(self.exposed_facilities),
            "known_population_lower_bound": self.known_population_lower_bound,
            "settlements_without_population_data":
                self.settlements_without_population,
            "elevation_bands": len(self.by_elevation_band),
        }


def _band_of(elev: float, bands: Sequence[float]) -> str:
    b = list(bands)
    if elev < b[0]:
        return f"below {b[0]:.0f} m"
    for lo, hi in zip(b[:-1], b[1:]):
        if lo <= elev < hi:
            return f"{lo:.0f}-{hi:.0f} m"
    return f"above {b[-1]:.0f} m"


def assess_exposure(
    points: Sequence[dict[str, Any]],
    snowfall_by_band: dict[float, Any] | None = None,
    hazard_name: str = "forecast snowfall",
    threshold_cm: float = 15.0,
) -> ExposureResult:
    """Count what lies in each elevation band and which bands exceed a threshold.

    Exposure is assigned by the elevation band a feature sits in, because
    that is the dimension along which GEOFF's snowfall estimate actually
    varies. Assigning it any finer would imply a spatial resolution the
    forecast does not have.
    """
    bands = gcfg.ELEVATION_BANDS
    res = ExposureResult(hazard=hazard_name)

    # Exposure is judged on the heaviest 24 hours, not the period total.
    # A 15 cm threshold against a nine-day total flagged 128 of 132
    # settlements, which is not a finding, it is a statement that it snows
    # in the Himalaya in December. The 24-hour figure is also the one that
    # corresponds to the closure thresholds used elsewhere, so the two
    # halves of the analysis finally refer to the same quantity.
    band_snow: dict[str, float] = {}
    if snowfall_by_band:
        keys = sorted(snowfall_by_band)
        for i, z in enumerate(keys):
            lo = z
            hi = keys[i + 1] if i + 1 < len(keys) else None
            label = f"{lo:.0f}-{hi:.0f} m" if hi else f"above {lo:.0f} m"
            band_snow[label] = snowfall_by_band[z].peak_24h_cm

    groups: dict[str, dict[str, Any]] = {}
    for p in points:
        z = p.get("elevation_m")
        if z is None:
            continue
        label = _band_of(float(z), bands)
        g = groups.setdefault(label, {
            "band": label, "settlements": 0, "health_facilities": 0,
            "accommodation": 0, "known_population": 0, "other": 0,
        })
        k = p["kind"]
        if k == "settlement":
            g["settlements"] += 1
            g["known_population"] += int(p.get("population") or 0)
        elif k in ("hospital", "clinic", "doctors", "pharmacy"):
            g["health_facilities"] += 1
        elif k == "accommodation":
            g["accommodation"] += 1
        else:
            g["other"] += 1

    def band_sort_key(label: str) -> float:
        digits = [t for t in label.replace("-", " ").split() if t.isdigit()]
        return float(digits[0]) if digits else 0.0

    for label in sorted(groups, key=band_sort_key):
        g = groups[label]
        g["peak_24h_snow_cm"] = round(band_snow.get(label, float("nan")), 1) \
            if label in band_snow else None
        g["forecast_snow_cm"] = g["peak_24h_snow_cm"]
        g["exceeds_threshold"] = (
            bool(band_snow.get(label, 0) >= threshold_cm) if label in band_snow
            else None
        )
        res.by_elevation_band.append(g)

    exposed_bands = {
        g["band"] for g in res.by_elevation_band if g.get("exceeds_threshold")
    }
    for p in points:
        z = p.get("elevation_m")
        if z is None or _band_of(float(z), bands) not in exposed_bands:
            continue
        rec = {
            "name": p.get("name"), "kind": p["kind"],
            "elevation_m": p.get("elevation_m"),
            "population": p.get("population"),
            "band": _band_of(float(z), bands),
        }
        if p["kind"] == "settlement":
            res.exposed_settlements.append(rec)
            res.known_population_lower_bound += int(p.get("population") or 0)
            if not p.get("population"):
                res.settlements_without_population += 1
        elif p["kind"] in ("hospital", "clinic"):
            res.exposed_facilities.append(rec)

    acc_by_band: dict[str, int] = {}
    for p in points:
        if p["kind"] != "accommodation" or p.get("elevation_m") is None:
            continue
        label = _band_of(float(p["elevation_m"]), bands)
        acc_by_band[label] = acc_by_band.get(label, 0) + 1
    res.accommodation_distribution = [
        {"band": b, "accommodation_features": n}
        for b, n in sorted(acc_by_band.items(), key=lambda t: band_sort_key(t[0]))
    ]

    res.caveats = [
        f"{res.settlements_without_population} of the exposed settlements "
        "have no population figure in OpenStreetMap. The population total "
        "is a LOWER BOUND from the few tagged settlements, not an estimate "
        "of people affected. GEOFF does not produce that estimate, because "
        "it would be its most quoted and least defensible number.",
        f"Exposure is judged on the heaviest 24-hour snowfall in each band "
        f"against a {threshold_cm:.0f} cm threshold, not on the total over "
        "the whole forecast period. The 24-hour figure is what loads a road "
        "and what the closure thresholds refer to.",
        "Exposure is assigned by elevation band, the dimension along which "
        "the snowfall estimate actually varies. A finer assignment would "
        "imply spatial resolution the forecast does not have.",
        "Accommodation counts show where visitors concentrate, not how "
        "many are present. No visitor-occupancy data exists in any source "
        "GEOFF can reach, so resident and visitor populations cannot be "
        "separated as the brief asks.",
    ]
    log.info("exposure: %s", res.summary())
    return res
