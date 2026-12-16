r"""The analyses GEoff can run.

GEoff is a single agent. These are not other agents: they are deterministic
functions over GEOFF's own modules, and GEoff's job is to decide which one a
question needs, run it, and report what came back. Every number in an answer
comes from one of these, and GEoff has no path by which it can produce a
figure that no tool returned. That property is the point of the design: the
directive requires that the language layer "interpret requests, orchestrate
analysis and communicate results rather than inventing numerical
predictions", and the way to guarantee that is to leave it nothing to invent
with.

Each tool declares what it needs, what it returns, and which datasets its
answer rests on, so a citation can be assembled rather than asserted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.intelligence.tools")


@dataclass
class ToolResult:
    """What a tool returns: data, provenance, and what it cannot say."""

    tool: str
    ok: bool = True
    data: dict[str, Any] = field(default_factory=dict)
    datasets: list[str] = field(default_factory=list)
    label: str = ""
    caveats: list[str] = field(default_factory=list)
    missing: str = ""

    @classmethod
    def unavailable(cls, tool: str, reason: str) -> "ToolResult":
        """A tool that cannot run says so. It never returns a plausible zero."""
        return cls(tool=tool, ok=False, missing=reason)


@dataclass
class Tool:
    name: str
    question: str
    needs: tuple[str, ...]
    run: Callable[..., ToolResult]
    describes: str = ""


# ---------------------------------------------------------------------------
# tool implementations
# ---------------------------------------------------------------------------

def _t_snowfall(ctx: dict[str, Any], **kw) -> ToolResult:
    fc = ctx.get("snowfall")
    if not fc:
        return ToolResult.unavailable(
            "snowfall_forecast",
            "No snowfall estimate has been computed. This usually means the "
            "weather provider could not be reached.",
        )
    elev = kw.get("elevation_m")
    bands = sorted(fc)
    rows = [{
        "elevation_m": z,
        "total_snow_cm": round(fc[z].total_snow_cm, 1),
        "peak_24h_cm": round(fc[z].peak_24h_cm, 1),
        "rain_mm": round(fc[z].total_rain_mm, 1),
        "plausible_range_cm": fc[z].uncertainty.get("plausible_total_cm"),
    } for z in bands]
    picked = None
    if elev is not None:
        z = min(bands, key=lambda b: abs(b - float(elev)))
        picked = next(r for r in rows if r["elevation_m"] == z)
    return ToolResult(
        tool="snowfall_forecast",
        data={"by_band": rows, "at_elevation": picked,
              "valley_cm": rows[1]["total_snow_cm"] if len(rows) > 1 else None,
              "period": ctx.get("forecast_period")},
        datasets=["Open-Meteo forecast API (national NWP models)",
                  "Copernicus DEM GLO-30"],
        label="GEOFF-GENERATED ESTIMATE, derived from an external forecast",
        caveats=[
            "Derived by elevation downscaling and independent phase "
            "partitioning of an external forecast; it is not an observation "
            "and not the provider's own snowfall figure.",
            "No orographic precipitation enhancement is applied, so "
            "high-elevation totals are likely underestimates.",
        ],
    )


def _t_exposed(ctx: dict[str, Any], **kw) -> ToolResult:
    exp = ctx.get("exposure")
    if not exp:
        return ToolResult.unavailable(
            "exposure", "Exposure has not been computed for this session."
        )
    return ToolResult(
        tool="exposure",
        data={
            "by_band": exp.by_elevation_band,
            "exposed_settlements": exp.exposed_settlements[:40],
            "n_exposed": len(exp.exposed_settlements),
            "known_population_lower_bound": exp.known_population_lower_bound,
            "settlements_without_population": exp.settlements_without_population,
        },
        datasets=["OpenStreetMap (ODbL)", "Copernicus DEM GLO-30",
                  "Open-Meteo forecast API"],
        label="COUNTS FROM OSM, CROSSED WITH A GEOFF ESTIMATE",
        caveats=exp.caveats,
    )


def _t_access(ctx: dict[str, Any], **kw) -> ToolResult:
    deg = ctx.get("access_degradation")
    if not deg:
        return ToolResult.unavailable(
            "accessibility",
            "The accessibility analysis has not been run for this session.",
        )
    return ToolResult(
        tool="accessibility",
        data={
            "trajectory": deg["trajectory"],
            "first_to_lose_access": deg["first_to_lose_access"],
            "excluded_never_reachable": deg.get("excluded_never_reachable", []),
            "saturation": deg.get("saturation", []),
        },
        datasets=["OpenStreetMap road network (ODbL)",
                  "Copernicus DEM GLO-30", "GEOFF closure thresholds"],
        label="MODELLED SCENARIO RESULT",
        caveats=[
            "Free-flow travel times with no junction delays, turn "
            "restrictions or traffic. The change between conditions and the "
            "order in which places lose access are reliable; the absolute "
            "minutes are optimistic.",
            "Road closure thresholds are GEOFF planning assumptions, not "
            "criteria published by any road authority.",
        ],
    )


def _t_roads(ctx: dict[str, Any], **kw) -> ToolResult:
    iso = ctx.get("isolation")
    if not iso:
        return ToolResult.unavailable(
            "critical_roads",
            "The critical-segment analysis has not been run. It is computed "
            "on request rather than with the rest of the pipeline.",
        )
    return ToolResult(
        tool="critical_roads",
        data={
            "critical_segments": iso["critical_segments"],
            "n_critical": iso["n_critical"],
            "segments_tested": iso["segments_tested"],
        },
        datasets=["OpenStreetMap road network (ODbL)"],
        label="MODELLED SCENARIO RESULT",
        caveats=[iso["note"]],
    )


def _t_ttes(ctx: dict[str, Any], **kw) -> ToolResult:
    t = ctx.get("ttes_baseline")
    if not t:
        return ToolResult.unavailable(
            "time_to_services", "TTES has not been computed for this session."
        )
    place = kw.get("place")
    row = None
    if place:
        low = place.lower()
        row = next(
            (r for r in t.rows if r["name"] and low in r["name"].lower()), None
        )
    worst = sorted(t.reachable, key=lambda r: -r["ttes_min"])[:10]
    return ToolResult(
        tool="time_to_services",
        data={
            "stats": t.stats(), "bands": t.banded(),
            "worst_served": worst, "place": row,
            "edge_effect": t.edge_effect, "off_network": t.off_network,
        },
        datasets=["OpenStreetMap (ODbL)", "Copernicus DEM GLO-30"],
        label="MODELLED RESULT ON CLEAR ROADS",
        caveats=t.caveats,
    )


def _t_hazards(ctx: dict[str, Any], **kw) -> ToolResult:
    hz = ctx.get("hazards")
    if not hz:
        return ToolResult.unavailable(
            "hazards", "No hazard assessment has been computed."
        )
    return ToolResult(
        tool="hazards",
        data={"by_elevation": [h.summary() for h in hz]},
        datasets=["Open-Meteo forecast API", "Copernicus DEM GLO-30"],
        label="GEOFF-GENERATED ESTIMATE",
        caveats=[
            "Thresholds are GEOFF planning values, not warning criteria "
            "issued by the India Meteorological Department or any other "
            "authority. GEOFF is not an emergency-warning service.",
        ],
    )


def _t_scenarios(ctx: dict[str, Any], **kw) -> ToolResult:
    sc = ctx.get("scenarios")
    if not sc:
        return ToolResult.unavailable(
            "scenarios", "No scenarios have been run in this session."
        )
    return ToolResult(
        tool="scenarios",
        data={"rows": sc["rows"], "ceiling": sc.get("model_ceiling", "")},
        datasets=["Open-Meteo forecast API", "OpenStreetMap", "Copernicus DEM"],
        label="HYPOTHETICAL SCENARIO, NOT A SIMULATION",
        caveats=[sc.get("metric_note", ""), sc.get("interpretation", "")],
    )


def _t_validation(ctx: dict[str, Any], **kw) -> ToolResult:
    v = ctx.get("validation")
    if not v:
        return ToolResult.unavailable(
            "validation",
            "The hindcast has not been run in this session. It requires "
            "reanalysis downloads for each event window.",
        )
    return ToolResult(
        tool="validation",
        data={"rows": v["rows"], "aggregate": v["aggregate_on_events"],
              "negative_control": v["negative_control"],
              "failed": v.get("failed", {})},
        datasets=["ERA5-Land reanalysis via Open-Meteo"],
        label="INDEPENDENTLY VALIDATED RESULT, WITH LIMITS",
        caveats=[v["what_this_does_not_show"], v["leakage_statement"]],
    )


def _t_sources(ctx: dict[str, Any], **kw) -> ToolResult:
    probes = ctx.get("source_probes")
    if not probes:
        return ToolResult.unavailable(
            "data_sources", "No connectivity probe results are available."
        )
    return ToolResult(
        tool="data_sources",
        data={"probes": probes},
        datasets=["GEOFF source catalogue"],
        label="DIRECT OBSERVATION OF SERVICE AVAILABILITY",
        caveats=[
            "Status reflects a real HTTP request made at the stated time. "
            "A source marked available was reachable then, not necessarily "
            "now, and reachable does not mean it holds data for Manali."
        ],
    )


def _t_terrain(ctx: dict[str, Any], **kw) -> ToolResult:
    terr = ctx.get("terrain")
    if terr is None:
        return ToolResult.unavailable("terrain", "No terrain is loaded.")
    place = kw.get("place")
    data: dict[str, Any] = {"stats": terr.stats()}
    if place:
        pts = ctx.get("points") or []
        low = place.lower()
        hit = next((p for p in pts if p.get("name")
                    and low in p["name"].lower()), None)
        if hit:
            data["place"] = {
                "name": hit["name"], "kind": hit["kind"],
                "elevation_m": hit["elevation_m"],
                "lon": hit["position"][0], "lat": hit["position"][1],
            }
    return ToolResult(
        tool="terrain", data=data,
        datasets=["Copernicus DEM GLO-30 (ESA)"],
        label="DIRECT OBSERVATION (satellite-derived elevation model)",
        caveats=[
            "A 30 m digital surface model. It averages the ground around "
            "sharp features, so summits read low by 10 to 20 m here."
        ],
    )


TOOLS: dict[str, Tool] = {
    "snowfall_forecast": Tool(
        "snowfall_forecast",
        "How much snow is expected, and at what elevation?",
        ("snowfall",), _t_snowfall,
        "Snowfall by elevation band with uncertainty ranges.",
    ),
    "time_to_services": Tool(
        "time_to_services",
        "How long does it take to reach a hospital from each settlement?",
        ("ttes_baseline",), _t_ttes,
        "Time to Essential Services per settlement on clear roads.",
    ),
    "accessibility": Tool(
        "accessibility",
        "Which settlements lose road access, and at what snow depth?",
        ("access_degradation",), _t_access,
        "Access degradation across snow depths, with cut-off depths.",
    ),
    "critical_roads": Tool(
        "critical_roads",
        "Which road segments, if lost, cut settlements off?",
        ("isolation",), _t_roads,
        "Single segments whose removal isolates settlements.",
    ),
    "exposure": Tool(
        "exposure",
        "Who and what is exposed to the forecast hazard?",
        ("exposure",), _t_exposed,
        "Settlements, facilities and accommodation by elevation band.",
    ),
    "hazards": Tool(
        "hazards",
        "What hazards are flagged, and where?",
        ("hazards",), _t_hazards,
        "Cold, wind, blizzard, rain-on-snow and melt flags by elevation.",
    ),
    "scenarios": Tool(
        "scenarios",
        "What if the storm were colder, warmer or heavier?",
        ("scenarios",), _t_scenarios,
        "Hypothetical weather inputs through the same downstream model.",
    ),
    "validation": Tool(
        "validation",
        "How well does GEOFF reproduce past events?",
        ("validation",), _t_validation,
        "Hindcast skill against reanalysis, with a negative control.",
    ),
    "data_sources": Tool(
        "data_sources",
        "Which data sources are connected and working?",
        ("source_probes",), _t_sources,
        "Live connectivity status per source.",
    ),
    "terrain": Tool(
        "terrain",
        "How high is a place, and what does the terrain look like?",
        ("terrain",), _t_terrain,
        "Elevation statistics and per-place elevation lookups.",
    ),
}


def run_tool(name: str, ctx: dict[str, Any], **kw) -> ToolResult:
    tool = TOOLS.get(name)
    if tool is None:
        return ToolResult.unavailable(name, f"No tool named {name!r} exists.")
    try:
        return tool.run(ctx, **kw)
    except Exception as exc:                       # pragma: no cover
        log.exception("tool %s failed", name)
        return ToolResult.unavailable(
            name, f"The analysis failed while running: {exc}"
        )


def describe_tools() -> list[dict[str, str]]:
    return [
        {"name": t.name, "question": t.question, "describes": t.describes}
        for t in TOOLS.values()
    ]
