# 04 — Dataset inventory and retrieval record (Gulmarg)

**Date:** 2026-12-16
**Step:** 3 of the §17 order ([02_migration_report.md](02_migration_report.md) §5).
**Companion:** [03_gulmarg_research.md](03_gulmarg_research.md) (why these datasets, what they mean).
**Rule applied throughout:** real fetches only; no synthetic, interpolated or
"plausible" data is written into a dataset file. Where a dataset does not exist it
is listed in §6 as **not acquired**, not filled in.

---

## 1. Summary — what is on disk

All Gulmarg-area data live under `datasets/gulmarg/cache/` (area-scoped by the
migration, see `geoff_config.area_cache_dir`). Files were produced on 2026-12-16
between 05:25 and 05:44 UTC.

| # | File | Bytes | SHA-256 (first 16) | Kind | Origin | Retrieved / produced (UTC) |
|---|---|---|---|---|---|---|
| D1 | `terrain_gulmarg_cop-dem-glo-30_900.npz` | 2,814,159 | `5bb846a6990f639f` | Observed (DEM) | Copernicus DEM GLO-30 via MPC STAC | 2026-12-16 05:25:24 |
| D2 | `infrastructure_gulmarg.json` | 3,993,934 | `94e2398716d0c5d2` | Observed (mapped) | OpenStreetMap via Overpass (+ supplement probe) | 2026-12-16 05:25:45 (supplement 05:34:00) |
| D3 | `forecast_328df3b508e0c6f5.json` | 24,899 | `bd6ed89f76d1fa5d` | Forecast | Open-Meteo forecast API | cached 2026-12-16 05:41:06 |
| D4 | `storm_lab_surrogate_gulmarg_7ed4f21491c7b52e.pkl` | 3,789,486 | `5d01f9079c0749cd` | Derived (model) | fitted by `geoff/scenarios/lab.py` to 131 GEOFF runs on D1–D3 | 2026-12-16 05:44:04 |
| | **Total `datasets/gulmarg/cache/`** | **10,622,478** (10.13 MB) | | | | |

Derived export shipped with the simulator (`backend/artifacts/`) — a deterministic
export of D1–D4 for the standalone FastAPI service (hashes are of the copies on
disk after the build):

| # | File | Bytes | SHA-256 (first 16) | Content |
|---|---|---|---|---|
| A1 | `graph_data.npz` | 2,242,760 | `a47dd60660c8b42a` | routable road-graph arrays (edges, weights, geometry indices) |
| A2 | `graph_meta.pkl` | 835,062 | `e1da6bb7471be5a8` | graph node/edge metadata |
| A3 | `meta.json` | 9,785 | `f1965fff97366865` | study area, graph stats, hub list, model quality, Storm Lab specs |
| A4 | `surrogate.joblib` | 1,256,072 | `303ea7912e3cfe47` | the D4 surrogate re-serialised for the API |
| A5 | `terrain.npz` | 5,821,757 | `f6b8590af8af273f` | terrain grid for the map cross-section |
| | **Total `backend/artifacts/`** | **10,165,436** (9.7 MB) | | |

Unchanged: `datasets/manali/cache/` (18 files, 23.2 MB) — the Manali secondary
site is untouched. `datasets/shared/cache/` was created by the config helper but
is empty in git (area-neutral GHCN / budget files remain in the Manali cache).

---

## 2. How the files are labelled

Every response or layer derived from these datasets carries one of four states:
**observed** (D1, D2 — with D2 meaning *mapped, unverified*), **forecast** (D3),
**derived** (D4, the road graph and all travel times), **hypothetical/scenario**
(Storm Lab sliders, chains toggle, peak-tourism demand). This inventory records
which state each file is.

---

## 3. Dataset detail

### 3.1 D1 — Copernicus DEM GLO-30 terrain (`terrain_gulmarg_cop-dem-glo-30_900.npz`)

