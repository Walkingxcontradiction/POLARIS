# 01 — Codebase audit before the Gulmarg migration

**Date:** 2026-12-16
**Scope:** the whole `POLARIS` tree as it stood at the Manali v1.0.0 baseline.
**Status of this document:** pre-implementation audit. No application code was
changed to produce it. The only actions taken beforehand were the verified
backup and the git baseline described in §2.

---

## 1. What was audited

| Area | Inspected |
|---|---|
| Application entry and navigation | `app.py`, `views/` (8 GEOFF views), `pages/` (10 POLARIS pages) |
| GEOFF configuration | `geoff_config.py` (study areas, events, thresholds, speeds, caches) |
| Data ingestion | `geoff/sources/` (`terrain`, `infrastructure`, `weather`, `metno`, `stations`, `imagery`, `catalogue`, `budget`) |
| Preprocessing / forecasting | `geoff/forecast/` (`downscale`, `phase`, `snowfall`, `hazards`) |
| Terrain analysis and twin | `geoff/twin/` (`terrain_mesh`, `layers`), `geoff_ui/deck3d.py` |
| Scenario simulation and risk | `geoff/scenarios/` (`storm`, `lab`, `risk`) |
| Human-impact chain | `geoff/impact/` (`network`, `accessibility`, `exposure`, `prioritisation`, `timeline`) |
| Historical replay | `geoff/hindcast/replay.py` |
| Intelligence layer | `geoff/intelligence/` (`agent`, `tools`) |
| Orchestration and UI state | `geoff/pipeline.py`, `geoff_ui/state.py`, `geoff_ui/theme.py` |
| Underlying engine | `polaris/` (48 files) and `polaris_ui/` — untouched by the Manali case study |
| Dependencies and config | `requirements.txt`, `pytest.ini`, `.streamlit/config.toml`, `.gitignore` |
| Tests | `tests/` (9 files, 169 tests) and `tests_geoff/` (12 files, 226 tests) |
| Cached Manali data | `datasets/manali/cache/` (23 files, 26.6 MB) |
| Research documents | `research/GEOFF_README.md`, `GEOFF_TECHNICAL.md`, `GEOFF_LIMITATIONS.md`, `GEOFF_DEMONSTRATION.md` |

The tree held **210 files (511.9 MB)** excluding `__pycache__` and
`.pytest_cache`, of which 454 MB is the gitignored POLARIS working cache
(`datasets/cache/`). The Manali implementation proper is 26.6 MB of cached
data plus ~65 000 lines of Python.

Runtime at audit time: Python 3.10.11, Streamlit 1.65.0, deck.gl 9.1.14
(vendored, no CDN), server `http://localhost:8507` (pid 5776 after restart,
health 200).

---

## 2. Preservation of the Manali implementation (done first)

The project was not a git repository. Two independent preservation layers
were created before any edit:

### 2.1 Verified archive backup (outside the project tree)

| Item | Value |
|---|---|
| Archive | `C:\Users\Administrator\Downloads\GEOFF\backups\POLARIS_manali_baseline_20261216_084730.zip` |
| Size | 146.0 MB |
| SHA-256 | `0736267AA5D954C8B904BE077AF9204F16F34F786A5C4E6BCB4F9A69D0365165` |
| File manifest | `...\POLARIS_manali_baseline_20261216_084730.sha256.csv` (hash + size + relative path per file) |
| Contents | every project file except `__pycache__` and `.pytest_cache` (includes `datasets/manali/cache`, `outputs/geoff`, `research/`, all code and tests, and the gitignored POLARIS cache) |
| Verification | archive extracted to a clean temporary directory; every one of the 210 files re-hashed and compared: **source = 210, extracted = 210, mismatched = 0, missing = 0, extra = 0** |

### 2.2 Git baseline (inside the project tree)

- `git init -b manali-baseline`, all 198 non-ignored files committed as
  `16750e6eac001f129cea1803f0acb4ef14f82a65` ("Baseline: Manali implementation of GEOFF v1.0.0 before Gulmarg migration").
