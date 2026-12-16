r"""Storm scenario lab.

What this is
------------
A scenario here is a **hypothetical weather input** propagated through the
same forecast, snow and accessibility machinery the live view uses. Change
the precipitation, the temperature or the freezing level, and see which
settlements lose access and when.

What this is explicitly not
---------------------------
The directive is blunt about this and it is worth repeating in the code:
*do not present a simple visual overlay as a physically validated storm
simulation*. GEOFF does not simulate a storm. There is no atmospheric
dynamics here, no moisture transport, no orographic lifting, no cloud
microphysics. A scenario is a *what-if on the inputs*, and every result
carries that label.

What makes it worth having anyway is that the downstream chain is real: the
phase partition, the elevation downscaling, the snow accumulation, the road
closure thresholds and the network routing are the same code paths, run on
the same terrain and the same road graph, as the live forecast. So the
*relationships* the scenario shows, which places go first and how the timing
shifts, are as trustworthy as those components are. The weather input is the
assumption; everything after it is the model.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from geoff.forecast.downscale import ElevationProfile, build_elevation_profile
from geoff.forecast.snowfall import forecast_snowfall_profile
from geoff.impact.accessibility import time_to_essential_services
from geoff.impact.network import RoadCondition

log = get_logger("geoff.scenarios.storm")


@dataclass
class StormScenario:
    """A hypothetical modification of the forecast inputs."""

    name: str
    description: str = ""
    precip_multiplier: float = 1.0
    temperature_offset_c: float = 0.0
    humidity_offset_pct: float = 0.0
    duration_multiplier: float = 1.0
    orographic_gradient_pct_per_km: float = 0.0
    note: str = ""

    def label(self) -> str:
        bits = []
        if self.precip_multiplier != 1.0:
            bits.append(f"precipitation x{self.precip_multiplier:g}")
        if self.temperature_offset_c:
            bits.append(f"temperature {self.temperature_offset_c:+g} degC")
        if self.humidity_offset_pct:
            bits.append(f"humidity {self.humidity_offset_pct:+g}%")
        if self.orographic_gradient_pct_per_km:
            bits.append(
                f"orographic {self.orographic_gradient_pct_per_km:+g}%/km"
            )
        return ", ".join(bits) or "unmodified forecast"


#: Scenarios worth asking about in this valley, each tied to a real question.
PRESET_SCENARIOS: dict[str, StormScenario] = {
    "baseline": StormScenario(
        name="Forecast as issued",
        description="The current forecast, unmodified.",
        note="The reference every other scenario is measured against.",
    ),
    "colder_2c": StormScenario(
        name="Two degrees colder",
        description="The same precipitation falling into a colder column.",
        temperature_offset_c=-2.0,
        note=(
            "The question this answers is how much of the valley's rain "
            "would have been snow. Two degrees is roughly the spread "
            "between forecast models on a western-disturbance passage, so "
            "this is a plausible error, not an extreme."
        ),
    ),
    "warmer_2c": StormScenario(
        name="Two degrees warmer",
        description="The same precipitation falling into a warmer column.",
        temperature_offset_c=2.0,
        note=(
            "The dangerous direction in this valley. Warmer does not mean "
            "safer: it raises the snowline, turning snow into rain on an "
            "existing snowpack, which both destabilises it and loads the "
            "drainage."
        ),
    ),
    "double_precip": StormScenario(
        name="Twice the precipitation",
        description="A substantially wetter storm at the same temperatures.",
        precip_multiplier=2.0,
        note=(
            "Tests whether access fails gradually or suddenly. In a "
            "corridor valley the answer is usually suddenly, because a "
            "single closure threshold on the through road governs "
            "everything above it."
        ),
    ),
    "severe_cold_heavy": StormScenario(
        name="Severe: heavy and cold",
        description="Twice the precipitation, four degrees colder.",
        precip_multiplier=2.0, temperature_offset_c=-4.0,
        note=(
            "A deep winter storm. Everything falls as snow to the valley "
            "floor and accumulates at a high snow-to-liquid ratio, so depth "
            "grows faster than the water equivalent suggests."
        ),
    ),
    "rain_on_snow": StormScenario(
        name="Rain on snow",
        description="A warm, wet episode onto lying snow.",
        precip_multiplier=1.6, temperature_offset_c=4.0,
        humidity_offset_pct=8.0,
        note=(
            "The combination most associated with damaging events in "
            "Himalayan valleys. GEOFF flags the co-occurrence; it does not "
            "model snowpack response or runoff, which would require "
            "stratigraphy and a hydrological model it does not have."
        ),
    ),
    "orographic_strong": StormScenario(
        name="Strong orographic enhancement",
        description="Precipitation increasing 40% per kilometre of elevation.",
        orographic_gradient_pct_per_km=40.0,
        note=(
            "GEOFF's baseline applies NO orographic enhancement, because it "
            "has no calibrated gradient for this valley. That is known to "
            "understate high-elevation snowfall. This scenario shows how "
            "much difference a plausible gradient makes, and so how much "
            "the missing calibration matters."
        ),
    ),
}


@dataclass
class ScenarioResult:
    scenario: StormScenario
    profile: ElevationProfile | None = None
    snowfall: dict[float, Any] = field(default_factory=dict)
    ttes: Any = None
    peak_snow_cm: float = 0.0
    valley_snow_cm: float = 0.0
    valley_rain_mm: float = 0.0
    #: Peak 24-hour fresh snowfall at the valley band: the quantity that
    #: actually loads the road, as distinct from the period total.
    loading_snow_cm: float = 0.0
    median_effective_min: float = float("nan")
    p90_effective_min: float = float("nan")
    n_over_2h: int = 0
    n_over_4h: int = 0
    settlements_losing_access: list[str] = field(default_factory=list)
    label: str = "HYPOTHETICAL SCENARIO, NOT A SIMULATION"
    caveats: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario.name,
            "modification": self.scenario.label(),
            "valley_snow_cm": round(self.valley_snow_cm, 1),
            "valley_rain_mm": round(self.valley_rain_mm, 1),
            "peak_snow_cm": round(self.peak_snow_cm, 1),
            "loading_snow_cm": round(self.loading_snow_cm, 1),
            "median_effective_min": (
                round(self.median_effective_min, 1)
                if np.isfinite(self.median_effective_min) else None
            ),
            "settlements_over_2h": self.n_over_2h,
            "settlements_over_4h": self.n_over_4h,
            "settlements_losing_vehicle_access":
                len(self.settlements_losing_access),
            "label": self.label,
        }


def _modified_series(series, sc: StormScenario):
    """Apply a scenario's modifications to a copy of the weather series."""
    import copy

    s = copy.deepcopy(series)
    if sc.precip_multiplier != 1.0:
        for k in ("precipitation", "rain", "snowfall", "showers"):
            if k in s.variables:
                s.variables[k] = s.variables[k] * sc.precip_multiplier
    if sc.temperature_offset_c:
        for k in ("temperature_2m", "dew_point_2m"):
            if k in s.variables:
                s.variables[k] = s.variables[k] + sc.temperature_offset_c
        if "freezing_level_height" in s.variables:
            # the isotherm moves with the column, at the lapse rate
            s.variables["freezing_level_height"] = (
                s.variables["freezing_level_height"]
                + sc.temperature_offset_c / gcfg.LAPSE_RATE_C_PER_KM * 1000.0
            )
    if sc.humidity_offset_pct and "relative_humidity_2m" in s.variables:
        s.variables["relative_humidity_2m"] = np.clip(
            s.variables["relative_humidity_2m"] + sc.humidity_offset_pct, 1, 100
        )
    if sc.duration_multiplier != 1.0 and getattr(s, "times", None):
        # Shortening a storm is not a matter of scaling the totals down: the
        # profiles are built from the time series, so the honest way to make
        # a storm shorter is to keep a prefix of the window. Scaling the
        # amounts would keep the timing of the peak and quietly misstate
        # when the road closes.
        n = len(s.times)
        k = max(2, int(round(n * sc.duration_multiplier)))
        s.times = list(s.times[:k])
        for key, arr in list(s.variables.items()):
            a = np.asarray(arr)
            if a.ndim and a.shape[0] == n:
                s.variables[key] = a[:k]
    s.label = (
        f"HYPOTHETICAL: {series.label} modified by {sc.label()}. "
        "This is not a forecast."
    )
    return s


