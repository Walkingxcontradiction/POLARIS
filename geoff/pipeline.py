r"""Orchestration: assemble everything GEOFF knows into one context.

This is the only place that knows the order in which GEOFF's subsystems
depend on each other. Every view and GEoff itself read from the context it
produces, so there is one assembly path rather than each view building its
own and quietly disagreeing with the others.

Stages are independent and failure is partial by design. If the weather
provider is rate limited, the terrain, the road network and the
accessibility baseline still build, and the context records what is missing
so the views can say so rather than render an empty panel with no
explanation.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.pipeline")


@dataclass
class BuildReport:
    """What built, what did not, and how long it took."""

    stages: list[dict[str, Any]] = field(default_factory=list)

    def record(self, name: str, ok: bool, seconds: float, note: str = "") -> None:
        self.stages.append({
            "stage": name, "ok": ok,
            "seconds": round(seconds, 2), "note": note,
        })

    @property
    def failures(self) -> list[dict[str, Any]]:
        return [s for s in self.stages if not s["ok"]]

    def summary(self) -> dict[str, Any]:
        return {
            "stages": len(self.stages),
            "failed": len(self.failures),
            "total_seconds": round(sum(s["seconds"] for s in self.stages), 2),
            "missing": [s["stage"] for s in self.failures],
        }


def build_context(
    area_key: str = gcfg.DEFAULT_STUDY_AREA,
    forecast_days: int = 7,
    valley_elevation_m: float | None = None,
    phase_method: str = "bivariate",
    with_isolation: bool = False,
    with_scenarios: bool = True,
    with_validation: bool = False,
    snow_depths_cm: tuple[float, ...] = (0, 10, 20, 30, 45),
) -> tuple[dict[str, Any], BuildReport]:
    """Assemble GEOFF's full analysis context.

    ``with_isolation`` and ``with_validation`` are off by default because
    they are the expensive stages: the isolation sweep splits the graph at
    every bridge, and validation needs a reanalysis download per event
    window.
    """
    ctx: dict[str, Any] = {"area_key": area_key}
    rep = BuildReport()
    area = gcfg.STUDY_AREAS[area_key]
    if valley_elevation_m is None:
        # The valley floor is a property of the study area (Manali 2,050 m;
        # Gulmarg 2,650 m from the IMD station elevation), never a hardcoded
        # constant that silently suits one area.
        valley_elevation_m = float(getattr(area, "reference_elevation_m", 2050.0))
    ctx["area"] = area

    def stage(name):
        def deco(fn):
            t0 = time.time()
            try:
                note = fn()
                rep.record(name, True, time.time() - t0, note or "")
            except Exception as exc:
                log.exception("stage %s failed", name)
                rep.record(name, False, time.time() - t0, str(exc))
            return fn
        return deco

    # ---- terrain -------------------------------------------------------
    @stage("terrain")
    def _terrain():
        from geoff.sources.terrain import fetch_terrain
        t = fetch_terrain(area_key)
        if t is None:
            raise RuntimeError("the DEM could not be retrieved or read")
        ctx["terrain"] = t
        return f"{t.shape[0]}x{t.shape[1]} cells"

    # ---- infrastructure -------------------------------------------------
    @stage("infrastructure")
    def _infra():
        from geoff.sources.infrastructure import fetch_infrastructure
        b = fetch_infrastructure(area_key)
        if b is None:
            raise RuntimeError("OpenStreetMap could not be reached")
        ctx["infrastructure"] = b
        return f"{len(b.features)} features"

    # ---- twin layers ----------------------------------------------------
    @stage("twin_layers")
    def _layers():
        from geoff.twin.layers import build_twin_layers
        if "infrastructure" not in ctx:
            raise RuntimeError("infrastructure is required first")
        L = build_twin_layers(ctx["infrastructure"], ctx.get("terrain"),
                              study_bbox=area.bbox)
        ctx["layers"] = L
        ctx["points"] = L.points
        ctx["settlements"] = [p for p in L.points if p["kind"] == "settlement"]
        ctx["facilities"] = [
            p for p in L.points if p["kind"] in ("hospital", "clinic")
        ]
        return (f"{len(L.points)} points, {len(L.roads)} roads, "
                f"{len(L.rivers)} rivers")

    # ---- forecast -------------------------------------------------------
    @stage("forecast")
    def _forecast():
        """Try each weather provider in turn, preferring live over stale.

        A single provider is a single point of failure, and GEOFF found that
        out the hard way: when the primary's daily quota was exhausted the
        whole application ran on a 27-hour-old cache. The fallback is a
        different organisation running different models, so the two do not
        fail together.

        A *live* answer from the second provider beats a *stale* one from
        the first, which is why the loop does not simply stop at the first
        non-None result.
        """
        from geoff.sources.weather import fetch_forecast as om_forecast
        from geoff.sources.metno import fetch_forecast as metno_forecast

        attempts: list[tuple[str, Any]] = []
        for name, fn in (("open-meteo", om_forecast), ("met.no", metno_forecast)):
            try:
                got = fn(
                    lon=area.centre[0], lat=area.centre[1],
                    elevation_m=valley_elevation_m,
                    forecast_days=forecast_days,
                    area=area,
                )
            except Exception as exc:
                log.warning("forecast provider %s failed: %s", name, exc)
                attempts.append((name, None))
                continue
            attempts.append((name, got))
            if got is not None and not got.is_stale:
                ctx["forecast_provider"] = name
                ctx["forecast_attempts"] = [
                    (n, "live" if g is not None and not g.is_stale else
                        "stale" if g is not None else "unavailable")
                    for n, g in attempts
                ]
                ctx["series"] = got
                ctx["forecast_period"] = (
                    f"{got.times[0]} to {got.times[-1]}" if got.times else ""
                )
                ctx["forecast_is_stale"] = False
                return f"{got.n_hours} hours from {name} (live)"

        # nothing live; take the freshest stale series rather than nothing
        stale = [(n, g) for n, g in attempts if g is not None]
        ctx["forecast_attempts"] = [
            (n, "stale" if g is not None else "unavailable") for n, g in attempts
        ]
        if not stale:
            raise RuntimeError(
                "No weather provider returned anything. Both the primary and "
                "the fallback are unreachable or out of quota, and no cache "
                "exists. Views depending on weather will say so rather than "
                "show an estimate."
            )
        name, got = min(stale, key=lambda t: t[1].cache_age_hours or 0.0)
        ctx["forecast_provider"] = name
        ctx["series"] = got
        ctx["forecast_period"] = f"{got.times[0]} to {got.times[-1]}" if got.times else ""
        ctx["forecast_is_stale"] = True
        return (f"{got.n_hours} hours from {name}, STALE by "
                f"{got.cache_age_hours or 0:.0f} h")

    # ---- snow and hazards ------------------------------------------------
    @stage("snowfall")
    def _snow():
        if "series" not in ctx:
            raise RuntimeError("no weather series")
        from geoff.forecast.downscale import build_elevation_profile
        from geoff.forecast.snowfall import (
            forecast_snowfall_profile, snowline_elevation,
        )
        prof = build_elevation_profile(ctx["series"])
        fc = forecast_snowfall_profile(prof, method=phase_method,
                                       provider_series=ctx["series"])
        ctx["profile"] = prof
        ctx["snowfall"] = fc
        ctx["snowline"] = snowline_elevation(prof, fc)
        bands = sorted(fc)
        vz = min(bands, key=lambda z: abs(z - valley_elevation_m))
        ctx["valley_band"] = vz
        ctx["valley_snow_cm"] = fc[vz].total_snow_cm
        ctx["loading_snow_cm"] = fc[vz].peak_24h_cm
        return f"{len(fc)} bands, valley {fc[vz].total_snow_cm:.1f} cm"

    @stage("hazards")
    def _haz():
        if "profile" not in ctx:
            raise RuntimeError("no elevation profile")
        from geoff.forecast.hazards import assess_hazards
        prof, fc, s = ctx["profile"], ctx["snowfall"], ctx["series"]
        out = []
        for i, z in enumerate(prof.bands_m):
            f = fc[float(z)]
            out.append(assess_hazards(
                f.snow_depth_cm, f.rain_mm, prof.temperature_c[i],
                s.var("wind_gusts_10m"), float(z), prof.times,
                s.var("snow_depth"),
            ))
        ctx["hazards"] = out
        return f"{len(out)} bands assessed"

    # ---- road network and accessibility -----------------------------------
    @stage("road_network")
    def _net():
        from geoff.impact.network import build_road_network, mark_routable_core
        if "infrastructure" not in ctx:
            raise RuntimeError("infrastructure is required first")
        net = build_road_network(ctx["infrastructure"], ctx.get("terrain"))
        mark_routable_core(net, ctx.get("facilities") or [])
        ctx["network"] = net
        return f"{net.n_nodes} nodes, {net.n_edges} edges"

    @stage("accessibility")
    def _access():
        from geoff.impact.accessibility import (
            accessibility_under_conditions, time_to_essential_services,
        )
        net = ctx.get("network")
        if net is None:
            raise RuntimeError("no road network")
        setts, facs = ctx.get("settlements"), ctx.get("facilities")
        if not setts or not facs:
            raise RuntimeError("no settlements or facilities")
        ctx["ttes_baseline"] = time_to_essential_services(net, setts, facs)
        ctx["access_degradation"] = accessibility_under_conditions(
            net, setts, facs, snow_depths_cm=snow_depths_cm
        )
        return f"{len(ctx['ttes_baseline'].rows)} settlements"

    # ---- exposure ---------------------------------------------------------
    @stage("exposure")
    def _exposure():
        from geoff.impact.exposure import assess_exposure
        if "points" not in ctx:
            raise RuntimeError("no features")
        ctx["exposure"] = assess_exposure(
            ctx["points"], ctx.get("snowfall"),
            hazard_name="forecast snowfall",
        )
        return f"{len(ctx['exposure'].exposed_settlements)} exposed"

    # ---- prioritisation ----------------------------------------------------
    @stage("prioritisation")
    def _prio():
        from geoff.impact.prioritisation import prioritise_response
        from geoff.impact.accessibility import time_to_essential_services
        from geoff.impact.network import RoadCondition
        net, base = ctx.get("network"), ctx.get("ttes_baseline")
        if net is None or base is None:
            raise RuntimeError("accessibility must run first")
        storm = time_to_essential_services(
            net, ctx["settlements"], ctx["facilities"],
            RoadCondition.from_snow(ctx.get("loading_snow_cm", 15.0)),
        )
        ctx["ttes_storm"] = storm
        ctx["priority"] = prioritise_response(
            base, storm, ctx.get("exposure"), ctx.get("isolation")
        )
        return f"stability {ctx['priority'].rank_stability}"

    # ---- optional expensive stages ------------------------------------------
    if with_isolation:
        @stage("isolation")
        def _iso():
            from geoff.impact.accessibility import isolation_report
            from geoff.impact.network import RoadCondition
            net = ctx.get("network")
            if net is None:
                raise RuntimeError("no road network")
            ctx["isolation"] = isolation_report(
                net, ctx["settlements"], ctx["facilities"],
                RoadCondition.clear(),
            )
            return f"{ctx['isolation']['n_critical']} critical segments"

    if with_scenarios:
        @stage("scenarios")
        def _scen():
            from geoff.scenarios import PRESET_SCENARIOS, compare_scenarios
            if "series" not in ctx:
                raise RuntimeError("no weather series")
            ctx["scenarios"] = compare_scenarios(
                ctx["series"], list(PRESET_SCENARIOS.values()),
                net=ctx.get("network"),
                settlements=ctx.get("settlements"),
                facilities=ctx.get("facilities"),
                valley_elevation_m=valley_elevation_m,
                phase_method=phase_method,
            )
            return f"{len(ctx['scenarios']['rows'])} scenarios"

    if with_validation:
        @stage("validation")
        def _val():
            from geoff.hindcast import validate_events
            ctx["validation"] = validate_events(
                elevation_m=valley_elevation_m, phase_method=phase_method
            )
            agg = ctx["validation"]["aggregate_on_events"]
            return f"{agg.get('n_events_scored', 0)} events scored"

    # ---- source probes (cached; never re-probed on every build) -----------
    @stage("source_status")
    def _sources():
        from geoff.sources.catalogue import cached_probe_results
        probes = cached_probe_results()
        if not probes:
            raise RuntimeError(
                "no cached connectivity probe; run the Data Observatory's "
                "test to populate it"
            )
        ctx["source_probes"] = probes
        return f"{len(probes)} sources"

    ctx["build_report"] = rep
    log.info("context built: %s", rep.summary())
    return ctx, rep
