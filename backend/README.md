---
title: Gulmarg Winter Emergency Response API
emoji: 🏔️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Gulmarg Winter Emergency Response — backend (Kangri Core)

FastAPI service backing the Gulmarg (Baramulla, Jammu & Kashmir) winter emergency
response demonstrator. It runs either as a **Vercel Function** (live at
<https://kangrinav-api.vercel.app>) or on **Hugging Face Spaces** with the Docker
SDK (the app listens on port **7860**).

## Kangri Core: one engine, three front doors, two audiences

This service is **Kangri Core**, the single shared scientific engine behind three
independently deployed front ends:

* **KangriLAB** (`kangrilab.vercel.app`) — research: storm design, the full
  road-network outlook and the surrogate beside it, the stress bench, validation
  and uncertainty, geographical impact, reproducible scenarios.
* **KangriNAV phone app** (`kangrinav.vercel.app`) — citizens: forecast,
  situation, point simulations, routes, care options, valley outlook.
* **KangriNAV digital twin** (`kangrinav-twin.vercel.app`) — the same citizen
  data on a map-first dashboard, with a research-only Snow Lab.

Both audiences share one engine loaded from `artifacts/` through the
`kangri_core/` package (`weather`, `snow`, `network_model`, `geospatial`,
`impact`, `evaluation`, `validation`, `scenarios`, `policy`). Nothing is
recomputed in a frontend and in the backend twice, and the HTTP layer
(`main.py`) does only validation, audience gating, error mapping and logging.
"They share the intelligence, not the interface."

### Two layers of computation (stated plainly)

| Layer | What it is | Where it appears |
|-------|-----------|------------------|
| **Full road-network model** (`network_model.py`, method `road_network`) | The cached forecast, modified by the storm levers, is downscaled and turned into fresh snow, then multi-source Dijkstra runs from every mapped clinic and hospital over the drivable OSM road graph to all **52 mapped settlements** (42 facility nodes). A fixed graph calculation — **not AI**. | Primary `POST /v1/outlook`, `GET /v1/situation`, the snow depth used by `POST /v1/simulate` and `POST /v1/impact/places`, the LAB headline and sweep. |
| **Fitted surrogate emulator** (`stormlab-gb-131runs-71911210`) | Gradient-boosted trees fitted to 131 full road-network runs; a real neural network (MLP) is the second candidate (held-out R² 0.792 vs 0.881). | Reported beside the outlook as a labelled comparison (`surrogate`, `comparison`), the live trace/internals, response curves and the stress bench. Shown as an explicit `surrogate_fallback` (with `fallback: {used: true, label}`) **only** if the road-network run is unavailable. The MLP is never the outlook or selected surrogate. |

Every road-network outlook carries `method`, `method_label`, `model`
(`primary_method`, `primary_model: kangrinav-graph-conditions`, surrogate family
facts), `road_classes` and per-settlement `places`. Surrogate output is never
presented as the full road-network simulation: the fallback path is labelled in
the payload and in both apps.

### `contract` block on every result

See `GET /v1/contracts` for the machine-readable catalogue.

| Field | Meaning |
|-------|---------|
| `schema`, `core_version` | contract id (`kangri-core/1.0`) and Core release |
| `model_version` | hash-derived id of the loaded model artifacts (e.g. `stormlab-gb-131runs-71911210`) |
| `kind`, `source`, `source_label` | endpoint family and epistemic class: `forecast`, `dataset`, `observed`, `simulation`, `model_fit`, `model_internals`, `registry` |
| `generated_at_utc`, `artifact_generated_at_utc` | when the result was computed / when the bundled artifacts were built |
| `coverage` | geographical / domain coverage (52 mapped settlements, 45 mapped health facilities, mapped road edges) |
| `basis`, `hypothetical` | what the numbers describe: `forecast_as_issued`, `forecast_depth`, `road_network_fresh_snow`, `surrogate_fresh_snow`, `user_what_if` |
| `assumptions` | honesty labels that travel with the result (same text both apps show) |
| `uncertainty` | where available: candidate model-form spread, held-out scores, sampling intervals |
| `execution` | execution metadata, see below |
| `cached`, `forecast`, `model` | cache hit flag, forecast-snapshot provenance, selected family + candidates |
| `audience` | `research` or `citizen` (stamped by the policy layer) |

### Execution metadata (every payload)

`contract.execution` makes it explicit what the server actually did for that
request:

| Field | Meaning |
|-------|---------|
| `execution_id` | id of the computation that produced the payload (stable across cache hits) |
| `status` | `ok` / degraded status |
| `mode` | what produced it: `road_network_valley`, `surrogate_fallback_valley`, `road_network_point`, `surrogate_fallback_point`, `road_network_point_what_if_depth`, `surrogate_trace`, `surrogate_stress_recomputed`, `model_card`, `surrogate_structure`, `validation_report_baked`, `forecast_snapshot`, `road_network_impact_places`, `surrogate_fallback_impact_places` |
| `computed` | `true` only when this request triggered the real computation |
| `cached` | `true` on a cache hit (`served_at_utc` added) |
| `inputs_key` | sha256[:12] of the canonical inputs |
| `computed_at_utc`, `elapsed_ms` | when and how long the computation took |
| `retrieval` | on scenario reads: `instance_memory`, `durable_store`, or `recomputed_from_id` |

A scenario payload recomputed on a fresh request reports `computed: true` with
the real elapsed time — the Blizzard preset never claims `reRun:false`.

### Audience policy (research vs citizen)

`kangri_core/policy.py` enforces the boundary in the service rather than by
front-end convention:

* A request is **research** only if it sends `X-Kangri-Audience: research`
  **and** its `Origin` (when present) is a known research front end
  (`kangrilab.vercel.app`, `kangrinav-twin.vercel.app`, …; extend with
  `KANGRI_RESEARCH_ORIGINS`) or a local development origin. Citizen origins are
  always citizen. No header / unknown origin → **citizen**.
* Research-only endpoints (`/v1/model`, `/v1/validation`, `/v1/surrogate`,
  `/v1/surrogate/structure`, `/v1/outlook`, `/v1/outlook/trace`, `/v1/surrogate/trace`,
  `/v1/stress`, `/v1/impact/places`, `/v1/scenarios*`) return **403** to a
  citizen caller.
* Research-only keys (`RESEARCH_ONLY_KEYS`: storm params, candidates, Sobol,
  PRCC, GEV, comparison, …) are stripped from shared payloads before a citizen
  response leaves Core.
* `POST /v1/simulate` rejects `storm_params` from a non-research caller.
* Every response echoes the resolved audience in `X-Kangri-Audience`
  (CORS-exposed), and `/v1/contracts` lists the audience of every endpoint.

This is a routing discipline plus contract separation, not a secret: a static
front end cannot keep a key, so the gate guarantees that the citizen app has no
path to research controls and that the two apps receive appropriately shaped
payloads from the same engine.

The permanent hidden target (`n_over_4h`, constant in the fitted model) is
stripped from every payload by `_prune_hidden` (and `scenarios._prune_hidden`)
before it leaves Core — it never appears in the API or the UI.

### Versioned endpoints (`/v1`)

| Method | Path | Audience | Purpose |
|--------|------|----------|---------|
| GET | `/v1/health` | both | Liveness, core + model version, uptime, cache stats |
| GET | `/v1/contracts` | both | Schema id, envelope, modules, endpoint catalogue with audience |
| GET | `/v1/meta` | both | Study area, graph, terrain, hubs, Storm Lab specs |
| GET | `/v1/forecast` | both | Live Open-Meteo forecast when reachable (labelled cached snapshot fallback), snowline, regional METAR cross-check (forecast, not observed) |
| GET | `/v1/situation` | both | Current forecast as issued through the road model + full road-network valley outlook |
| GET | `/v1/terrain-grid` | both | Downsampled DEM grid for the elevation-gated overlay |
| GET | `/v1/geo/terrain?lat&lng` | both | Point terrain: elevation, slope, distance to forecast snowline |
| GET | `/v1/hubs` | both | Mapped health facilities and police posts (OSM community records checked against OSM) + mapped Ski Patrol/fire responder records (informational, not routed) |
| GET | `/v1/surrogate`, `/v1/surrogate/structure` | research | Fitted surrogate structure (trees or MLP weights) |
| GET | `/v1/model` | research | Model evaluation: candidate race, per-head held-out scores, artifact hash |
| GET | `/v1/validation` | research | Cross-validation against baselines (constant, ridge, MLP, boosted), empirical 80% error intervals, error by snow-load stratum, observational-validation status, uncertainty taxonomy, limitations |
| POST | `/v1/outlook` | research | Valley-wide outlook: **full road-network run** with the surrogate as a labelled comparison (or labelled fallback) |
| POST | `/v1/outlook/trace` | research | Surrogate internals for one setting + one-lever response curves |
| POST | `/v1/simulate` | both | One point scenario on the road network (depth from the full-network outlook unless a what-if `snowfall_cm` is supplied) |
| POST | `/v1/impact/places` | research | Designed storm impacts on every reference place (depth from the full-network outlook) |
| POST | `/v1/stress` | research | Stress test on the fitted surrogate: ensemble, Wilson intervals, Sobol, PRCC, GEV, reliability, fragility, matrix |
| POST | `/v1/scenarios` | research | Run and record a reproducible scenario (self-describing `scn-` id) |
| GET | `/v1/scenarios`, `/v1/scenarios/{id}` | research | List / fetch recorded scenarios (memory → durable store → rebuild from id) |
| POST | `/v1/scenarios/compare` | research | Deltas between two storms on every reported outlook head |

Legacy unversioned paths (`/health`, `/meta`, `/hubs`, `/forecast`, `/situation`,
`/terrain-grid`, `/surrogate`, `/surrogate/structure`, `/surrogate/trace`,
`/outlook`, `/outlook/trace`, `/simulate`, `/stress`) remain as aliases returning
the same payloads including `contract`.

### Caching and monitoring

Deterministic Core responses are held in a small in-process TTL/LRU cache (96
entries, 300 s). Each cache entry is keyed by the canonical inputs (including
the chains flag where relevant); a repeat call has `contract.cached = true`,
`contract.execution.cached = true`, `computed = false` and the same
`execution_id`. Every response carries `X-Kangri-Core`, `X-Kangri-Audience`,
`X-Request-Id` and `Server-Timing` headers and requests are logged. If Core is
unreachable, the front ends show an explicit error or their last-cached payload
labelled as cached — never a fabricated prediction.

### Scenario persistence

Scenario ids are self-describing: `scn-` + base64url(zlib(canonical spec JSON)).
The same storm always returns the same id and identical outputs.

* `create` → `persistence: {backend, durable, retrieval: "computed", storage}`.
* `get` resolves in order: this instance's memory (`retrieval:
  "instance_memory"`) → the optional durable store (`"durable_store"`) → rebuild
  from the id alone (`"recomputed_from_id"`, note: *recomputation, not persistent
  storage*; a custom name and original time are unrecoverable). A cold serverless
  instance therefore still serves a scenario by id — and says that it
  recomputed it.
* **Durable store (opt-in):** an Upstash / Vercel-KV compatible REST store
  configured with `KANGRI_STORE_URL` + `KANGRI_STORE_TOKEN` (or the standard
  `KV_REST_API_URL` / `KV_REST_API_TOKEN`). When configured and healthy,
  records and the list index survive cold starts; on any error it degrades to
  the instance layer and reports `durable: false`.
* Without a durable store, records live in the running instance's memory and
  `GET /v1/scenarios` says so (`persistence.backend: "instance"`).

Measured on the dev machine: Blizzard create (n=200 / n=800) ≈ 2.5–2.7 s,
payload ≈ 30 KB, within the 60 s `maxDuration` in `vercel.json`.

### Validation and model comparison

`artifacts/validation_report.json` is baked by `build_validation.py` from
`artifacts/validation_table.json` (131 runs: 120 Latin-hypercube seed 7 +
baseline + 10 one-lever corners; forecast fingerprint `7ed4f21491c7b52e`).
`GET /v1/validation` serves it (`execution.mode: validation_report_baked`) and
`kangri_core/validation.py` can recompute it (`run_validation`, 5-fold KFold
seed 7). Reported, without rounding up:

* **Out-of-fold comparison** (constant, ridge, MLP(64,32), boosted) on every
  shown target — R², MAE, RMSE, bias, error p10/p50/p90, n — e.g. boosted mean
  R² 0.904 / MAE 5.372, MLP 0.822 / 8.661, ridge 0.714 / 12.458, constant
  −0.005 / 25.324.
* **Empirical 80% residual intervals** and out-of-fold error by snow-load
  stratum.
* **Observational validation: `available: false`, status "not claimed"** — with
  the reason, what would close it and the sources considered. No fabricated
  observations or metrics.
* **Uncertainty taxonomy:** `model_form`, `emulator_residual`, `scenario`
  available; `input_data`, `measurement` not available. Model-form spread is
  candidate disagreement, not a weather confidence interval.

The validation measures **fidelity to the road-network model inside the lever
design box** — not forecast skill and not agreement with observations.

### Snow-depth semantics (preserved across all front doors)

* **KangriNAV default** = the current forecast's lying snow (31 cm at Gulmarg
  town) for the unmodified map and places.
* **Shared LAB/NAV fresh-snow outlook** = full road-network run at default
  levers: **18.51 cm** fresh snow (surrogate comparison 18.53 cm; surrogate
  baseline `n_losing_access` 25.1 vs network 24 — source difference not yet
  investigated, both reported labelled).
* **LAB → NAV hand-off:** the shared depth (`cm`) is the rounded storm
  fresh-snow figure and is labelled as a shared-lab what-if depth in NAV, never
  silently substituted for the forecast measurement.
* **Gulmarg is a place name**; the app is **KangriNAV**.

### Build scripts and artifacts (`backend/`)

| Script | Artifact | Purpose |
|--------|----------|---------|
| `build_artifacts.py` | graph, hubs, terrain, forecast, surrogate (`artifacts/`) | Base data build (OSM + Copernicus DEM + forecast snapshot + fitted surrogate) |
| `build_reference_data.py` | `artifacts/validation_table.json` (131 rows, fingerprint `7ed4f21491c7b52e`), `artifacts/settlements.json` (52 settlements, 45 health facilities, reference elevation 2650 m) | Full road-network reference runs for validation and the graph outlook |
| `build_validation.py` | `artifacts/validation_report.json` | Baked validation report (`source_table_sha256_12`, `baked_at_utc`, `bake_seconds`) |

`kangri_core/network_model.py` (`valley_run`) runs the full model live:
observed baseline 18.51 / 33.49 / 6.15 / 25.09 / 54.47 / 0 / 24 across 52
settlements and 42 facility nodes; payload ≈ 18 KB; ~0.45 s warm (~1.2 s cold)
per run. `kangri_core/forecast_physics/` is the vendored forecast downscaling and
snowfall code used for both the reference table and live runs.

### Tests

```bash
cd backend
python -m unittest discover -s tests -p "test_core.py"
```

23 tests (~57 s): envelope on every endpoint, catalogue completeness, hidden
head never appears (including `/v1/validation` and scenario create), legacy-vs-v1
parity, execution metadata (a fresh lever setting reports `computed: true` with
real elapsed time, the repeat reports a cache hit with the same execution id),
audience policy (research 200 / citizen 403, citizen payloads stripped, citizen
`/v1/simulate` rejects `storm_params`), validation report honest and comparing
baselines, full road-network outlook + labelled fallback, stress statistical
consistency (ordered quantiles, Wilson intervals, Sobol bounds, GEV return
levels, reliability β = −Φ⁻¹(p_fail), design point, fragility/matrix shapes),
seed reproducibility, wider box → larger spread, cross-application consistency
(NAV default depth vs LAB outlook fresh snow; situation == direct `/simulate`;
LAB impact == direct `/simulate`; model race 0.881 vs 0.792), scenario
persistence (memory, durable adapter via fake KV, cold-instance recomputation
from id), reproducible/comparable scenarios and clean error handling.

## Legacy endpoint notes

| Method | Path        | Purpose                                                        |
|--------|-------------|----------------------------------------------------------------|
| GET    | `/health`   | Liveness probe, returns `{"status": "ok"}`.                    |
| GET    | `/meta`     | Study area, graph/terrain/model metadata, Storm Lab slider specs, mapped hubs. |
| GET    | `/hubs`     | Mapped health facilities and police posts (OSM community records checked against OSM) + mapped Ski Patrol/fire responder records (informational, not routed). |
| POST   | `/simulate` | One scenario for a clicked point.                              |
| GET    | `/docs`     | Interactive OpenAPI documentation.                             |

### `POST /simulate`

```json
{ "lat": 34.04897, "lng": 74.39212, "snowfall_cm": 25, "has_chains": false }
```

All fields except `lat` and `lng` are optional. `snowfall_cm` omitted means "use
the fresh snow from the full road-network valley outlook" (labelled
`road_network_fresh_snow`; if that run is unavailable the surrogate estimate is
used and labelled `surrogate_fresh_snow`); an explicit `snowfall_cm` is labelled
`user_what_if` and does not replace the forecast semantics. Optional extras:
`is_snowing` (bool) and `storm_params` (research audience only) with any of
`precip_multiplier`, `temperature_offset_c`, `humidity_offset_pct`,
`duration_multiplier`, `orographic_gradient_pct_per_km`. Points more than 0.02°
outside the study bounding box return **422** with a message.

The response includes `baseline_eta_min`, `snow_eta_min`, `delay_min`,
`delay_multiplier`, `nearest_hub` (name, type, coordinates, OSM id),
`route_coords` (list of `[lat, lng]` from the hub to the point), `citizen_impact`
(risk level, road status, blockage warnings, safety advice), `off_road_rescue`
and `off_road_details` for points beyond 1,500 m of a drivable road, plus
`conditions`, `valley_context` (full road-network outlook, or labelled surrogate
fallback), `depth_source` and `disclaimer`.

## What is real and what is assumed

* **Network, hubs, terrain:** OpenStreetMap via Overpass (Gulmarg bbox
  `74.22, 33.93, 74.54, 34.26`) and Copernicus DEM GLO-30, both fetched live on
  2026-12-16 and exported by `build_artifacts.py`. Every mapped facility is an
  OSM community record, checked against live OSM by `build_osm_verification.py`
  (`artifacts/osm_verification.json`: 49/49 bundled hubs present; OSM base
  2026-12-19T04:49:27Z). Presence confirms only that OSM has the feature, not
  that it is open, staffed or equipped. That script also lists mapped responder
  records: Gulmarg Ski Patrol Office and Ski Patrol Hut inside the study area,
  and five fire stations nearby (nearest: Firestation Pattan, ~19 km). These
  responders are informational only and are not in the routing model or the
  hospital ranking.
* **Weather:** `forecast_public` fetches Open-Meteo live (Open-Meteo forecast
  at Gulmarg town 34.04897, 74.39212, 2,650 m; 15-minute in-process TTL, 4 s
  timeout; `KANGRI_LIVE_WEATHER=0` forces the bundled snapshot). Any failure
  falls back to the bundled snapshot, labelled `source: "snapshot"` with
  `live_error`. A real METAR observation from Srinagar airport (VISR, 1,655 m)
  is attached as a regional cross-check only — never used for Gulmarg snow
  depth or snowline. The valley outlook, surrogate and stress bench remain
  computed on the bundled forecast baseline the surrogate was fitted to; this
  is stated in the payload notes.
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
* **Full road-network model:** `network_model.valley_run` applies the bundled
  forecast baseline moved by the levers, `engine.condition`, and Dijkstra over the
  drivable graph from mapped health facilities to the 52 mapped settlements.
  This is the primary valley outlook, the default `simulate` depth and the
  impact depth.
* **Surrogate emulator (AI):** gradient boosting fitted to 131 full road-network
  runs (mean held-out R² 0.88; MLP second candidate 0.792). It is reported
  beside the outlook as a comparison, powers trace/curves/stress, and is a
  labelled fallback only when the network run is unavailable. It is never used
  to route a point and never presented as the full road-network simulation.
* **Validation:** out-of-fold comparison against constant/ridge/MLP baselines and
  empirical error intervals measure fidelity to the road-network model inside the
  design box. No observational dataset is bundled; observational validation is
  reported as not claimed.
* **Network access at runtime is limited to weather:** the live Open-Meteo
  forecast and the regional METAR cross-check, both optional with labelled
  fallbacks. No live road-closure or traffic feed is connected; travel times
  are free-flow model estimates and delay is modelled, not live traffic.

## Run locally

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 7860
```

The artifacts in `artifacts/` are pre-built; `build_artifacts.py`,
`build_reference_data.py` and `build_validation.py` are only needed to
regenerate them from the parent POLARIS repository.

## Deploy on Vercel

This folder is a self-contained Vercel project root (project `kangrinav-api`).
Vercel detects FastAPI from `requirements.txt`, loads the ASGI app exported as
`app` in `main.py`, installs the pinned dependencies on Python 3.12
(`.python-version`), and bundles `artifacts/` with the function. No rewrites or
`api/` directory are needed — FastAPI matches every route itself.

* `vercel.json` — raises `maxDuration` for `main.py` to 60 s (engine cold start is
  a few seconds; an idle instance reloads `artifacts/` on the next request).
* `.python-version` — pins Python 3.12 (Vercel's default) so the pinned scientific
  wheels resolve.
* `.vercelignore` — keeps caches and the CLI link folder out of the upload.
* Optional environment variables: `KANGRI_STORE_URL`, `KANGRI_STORE_TOKEN`
  (or `KV_REST_API_URL`, `KV_REST_API_TOKEN`) for durable scenario storage;
  `KANGRI_RESEARCH_ORIGINS` (comma-separated) to extend the research origins.

```bash
cd backend
vercel link --yes --project kangrinav-api
vercel deploy --prod --yes          # -> https://kangrinav-api.vercel.app
```

The engine reads `artifacts/` relative to `engine.py`
(`Path(__file__).resolve().parent / "artifacts"`), so keep that folder next to the
Python files in any deployment. CORS is `*` with `X-Kangri-Audience` exposed, so
the separately hosted front ends (`kangrilab/`, `kangrinav-app/`, `frontend/`)
can call the API from any origin. A push to GitHub does not auto-redeploy unless
the Vercel project is connected to the repository; otherwise redeploy with the
CLI command above.