- Annotated tag `manali-v1.0-baseline` on that commit.
- Branch `manali-baseline` left untouched; all migration work happens on
  the new branch `gulmarg-migration` (created from the tag).
- The 12 files not tracked by git are exactly those excluded by the existing
  `.gitignore` (`datasets/cache/*`, `models/.gitkeep` rules, `datasets/{raw,interim,processed}/` placeholders). They are covered by the zip archive.

**How to restore the Manali implementation at any time**

```powershell
# option A — git
git checkout manali-v1.0-baseline -- .        # or: git switch manali-baseline

# option B — archive (independent of git)
Expand-Archive 'C:\Users\Administrator\Downloads\GEOFF\backups\POLARIS_manali_baseline_20261216_084730.zip' -DestinationPath <empty-folder>
# then compare with the .sha256.csv manifest
```

---

## 3. Current architecture (as found)

```
app.py                      Streamlit navigation (GEOFF views + POLARIS pages)
views/01..08_*.py           presentation only: dashboard, twin, snowfall, hazards,
                            storm lab, replay, impact, observatory
geoff_ui/state.py           @st.cache_resource wrappers around the pipeline
geoff_ui/deck3d.py          inlined deck.gl 9.1.14 3D terrain twin (iframe)
geoff_ui/theme.py           dark visual system, provenance chips, caveats
        │
geoff/pipeline.py           build_context(area_key, forecast_days, valley_elevation_m, …)
        │  12 stages, partial failure by design:
        │  terrain → infrastructure → twin_layers → forecast → snowfall → hazards
        │  → road_network → accessibility → exposure → prioritisation
        │  → scenarios (optional) → validation (optional) → source_status
        │
geoff/sources/              DEM (Copernicus GLO-30 via MPC STAC), OSM Overpass,
                            Open-Meteo forecast + ERA5 archive, met.no fallback,
                            NOAA GHCN stations, Esri imagery mosaics, source catalogue
geoff/forecast/             downscaling, precipitation phase (Jennings 2018),
                            snowfall + SLR + uncertainty, hazards + avalanche triage
geoff/impact/               routable road graph, TTES, exposure, prioritisation, closure timeline
geoff/scenarios/            preset storms, Storm Lab + surrogate, spatial storm risk
geoff/hindcast/             ERA5 event replay and skill metrics
geoff/intelligence/         deterministic GEoff routing over tool results
geoff_config.py             StudyArea(s), HistoricalEvent(s), constants, paths
polaris/                    preserved POLARIS research engine (untouched)
```

**Key architectural property to keep:** every scientific computation lives in
`geoff/` or `polaris/` and is testable headless; `views/` and `geoff_ui/`
only render. The Gulmarg migration must not move geography or science into
the views.

---

## 4. Where Manali is currently baked in

Counted by searching `.py` files for `manali|beas|kullu|rohtang|solang|koksar|lahaul|himachal`.
The geographies are of three kinds: (i) **data**, (ii) **defaults/identifiers**,
(iii) **prose**.

### 4.1 Hard-coded geography that changes behaviour