| Property | Value | Check |
|---|---|---|
| Source | Copernicus DEM GLO-30 COG tiles via the MPC STAC API (collection `cop-dem-glo-30`) | `collection` field = `cop-dem-glo-30` |
| Tiles | `Copernicus_DSM_COG_10_N33_00_E074_00_DEM`, `Copernicus_DSM_COG_10_N34_00_E074_00_DEM` | `n_tiles` = 2 |
| Native resolution | 30.92 m (1 arc-second) | `native_res` |
| Working grid | 928 rows × 900 columns, ≈ 39.6 m effective sampling (`grid_resolution_m` 500 m for model grid) | `meta` field `effective_sampling_m` = 39.6 |
| Bounding box | 74.22° E, 33.93° N, 74.54° E, 34.26° N | equals `STUDY_AREAS["gulmarg"].bbox` |
| Elevation range | **1,516.5 m → 4,326.2 m** (float32, no voids reported) | computed from `elevation` array |
| Coverage before fill | 1.0 | `meta.coverage_before_fill` = 1.0 |
| Fetch time | 26.6 s | `meta.fetch_seconds` |
| Licence / attribution | Copernicus DEM, © DLR e.V. / Airbus — free and open under the Copernicus DEM licence; attribution required | keep attribution on any map showing it |

Quality notes: elevation min/max are consistent with the documented study box
(Baramulla valley floor → Apharwat ridge; see 03 §3). No voids to interpolate.
The DEM is a surface model (includes vegetation/buildings); it is used for
terrain and slope, not for engineering heights.

### 3.2 D2 — OpenStreetMap extract (`infrastructure_gulmarg.json`)

| Property | Value |
|---|---|
| Source | Overpass API (`https://overpass-api.de/api/interpreter`); read-only supplement probe for `healthcare=*` / police ways, merged 2026-12-16 05:34 UTC |
| Retrieved | 2026-12-16 05:25:45 UTC |
| Bounding box | `[74.22, 33.93, 74.54, 34.26]` |
| Features | **1,859** records |
| Attribution / licence | © OpenStreetMap contributors, ODbL 1.0 |
| Operational status field | every record carries `operational_status: "unverified"` |

Counts by layer (`counts` field, matches the per-record scan):

| Layer | Count | Layer | Count |
|---|---|---|---|
| road | 1,578 | hospital | 9 |
| river | 114 | accommodation | 29 |
| settlement | 52 | peak (mountain) | 18 |
| clinic | 36 | mountain_pass | 10 |
| power | 6 | police | 4 |
| doctors | 2 | pharmacy | 1 |

Roads by `highway` class: `unclassified` 553, `residential` 445, `track` 365,
`tertiary` 124, `trunk` 62, `primary` 16, `secondary` 7, `primary_link` 3,
`trunk_link` 3 (= 1,578). Settlements: 1 city, 3 towns, 45 villages, 3 hamlets.

Health / police features inside the resort and along the corridor (from the
records; names as tagged in OSM):

| Tag | Name (OSM) | lat, lon |
|---|---|---|
| hospital (centre) | **PHC GULMARG** | 34.04955, 74.39569 |
| police | **Gulmarg Police** | 34.04857, 74.38587 |
| centre | **CHC TANGMARG** | 34.06394, 74.42697 |
| hospital | Sub District Hospital (Tangmarg) | 34.06323, 74.42656 |
| centre | PHC BABA RESHI | 34.07793, 74.39473 |
| centre | PHC KUNZAR | 34.08439, 74.50092 |
| centre | PHC HARIWATNOO | 34.08732, 74.45000 |
| police (unnamed) | — | 34.04877, 74.39760 · 34.05317, 74.39915 · 34.08515, 74.50522 |

Remaining health records are in Baramulla town / Magam / Pattan (9 hospitals
total, 36 clinics/centres, 2 doctors, 1 pharmacy in the box).

**Coverage gaps recorded in the extract — none of the following was found in
OSM inside the box:**
* aerialway / gondola / chairlift geometry (the Gondola is documented in 03 §6.4
  but has **no mapped line or stations** in the extract);
* helipad / landing site;
* fire station;
* Ski Patrol base, Gulmarg Avalanche Centre, Army camp / rescue team;
* ambulance station.

This is why the map shows "not mapped" for those functions. Records tagged with
a name are still **unverified**: a marker means OSM records a feature there, not
that it is open, staffed or equipped.

### 3.3 D3 — Open-Meteo operational forecast snapshot (`forecast_328df3b508e0c6f5.json`)

