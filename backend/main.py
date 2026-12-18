"""FastAPI backend for the Gulmarg Winter Emergency Response simulator.

Deploy targets: Vercel Functions (project root ``backend/``, ASGI entrypoint
``main:app``; see ``vercel.json`` and README) or Hugging Face Spaces (Docker,
port 7860).

Endpoints
---------
GET  /health    liveness probe -> {"status": "ok"}
GET  /meta      study area, graph stats, hub list, model quality, Storm Lab specs
GET  /hubs      mapped health facilities and police posts (unverified OSM records)
GET  /forecast  cached Open-Meteo forecast snapshot and snowline (external product)
GET  /situation cached forecast as issued, run through the road model with no levers
GET  /terrain-grid  downsampled elevation grid for the elevation-gated snow overlay
POST /simulate  one scenario for a clicked point
POST /outlook   valley-wide outlook from the Storm Lab gradient-boosting surrogate
GET  /surrogate       what the fitted surrogate is made of (inputs, target heads, trees)
POST /surrogate/trace live state of the surrogate: standardised inputs, per-tree leaf
                      values and one-lever response curves for the current slider settings
POST /stress    research stress test of the fitted surrogate around one storm: ensemble
                statistics, Sobol sensitivity, GEV return levels, reliability index,
                fragility curves and a 2-D critical-scenario matrix (one batched call)

The engine (``engine.py``) is self-contained: it reads the exported artifacts in
``artifacts/`` and needs neither the parent POLARIS repository nor network
access at request time. Everything it returns is a simulation; see the
``disclaimer`` field of every response.
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field

from engine import DISCLAIMER, GulmargEngine

log = logging.getLogger("gulmarg.api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

#: Filled once by the lifespan handler; read-only afterwards.
STATE: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    t0 = time.perf_counter()
    engine = GulmargEngine()
    STATE["engine"] = engine
    STATE["started_at"] = time.time()
    log.info(
        "GulmargEngine loaded in %.2fs: %d nodes, %d drivable, %d hubs, surrogate=%s",
        time.perf_counter() - t0, engine.n_nodes, int(engine.drivable_mask.sum()),
        len(engine.hubs), None if engine.surrogate is None else engine.surrogate["family"],
    )
    try:
        yield
    finally:
        STATE.clear()


app = FastAPI(
    title="Gulmarg Winter Emergency Response API",
    description=(
        "Simulation API for the Gulmarg (Baramulla, Jammu & Kashmir) winter emergency "
        "response demonstrator. Travel times, road status and off-road approaches are "
        "model estimates, not operational advice or guaranteed response times."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# The frontend is deployed separately (Vercel) and may also be opened from a
# local dev server, so every origin is accepted. No cookies or credentials are
# used, so a wildcard origin is safe here.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


class StormParams(BaseModel):
    """Optional Storm Lab sliders. Each omitted field takes KangriNAV's default."""

    model_config = ConfigDict(extra="ignore")

    precip_multiplier: float | None = Field(
        None, ge=0.3, le=3.0,
        description="Multiplier on forecast precipitation (1.0 = forecast as issued).")
    temperature_offset_c: float | None = Field(
        None, ge=-8.0, le=8.0,
        description="Shift of the whole air column in degC relative to the forecast.")
    humidity_offset_pct: float | None = Field(
        None, ge=-15.0, le=15.0,
        description="Shift in relative humidity, percentage points.")
    duration_multiplier: float | None = Field(
        None, ge=0.5, le=2.0,
        description="Share of the 7-day forecast window the storm may use.")
    orographic_gradient_pct_per_km: float | None = Field(
        None, ge=0.0, le=60.0,
        description="Precipitation increase per km of elevation, percent (0 = KangriNAV baseline).")


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude (WGS84), e.g. 34.0484")
    lng: float = Field(..., ge=-180.0, le=180.0, description="Longitude (WGS84), e.g. 74.3805")
    snowfall_cm: float | None = Field(
        None, ge=0.0, le=300.0,
        description=(
            "Lying snow depth in cm (the dashboard slider covers 0-100). "
            "Omit it to use the Storm Lab surrogate's forecast fresh-snow prediction."
        ))
    has_chains: bool = Field(
        False, description="4x4 with snow chains fitted: simulated scenario lever on low-class roads.")
    is_snowing: bool | None = Field(
        None,
        description=(
            "Whether snow is falling right now. Defaults to true when snowfall_cm >= 1. "
            "Only matters below 1 cm, where KangriNAV distinguishes clear from snowing-with-no-lying-snow."
        ))
    storm_params: StormParams | None = Field(
        None, description="Optional Storm Lab slider overrides for the valley-wide outlook.")