| # | Location | What is Manali-specific | Effect if not changed |
|---|---|---|---|
| G1 | `geoff_config.py:38-39` | `GEOFF_DATA = ROOT/"datasets"/"manali"`, `GEOFF_CACHE = GEOFF_DATA/"cache"` | Every area writes into the Manali cache: terrain, OSM, weather, imagery, surrogates |
| G2 | `geoff_config.py:100-134` | `STUDY_AREAS` has only `manali`; `DEFAULT_STUDY_AREA = "manali"` | No other area exists; every default resolves to Manali |
| G3 | `geoff_config.py:50-72` | `StudyArea` has **no** `reference_elevation_m` field | See §5 bug: callers fall back to `2000.0` m |
| G4 | `geoff_config.py:165-216` | `HISTORICAL_EVENTS` are four Upper-Beas events/controls | Replay, hindcast validation and the dashboard's replay tile describe Manali only |
| G5 | `geoff/pipeline.py:54-61` | `build_context` defaults `valley_elevation_m=2050.0`, and callers do not pass the area's elevation | Forecast is requested for 2050 m even for a 2 650 m valley; valley band and "valley" closure keyed to 2000 m band |
| G6 | `geoff/sources/weather.py:40` | `_STUDY_DEFAULT = STUDY_AREAS["manali"]` used by `fetch_archive`/`fetch_multi_point` guard defaults | Out-of-area guard checks Manali box for other areas if caller omits `area` |
| G7 | `geoff/sources/weather.py:232,360`; `metno.py:74`; `terrain.py:124`; `infrastructure.py:197`; `imagery.py:140`; `stations.py:139`; `lab.py:788`; `budget.py:117`; `catalogue.py:929` | All caches use the single `gcfg.GEOFF_CACHE` | Mixing of areas in one folder; `_nearest_cache` in weather.py could even serve another area's forecast if coordinates were close to tolerance (only if boxes overlap, but the key space is shared) |
| G8 | `geoff/sources/catalogue.py:121-126, 591, 642, 714, 906` | `_MANALI_BBOX`, probe URLs with `latitude=32.24&longitude=77.19`, `q=Manali`, met.no probe `lat=32.24&lon=77.19&altitude=2050` | Source connectivity probes test Manali coordinates, not the active area |
| G9 | `geoff/sources/stations.py:79-105, 265-345` | `ROHTANG_CREST_LAT = 32.372`; regimes "lahaul"/"beas valley"; gradient analysis across Rohtang; module docstring findings | A Rohtang-specific analysis run against Gulmarg stations would be meaningless (and wrong) |
| G10 | `geoff_ui/deck3d.py:45-85, 188, 345` | `CAMERA_PRESETS` (valley_overview, manali_town, rohtang_corridor, solang_valley, plan_view) with Manali lon/lat; `<title>GEOFF | Manali Digital Twin`, header "Manali Digital Twin · Upper Beas Valley"; comment "seven hospitals within a few hundred metres of Manali" | Camera opens in the wrong place; title mislabels the area |
| G11 | `views/02_twin.py:1,12,116-117,388-390` | `PRESETS`, `CLOSEUPS` ("Manali town", "Solang valley", "Rohtang corridor") and their coordinates | Same as G10 for the close-up selector |
| G12 | `geoff_ui/state.py:20-34, 101-105` | `get_context(area_key=DEFAULT_STUDY_AREA)`; `get_validation(elevation_m=2050.0)` | Area is never exposed to the UI; validation pinned to 2050 m |
| G13 | `views/05_scenarios.py:31`; `geoff/scenarios/risk.py:249-251` | `getattr(ctx["area"], "reference_elevation_m", 2000.0)` | See §5 bug |
| G14 | `geoff/scenarios/lab.py:266,558,688`; `storm.py:238`; `replay.py:115,254`; `views/08_observatory.py` | Default `valley_elevation_m=2000.0`, `elevation_m=2050.0` | Same as G5: valley keying and replay elevation default to Manali numbers |
| G15 | `geoff/twin/layers.py:290` | default `study_bbox` = `DEFAULT_STUDY_AREA.bbox` | If a caller forgets `study_bbox`, geometry is clipped to Manali |
| G16 | `app.py:32,40,79` | page title `GEOFF | Manali`, view title "Manali Digital Twin", sidebar "Manali, Upper Beas Valley" | Shell mislabels the product |
| G17 | `geoff/intelligence/agent.py:104-108` | "GEOFF covers the Manali study area only" | GEoff refuses/answers with the wrong area name |
| G18 | `geoff/sources/terrain.py:318`; `geoff/twin/terrain_mesh.py:240-263`; `geoff/impact/network.py`; comments elsewhere | Comments/narrative only (`Beas valley`, "Manali town, orchards and deodar", "Rohtang approach"). The hypsometric stops are keyed to absolute elevation 1200–6200 m so they remain valid, but the colour comments do not describe Gulmarg's vegetation limits | Documentation accuracy |

### 4.2 Prose and labels only (no behavioural effect)