| Property | Value |
|---|---|
| Endpoint | Open-Meteo forecast API (hourly, multi-day) |
| Request (`_geoff_request`) | lat 34.0536, lon 74.3819, **elevation_m 2,650**, `forecast_days=7`, `past_days=2`, timezone UTC, wind in m/s |
| Model grid point returned | lat 34.0598, lon 74.3625, elevation 2,650 m (`payload.elevation`) |
| Hourly records | **216** (2026-12-14 00:00 → 2026-12-22 23:00 UTC) |
| Variables | temperature_2m, relative_humidity_2m, dew_point_2m, precipitation, rain, showers, snowfall, snow_depth, surface_pressure, pressure_msl, cloud_cover, wind_speed_10m, wind_gusts_10m, wind_direction_10m, freezing_level_height, weather_code |
| Cached | 2026-12-16 05:41:06 UTC (request `generationtime_ms` 0.32) |
| First/last temperature in window | −12.4 °C → −10.1 °C |
| Fresh snow in the window | 0.0 cm in the first 24 h; **33.04 cm total** over the window |
| Max modelled snow depth | 0.60 m |
| Licence / attribution | Open-Meteo — CC BY 4.0, attribution required; free tier is for non-commercial use |

Quality notes: this is a **forecast snapshot**, valid only for the moment it was
cached; the engine must not present it as climatology. It is the forecast the D4
surrogate was fitted on (fallback default snowfall "forecast as issued"). For
the replay / hindcast validation (step 5 of §17) the **ERA5 archive** endpoint of
Open-Meteo still has to be fetched for the study box — it is not in this
inventory.

### 3.4 D4 — Storm Lab surrogate (`storm_lab_surrogate_gulmarg_7ed4f21491c7b52e.pkl`)

| Property | Value |
|---|---|
| Kind | **Derived** — fitted model, not an observation |
| Family | gradient boosting (`family: "gradient boosting"`, schema 2) |
| Training samples | **131** full GEOFF Storm Lab runs over the cached forecast window (D3) at the area's reference elevation |
| Fit time | 49.6 s |
| Trained at | 2026-12-16 05:44:04 UTC |
| Fingerprint | `7ed4f21491c7b52e` (in filename) |
| Targets (8) | `loading_snow_cm`, `valley_snow_cm`, `valley_rain_mm`, `median_effective_min`, `p90_effective_min`, `n_over_2h`, `n_over_4h`, `n_losing_access` |
| Accuracy | mean held-out R² **0.881**; worst target `n_over_2h` R² 0.844 |
| Per-target R² (reported subset) | loading_snow 0.901 · valley_snow 0.944 · valley_rain 0.863 · median_effective 0.906 |
| Per-target MAE (reported) | loading 3.41 cm · valley_snow 6.37 cm · valley_rain 4.44 mm · median_effective 4.42 min |
| Licence | own derived work (fitted to D3, delivered with this repository) |

**Limits to state wherever the surrogate is shown:** it is an emulator of GEOFF
for one 7-day forecast window, not a trained hazard model; outside the sampled
slider ranges it extrapolates poorly (the service exposes `bounds`); it says
nothing about avalanche probability or road-authority decisions.

---

## 4. Retrieval log (what was actually requested)

| Step | Request | Result |
|---|---|---|
| 1 | STAC search + asset download for the study box, collection `cop-dem-glo-30` | 2 COG tiles; resampled to 928×900; 26.6 s |
| 2 | Overpass query (roads, settlements, peaks, passes, accommodation, health, police, waterways, power) for `74.22,33.93,74.54,34.26` | 1,859 features; primary mirror `overpass-api.de` |
| 3 | Overpass supplement probe (`healthcare=*`, police ways) same box | merged into D2 at 05:34:00 UTC |
| 4 | Open-Meteo forecast, 9-day window (2 past + 7 forecast), hourly, at 2,650 m | 216 hourly records cached |
| 5 | Storm Lab surrogate training (local CPU, 131 GEOFF runs) | D4, 49.6 s |
| 6 | `backend/build_artifacts.py` | A1–A5 exported; 10,165,436 bytes |

No API keys or paid tiers were used. No data was hand-edited after download.
The request budget helper (`geoff/sources/budget.py`) was not exceeded for the
above (single-digit requests per source).

---

## 5. Verification performed

