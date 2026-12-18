"""Registry of Kangri Core modules and versioned endpoints (inspectable)."""
from __future__ import annotations

MODULES: list[dict] = [
    {
        "id": "weather",
        "name": "Weather pipeline",
        "responsibility": "Cached forecast snapshot, snowline and data freshness / provenance.",
        "implementation": "engine.forecast_public + kangri_core.weather",
        "endpoints": ["/v1/forecast"],
        "artifacts": ["artifacts/forecast.json", "artifacts/meta.json#forecast"],
    },
    {
        "id": "snow",
        "name": "Snow model",
        "responsibility": (
            "Fresh snowfall, valley snow, valley rain, median and slowest-tenth journey times and "
            "access loss from the fitted surrogate; cross-candidate uncertainty."
        ),
        "implementation": "engine.surrogate_predict / surrogate_trace / stress + kangri_core.snow",
        "endpoints": ["/v1/outlook", "/v1/outlook/trace", "/v1/stress", "/v1/uncertainty"],
        "artifacts": ["artifacts/surrogate.joblib"],
    },
    {
        "id": "geospatial",
        "name": "Geospatial engine",
        "responsibility": (
            "Terrain elevation at a point, downsampled DEM grid and the elevation-gated snow overlay input."
        ),
        "implementation": "engine.point_terrain / terrain_grid_public + kangri_core.geospatial",
        "endpoints": ["/v1/geo/terrain", "/v1/terrain-grid"],
        "artifacts": ["artifacts/terrain.npz", "artifacts/elev_grid.json"],
    },
    {
        "id": "impact",
        "name": "Impact engine",
        "responsibility": (
            "Road-network accessibility for a point, valley-wide outlook, reference-place impact "
            "for a designed storm, and the forecast-as-issued situation."
        ),
        "implementation": "engine.simulate / situation_public + kangri_core.impact",
        "endpoints": ["/v1/simulate", "/v1/situation", "/v1/impact/places", "/v1/hubs", "/v1/meta"],
        "artifacts": ["artifacts/graph_data.npz", "artifacts/graph_meta.pkl", "artifacts/meta.json"],
    },
    {
        "id": "evaluation",
        "name": "Model evaluation",
        "responsibility": (
            "Held-out scores, the boosted-tree vs MLP race, structural inspection and the stress-bench statistics."
        ),
        "implementation": "engine.model_quality / surrogate_structure / surrogate_trace / stress + kangri_core.evaluation",
        "endpoints": ["/v1/model", "/v1/model/structure", "/v1/stress"],
        "artifacts": ["artifacts/surrogate.joblib", "artifacts/meta.json#storm_lab"],
    },
    {
        "id": "scenarios",
        "name": "Scenario management",
        "responsibility": (
            "Reproducible scenario records (canonical inputs, seed, model version) and side-by-side comparison."
        ),
        "implementation": "kangri_core.scenarios",
        "endpoints": ["/v1/scenarios", "/v1/scenarios/compare"],
        "artifacts": ["artifacts/surrogate.joblib"],
    },
]