`views/01_dashboard.py` (suggested questions incl. "How high is Rohtang Pass?"),
`views/04_hazards.py`, `views/07_impact.py` (placeholder "e.g. Koksar, Solang, Rohtang"),
`views/08_observatory.py` (GHCN station narrative, known-gaps text about
WorldPop/2,039 m Manali station), `geoff/impact/exposure.py`,
`geoff/impact/accessibility.py`, `geoff/impact/network.py`,
`geoff/intelligence/tools.py`, `geoff/forecast/phase.py`, `downscale.py`,
`geoff/sources/weather.py`, and `research/*.md` (Manali documentation).

### 4.3 Tests that encode Manali names or numbers

`tests_geoff/test_resilience.py` (Koksar/Rohtang gradient fixtures),
`test_intelligence.py` (Manali/Rohtang questions), `test_storm_lab.py`
(surrogate path stability for `manali`), `test_phase.py`, `test_network.py`,
`test_downscale.py` (Manali values inside synthetic fixtures). These are
legitimate Manali regression tests and stay valid while Manali remains a
supported secondary area.

---

## 5. Latent defect uncovered by the audit

`StudyArea` (`geoff_config.py:50-72`) does **not** define
`reference_elevation_m`, yet two places read it:

- `views/05_scenarios.py:31` — `VALLEY_M = float(getattr(ctx.get("area"), "reference_elevation_m", 2000.0) or 2000.0)`
- `geoff/scenarios/risk.py:250` — the same expression

For Manali this silently evaluates to **2000.0 m**, which happens to be the
nearest valley band (the Manali analysis grid uses 500 m bands: 1500, 2000,
2500 …). Nothing visibly breaks, so the defect was never noticed.

For Gulmarg (valley floor ≈ 2 650 m, Tangmarg ≈ 2 000 m) the silent fallback
would key closure thresholds, Storm Lab readings and the risk view to the
wrong altitude. **Fix in the migration:** make `reference_elevation_m` a real,
documented `StudyArea` field and use it everywhere
(`pipeline.build_context`, `lab`, `risk`, `storm`, `replay`, `state`, views).

---

## 6. Classification: A / B / C / D

- **A — reusable without geographical change**
- **B — reusable after geographical adaptation**
- **C — must be redeveloped (or newly built)**
- **D — needs data and/or research before it can be built**

### 6.1 Configuration and core engine

| Component | Class | Notes |
|---|---|---|
| `polaris/` package (geospatial, infrastructure, environmental, simulation, optimisation, evaluation, modelling, acquisition, utilities) | **A** | Generic research engine; no Manali assumption found |
| `polaris_ui/` and `pages/00..09` (POLARIS pages) | **A** | Preserved research pages; untouched |
| `geoff_config.py` — coefficients, thresholds, speeds, SLR, Jennings, theme, paths structure | **A** | Physical/planning constants, not geography-specific (thresholds remain stated assumptions) |
| `geoff_config.py` — `StudyArea`, `DEFAULT_STUDY_AREA`, per-area data paths, `reference_elevation_m` | **B** | Add `gulmarg`; make cache dirs area-aware; add elevation field; keep `manali` intact |
| `geoff_config.py` — `HISTORICAL_EVENTS` for Gulmarg | **D** | Require documented Gulmarg-area events and controls |
| `geoff/pipeline.py` | **B** | Pass `area` + `area.reference_elevation_m` through; make weather guard area-aware |
| `geoff_ui/state.py` | **A/B** | Caching wrappers are generic; defaults must follow the active area |

### 6.2 Data ingestion

