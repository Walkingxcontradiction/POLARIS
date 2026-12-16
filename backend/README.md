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

## Endpoints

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
