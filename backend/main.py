"""FastAPI layer over Kangri Core — the shared winter-emergency intelligence engine.

KangriLAB (research) and KangriNAV (citizens) are independent front ends that
consume this one API. The HTTP handlers here do only validation and error
mapping; every scientific computation and every provenance stamp comes from
``kangri_core`` (which wraps the single ``GulmargEngine`` loaded from
``artifacts/``).

Deploy targets: Vercel Functions (project root ``backend/``, ASGI entrypoint
``main:app``; see ``vercel.json`` and README) or Hugging Face Spaces (Docker,
port 7860).

Versioned contracts (``/v1``, see ``GET /v1/contracts``)
--------------------------------------------------------
GET  /v1/health            liveness, core + model version, uptime, cache stats
GET  /v1/contracts         schema id, provenance envelope, modules, endpoints
GET  /v1/meta              study area, graph, terrain, hubs, Storm Lab specs
GET  /v1/forecast          live Open-Meteo forecast (or labelled snapshot fallback), snowline, METAR cross-check
GET  /v1/situation         current forecast as issued through the road model
GET  /v1/terrain-grid      downsampled DEM grid for the elevation-gated overlay
GET  /v1/geo/terrain       point terrain (elevation, slope, snowline comparison)
GET  /v1/hubs              mapped health facilities and police posts
GET  /v1/surrogate         fitted surrogate structure (trees or MLP weights)
GET  /v1/model             model evaluation: candidate race, held-out scores
GET  /v1/validation        cross-validation vs baselines, error distribution, uncertainty taxonomy
POST /v1/outlook           valley-wide outlook from the full road-network run (+ surrogate comparison)
POST /v1/outlook/trace     live internals + one-lever response curves
POST /v1/simulate          one point scenario on the road network
POST /v1/impact/places     designed storm impacts on every reference place
POST /v1/stress            research stress test (ensemble, Sobol, GEV, reliability...)
POST /v1/scenarios         record a reproducible scenario
GET  /v1/scenarios         list recorded scenarios
GET  /v1/scenarios/{id}    fetch a recorded scenario
POST /v1/scenarios/compare compare two storms on the outlook heads

Legacy unversioned paths (``/meta``, ``/outlook``, ``/simulate``, ...) remain
for existing clients and return the same payloads, including the ``contract``
provenance block.
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field

from engine import DISCLAIMER, GulmargEngine
from kangri_core import CORE_NAME, CORE_VERSION, SCHEMA_ID
from kangri_core.service import KangriCore
from kangri_core.policy import AUDIENCE_HEADER, CITIZEN, RESEARCH, resolve_audience

log = logging.getLogger("kangri.core")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

#: Filled once by the lifespan handler; read-only afterwards.
STATE: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    t0 = time.perf_counter()
    engine = GulmargEngine()
    core = KangriCore(engine)
    STATE["engine"] = engine
    STATE["core"] = core
    STATE["started_at"] = time.time()
    log.info(
        "Kangri Core %s loaded in %.2fs: %d nodes, %d drivable, %d hubs, model=%s (%s)",
        CORE_VERSION, time.perf_counter() - t0, engine.n_nodes, int(engine.drivable_mask.sum()),
        len(engine.hubs), None if engine.surrogate is None else engine.surrogate["family"],
        core.artifact_facts.get("model_version"),
    )
    try:
        yield
    finally:
        STATE.clear()


app = FastAPI(
    title="Kangri Core — winter emergency intelligence API",
    description=(
        "One shared scientific engine behind KangriLAB (research) and KangriNAV (citizens). "
        "Simulation API for the Gulmarg (Baramulla, Jammu & Kashmir) winter emergency "
        "response demonstrator. Travel times, road status and off-road approaches are "
        "model estimates, not operational advice or guaranteed response times."
    ),
    version=CORE_VERSION,
    lifespan=lifespan,
)

# The frontends are deployed separately (Vercel) and may also be opened from a
# local dev server, so every origin is accepted. No cookies or credentials are
# used, so a wildcard origin is safe here.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Kangri-Core", "X-Kangri-Audience", "X-Request-Id", "Server-Timing"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def observe(request: Request, call_next):
    """Lightweight monitoring: timing, request id and core-version headers."""
    import uuid

    rid = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    # Audience policy (see kangri_core.policy): citizen by default; research
    # only when claimed and coming from a research front end or local dev.
    request.state.audience = resolve_audience(request.headers)
    response = await call_next(request)
    ms = (time.perf_counter() - t0) * 1000.0
    response.headers["X-Kangri-Core"] = f"{CORE_NAME.lower().replace(' ', '-')}/{CORE_VERSION}"
    response.headers["X-Kangri-Audience"] = request.state.audience
    response.headers["X-Request-Id"] = rid
    response.headers["Server-Timing"] = f"core;dur={ms:.1f}"
    if not request.url.path.startswith("/health"):
        log.info("%s %s -> %s %.0fms aud=%s rid=%s", request.method, request.url.path, response.status_code, ms, request.state.audience, rid)
    return response


# --------------------------------------------------------------------- models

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
    destination: str | None = Field(
        None, max_length=24,
        description=(
            "Which mapped facility the returned route leads to: 'care' (default, the recommended place "
            "for care), 'hospital' (the nearest mapped Hospital under this snow — what the citizen SOS "
            "button uses) or a mapped medical facility id such as 'hub-04'. Does not change the ranking; "
            "the block is returned as 'destination'. Routing only — no call or dispatch is made."
        ))


class OutlookRequest(BaseModel):
    """Optional Storm Lab sliders for the valley-wide surrogate outlook."""

    model_config = ConfigDict(extra="ignore")

    storm_params: StormParams | None = Field(
        None, description="Storm Lab slider settings; omitted fields take KangriNAV's defaults.")
    model: str | None = Field(
        None, description=(
            "Which fitted candidate to run: the selected one by default, or e.g. "
            "'neural (MLP)' to run the neural network candidate on the same levers."))


class ImpactPlacesRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    storm_params: StormParams | None = Field(None, description="The designed storm; defaults to forecast as issued.")
    lat: float | None = Field(None, ge=-90.0, le=90.0, description="Optional extra point to include.")
    lng: float | None = Field(None, ge=-180.0, le=180.0, description="Optional extra point to include.")
    has_chains: bool = Field(False, description="Chains-on what-if for the point simulations.")


class StressState(BaseModel):
    """One limit state for the stress bench: P(target >= limit)."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = Field(None, max_length=24)
    label: str | None = Field(None, max_length=80)
    target: str = Field(..., description="One of the surrogate's reported heads.")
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