| Component | Class | Notes |
|---|---|---|
| `sources/terrain.py` | **B** | Generic STAC DEM fetch; cache path must be area-aware and guard area object |
| `sources/infrastructure.py` | **B** | Generic Overpass template + mirrors; area-aware cache. Query likely needs extra keys for Gulmarg (cable car / gondola, helipad, huts, viewpoint, military landuse) — to be decided from research |
| `sources/weather.py` | **B** | Generic Open-Meteo fetch/archive; area-aware cache, `_STUDY_DEFAULT`, explicit `area=` from pipeline |
| `sources/metno.py` | **B** | Generic fallback provider; area-aware cache |
| `sources/imagery.py` | **B** | Generic Esri mosaic; area-aware cache. Coverage of Gulmarg by Esri World Imagery to be verified on first fetch (D) |
| `sources/catalogue.py` | **B** | Catalogue text is global; probe URLs and `_MANALI_BBOX` must be generated from the active area; Manali/Himachal mentions in limitations/provenance are prose. Any new Gulmarg-relevant sources (e.g. JKDMA avalanche bulletins) → D |
| `sources/stations.py` | **C** | GHCN discovery loop is generic, but regimes, gradient logic and docstring are a Rohtang/Beas analysis. Needs a Gulmarg station analysis built from actual station records (D) |
| `sources/budget.py` | **A** | Generic request budgeting; state file path should move to a shared cache location (B, trivial) |
| `sources/__init__.py` | **A** | — |

### 6.3 Forecasting, preprocessing, satellite/imagery processing

| Component | Class | Notes |
|---|---|---|
| `forecast/downscale.py` | **A** | Physics; `ELEVATION_BANDS` (1500…5500 m) covers Gulmarg's 1 580–4 500 m range. Band list could become per-area later (B, optional) |
| `forecast/phase.py` | **A** | Jennings et al. partitioning; no geography |
| `forecast/snowfall.py` | **A** | SLR, uncertainty, spatial field; no geography |
| `forecast/hazards.py` (`assess_hazards`, `avalanche_susceptibility`) | **A** | Terrain/snow inputs only; hazard thresholds are global planning assumptions |
| `twin/terrain_mesh.py` | **A** | Absolute-elevation hypsometric stops 1 200–6 200 m are valid for Gulmarg; only comments mention Manali (C: prose) |
| `sources/imagery.py` resampling (`resample_to_grid`, `tiles_for_bbox`, `choose_zoom`) | **A** | Latitude-generic; resolution numbers in docstring are for 32.2 °N (prose) |
| `geoff/twin/layers.py` | **B** | Generic layer builder; default bbox must come from the active area |

### 6.4 Scenario simulation, risk and impact

| Component | Class | Notes |
|---|---|---|
| `scenarios/storm.py` | **A/B** | Generic storm presets; default valley elevation → area |
| `scenarios/lab.py` | **A/B** | Surrogate + Storm Lab generic; cache path and valley default area-aware; **per-area surrogate needs training for Gulmarg (D)** |
| `scenarios/risk.py` | **A/B** | Generic spatial risk; valley default → area field |
| `impact/network.py` | **A/B** | Generic graph builder. Assumptions (speeds, closure depths) are config values to re-examine for Gulmarg's steeper approach road (D) |
| `impact/accessibility.py` | **A** | Generic TTES, isolation, saturation guard |
| `impact/exposure.py` | **A** | Generic, counts settlements; population data for Gulmarg → D |
| `impact/prioritisation.py` | **A** | Generic |
| `impact/timeline.py` | **A** | Generic |
| `hindcast/replay.py` | **A/B** | Generic replay logic; elevation default → area; Gulmarg events → D |
| `intelligence/agent.py`, `tools.py` | **A/B** | Deterministic routing reusable; area wording and known-places list → B |
| **New modules required by the directive** — map-first workspace, risk layers, road-accessibility module, emergency response simulation, pedestrian accessibility, helicopter feasibility, traffic/congestion module, traffic–emergency integration, Christmas/peak-tourism scenarios, historical replay for Gulmarg, cross-regional experiment | **C / D** | Do not exist. Build only in the directive's §17 order; each depends on Gulmarg data first |

### 6.5 Presentation layer

