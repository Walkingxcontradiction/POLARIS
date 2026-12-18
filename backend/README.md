---
title: Gulmarg Winter Emergency Response API
emoji: 🏔️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Gulmarg Winter Emergency Response — backend

FastAPI service backing the Gulmarg (Baramulla, Jammu & Kashmir) winter emergency
response demonstrator. It runs either as a **Vercel Function** (see
[Deploy on Vercel](#deploy-on-vercel), live at
<https://gulmarg-api.vercel.app>) or on **Hugging Face Spaces** with the Docker
SDK (the app listens on port **7860**).

## Kangri Core: one engine, two applications

This service is **Kangri Core**, the single shared scientific engine behind two
independently deployed front ends:

* **KangriLAB** (`kangrilab.vercel.app`) — research: storm design, the surrogate,
  the stress bench, model evaluation, geographical impact, reproducible scenarios.
* **KangriNAV** (`kangrinav.vercel.app`) — citizens: forecast, situation, point
  simulations, routes, care options.

Both call the same `GulmargEngine` loaded from `artifacts/` through the
`kangri_core/` package (`weather`, `snow`, `geospatial`, `impact`, `evaluation`,
`scenarios`). Nothing is recomputed in a frontend and in the backend twice, and
the HTTP layer (`main.py`) does only validation, error mapping and logging.

Every result carries a **`contract`** block (see `GET /v1/contracts`):

| Field | Meaning |
|-------|---------|
| `schema`, `core_version` | contract id (`kangri-core/1.0`) and Core release |
| `model_version` | hash-derived id of the loaded model artifacts (e.g. `stormlab-gb-131runs-71911210`) |
| `kind`, `source`, `source_label` | endpoint family and epistemic class: `forecast`, `dataset`, `observed`, `simulation`, `model_fit`, `model_internals`, `registry` |
| `generated_at_utc`, `artifact_generated_at_utc` | when the result was computed / when the bundled artifacts were built |
| `coverage` | geographical / domain coverage of the numbers |
| `assumptions` | honesty labels that travel with the result (same text both apps show) |
| `uncertainty` | where available: candidate spread, held-out scores, sampling intervals |
| `cached`, `forecast`, `model` | cache hit flag, forecast-snapshot provenance, selected family + candidates |

The permanent hidden target (`n_over_4h`, constant in the fitted model) is
stripped from every payload by `_prune_hidden` before it leaves Core.

### Versioned endpoints (`/v1`)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/v1/health` | Liveness, core + model version, uptime, cache stats |
| GET | `/v1/contracts` | Schema id, envelope, modules, endpoint catalogue |
| GET | `/v1/meta` | Study area, graph, terrain, hubs, Storm Lab specs |
| GET | `/v1/forecast` | Cached forecast snapshot and snowline (not live, not observed) |
| GET | `/v1/situation` | Cached forecast as issued through the road model |
| GET | `/v1/terrain-grid` | Downsampled DEM grid for the elevation-gated overlay |
| GET | `/v1/geo/terrain?lat&lng` | Point terrain: elevation, slope, distance to forecast snowline |
| GET | `/v1/hubs` | Mapped health facilities and police posts (unverified OSM) |
| GET | `/v1/surrogate`, `/v1/surrogate/structure` | Fitted surrogate structure (trees or MLP weights) |
| GET | `/v1/model` | Model evaluation: candidate race, per-head held-out scores, artifact hash |
| POST | `/v1/outlook` | Valley-wide outlook from the surrogate (+ candidate-disagreement uncertainty) |
| POST | `/v1/outlook/trace` | Live internals for one setting + one-lever response curves |
| POST | `/v1/simulate` | One point scenario on the road network |
| POST | `/v1/impact/places` | Designed storm impacts on every reference place |
| POST | `/v1/stress` | Stress test: ensemble, Wilson intervals, Sobol, PRCC, GEV, reliability, fragility, matrix |
| POST | `/v1/scenarios` | Run and record a reproducible scenario (canonical `scn-` id) |
| GET | `/v1/scenarios`, `/v1/scenarios/{id}` | List / fetch recorded scenarios |
| POST | `/v1/scenarios/compare` | Deltas between two storms on every reported outlook head |

Legacy unversioned paths (`/health`, `/meta`, `/hubs`, `/forecast`, `/situation`,
`/terrain-grid`, `/surrogate`, `/surrogate/trace`, `/outlook`, `/simulate`,
`/stress`) remain as aliases returning the same payloads including `contract`.

**Caching and monitoring.** Deterministic Core responses are held in a small
in-process TTL/LRU cache (96 entries, 300 s); a repeat call has
`contract.cached = true` and avoids recomputation. Every response carries
`X-Kangri-Core`, `X-Request-Id` and `Server-Timing` headers and requests are
logged. Scenario records live in the running instance only (Vercel Functions
have no persistent storage): re-posting the same spec reproduces the same id
and outputs. If Core is unreachable, both front ends show an explicit error or
their last-cached payload labelled as cached — never a fabricated prediction.

### Tests

```bash
cd backend
python -m unittest discover -s tests -p "test_core.py"
```

12 tests (~24 s): envelope on every endpoint, catalogue completeness, hidden
head never appears, legacy-vs-v1 parity, cache hit, stress statistical
consistency (ordered quantiles, Wilson intervals, Sobol bounds, GEV return
levels, reliability β = −Φ⁻¹(p_fail), design point, fragility/matrix shapes),
seed reproducibility, wider box → larger spread, cross-application consistency
(KangriNAV default depth == KangriLAB outlook fresh snow; situation == direct
`/simulate`; LAB impact == direct `/simulate`; model race 0.881 vs 0.792),
reproducible/comparable scenarios and clean error handling.

## Endpoints (legacy aliases)

| Method | Path        | Purpose                                                        |
|--------|-------------|----------------------------------------------------------------|
| GET    | `/health`   | Liveness probe, returns `{"status": "ok"}`.                    |
| GET    | `/meta`     | Study area, graph/terrain/model metadata, Storm Lab slider specs, mapped hubs. |
| GET    | `/hubs`     | Mapped health facilities and police posts (unverified OSM records). |
| POST   | `/simulate` | One scenario for a clicked point.                              |
| GET    | `/docs`     | Interactive OpenAPI documentation.                             |

### `POST /simulate`

```json
{ "lat": 34.04897, "lng": 74.39212, "snowfall_cm": 25, "has_chains": false }
```

All fields except `lat` and `lng` are optional. `snowfall_cm` omitted means "use the
Storm Lab surrogate's forecast fresh-snow prediction". Optional extras:
`is_snowing` (bool) and `storm_params` with any of `precip_multiplier`,
`temperature_offset_c`, `humidity_offset_pct`, `duration_multiplier`,
`orographic_gradient_pct_per_km`. Points more than 0.02° outside the study
bounding box return **422** with a message.

The response includes `baseline_eta_min`, `snow_eta_min`, `delay_min`,
`delay_multiplier`, `nearest_hub` (name, type, coordinates, OSM id),
`route_coords` (list of `[lat, lng]` from the hub to the point), `citizen_impact`
(risk level, road status, blockage warnings, safety advice), `off_road_rescue`
and `off_road_details` for points beyond 1,500 m of a drivable road, plus
`conditions`, `valley_context` (Storm Lab surrogate) and `disclaimer`.

## What is real and what is assumed

* **Network, hubs, terrain:** OpenStreetMap via Overpass (Gulmarg bbox
  `74.22, 33.93, 74.54, 34.26`) and Copernicus DEM GLO-30, both fetched live on
  2026-12-16 and exported by `build_artifacts.py`. Every mapped facility is an
  unverified OSM record. No fire station or Ski Patrol base is mapped here.
* **Drivable network:** GEOFF's routable core minus track-class edges at or above
  2,700 m mean elevation. This excludes the mapped summer tracks up Apharwat /
  Kongdori / Mary Shoulder from vehicle routing; clicks beyond 1,500 m of the
  drivable network are treated as off-road and get a foot approach from the
  nearest road head over mapped tracks (3 km/h), not a vehicle route.
* **Road slowdown and closures:** GEOFF's deterministic snow-depth thresholds per
  road class (`unclassified`/`residential` 15 cm, `tertiary` 20 cm, `secondary`
  25 cm, `primary` 35 cm, `trunk` 40 cm, `track` 10 cm, `service` 12 cm) and
  winter speed factors. These are planning assumptions, not published road-authority
  criteria, and no avalanche probability is computed.
* **Snow-chains toggle:** a hypothetical scenario lever. It only reopens low-class
  roads that the base rule closes, when the depth is below 1.5× their threshold,
  at an assumed 0.45× speed factor. It is not fitted or validated.
* **Machine learning:** the Storm Lab surrogate (gradient boosting fitted to 131
  full GEOFF runs for the cached 7-day forecast; mean held-out R² 0.88, worst
  meaningful target 0.84). It powers `valley_context` and the default snowfall.
* **No network access at runtime.** Travel times are free-flow model estimates.

## Run locally

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 7860
```

The artifacts in `artifacts/` are pre-built; `build_artifacts.py` is not needed to
run or deploy, only to regenerate them from the parent POLARIS repository.

## Deploy on Vercel

This folder is a self-contained Vercel project root. Vercel detects FastAPI from
`requirements.txt`, loads the ASGI app exported as `app` in `main.py`, installs the
pinned dependencies on Python 3.12 (`.python-version`), and bundles `artifacts/`
with the function (Vercel includes all project files by default; the uncompressed
bundle is well under the 500 MB limit). No rewrites or `api/` directory are
needed — FastAPI matches every route itself.

* `vercel.json` — raises `maxDuration` for `main.py` to 60 s (engine cold start is
  a few seconds; an idle instance reloads `artifacts/` on the next request).
* `.python-version` — pins Python 3.12 (Vercel's default) so the pinned scientific
  wheels resolve.
* `.vercelignore` — keeps caches and the CLI link folder out of the upload.

```bash
cd backend
vercel link --yes --project gulmarg-api
vercel deploy --prod --yes          # -> https://gulmarg-api.vercel.app
```

The engine reads `artifacts/` relative to `engine.py`
(`Path(__file__).resolve().parent / "artifacts"`), so keep that folder next to the
Python files in any deployment. CORS is `*`, so the separately hosted frontend
(`frontend/` on Vercel, with `VITE_API_URL=https://gulmarg-api.vercel.app` set at
build time) can call the API from any origin. A push to GitHub does not
auto-redeploy unless the Vercel project is connected to the repository; otherwise
redeploy with the CLI command above.