def run_scenario(
    series,
    scenario: StormScenario,
    net=None,
    settlements: Sequence[dict] | None = None,
    facilities: Sequence[dict] | None = None,
    valley_elevation_m: float = 2000.0,
    phase_method: str = "bivariate",
) -> ScenarioResult:
    """Propagate one scenario through the full chain."""
    modified = _modified_series(series, scenario)
    profile = build_elevation_profile(
        modified,
        precipitation_gradient_pct_per_km=scenario.orographic_gradient_pct_per_km,
    )
    snow = forecast_snowfall_profile(profile, method=phase_method)

    bands = sorted(snow)
    valley_band = min(bands, key=lambda z: abs(z - valley_elevation_m))
    res = ScenarioResult(
        scenario=scenario, profile=profile, snowfall=snow,
        peak_snow_cm=max(f.total_snow_cm for f in snow.values()),
        valley_snow_cm=snow[valley_band].total_snow_cm,
        valley_rain_mm=snow[valley_band].total_rain_mm,
    )

    if net is not None and settlements and facilities:
        # Road closure responds to snow lying on the carriageway, which is
        # driven by the heaviest 24 hours of fresh snowfall, not by the
        # total over the whole forecast period. Feeding the nine-day total
        # in made every scenario close every road and the comparison carried
        # no information at all. The seasonal snowpack beside the road,
        # which the provider reports as snow_depth and which reaches 1.5 m
        # here, is likewise not what shuts a ploughed route.
        res.loading_snow_cm = snow[valley_band].peak_24h_cm
        cond = RoadCondition.from_snow(res.loading_snow_cm)
        res.ttes = time_to_essential_services(net, settlements, facilities, cond)
        res.settlements_losing_access = list(res.ttes.snow_closed)

        # The binary "vehicle access lost" count saturates almost at once in
        # this valley: every settlement reaches the network through a local
        # street, local streets close at 15 cm, and every scenario here
        # exceeds that. The count was 129 for all seven scenarios, which
        # tells a reader nothing. The graded effective time, which allows
        # movement over a closed segment on foot, is what discriminates, so
        # it is what the lab reports.
        eff = np.array(
            [r["ttes_effective_min"] for r in res.ttes.rows
             if np.isfinite(r["ttes_effective_min"])], dtype=float,
        )
        if eff.size:
            res.median_effective_min = float(np.median(eff))
            res.p90_effective_min = float(np.percentile(eff, 90))
            res.n_over_2h = int((eff > 120).sum())
            res.n_over_4h = int((eff > 240).sum())

    res.caveats = [
        "This is a what-if on the weather inputs, not a storm simulation. "
        "There is no atmospheric dynamics, moisture transport, orographic "
        "lifting or cloud microphysics in GEOFF.",
        "Everything downstream of the modified input, the phase partition, "
        "the elevation downscaling, the accumulation and the road network "
        "routing, is the same code the live forecast uses, so the "
        "relationships shown are as sound as those components are.",
        scenario.note or "",
    ]
    res.caveats = [c for c in res.caveats if c]
    log.info("scenario %s: %s", scenario.name, res.summary())
    return res