| Check | Result |
|---|---|
| Re-read every cache file in Python | terrain `.npz` loads; forecast JSON parses; OSM JSON parses; surrogate unpickles to `SurrogateModel` |
| Terrain bbox equals config bbox | yes `[74.22, 33.93, 74.54, 34.26]` |
| Elevation range consistent with documented geography | 1,516.5–4,326.2 m; 03 §3 agrees |
| OSM `counts` dict equals recomputed layer tally | 1,859 = 1,859 |
| Surrogate metadata | 131 samples, mean R² 0.881, worst R² 0.844, fingerprint matches filename |
| Local engine parity, local backend vs deployed Vercel backend | 5/5 identical responses (Gulmarg Market 25 cm; Gondola Phase 1 clear; Apharwat 40 cm; Gulmarg Market default/surrogate; Tangmarg chains + storm params) |
| `python -m pytest tests_geoff/ -q` | **225 passed** in 12.1 s |
| `python -m pytest tests/ -q` | **173 passed**, 6 warnings in 136.5 s (POLARIS suite untouched) |
| Manali snapshot | unchanged; `datasets/manali/cache` not written by any step above |

SHA-256 values in §1 were computed from the files on disk on 2026-12-16; they are
the reference values for future re-checks.

---

## 6. Not acquired — registered gaps

These are things the directive's later modules will ask for. Each is **absent on
purpose** (not located / no open dataset) and must not be replaced by invented
data; later modules must say "no data" or use stated assumptions until a source
is obtained.

| Gap | Why it matters | Status / what exists instead |
|---|---|---|
| IMD daily station series (Gulmarg 42026) | real snow-depth / temperature history | only the public monthly extremes page (03 [S16]); usable as citation, not as a series |
| ERA5 reanalysis for the box | replay & forecast validation (step 5) | available via Open-Meteo archive API; **not fetched for Gulmarg yet** |
| GHCN station analysis near Gulmarg | station-inventory evidence, replaces the Rohtang analysis | global GHCN inventory tool exists in `geoff/sources/stations.py`; no Gulmarg analysis run yet |
| Gulmarg Avalanche Centre advisories | event record for replay / avalanche timeline | public HTML archive [S21]; no API, not archived |
| JKDMA avalanche warnings for Baramulla/Gulmarg | event record | press reports only [S30][S32]; not a dataset |
| Road closure / clearance log (Tangmarg–Gulmarg) | observed closure history | none located; restrictions documented only as advisory wording [S23–S25] |
| Traffic counts / parking capacity / vehicle volumes | traffic module (§12 of directive) | **no open dataset located**; must be assumption-based and labelled |
| Hotel / bed register and occupancy time series | peak-tourism demand inputs | press snapshots only: ≈ 2,300 beds, 100% occupancy 31 Dec 2025 [S49]; 15,000 Gondola riders over two days [S31] |
| Seasonal resident / worker population | exposure layer | Census 2011: 1,965 residents, 77 households, 8.1 km² [S11]; not current |
| Gridded population (e.g. WorldPop) | exposure layer alternative | not fetched; do not assume it is available |
| Fire station / fire-service resources | emergency simulation | none mapped in box; no official source located |
| Ambulance locations / counts | emergency simulation | none located; 108/112 numbers only [S41][S12] |
| Helipad coordinates / helicopter availability | helicopter feasibility (§11) | none mapped in box; no official location found; press confirms helicopters have been used in rescue [S43][S46] |
| Ski Patrol / GAC / Army rescue team base locations | dispatch units | actors documented [S20][S42–S45], locations not mapped |
| Gulmarg historical event catalogue | `HISTORICAL_EVENTS` for replay | only the events in 03 §7; Manali events remain in config; Gulmarg events **not yet added** |

---

## 7. Reproducing / refreshing

```powershell
# from the repository root
python -c "import geoff_config as g; print(g.area_cache_dir('gulmarg'))"
# rebuild the standalone backend export from the cache (writes backend/artifacts/)
python backend/build_artifacts.py
# tests
python -m pytest tests_geoff/ -q
python -m pytest tests/ -q
```

Caveats: refreshing D3 (forecast) or D4 (surrogate) is **not** a drop-in cache
clear — the surrogate is tied to the forecast fingerprint in its filename
(`…_7ed4f21491c7b52e.pkl`) and must be refitted when the forecast changes. A new
fetch therefore produces new files rather than silently overwriting the ones
this note records. Any refresh should update §1 (sizes, hashes, dates) and be
committed together with the changed cache files.