class ScenarioRequest(BaseModel):
    """A reproducible scenario record: canonical inputs, seed and sample size."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(None, max_length=80)
    storm_params: StormParams | None = None
    band: dict[str, float] | None = None
    n: int = Field(800, ge=200, le=5000, description="Ensemble size stored with the scenario.")
    seed: int = Field(7, ge=0, le=2_147_483_647)
    model: str | None = None


class ScenarioCompareRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    a: dict[str, Any] | str = Field(..., description="A stored scenario id, or a scenario spec ({storm_params, ...}).")
    b: dict[str, Any] | str = Field(..., description="A stored scenario id, or a scenario spec ({storm_params, ...}).")


def _core() -> KangriCore:
    core = STATE.get("core")
    if core is None:  # pragma: no cover - only before startup completes
        raise HTTPException(status_code=503, detail="Kangri Core is still loading. Retry shortly.")
    return core


def _storm(req: Any) -> dict[str, Any] | None:
    sp = getattr(req, "storm_params", None) if req is not None else None
    return sp.model_dump(exclude_none=True) if sp else None


def _audience(request: Request) -> str:
    return getattr(request.state, "audience", CITIZEN)


def research_only(request: Request) -> str:
    """Gate for research endpoints: KangriLAB and the twin's Snow Lab only.

    The gate is the application boundary between the two audiences: the
    citizen app has no route to hypothetical-storm controls, the stress bench,
    scenario management or model internals. See kangri_core/policy.py.
    """
    aud = _audience(request)
    if aud != RESEARCH:
        raise HTTPException(
            status_code=403,
            detail=(
                "This endpoint is part of the KangriLAB research surface and is not available to the "
                "citizen app. KangriNAV reads /v1/forecast, /v1/situation and /v1/simulate."
            ),
        )
    return aud


# ------------------------------------------------------------------- registry

@app.get("/", include_in_schema=False)
def root() -> dict[str, Any]:
    core = STATE.get("core")
    endpoints = ["/health", "/meta", "/hubs", "/simulate", "/outlook", "/forecast",
                 "/situation", "/terrain-grid", "/surrogate", "/surrogate/trace", "/stress",
                 "/v1/health", "/v1/contracts", "/v1/meta", "/v1/forecast", "/v1/situation",
                 "/v1/terrain-grid", "/v1/geo/terrain", "/v1/hubs", "/v1/surrogate", "/v1/model",
                 "/v1/validation", "/v1/outlook", "/v1/outlook/trace", "/v1/simulate", "/v1/impact/places",
                 "/v1/stress", "/v1/scenarios", "/v1/scenarios/compare"]
    return {
        "name": f"{CORE_NAME} — winter emergency intelligence API",
        "core_version": CORE_VERSION,
        "schema": SCHEMA_ID,
        "model_version": core.artifact_facts.get("model_version") if core else None,
        "docs": "/docs",
        "endpoints": endpoints,
        "disclaimer": DISCLAIMER,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/health")
def v1_health() -> dict[str, Any]:
    return _core().health()


@app.get("/v1/contracts")
def v1_contracts() -> dict[str, Any]:
    return _core().contracts()


# ------------------------------------------------------------ data endpoints

@app.get("/meta")
@app.get("/v1/meta")
def meta() -> dict[str, Any]:
    """Study area, graph/model metadata and the mapped hub list for the map."""
    core = _core()
    out = core.meta()
    out["load_seconds"] = getattr(STATE.get("engine"), "load_seconds", None)
    out["disclaimer"] = DISCLAIMER
    return out


@app.get("/forecast")
@app.get("/v1/forecast")
def forecast() -> dict[str, Any]:
    """Current forecast at Gulmarg town: live Open-Meteo fetch when reachable,
    else the labelled cached snapshot. A forecast, not an observation; a real
    METAR from Srinagar airport is attached as a regional cross-check."""
    return _core().forecast()


@app.get("/situation")
@app.get("/v1/situation")
def situation(request: Request) -> dict[str, Any]:
    """The current forecast as issued, with no what-if levers.

    A citizen caller gets the citizen projection (research controls and model
    diagnostics removed); the research surface gets the full payload.
    """
    return _core().situation(audience=_audience(request))


@app.get("/terrain-grid")
@app.get("/v1/terrain-grid")
def terrain_grid() -> dict[str, Any]:
    """Downsampled Copernicus DEM grid (metres) for the elevation-gated overlay."""
    return _core().terrain_grid()


@app.get("/v1/geo/terrain")
def geo_terrain(
    lat: float = Query(..., ge=-90.0, le=90.0, description="Latitude (WGS84)"),
    lng: float = Query(..., ge=-180.0, le=180.0, description="Longitude (WGS84)"),
) -> dict[str, Any]:
    """Point terrain: elevation, slope and comparison with the forecast snowline."""
    try:
        return _core().terrain(lat, lng)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/hubs")
@app.get("/v1/hubs")
def hubs() -> dict[str, Any]:
    return _core().hubs()


@app.get("/surrogate")
@app.get("/v1/surrogate")
def surrogate(model: str | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """What the fitted surrogate is made of, read from the loaded artifact."""
    return _core().structure(model=model)


@app.get("/v1/surrogate/structure")
def surrogate_structure(model: str | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    return _core().structure(model=model)


@app.get("/v1/model")
def model_card(_: str = Depends(research_only)) -> dict[str, Any]:
    """Model evaluation: selected family, candidate race and held-out head scores."""
    return _core().model_card()


@app.get("/v1/validation")
def validation(_: str = Depends(research_only)) -> dict[str, Any]:
    """Validation report: 5-fold CV vs baselines, error distribution, uncertainty taxonomy.

    Built at build time from the 131-run design table (see backend/build_validation.py);
    the execution block reports mode=validation_report_baked. Observational validation
    is explicitly not claimed.
    """
    return _core().validation()


# ------------------------------------------------------------- model endpoints

@app.post("/outlook")
@app.post("/v1/outlook")
def outlook(req: OutlookRequest | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """Valley-wide outlook from the full road-network run; surrogate beside it as comparison."""
    return _core().outlook(_storm(req), model=req.model if req else None)


@app.post("/surrogate/trace")
@app.post("/v1/outlook/trace")
@app.post("/v1/surrogate/trace")
def surrogate_trace(req: OutlookRequest | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """Live state of a fitted candidate for the given slider settings."""
    return _core().trace(_storm(req), model=req.model if req else None)


@app.post("/stress")
@app.post("/v1/stress")
def stress(req: StressRequest | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """Research stress test of the fitted surrogate around one storm setting."""
    r = req or StressRequest()
    return _core().stress(
        _storm(r), band=r.band, n=r.n, method=r.method, seed=r.seed, model=r.model,
        thresholds=r.thresholds,
        states=[s.model_dump() for s in r.states] if r.states else None,
        fragility_lever=r.fragility_lever, fragility_points=r.fragility_points,
        fragility_n=r.fragility_n, sobol_n=r.sobol_n,
        matrix=r.matrix.model_dump() if r.matrix else None,
    )


# ------------------------------------------------------------- impact endpoints

@app.post("/simulate")
@app.post("/v1/simulate")
def simulate(req: SimulateRequest, request: Request) -> dict[str, Any]:
    """Run one winter emergency scenario for a point in the Gulmarg study area.

    Shared by both audiences: a citizen caller may choose a place, a lying-snow
    depth and whether chains are fitted, and receives the citizen projection
    marked forecast-as-issued or hypothetical. Storm Lab parameters are
    research controls and are rejected for a citizen caller.
    """
    aud = _audience(request)
    storm = _storm(req)
    if storm and aud != RESEARCH:
        raise HTTPException(
            status_code=403,
            detail=(
                "Storm Lab parameters (storm_params) are research controls and are not accepted on the "
                "citizen surface. KangriNAV simulates the forecast conditions or a chosen lying-snow depth; "
                "design hypothetical storms in KangriLAB."
            ),
        )
    try:
        return _core().simulate(
            lat=req.lat, lng=req.lng, snowfall_cm=req.snowfall_cm,
            has_chains=req.has_chains, storm_params=storm, is_snowing=req.is_snowing,
            audience=aud, destination=req.destination,
        )
    except ValueError as exc:
        # Out-of-area clicks and unreachable points are client errors, not crashes.
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/v1/impact/places")
def impact_places(req: ImpactPlacesRequest | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """Geographical impact of a designed storm on each reference place (research surface)."""
    r = req or ImpactPlacesRequest()
    if (r.lat is None) != (r.lng is None):
        raise HTTPException(status_code=422, detail="Provide both lat and lng, or neither.")
    return _core().impact_places(_storm(r), lat=r.lat, lng=r.lng, has_chains=r.has_chains)


# ----------------------------------------------------------- scenario endpoints

@app.post("/v1/scenarios")
def scenario_create(req: ScenarioRequest | None = None, _: str = Depends(research_only)) -> dict[str, Any]:
    """Run and record a reproducible scenario; the same spec always returns the same id."""
    r = req or ScenarioRequest()
    body = r.model_dump(exclude_none=True)
    return _core().scenario_create(body)


@app.get("/v1/scenarios")
def scenario_list(_: str = Depends(research_only)) -> dict[str, Any]:
    return _core().scenario_list()


@app.get("/v1/scenarios/{scenario_id}")
def scenario_get(scenario_id: str, _: str = Depends(research_only)) -> dict[str, Any]:
    out = _core().scenario_get(scenario_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"No scenario recorded under that id in this instance: {scenario_id}")
    return out


@app.post("/v1/scenarios/compare")
def scenario_compare(req: ScenarioCompareRequest, _: str = Depends(research_only)) -> dict[str, Any]:
    """Compare two storms (stored ids or specs) on every reported outlook head."""
    try:
        return _core().scenario_compare(req.a, req.b)
    except (KeyError, LookupError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
