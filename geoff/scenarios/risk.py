"""What a Storm Lab setting does on the ground: a spatial risk assessment.

The Storm Lab answers *how big is this storm* with a handful of numbers. This
module turns the same slider setting into something that can be drawn on the
Digital Twin and read as a risk assessment:

* the **snow field** the setting produces at every DEM cell,
* which **road classes** the resulting snow depth shuts, and therefore which
  drawn road segments are closed,
* what that does to each **settlement's** journey to a hospital or clinic —
  by road where a route survives, on foot through snow where it does not,
* the **terrain avalanche susceptibility index** under that snow load.

Everything downstream of the sliders is the same code the live forecast and
the Storm Lab's exact run use (phase partition, downscaling, closure
thresholds, routing). What is hypothetical is the weather input and only the
weather input, and every result is labelled as such.

Honesty notes carried through to the view
-----------------------------------------
* Closure is class-uniform: one snow depth (the valley-band peak 24 h) shuts
  a whole road class at once, using GEOFF's stated planning thresholds. It is
  not a road-by-road forecast, and above the trunk threshold every class is
  shut, so the gradient disappears (the field saturates).
* Avalanche susceptibility is a terrain triage index, not an avalanche
  forecast: no snowpack stratigraphy enters it.
* A settlement that cannot be routed to care even with the roads clear is a
  study-extent artefact, not a finding about the storm, and is classed on its
  own rather than counted as cut off.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from geoff.forecast.downscale import build_elevation_profile
from geoff.forecast.hazards import avalanche_susceptibility
from geoff.forecast.snowfall import (
    forecast_snowfall_profile, spatial_snowfall_field,
)
from geoff.impact.accessibility import time_to_essential_services
from geoff.impact.network import OVER_SNOW_SPEED_KPH, RoadCondition, _LINK_PARENT
from geoff.scenarios.lab import LabParams
from geoff.scenarios.storm import _modified_series

log = get_logger("geoff.scenarios.risk")

#: Settlement risk bands, worst last, with the colour each is drawn in on the
#: twin and the plain-language meaning shown in the legend. The colours are
#: the only place the ordering lives, so the legend and the markers cannot
#: drift apart.
RISK_BANDS: dict[str, dict[str, Any]] = {
    "car_under_1h": {
        "color": [74, 222, 128],
        "label": "Reachable by road within 60 min",
        "short": "by road, under 1 h",
    },
    "car_over_1h": {
        "color": [251, 191, 36],
        "label": "Reachable by road, over 60 min",
        "short": "by road, over 1 h",
    },
    "on_foot_under_2h": {
        "color": [251, 146, 60],
        "label": "No vehicle route; on foot within 2 h",
        "short": "on foot, under 2 h",
    },
    "on_foot_over_2h": {
        "color": [239, 68, 68],
        "label": "No vehicle route; on foot over 2 h",
        "short": "on foot, over 2 h",
    },
    "not_connected": {
        "color": [100, 116, 139],
        "label": "Not connected to care within the study network (not a storm finding)",
        "short": "not connected (artefact)",
    },
}

#: The on-foot band boundary, in minutes. Matches the "over 2 h" tile the
#: Storm Lab shows beside the surrogate's prediction.
ON_FOOT_BAND_MIN = 120.0

#: The road colour for a segment this setting closes.
ROAD_CLOSED_COLOR = [255, 86, 74]


def _band_for_row(row: dict[str, Any]) -> str:
    """Classify one accessibility row into a RISK_BANDS key."""
    t = row.get("ttes_min", float("inf"))
    te = row.get("ttes_effective_min", float("inf"))
    if np.isfinite(t):
        return ("car_under_1h" if t <= gcfg.TTES_CRITICAL_MIN
                else "car_over_1h")
    if np.isfinite(te):
        return ("on_foot_under_2h" if te <= ON_FOOT_BAND_MIN
                else "on_foot_over_2h")
    return "not_connected"


def road_class_threshold_cm(road_class: str) -> float | None:
    """Closure snow depth for an OSM road class, following link classes."""
    cls = _LINK_PARENT.get(road_class, road_class)
    thr = gcfg.ROAD_CLOSURE_SNOW_CM.get(cls)
    return None if thr is None else float(thr)


def road_status(condition: RoadCondition, road_class: str) -> dict[str, Any]:
    """Open or closed, with the factor and threshold behind the verdict."""
    cls = _LINK_PARENT.get(road_class, road_class)
    thr = road_class_threshold_cm(road_class)
    factor = float(condition.factor_for(road_class))
    closed = cls in condition.closed or factor <= 0.0
    if closed:
        label = "closed under this scenario"
    elif factor < 0.99:
        label = f"open, traffic at {factor * 100:.0f}% of clear-weather speed"
    else:
        label = "open at clear-weather speed"
    return {
        "closed": bool(closed), "factor": factor,
        "threshold_cm": thr, "closure_class": cls, "status": label,
    }


@dataclass
class StormRiskAssessment:
    """Everything the twin draws and says for one Storm Lab setting."""

    params: LabParams
    description: list[str]
    params_vector: list[float]

    valley_band_m: float = 2000.0
    valley_peak24_cm: float = 0.0
    valley_total_cm: float = 0.0
    valley_rain_mm: float = 0.0
    condition_name: str = ""

    #: Fields on the terrain grid, kept for the texture builder.
    snow_field_total: Any = None
    snow_field_24h: Any = None
    avalanche_index: Any = None

    #: Per-road-segment verdict keyed by OSM id (all pieces of a way share it).
    road_verdicts: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Per-settlement risk keyed by settlement name.
    settlement_risk: dict[str, dict[str, Any]] = field(default_factory=dict)

    classes: list[dict[str, Any]] = field(default_factory=list)
    bands: dict[str, int] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    #: Compact, JSON-serialisable payload handed to the browser component.
    def to_payload(self) -> dict[str, Any]:
        legend = [
            {"color": RISK_BANDS[k]["color"], "text": RISK_BANDS[k]["label"]}
            for k in RISK_BANDS
        ]
        legend.append({
            "color": ROAD_CLOSED_COLOR,
            "text": "Road closed by the class snow threshold",
        })
        return {
            "title": "STORM LAB SCENARIO · HYPOTHETICAL",
            "description": "; ".join(self.description),
            "valley_peak24_cm": round(self.valley_peak24_cm, 1),
            "valley_total_cm": round(self.valley_total_cm, 1),
            "condition": self.condition_name,
            "headline": self.headline(),
            "bands": {k: int(v) for k, v in self.bands.items()},
            "road_verdicts": self.road_verdicts,
            "settlement_risk": self.settlement_risk,
            "road_closed_color": ROAD_CLOSED_COLOR,
            "legend": legend,
        }

    def headline(self) -> str:
        st = self.stats
        bits = []
        if self.valley_peak24_cm > 0:
            bits.append(
                f"{self.valley_peak24_cm:.0f} cm of fresh snow in the heaviest "
                "24 h at the valley band"
            )
        closed = st.get("closed_classes", [])
        if closed:
            bits.append(f"{len(closed)} road class(es) shut")
        else:
            bits.append("no road class shuts")
        bits.append(
            f"vehicle access lost for {st.get('n_lost_vehicle_access', 0)} "
            f"of {st.get('n_settlements_in_scope', 0)} connected settlements"
        )
        if st.get("median_effective_min") is not None:
            bits.append(
                f"median journey on foot through snow "
                f"{st['median_effective_min']:.0f} min"
            )
        return " · ".join(bits)

    def summary(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "valley_peak24_cm": round(self.valley_peak24_cm, 1),
            "valley_total_cm": round(self.valley_total_cm, 1),
            "condition": self.condition_name,
            "bands": dict(self.bands),
            "n_roads": len(self.road_verdicts),
            "n_roads_closed": self.stats.get("n_roads_closed"),
            "avalanche": self.stats.get("avalanche"),
        }


def _modified_snow_profile(series, params: LabParams, valley_elevation_m: float):
    """Run the slider setting through the Snow Lab's exact chain."""
    modified = _modified_series(series, params.to_scenario())
    profile = build_elevation_profile(
        modified,
        precipitation_gradient_pct_per_km=params.orographic_gradient_pct_per_km,
    )
    snow = forecast_snowfall_profile(profile, method="bivariate")
    bands = sorted(snow)
    valley_band = min(bands, key=lambda z: abs(z - valley_elevation_m))
    return snow, valley_band, snow[valley_band]