ENDPOINTS: list[dict] = [
    {"method": "GET", "path": "/v1/health", "legacy": "/health", "audience": "citizen", "kind": "registry",
     "summary": "Liveness, core version, model version, uptime and cache statistics."},
    {"method": "GET", "path": "/v1/contracts", "legacy": None, "audience": "citizen", "kind": "registry",
     "summary": "This catalogue: schema id, provenance envelope, modules and endpoints."},
    {"method": "GET", "path": "/v1/meta", "legacy": "/meta", "audience": "citizen", "kind": "meta",
     "summary": "Study area, graph, terrain, forecast provenance, hub list and Storm Lab specs."},
    {"method": "GET", "path": "/v1/forecast", "legacy": "/forecast", "audience": "citizen", "kind": "forecast",
     "summary": "Cached forecast snapshot (hourly series, daily summary, snowline). Not live, not observed."},
    {"method": "GET", "path": "/v1/situation", "legacy": "/situation", "audience": "citizen", "kind": "situation",
     "summary": "Cached forecast as issued through the road model: road classes, reference-place routes, outlook."},
    {"method": "GET", "path": "/v1/terrain-grid", "legacy": "/terrain-grid", "audience": "citizen", "kind": "terrain",
     "summary": "Downsampled Copernicus DEM grid for the elevation-gated overlay."},
    {"method": "GET", "path": "/v1/geo/terrain", "legacy": None, "audience": "citizen", "kind": "terrain",
     "query": "lat, lng", "summary": "Point terrain: elevation, slope band and snowline comparison."},
    {"method": "GET", "path": "/v1/hubs", "legacy": "/hubs", "audience": "citizen", "kind": "hubs",
     "summary": "Mapped health facilities and police posts (unverified OSM records)."},
    {"method": "POST", "path": "/v1/outlook", "legacy": "/outlook", "audience": "research", "kind": "outlook",
     "body": "{storm_params?, model?}",
     "summary": "Valley-wide outlook from the fitted surrogate, with candidate disagreement as uncertainty."},
    {"method": "POST", "path": "/v1/outlook/trace", "legacy": "/surrogate/trace", "audience": "research", "kind": "surrogate",
     "body": "{storm_params?, model?}",
     "summary": "Live internals for one setting (leaf values / neuron activations) plus one-lever response curves."},
    {"method": "POST", "path": "/v1/simulate", "legacy": "/simulate", "audience": "citizen", "kind": "simulate",
     "body": "{lat, lng, snowfall_cm?, has_chains?, is_snowing?, storm_params?}",
     "summary": "One scenario for a point: routes, ETAs, care options, road delay."},
    {"method": "POST", "path": "/v1/impact/places", "legacy": None, "audience": "research", "kind": "impact",
     "body": "{storm_params?, lat?, lng?}",
     "summary": "Geographical impact of a designed storm on every reference place (fresh-snow depth from the surrogate)."},
    {"method": "POST", "path": "/v1/stress", "legacy": "/stress", "audience": "research", "kind": "stress",
     "body": "{storm_params?, band?, n?, method?, seed?, model?, thresholds?, states?, fragility_lever?, matrix?}",
     "summary": "Bulk stress test: ensemble, Wilson intervals, Sobol, PRCC, GEV, reliability, fragility, matrix."},
    {"method": "GET", "path": "/v1/surrogate", "legacy": "/surrogate", "audience": "research", "kind": "surrogate",
     "query": "model?", "summary": "What the fitted surrogate is made of (inputs, heads, trees or MLP weights)."},
    {"method": "GET", "path": "/v1/model", "legacy": None, "audience": "research", "kind": "evaluation",
     "summary": "Model evaluation: selected family, candidate race scores, per-head held-out scores, artifact hash."},
    {"method": "GET", "path": "/v1/surrogate/structure", "legacy": None, "audience": "research", "kind": "surrogate",
     "query": "model?", "summary": "Alias of /v1/surrogate for symmetry with the evaluation module."},
    {"method": "POST", "path": "/v1/scenarios", "legacy": None, "audience": "research", "kind": "scenario",
     "body": "{name?, storm_params, band?, n?, seed?, model?}",
     "summary": "Run and record a reproducible scenario (canonical id, inputs, seed, outlook + stress summary)."},
    {"method": "GET", "path": "/v1/scenarios", "legacy": None, "audience": "research", "kind": "scenario",
     "summary": "List recorded scenarios held by this instance."},
    {"method": "GET", "path": "/v1/scenarios/{scenario_id}", "legacy": None, "audience": "research", "kind": "scenario",
     "summary": "Re-run / fetch a recorded scenario by id."},
    {"method": "POST", "path": "/v1/scenarios/compare", "legacy": None, "audience": "research", "kind": "scenario",
     "body": "{a: {storm_params, ...}, b: {storm_params, ...}}",
     "summary": "Compare two storms from the single engine: deltas on every outlook head."},
]