class OutlookRequest(BaseModel):
    """Optional Storm Lab sliders for the valley-wide surrogate outlook."""

    model_config = ConfigDict(extra="ignore")

    storm_params: StormParams | None = Field(
        None, description="Storm Lab slider settings; omitted fields take KangriNAV's defaults.")
    model: str | None = Field(
        None, description=(
            "Which fitted candidate to run: the selected one by default, or e.g. "
            "'neural (MLP)' to run the neural network candidate on the same levers."))


class StressState(BaseModel):
    """One limit state for the stress bench: P(target >= limit)."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = Field(None, max_length=24)
    label: str | None = Field(None, max_length=80)
    target: str = Field(..., description="One of the surrogate's heads except n_over_4h.")
    limit: float = Field(..., description="Limit-state threshold in the target's unit.")
    unit: str | None = Field(None, max_length=40)


class StressMatrix(BaseModel):
    """Two levers swept on the axes of the critical-scenario matrix."""

    model_config = ConfigDict(extra="ignore")

    x: str | None = Field(None, description="Lever on the x axis (default precip_multiplier).")
    y: str | None = Field(None, description="Lever on the y axis (default temperature_offset_c).")
    nx: int = Field(9, ge=3, le=15)
    ny: int = Field(9, ge=3, le=15)
    inner: int = Field(48, ge=16, le=128, description="Inner samples per cell.")


class StressRequest(BaseModel):
    """Bulk stress test around one storm setting, over a design box of levers."""

    model_config = ConfigDict(extra="ignore")

    storm_params: StormParams | None = Field(
        None, description="Centre of the design box; omitted fields take KangriNAV's defaults.")
    model: str | None = Field(None, description="Fitted candidate to stress (default: selected).")
    band: dict[str, float] | None = Field(
        None, description=(
            "Half-width of the design box per lever, in native units. Defaults: "
            "precip_multiplier 0.35, temperature_offset_c 2.0, humidity_offset_pct 8.0, "
            "duration_multiplier 0.2, orographic_gradient_pct_per_km 10.0."))
    n: int = Field(2000, ge=200, le=20000, description="Ensemble size.")
    method: str = Field("lhs", description="Sampler: lhs (Latin hypercube), mc, or halton.")
    seed: int = Field(7, ge=0, le=2_147_483_647)
    thresholds: dict[str, list[float]] | None = Field(
        None, description="Exceedance thresholds per target, overriding the defaults.")
    states: list[StressState] | None = Field(
        None, description="Limit states for the reliability index and fragility curves.")
    fragility_lever: str | None = Field(
        None, description="Lever swept for the fragility curves (default precip_multiplier).")
    fragility_points: int = Field(11, ge=5, le=41)
    fragility_n: int = Field(256, ge=64, le=1000, description="Samples per fragility point.")
    sobol_n: int | None = Field(
        None, ge=64, le=2048, description="Base sample size N of the Saltelli Sobol design (N*(d+2) runs).")
    matrix: StressMatrix | None = Field(None, description="Critical-scenario matrix settings.")


def _engine() -> GulmargEngine:
    eng = STATE.get("engine")
    if eng is None:  # pragma: no cover - only before startup completes
        raise HTTPException(status_code=503, detail="Engine is still loading. Retry shortly.")
    return eng


@app.get("/", include_in_schema=False)
def root() -> dict[str, Any]:
    return {
        "name": "Gulmarg Winter Emergency Response API",
        "docs": "/docs",
        "endpoints": ["/health", "/meta", "/hubs", "/simulate", "/outlook", "/forecast",
                      "/situation", "/terrain-grid", "/surrogate", "/surrogate/trace", "/stress"],
        "disclaimer": DISCLAIMER,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/meta")
def meta() -> dict[str, Any]:
    """Study area, graph/model metadata and the mapped hub list for the map."""
    out = _engine().meta_public()
    out["load_seconds"] = _engine().load_seconds
    out["disclaimer"] = DISCLAIMER
    return out


@app.get("/forecast")
def forecast() -> dict[str, Any]:
    """Cached Open-Meteo forecast snapshot at Gulmarg town: hourly series,
    daily summary and the freezing-level snowline. Not live, not observed."""
    return _engine().forecast_public()


@app.get("/situation")
def situation() -> dict[str, Any]:
    """The cached forecast as issued, with no what-if levers: forecast
    conditions, road classes shut at the forecast snow depth, each reference
    place's route and ETA, and the unmodified valley-wide outlook. The forecast
    is a cached external product, not a live observation."""
    return _engine().situation_public()


@app.get("/terrain-grid")
def terrain_grid() -> dict[str, Any]:
    """Downsampled Copernicus DEM grid (metres) for elevation-gated map overlay."""
    return _engine().terrain_grid_public()


@app.get("/hubs")
def hubs() -> dict[str, Any]:
    eng = _engine()
    return {
        "hubs": eng.hubs_public(),
        "note": (
            "Mapped OpenStreetMap health facilities and police posts. Every record is "
            "unverified: a marker means OSM records a feature there, not that it is open, "
            "staffed or equipped. No fire station and no Ski Patrol base are mapped in this area."
        ),
    }


@app.post("/outlook")
def outlook(req: OutlookRequest | None = None) -> dict[str, Any]:
    """Valley-wide outlook from the fitted gradient-boosting surrogate.

    Given the five Storm Lab slider settings it returns the surrogate's
    predicted fresh snow, valley snow/rain totals, median and 90th-percentile
    travel times across the 132 mapped settlements, and how many settlements
    lose vehicle access. A surrogate of full KangriNAV runs for the cached
    forecast: not a weather forecast and not observed data."""
    eng = _engine()
    storm = req.storm_params.model_dump(exclude_none=True) if req and req.storm_params else None
    out = eng.surrogate_predict(storm or None, model=req.model if req else None)
    if out is None:
        return {"available": False, "reason": "No surrogate model artifact is loaded."}
    return {"available": True, **out, "disclaimer": DISCLAIMER}


@app.get("/surrogate")
def surrogate(model: str | None = None) -> dict[str, Any]:
    """What the fitted Storm Lab surrogate is made of, read from the loaded
    artifact. For the selected boosted-tree model: the five inputs with their
    standardiser, and per target head the number of trees, leaves, depth and
    split counts per lever. Pass ?model=neural%20(MLP) for the fitted neural
    network candidate: its layers, every weight and bias, and held-out scores.
    Both were fitted at the same time; the boosted trees won the held-out
    bake-off and are the model the outlook uses by default."""
    return _engine().surrogate_structure(model=model)


@app.post("/surrogate/trace")
def surrogate_trace(req: OutlookRequest | None = None) -> dict[str, Any]:
    """Live state of a fitted candidate for the given slider settings:
    standardised inputs, clipped prediction, each boosted tree's leaf value (or
    each MLP neuron's activation) for this setting, and a one-lever-at-a-time
    response curve for every lever and target. Pass {"model": "neural (MLP)"}
    to trace the neural network candidate; omitted, the selected model runs."""
    eng = _engine()
    storm = req.storm_params.model_dump(exclude_none=True) if req and req.storm_params else None
    out = eng.surrogate_trace(storm or None, model=req.model if req else None)
    if out is None:
        return {"available": False, "reason": "No surrogate model artifact is loaded."}
    return {"available": True, **out, "disclaimer": DISCLAIMER}


@app.post("/stress")
def stress(req: StressRequest | None = None) -> dict[str, Any]:
    """Research stress test of the fitted surrogate around one storm setting.

    One batched call to the fitted surrogate returns the Monte Carlo / Latin
    hypercube ensemble summary, Wilson intervals on exceedance probabilities,
    Sobol first-order and total sensitivity indices, partial rank correlations,
    a GEV tail fit by L-moments with bootstrap return levels, reliability
    indices with the minimum-norm failing scenario, fragility curves and a 2-D
    critical-scenario matrix. Computed over the fitted surrogate's design box:
    not weather probabilities and not observed data."""
    eng = _engine()
    r = req or StressRequest()
    storm = r.storm_params.model_dump(exclude_none=True) if r.storm_params else None
    out = eng.stress(
        storm or None,
        band=r.band, n=r.n, method=r.method, seed=r.seed, model=r.model,
        thresholds=r.thresholds,
        states=[s.model_dump() for s in r.states] if r.states else None,
        fragility_lever=r.fragility_lever, fragility_points=r.fragility_points,
        fragility_n=r.fragility_n, sobol_n=r.sobol_n,
        matrix=r.matrix.model_dump() if r.matrix else None,
    )
    if out is None:
        return {"available": False, "reason": "No surrogate model artifact is loaded."}
    return {"available": True, **out, "disclaimer": DISCLAIMER}


@app.post("/simulate")
def simulate(req: SimulateRequest) -> dict[str, Any]:
    """Run one winter emergency scenario for a point in the Gulmarg study area."""
    eng = _engine()
    storm = req.storm_params.model_dump(exclude_none=True) if req.storm_params else None
    try:
        return eng.simulate(
            lat=req.lat, lng=req.lng, snowfall_cm=req.snowfall_cm,
            has_chains=req.has_chains, storm_params=storm or None,
            is_snowing=req.is_snowing,
        )
    except ValueError as exc:
        # Out-of-area clicks and unreachable points are client errors, not crashes.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