def assess_storm_risk(ctx: dict[str, Any], params: LabParams) -> StormRiskAssessment | None:
    """Assess what one Storm Lab setting does on the Digital Twin's terrain.

    Returns ``None`` when the context lacks the pieces the assessment is built
    from (forecast series, terrain, road network, settlements or
    facilities); the view says so rather than drawing a partial picture.
    """
    series = ctx.get("series")
    terrain = ctx.get("terrain")
    net = ctx.get("network")
    setts = ctx.get("settlements")
    facs = ctx.get("facilities")
    if series is None or terrain is None or net is None or not setts or not facs:
        return None

    valley_m = float(
        getattr(ctx.get("area"), "reference_elevation_m", 2000.0) or 2000.0
    )
    snow, valley_band, v = _modified_snow_profile(series, params, valley_m)
    peak24 = float(v.peak_24h_cm)
    total = float(v.total_snow_cm)
    rain = float(v.total_rain_mm)

    elevation = np.asarray(terrain.elevation, dtype=float)
    field_total = spatial_snowfall_field(elevation, snow, "total")
    field_24 = spatial_snowfall_field(elevation, snow, "peak_24h")

    # ---- roads: class-uniform closure from the valley-band 24 h depth ----
    condition = RoadCondition.from_snow(peak24)
    ttes = time_to_essential_services(net, setts, facs, condition)

    layers = ctx.get("layers")
    verdict_cache: dict[str, dict[str, Any]] = {}
    road_verdicts: dict[str, dict[str, Any]] = {}
    n_closed = n_total = n_bridges_closed = 0
    tier_totals: dict[str, dict[str, int]] = {}
    if layers is not None:
        for r in layers.roads:
            cls = r.get("road_class") or "unknown"
            if cls not in verdict_cache:
                verdict_cache[cls] = road_status(condition, cls)
            verd = verdict_cache[cls]
            oid = r.get("osm_id")
            if oid is not None and str(oid) not in road_verdicts:
                road_verdicts[str(oid)] = {
                    "closed": verd["closed"],
                    "factor": round(verd["factor"], 3),
                    "threshold_cm": verd["threshold_cm"],
                    "road_class": cls,
                    "closure_class": verd["closure_class"],
                    "label": verd["status"],
                }
            n_total += 1
            tier = r.get("tier") or "other"
            tt = tier_totals.setdefault(tier, {"total": 0, "closed": 0})
            tt["total"] += 1
            if verd["closed"]:
                n_closed += 1
                tt["closed"] += 1
                if r.get("is_bridge"):
                    n_bridges_closed += 1

    classes: list[dict[str, Any]] = []
    for cls in sorted(verdict_cache):
        verd = verdict_cache[cls]
        classes.append({
            "road_class": cls,
            "closure_class": verd["closure_class"],
            "threshold_cm": verd["threshold_cm"],
            "closed": verd["closed"],
            "factor": round(verd["factor"], 3),
            "status": verd["status"],
        })

    # ---- settlements: what the closure does to the journey to care -------
    settlement_risk: dict[str, dict[str, Any]] = {}
    bands = {k: 0 for k in RISK_BANDS}
    eff_values: list[float] = []
    for row in ttes.rows:
        band = _band_for_row(row)
        bands[band] += 1
        t = row["ttes_min"]
        te = row["ttes_effective_min"]
        if np.isfinite(te):
            eff_values.append(float(te))
        settlement_risk[row["name"]] = {
            "band": band,
            "color": RISK_BANDS[band]["color"],
            "status": RISK_BANDS[band]["short"],
            "detail": row["status"],
            "ttes_min": round(float(t), 1) if np.isfinite(t) else None,
            "ttes_effective_min": round(float(te), 1) if np.isfinite(te) else None,
        }

    # ---- avalanche susceptibility under the same snow load --------------
    from polaris.geospatial.raster_ops import terrain_derivatives

    deriv = terrain_derivatives(elevation, 30.0)
    av = avalanche_susceptibility(deriv["slope_deg"], elevation, field_24)
    av_index = np.asarray(av["index"], dtype=float)
    av_stats = {
        "mean_index": round(float(np.nanmean(av_index)), 3),
        "pct_area_over_0_5": round(100.0 * float(np.nanmean(av_index > 0.5)), 1),
        "label": av["label"],
    }

    # Closure is per parent road class (a trunk_link closes with its trunk),
    # so the list a reader sees names each class once.
    closed_by_class: dict[str, dict[str, Any]] = {}
    open_names: set[str] = set()
    for c in classes:
        if c["closed"]:
            closed_by_class.setdefault(c["closure_class"], c)
        else:
            open_names.add(c["closure_class"])
    closed_names = sorted(closed_by_class)
    n_real = bands["car_under_1h"] + bands["car_over_1h"] + \
        bands["on_foot_under_2h"] + bands["on_foot_over_2h"]
    n_lost = bands["on_foot_under_2h"] + bands["on_foot_over_2h"]
    n_over_2h = bands["on_foot_over_2h"] + sum(
        1 for r in ttes.rows
        if r["status"] == "reachable" and np.isfinite(r["ttes_effective_min"])
        and r["ttes_effective_min"] > 120.0
    )
    car_times = [r["ttes_min"] for r in ttes.rows if np.isfinite(r["ttes_min"])]

    stats: dict[str, Any] = {
        "n_settlements": len(ttes.rows),
        "n_settlements_in_scope": n_real,
        "n_lost_vehicle_access": n_lost,
        "n_over_2h_effective": n_over_2h,
        "n_by_road": bands["car_under_1h"] + bands["car_over_1h"],
        "median_effective_min": (
            round(float(np.median(eff_values)), 1) if eff_values else None
        ),
        "p90_effective_min": (
            round(float(np.percentile(eff_values, 90)), 1) if eff_values else None
        ),
        "median_vehicle_min": (
            round(float(np.median(car_times)), 1) if car_times else None
        ),
        "n_roads": n_total,
        "n_roads_closed": n_closed,
        "n_bridges_closed": n_bridges_closed,
        "closed_classes": closed_names,
        "open_classes": sorted(open_names),
        "tiers": tier_totals,
        "saturated": bool(ttes.saturated),
        "avalanche": av_stats,
    }

    findings: list[str] = []
    if peak24 <= 0:
        findings.append(
            "No fresh snow reaches the valley band at this setting, so no road "
            "class closes and the surface shows no snow cover."
        )
    else:
        findings.append(
            f"Snow at the valley band ({valley_band:.0f} m) peaks at "
            f"{peak24:.0f} cm in 24 h and totals {total:.0f} cm over the window."
        )
    if closed_names:
        detail = ", ".join(
            f"{name} (closes at {closed_by_class[name]['threshold_cm']:.0f} cm)"
            for name in closed_names
            if closed_by_class[name]["threshold_cm"] is not None
        )
        n_parent = len({c["closure_class"] for c in classes})
        findings.append(
            f"At {peak24:.0f} cm on the valley floor, {len(closed_names)} of "
            f"{n_parent} road classes drawn here are shut: {detail}."
        )
    else:
        factors = sorted({c["factor"] for c in classes if c["factor"] < 0.99})
        if factors:
            findings.append(
                "No road class closes at this depth; open roads run at "
                f"{min(factors) * 100:.0f}–{max(factors) * 100:.0f}% of "
                "clear-weather speed."
            )
        else:
            findings.append("No road class closes and open roads keep clear-weather speeds.")
    if n_lost == 0:
        findings.append(
            f"No settlement loses vehicle access to care at this setting "
            f"({n_real} settlements connect to the road network)."
        )
    elif n_lost == n_real:
        findings.append(
            f"Vehicle access to care is lost for all {n_real} settlements "
            "that connect to the road network. Each is still routed on foot."
        )
    else:
        findings.append(
            f"Vehicle access to care is lost for {n_lost} of {n_real} "
            "settlements that connect to the road network. Each is still "
            "routed on foot."
        )
    if eff_values:
        findings.append(
            f"Journey to the nearest hospital or clinic allowing walking over "
            f"closed roads: median {np.median(eff_values):.0f} min, slowest "
            f"tenth {np.percentile(eff_values, 90):.0f} min; "
            f"{n_over_2h} settlements take over 2 h."
        )
    findings.append(
        f"Terrain avalanche susceptibility index under this snow load: mean "
        f"{av_stats['mean_index']:.2f}, with {av_stats['pct_area_over_0_5']:.0f}% "
        "of the study area above 0.5. This is a terrain triage index, not an "
        "avalanche forecast."
    )

    caveats = [
        "This is a hypothetical storm input run through GEOFF's real forecast, "
        "snow, road-closure and routing chain. It is not a storm simulation: "
        "there is no atmospheric dynamics in GEOFF.",
        "Road closure is class-uniform: one snow depth, the valley-band peak "
        "24 h, shuts a whole road class at once using GEOFF's stated planning "
        "thresholds (track 10 cm, service 12, residential/unclassified 15, "
        "tertiary 20, secondary 25, primary 35, trunk 40). It is not a "
        "road-by-road prediction, and no road authority publishes these "
        "thresholds.",
        "Journey times are free-flow, with no traffic, junction delay or "
        "ploughing schedule; the change between settings is more trustworthy "
        "than any absolute minute. Walking over a closed road is assumed at "
        f"{OVER_SNOW_SPEED_KPH:.0f} km/h through snow.",
        "Settlements marked grey are not connected to a hospital or clinic "
        "even within the study network; that is a boundary artefact, not a "
        "finding about the storm.",
    ]
    if ttes.saturated:
        caveats.insert(1, ttes.saturation_note)
    caveats.append(
        "The avalanche susceptibility index is a terrain triage score, not an "
        "avalanche forecast: no snowpack stratigraphy, weak layers or bonding "
        "enter it. Its snow-loading term stops rising at 30 cm of fresh snow "
        "in 24 h, so at valley-band depths above that it barely moves between "
        "storm settings and the shading on the terrain mostly shows slope."
    )
    if av.get("must_not_be_used_for"):
        caveats.append(f"{av['label']}. {av['must_not_be_used_for']}")

    out = StormRiskAssessment(
        params=params,
        description=params.describe(),
        params_vector=params.as_vector().tolist(),
        valley_band_m=valley_band,
        valley_peak24_cm=peak24,
        valley_total_cm=total,
        valley_rain_mm=rain,
        condition_name=condition.name,
        snow_field_total=field_total,
        snow_field_24h=field_24,
        avalanche_index=av_index,
        road_verdicts=road_verdicts,
        settlement_risk=settlement_risk,
        classes=classes,
        bands=bands,
        stats=stats,
        findings=findings,
        caveats=caveats,
    )
    log.info("storm risk: %s", out.summary())
    return out
