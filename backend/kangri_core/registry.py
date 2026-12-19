"""Registry of Kangri Core modules and versioned endpoints (inspectable)."""
from __future__ import annotations

MODULES: list[dict] = [
    {
        "id": "weather",
        "name": "Weather pipeline",
        "responsibility": (
            "Forecast (live Open-Meteo fetch when reachable, bundled snapshot fallback), regional METAR "
            "observation cross-check, snowline and data freshness / provenance."
        ),
        "implementation": "engine.forecast_public + kangri_core.weather (LiveWeather)",
        "endpoints": ["/v1/forecast"],
        "artifacts": ["artifacts/forecast.json", "artifacts/meta.json#forecast"],
    },
    {
        "id": "snow",
        "name": "Snow model",
        "responsibility": (
            "Valley-wide outlook from the full road-network model (forecast physics at the lever "
            "settings, then multi-source Dijkstra from mapped health facilities to mapped settlements); "
            "the fitted surrogate is reported beside it as an emulator comparison and labelled fallback. "
            "The stress bench and live trace run on the surrogate."
        ),
        "implementation": "kangri_core.snow + kangri_core.network_model + engine.surrogate_predict / stress",
        "endpoints": ["/v1/outlook", "/v1/outlook/trace", "/v1/stress", "/v1/uncertainty"],
        "artifacts": ["artifacts/surrogate.joblib", "artifacts/settlements.json", "artifacts/forecast.json"],
    },
    {
        "id": "network",
        "name": "Full road-network valley model",
        "responsibility": (
            "Graph-based accessibility for a designed storm: bundled forecast snapshot modified by the "
            "five levers, elevation-band downscaling, Jennings precipitation phase, road-class speed "
            "factors and closures, multi-source Dijkstra over the drivable graph; per-settlement routes, "
            "road-class open/closed summary and ranked destinations by calculated accessibility."
        ),
        "implementation": "kangri_core.network_model.valley_run + kangri_core.forecast_physics",
        "endpoints": ["/v1/outlook", "/v1/situation", "/v1/impact/places", "/v1/simulate"],
        "artifacts": [
            "artifacts/graph_data.npz", "artifacts/graph_meta.pkl", "artifacts/forecast.json",
            "artifacts/settlements.json", "artifacts/terrain.npz", "artifacts/elev_grid.json",
        ],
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
        "id": "validation",
        "name": "Validation and uncertainty",
        "responsibility": (
            "Independent cross-validation report: 5-fold CV over the 131 full road-network design runs for "
            "constant, ridge, MLP and boosted-tree models; per-target MAE/RMSE/R2/bias, empirical 80% "
            "residual intervals, errors by snow-load stratum, and an explicit uncertainty taxonomy that "
            "marks observational validation as not claimed (no observation series bundled)."
        ),
        "implementation": "kangri_core.validation (build time) + baked artifacts/validation_report.json",
        "endpoints": ["/v1/validation"],
        "artifacts": ["artifacts/validation_table.json", "artifacts/validation_report.json"],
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
     "summary": "Live Open-Meteo forecast when reachable (hourly series, daily summary, snowline, regional METAR observation cross-check); labelled cached snapshot fallback. Forecast, not observed."},
    {"method": "GET", "path": "/v1/situation", "legacy": "/situation", "audience": "citizen", "kind": "situation",
     "summary": "Current forecast as issued through the road model: road classes, reference-place routes, outlook."},
    {"method": "GET", "path": "/v1/terrain-grid", "legacy": "/terrain-grid", "audience": "citizen", "kind": "terrain",
     "summary": "Downsampled Copernicus DEM grid for the elevation-gated overlay."},
    {"method": "GET", "path": "/v1/geo/terrain", "legacy": None, "audience": "citizen", "kind": "terrain",
     "query": "lat, lng", "summary": "Point terrain: elevation, slope band and snowline comparison."},
    {"method": "GET", "path": "/v1/hubs", "legacy": "/hubs", "audience": "citizen", "kind": "hubs",
     "summary": "Mapped health facilities and police posts (OSM community records checked against OSM), plus mapped Ski Patrol / fire / ambulance responder records (not in the routing model)."},
    {"method": "POST", "path": "/v1/outlook", "legacy": "/outlook", "audience": "research", "kind": "outlook",
     "body": "{storm_params?, model?}",
     "summary": "Valley-wide outlook from the full road-network run, with the fitted surrogate beside it as a labelled comparison (fallback labelled if unavailable)."},
    {"method": "GET", "path": "/v1/validation", "legacy": None, "audience": "research", "kind": "validation",
     "summary": "Validation report: 5-fold CV vs baselines over the 131-run design, error distribution, uncertainty taxonomy; observational validation not claimed."},
    {"method": "POST", "path": "/v1/outlook/trace", "legacy": "/surrogate/trace", "audience": "research", "kind": "surrogate",
     "body": "{storm_params?, model?}",
     "summary": "Live internals for one setting (leaf values / neuron activations) plus one-lever response curves."},
    {"method": "POST", "path": "/v1/simulate", "legacy": "/simulate", "audience": "citizen", "kind": "simulate",
     "body": "{lat, lng, snowfall_cm?, has_chains?, is_snowing?, storm_params?}",
     "summary": "One scenario for a point: routes, ETAs, care options, road delay."},
    {"method": "POST", "path": "/v1/impact/places", "legacy": None, "audience": "research", "kind": "impact",
     "body": "{storm_params?, lat?, lng?}",
     "summary": "Geographical impact of a designed storm on every reference place (fresh-snow depth from the full road-network outlook; labelled surrogate fallback if unavailable)."},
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
     "summary": "Run and record a reproducible scenario (canonical, self-describing id, inputs, seed, full-network outlook + stress summary, explicit persistence status)."},
    {"method": "GET", "path": "/v1/scenarios", "legacy": None, "audience": "research", "kind": "scenario",
     "summary": "List recorded scenarios held by this instance."},
    {"method": "GET", "path": "/v1/scenarios/{scenario_id}", "legacy": None, "audience": "research", "kind": "scenario",
     "summary": "Fetch a recorded scenario: durable store if configured, else this instance's memory, else rebuilt from the canonical spec encoded in the id (labelled recomputed_from_id)."},
    {"method": "POST", "path": "/v1/scenarios/compare", "legacy": None, "audience": "research", "kind": "scenario",
     "body": "{a: {storm_params, ...}, b: {storm_params, ...}}",
     "summary": "Compare two storms from the single engine: deltas on every valley-outlook head (full road-network run)."},
]
