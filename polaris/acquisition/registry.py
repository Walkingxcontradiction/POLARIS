"""Acquisition orchestration.

:func:`acquire_scenario` is the single entry point the pipeline uses. It tries
every configured provider, records what succeeded and what did not, and then
decides what can be built from what survived:

* all required layers live  -> an observational scenario
* some layers live          -> a mixed scenario, with the gaps named in the ledger
                               and a warning banner surfaced to the application
* nothing live              -> a synthetic scenario, clearly labelled

The decision and its reasoning are written into the ledger, so the Data
Provenance page can show not only which datasets exist but why the run is in
the mode it is in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

import config
from polaris.geospatial.grid import GeoGrid, build_grid
from polaris.geospatial.raster_ops import RasterProduct, resample_to_grid
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .base import ProviderUnavailable, guard_live_only
from .copernicus import (
    CopernicusDemProvider, Era5Provider, LandCoverProvider, SentinelDiscoveryProvider,
)
from .nasa import BlackMarbleProvider, ImergPrecipProvider, ModisSnowProvider
from .noaa import NoaaStormEventsProvider, rasterise_events
from .osm import OsmFeature, OverpassProvider
from .synthetic import SyntheticParams, SyntheticScenario, generate_scenario

log = get_logger("acquisition.registry")

# Layers the supervised experiment cannot proceed without.
REQUIRED_LAYERS = ("snow_or_precip", "terrain", "infrastructure", "labels")


@dataclass
class AcquiredScenario:
    """Assembled inputs for one region and event, whatever their origin."""

    grid: GeoGrid
    region_key: str
    event_key: str
    ledger: ProvenanceLedger
    env: dict[str, np.ndarray] = field(default_factory=dict)
    static: dict[str, np.ndarray] = field(default_factory=dict)
    daily: dict[str, np.ndarray] = field(default_factory=dict)
    osm_features: list[OsmFeature] = field(default_factory=list)
    synthetic_nodes: dict[str, np.ndarray] = field(default_factory=dict)
    synthetic_edges: list[tuple[int, int, dict[str, Any]]] = field(default_factory=list)
    facilities: list[dict[str, Any]] = field(default_factory=list)
    substations: list[dict[str, Any]] = field(default_factory=list)
    labels: np.ndarray | None = None
    label_intensity: np.ndarray | None = None
    truth: dict[str, np.ndarray] = field(default_factory=dict)
    stac_items: dict[str, list[Any]] = field(default_factory=dict)
    mode: str = "unknown"          # observational | mixed | synthetic
    _synthetic: SyntheticScenario | None = None

    @property
    def is_synthetic(self) -> bool:
        return self.ledger.fully_synthetic

    @property
    def positive_rate(self) -> float:
        return float(np.mean(self.labels)) if self.labels is not None else float("nan")

    def describe(self) -> dict[str, Any]:
        return {
            "region_key": self.region_key,
            "event_key": self.event_key,
            "mode": self.mode,
            "grid": self.grid.describe(),
            "n_env_layers": len(self.env),
            "n_static_layers": len(self.static),
            "n_daily_layers": len(self.daily),
            "n_osm_features": len(self.osm_features),
            "n_facilities": len(self.facilities),
            "n_substations": len(self.substations),
            "n_graph_edges": len(self.synthetic_edges),
            "positive_rate": self.positive_rate,
            "integrity": self.ledger.integrity_banner(),
        }


def _decision_record(mode: str, detail: str, attempted: dict[str, str]) -> DatasetProvenance:
    rec = DatasetProvenance(
        dataset_id="polaris__acquisition_decision",
        provider="POLARIS",
        title="Acquisition mode decision and provider outcomes",
        access_status="derived",
        temporal_resolution="per run",
        licence="POLARIS derived record",
        variables=sorted(attempted.keys()),
        extra={"mode": mode, "provider_outcomes": attempted},
    )
    rec.add_step(f"Acquisition resolved to mode '{mode}': {detail}")
    for name, outcome in sorted(attempted.items()):
        rec.add_step(f"{name}: {outcome}")
    return rec


def acquire_scenario(
    region_key: str = config.DEFAULT_REGION,
    event_key: str = config.DEFAULT_EVENT,
    synthetic_params: SyntheticParams | None = None,
    ledger: ProvenanceLedger | None = None,
    grid_resolution_m: float | None = None,
    include_sentinel_discovery: bool = True,
) -> AcquiredScenario:
    """Acquire everything needed for one region and event."""
    region = config.REGIONS[region_key]
    event = config.EVENTS[event_key]
    if event.region_key != region_key:
        log.warning(
            "event %s is defined for region %s but was requested with %s; "
            "proceeding, but the event window may not match the region's climate",
            event_key, event.region_key, region_key,
        )

    grid = build_grid(
        region.key, region.bbox, region.projected_crs,
        grid_resolution_m or region.grid_resolution_m,
    )
    # explicit None test: an empty ledger is falsy (it defines __len__)
    ledger = ProvenanceLedger() if ledger is None else ledger
    ledger.register(grid.provenance(), replace=True)

    attempted: dict[str, str] = {}
    env: dict[str, np.ndarray] = {}
    static: dict[str, np.ndarray] = {}
    osm_features: list[OsmFeature] = []
    labels: np.ndarray | None = None
    label_intensity: np.ndarray | None = None
    stac_items: dict[str, list[Any]] = {}

    def _ingest(result, grid_: GeoGrid, target: dict[str, np.ndarray], stat_map: dict[str, str]):
        for name, prod in (result.payload or {}).items():
            if not isinstance(prod, RasterProduct):
                continue
            stat = stat_map.get(name, "mean")
            vals, rec = resample_to_grid(prod, grid_, stat)
            ledger.register(rec, replace=True)
            target[name] = vals

    if config.DATA_MODE != "synthetic":
        providers = [
            ("modis_snow", ModisSnowProvider(ledger), {"bbox": region.bbox, "window": event.window},
             {"snow_cover_frac_mean": "mean", "snow_cover_frac_max": "max",
              "snow_cover_change": "mean"}, env),
            ("gpm_imerg", ImergPrecipProvider(ledger), {"bbox": region.bbox, "window": event.window},
             {"precip_total_mm": "mean", "precip_max_hourly_mm": "max"}, env),
            ("cop_dem", CopernicusDemProvider(ledger), {"bbox": region.bbox},
             {"elevation_m": "mean"}, static),
            ("io_lulc", LandCoverProvider(ledger), {"bbox": region.bbox,
                                                    "year": int(event.start[:4])},
             {"impervious_frac": "mean", "forest_frac": "mean"}, static),
            ("era5", Era5Provider(ledger), {"bbox": region.bbox, "window": event.window},
             {}, env),
            ("viirs_black_marble", BlackMarbleProvider(ledger),
             {"bbox": region.bbox, "window": event.window},
             {"nighttime_lights_mean": "mean"}, static),
        ]
        for name, prov, kwargs, stat_map, target in providers:
            usable, reason = prov.availability()
            if not usable:
                guard_live_only(name, reason)
                attempted[name] = f"skipped: {reason}"
                prov.unavailable(
                    dataset_id=f"provider__{name}", title=f"{prov.organisation} {name}",
                    reason=reason,
                )
                continue
            try:
                res = prov.fetch(**kwargs)
            except ProviderUnavailable:
                raise
            except Exception as exc:
                log.exception("provider %s raised", name)
                attempted[name] = f"error: {exc}"
                prov.unavailable(
                    dataset_id=f"provider__{name}", title=f"{prov.organisation} {name}",
                    reason=f"exception during fetch: {exc}",
                )
                continue
            if res is None or not res.ok:
                attempted[name] = "unavailable (see dataset record)"
                continue
            _ingest(res, grid, target, stat_map)
            attempted[name] = f"live: {len(res.payload or {})} layer(s)"

        # infrastructure
        osm = OverpassProvider(ledger)
        usable, reason = osm.availability()
        if usable:
            try:
                res = osm.fetch(bbox=region.bbox)
                if res is not None and res.ok:
                    osm_features = list(res.payload)
                    attempted["osm_overpass"] = f"live: {len(osm_features)} features"
                else:
                    attempted["osm_overpass"] = "unavailable (see dataset record)"
            except Exception as exc:
                attempted["osm_overpass"] = f"error: {exc}"
                osm.unavailable("osm__infrastructure", "OSM infrastructure", str(exc))
        else:
            guard_live_only("osm_overpass", reason)
            attempted["osm_overpass"] = f"skipped: {reason}"
            osm.unavailable("osm__infrastructure", "OSM infrastructure", reason)

        # labels
        noaa = NoaaStormEventsProvider(ledger)
        usable, reason = noaa.availability()
        if usable:
            try:
                res = noaa.fetch(bbox=region.bbox, start=event.start, end=event.end)
                if res is not None and res.ok:
                    labels, label_intensity = rasterise_events(grid, res.payload)
                    rec = ledger.require("noaa__storm_events")
                    rec.add_step(
                        "Rasterised point reports onto the analysis grid with a "
                        "2-cell influence radius, acknowledging that report "
                        "coordinates are locators rather than damage footprints"
                    )
                    rec.add_limitation(
                        "Label smoothing over a 2-cell radius inflates the positive "
                        "class and induces short-range spatial autocorrelation in y. "
                        "Evaluation must therefore use buffered spatial blocks."
                    )
                    attempted["noaa_storm_events"] = f"live: {len(res.payload)} events"
                else:
                    attempted["noaa_storm_events"] = "unavailable (see dataset record)"
            except Exception as exc:
                attempted["noaa_storm_events"] = f"error: {exc}"
                noaa.unavailable("noaa__storm_events", "NOAA Storm Events", str(exc))
        else:
            guard_live_only("noaa_storm_events", reason)
            attempted["noaa_storm_events"] = f"skipped: {reason}"
            noaa.unavailable("noaa__storm_events", "NOAA Storm Events", reason)

        if include_sentinel_discovery:
            sd = SentinelDiscoveryProvider(ledger)
            if sd.availability()[0]:
                try:
                    res = sd.fetch(bbox=region.bbox, window=event.window)
                    if res is not None:
                        stac_items.update(res.payload)
                        attempted["sentinel_discovery"] = (
                            f"live: {sum(len(v) for v in res.payload.values())} scenes listed"
                        )
                except Exception as exc:
                    attempted["sentinel_discovery"] = f"error: {exc}"
    else:
        attempted["all_live_providers"] = (
            "skipped: POLARIS_DATA_MODE=synthetic disables network access"
        )

    # ---------------------------------------------------------------- decide
    have_weather = bool({"snow_cover_frac_mean", "precip_total_mm"} & set(env))
    have_terrain = "elevation_m" in static
    have_infra = bool(osm_features)
    have_labels = labels is not None and float(np.sum(labels)) > 0

    missing = [
        n for n, ok in (
            ("snow_or_precip", have_weather), ("terrain", have_terrain),
            ("infrastructure", have_infra), ("labels", have_labels),
        ) if not ok
    ]

    sc = AcquiredScenario(
        grid=grid, region_key=region_key, event_key=event_key, ledger=ledger,
        env=env, static=static, osm_features=osm_features,
        labels=labels, label_intensity=label_intensity, stac_items=stac_items,
    )

    if not missing:
        sc.mode = "observational"
        ledger.register(
            _decision_record(
                "observational",
                "every required layer was retrieved from a live provider",
                attempted,
            ),
            replace=True,
        )
        log.info("acquisition complete in observational mode")
        return sc

    if config.DATA_MODE == "live":
        raise ProviderUnavailable(
            "POLARIS_DATA_MODE=live but these required layers are missing: "
            f"{missing}. Provider outcomes: {attempted}"
        )

    # Fall back to synthetic for the whole scenario rather than stitching
    # synthetic and observational layers into one incoherent region. Mixing a
    # real DEM with a synthetic population surface would produce a scenario
    # that is neither reproducible nor interpretable.
    log.warning(
        "falling back to a synthetic scenario; missing required layers: %s", missing
    )
    syn = generate_scenario(grid, synthetic_params or SyntheticParams())
    for rec in syn.provenance:
        ledger.register(rec, replace=True)

    detail = (
        "required layers " + ", ".join(missing) + " could not be acquired, so the "
        "entire scenario is synthetic. Observational layers that were retrieved "
        "remain recorded in the ledger but are NOT used, to avoid an incoherent "
        "mixture of real and generated geography."
    )
    ledger.register(_decision_record("synthetic", detail, attempted), replace=True)

    sc.env = syn.env
    sc.static = syn.static
    sc.daily = syn.daily
    sc.synthetic_nodes = syn.nodes
    sc.synthetic_edges = syn.edges
    sc.facilities = syn.facilities
    sc.substations = syn.substations
    sc.labels = syn.labels
    sc.label_intensity = syn.label_intensity
    sc.truth = syn.truth
    sc.mode = "synthetic"
    sc._synthetic = syn
    return sc


#: Appended to every unavailable reason so the inventory always says what
#: POLARIS *does* in that case. A bare "pystac-client is not installed"
#: answers why a provider is out but not what the reader is looking at
#: instead, and the answer to that second question is the synthetic scenario,
#: clearly labelled.
FALLBACK_CLAUSE = (
    " POLARIS falls back to a clearly labelled synthetic scenario, so no "
    "live layer of this kind is used."
)


def provider_inventory() -> list[dict[str, Any]]:
    """Static inventory of every provider, for the Data Provenance page."""
    rows = []
    for cls in (
        ModisSnowProvider, ImergPrecipProvider, BlackMarbleProvider,
        CopernicusDemProvider, LandCoverProvider, Era5Provider,
        SentinelDiscoveryProvider, NoaaStormEventsProvider, OverpassProvider,
    ):
        inst = cls()
        usable, reason = inst.availability()
        if not usable and "synthetic" not in (reason or "").lower():
            reason = (reason or "unavailable").rstrip(".") + "." + FALLBACK_CLAUSE
        rows.append({
            "provider_id": cls.provider_id,
            "organisation": cls.organisation,
            "requires_credentials": cls.requires_credentials,
            "usable_now": usable,
            "status_reason": reason,
        })
    return rows