| Component | Class | Notes |
|---|---|---|
| `geoff_ui/theme.py` | **A** | Visual system and provenance chips |
| `geoff_ui/deck3d.py` | **C** | The 3D terrain twin is a working, testable component, but its camera presets/title are Manali and its layout is not the directive's map-first workspace (~75–85 % map, compact collapsible controls). Keep it as the terrain engine for the new workspace and drive presets/labels from the active area (B inside a C redesign) |
| `views/01_dashboard.py` | **C** | Paragraph/chip dashboard + GEoff Q&A; directive replaces it as the primary surface with a map-first workspace |
| `views/02_twin.py` | **C** | Replaced by the map-first workspace (Manali close-ups removed from the primary flow) |
| `views/03_snowfall.py`, `04_hazards.py`, `06_replay.py`, `08_observatory.py` | **B/C** | Analytical deep-dives: content is mostly generic but labels, station prose, events and some defaults are Manali. Retain behind a secondary "Analysis" area once geography is parameterised, or retire from the primary nav |
| `views/05_scenarios.py` | **B/C** | Storm Lab works generically once valley elevation is area-aware; will be superseded by the map-based scenario controls for the primary flow |
| `views/07_impact.py` | **B/C** | Generic impact view with Manali placeholders and prose |
| `app.py` | **B/C** | Navigation shell: new map-first default page, area from config, sidebar text from active area |
| `geoff_ui/vendor/` (deck.gl 9.1.14) | **A** | Vendored, no network dependency |

### 6.6 Tests and documentation

| Component | Class | Notes |
|---|---|---|
| `tests/` (POLARIS, 169 tests) | **A** | No change expected |
| `tests_geoff/` (226 tests) | **A** | Must stay green; add area-aware tests; Manali-specific fixtures stay |
| `research/GEOFF_*.md`, `README.md`, `GEOFF_START_HERE.md` | **C** | Describe Manali only; new Gulmarg documents go in `research/gulmarg/`, Manali docs retained as the secondary validation-site record |

### 6.7 Summary counts

| Class | Number of components (approx. grouping above) |
|---|---|
| **A — reusable as-is** | 20 (all of `polaris`, physics/forecast modules, impact chain, theme, vendor, tests) |
| **B — reuse with geographical adaptation** | 17 (config study areas/paths, pipeline, weather/metno/terrain/infrastructure/imagery/catalogue caches and guards, layers, storm/lab/risk defaults, agent wording, app shell, deep-dive views) |
| **A/B — mostly reusable, small default changes** | 7 (`state.py`, `storm.py`, `lab.py`, `risk.py`, `replay.py`, `network.py`, `imagery` resampling) |
| **C — redevelop** | 6 (stations analysis; map-first workspace replacing dashboard/twin as primary UI; scenario/impact views rework; documentation; the directive's new simulation/traffic modules) |
| **D — needs data / research** | 12 (Gulmarg boundary and elevation; historical events; stations; DEM; OSM layers incl. gondola/helipads/shelters; imagery coverage; forecast/reanalysis; per-area surrogate; population; traffic observations; helicopter landing facilities; cross-regional datasets) |

---

## 7. Audit conclusions

1. The scientific core is genuinely geography-agnostic. The only things that
   make GEOFF "Manali" are the `datasets/manali` cache root, one
   `StudyArea` entry, Manali defaults for valley elevation, camera presets,
   historical events, the station analysis, and display strings.
2. The data-ingestion layer already takes a `StudyArea`/`area_key` in most
   functions, but **caches do not** (all go to `GEOFF_CACHE`) and several
   callers omit `area=`. Fixing cache scoping and threaded area context is the
   central technical task of the migration.
3. One real defect exists (`reference_elevation_m` missing from `StudyArea`,
   hidden by a `getattr(..., 2000.0)` fallback). It must be fixed before any
   Gulmarg numbers are produced.
4. The presentation layer is the part that the directive requires to change
   most: the current UI is dashboard-first, the target is map-first. That is
   a `C` redevelopment to be done after the geography, data and forecasting
   validation are in place — not before.
5. Nothing was found that prevents keeping the Manali case study working as a
   secondary validation site on the same codebase: with area-aware caches and
   `StudyArea` fields, `area_key="manali"` can continue to read the existing
   `datasets/manali/cache` unchanged.