def compare_scenarios(
    series, scenarios: Sequence[StormScenario], **kwargs
) -> dict[str, Any]:
    """Run several scenarios and tabulate the differences from baseline."""
    results = [run_scenario(series, sc, **kwargs) for sc in scenarios]
    base = results[0]
    rows = []
    for r in results:
        base_lost = set(base.settlements_losing_access)
        now_lost = set(r.settlements_losing_access)
        rows.append({
            "scenario": r.scenario.name,
            "modification": r.scenario.label(),
            "valley_snow_cm": round(r.valley_snow_cm, 1),
            "valley_rain_mm": round(r.valley_rain_mm, 1),
            "peak_snow_cm": round(r.peak_snow_cm, 1),
            "loading_snow_cm": round(r.loading_snow_cm, 1),
            "delta_valley_snow_cm": round(r.valley_snow_cm - base.valley_snow_cm, 1),
            "median_effective_min": (
                round(r.median_effective_min, 1)
                if np.isfinite(r.median_effective_min) else None
            ),
            "p90_effective_min": (
                round(r.p90_effective_min, 1)
                if np.isfinite(r.p90_effective_min) else None
            ),
            "delta_effective_min": (
                round(r.median_effective_min - base.median_effective_min, 1)
                if np.isfinite(r.median_effective_min)
                and np.isfinite(base.median_effective_min) else None
            ),
            "settlements_over_2h": r.n_over_2h,
            "settlements_over_4h": r.n_over_4h,
            "settlements_losing_vehicle_access": len(now_lost),
            "newly_affected": sorted(now_lost - base_lost)[:10],
            "n_newly_affected": len(now_lost - base_lost),
        })
    # Detect the model's upper ceiling: once every class including the
    # trunk route is shut, the whole network runs at walking pace and more
    # snow changes nothing. Scenarios above that point report identical
    # access figures, and a reader is entitled to know that is the model
    # running out of resolution rather than the valley being indifferent to
    # another 60 cm of snow.
    trunk_close = gcfg.ROAD_CLOSURE_SNOW_CM.get("trunk", 40.0)
    ceiling_rows = [
        r["scenario"] for r in rows if r["loading_snow_cm"] >= trunk_close
    ]
    ceiling_note = ""
    if len(ceiling_rows) > 1:
        ceiling_note = (
            f"{len(ceiling_rows)} scenarios load the roads with at least "
            f"{trunk_close:.0f} cm of fresh snow in 24 hours, at which point "
            "every road class including the trunk route is shut and the "
            "whole network is at walking pace. Their access figures are "
            "therefore identical and the differences between them are "
            "invisible to this model: "
            f"{', '.join(ceiling_rows)}. GEOFF's access model discriminates "
            f"over roughly 0 to {trunk_close:.0f} cm of 24-hour snowfall "
            "and has no resolution above it. Distinguishing a severe storm "
            "from an extreme one would need clearance-rate and "
            "ploughing-priority data that GEOFF does not have."
        )

    return {
        "rows": rows,
        "results": results,
        "label": "HYPOTHETICAL SCENARIOS, NOT SIMULATIONS",
        "model_ceiling": ceiling_note,
        "metric_note": (
            "Vehicle access is reported but saturates: every settlement "
            "reaches the network through a local street, local streets "
            "close at 15 cm of fresh snow, and every scenario here exceeds "
            "that, so the count is near-identical across scenarios and "
            "carries no information. The effective time, which allows "
            "movement over a closed segment at walking pace, is the metric "
            "that discriminates between these scenarios and is the one to "
            "read."
        ),
        "interpretation": (
            "Read the differences, not the absolute values. Each row shares "
            "the same downstream model, so the comparison between rows "
            "isolates the effect of the weather assumption. The absolute "
            "snow depths inherit every caveat of the live forecast, "
            "including the absent orographic gradient."
        ),
    }
