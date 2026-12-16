# 02 — Migration report: Manali → Gulmarg

**Date:** 2026-12-16
**Companion document:** [01_codebase_audit.md](01_codebase_audit.md) (A/B/C/D classification and full Manali-coupling inventory).
**Status:** pre-implementation report. Written after the audit and the verified
backup, before any application code change.

---

## 1. Objective

Migrate GEOFF's **primary case study** from Manali (upper Beas valley, Kullu
district, Himachal Pradesh) to **Gulmarg, Baramulla district, Jammu & Kashmir**,
keep Manali as a **secondary validation site**, and evolve GEOFF into a
**map-first winter emergency, accessibility and traffic simulation platform**
as set out in the master engineering and research directive. Order of work is
fixed by §17 of the directive; no module is built ahead of the data it needs.

## 2. What has been done so far (no application code touched)

| Step | Result |
|---|---|
| Verified archive backup | `C:\Users\Administrator\Downloads\GEOFF\backups\POLARIS_manali_baseline_20261216_084730.zip`, SHA-256 `0736267A…0365165`, 210/210 files hash-verified after extraction |
| Git baseline | branch `manali-baseline`, commit `16750e6`, annotated tag `manali-v1.0-baseline` |
| Working branch | `gulmarg-migration` (branched from the tag) |
| Server | restarted on `http://localhost:8507`, health 200 |
| Audit | `research/gulmarg/01_codebase_audit.md` |

## 3. Findings in brief

1. **The scientific core is geography-agnostic.** `polaris/`, the forecast
   chain (`downscale`, `phase`, `snowfall`, `hazards`), the impact chain
   (`network`, `accessibility`, `exposure`, `prioritisation`, `timeline`),
   `scenarios/{storm,lab,risk}`, `hindcast/replay` and `geoff_ui/theme` contain
   no Manali-specific logic.
2. **Geography enters in a small, enumerable set of places:**
   - the single cache root `GEOFF_CACHE = datasets/manali/cache` used by every
     fetcher, the Storm Lab surrogate, request budget and probe cache;
   - one `StudyArea` entry (`manali`) and `DEFAULT_STUDY_AREA = "manali"`;
   - Manali defaults for valley elevation (`2050.0`, `2000.0`) in
     `pipeline`, `lab`, `risk`, `storm`, `replay`, `state`, `views/05`;
   - Manali camera presets, close-ups and titles in `geoff_ui/deck3d.py` and
     `views/02_twin.py`;
   - Manali historical events in `geoff_config.HISTORICAL_EVENTS`;
   - the Rohtang-specific station analysis in `geoff/sources/stations.py`;
   - Manali coordinates and "Manali" literals in `geoff/sources/catalogue.py`
     probe URLs;
   - display strings in `app.py`, the views and `geoff/intelligence/agent.py`.
3. **One latent defect:** `StudyArea` has no `reference_elevation_m`, while
   `views/05_scenarios.py:31` and `geoff/scenarios/risk.py:250` read it through
   `getattr(..., 2000.0)`. Manali works by coincidence (2 000 m is its valley
   band). Gulmarg would not.
4. **Presentation layer requires redevelopment** (directive §13): the primary
   surface must be a map workspace (~75–85 % of the screen) with a compact
   collapsible control panel, not the current dashboard/paragraph layout.

## 4. Migration design

### 4.1 Study areas and configuration

- `StudyArea` gains a required `reference_elevation_m` — the elevation of the
  valley floor / main settlement used to key "valley band" snow depth, road
  closure classes and Storm Lab readings.
- Add a `gulmarg` `StudyArea` built **only from the research in
  `03_gulmarg_research.md`** (bbox with rationale, centre, CRS, grid
  elevation range, timezone `Asia/Kolkata`, reference elevation).
- `DEFAULT_STUDY_AREA` changes to `"gulmarg"` **only after** the Gulmarg
  context builds end to end and its forecast chain has been validated. Until
  then the working branch can build Gulmarg explicitly with
  `build_context(area_key="gulmarg")`.
- `manali` stays in `STUDY_AREAS` unchanged. Manali regression facts from the
  v1.0.0 baseline are frozen as an acceptance gate (§6).

### 4.2 Per-area data directories

```
datasets/
  manali/cache/      unchanged — existing Manali files stay where they are
  gulmarg/cache/     new — terrain, OSM, weather, imagery, surrogate
  shared/cache/      area-neutral: GHCN station inventory and records,
                     request_budget.json, source_probes.json
```

- Helpers in `geoff_config.py`: `area_data_dir(area_key)`,
  `area_cache_dir(area_key)`, `shared_cache_dir()`. `GEOFF_DATA`/`GEOFF_CACHE`
  remain as backward-compatible aliases for the default area's directories so
  existing imports keep working.
- Shared cache is seeded once from `datasets/manali/cache` for files that
  already exist there (`ghcnd-stations.txt`, `ghcn_*.dly`, `source_probes.json`,
  `request_budget.json`) so no already-downloaded observation is lost and the
  Data Observatory keeps showing real probe results.
- Two tests monkeypatch `gcfg.GEOFF_CACHE` to a temp directory
  (`tests_geoff/test_imagery.py:125`, `test_storm_lab.py:278`). Cache helpers
  must honour that (monkeypatchable path function) or the tests are updated
  with the refactor; either way they must stay green.
- `weather._nearest_cache` currently globs `GEOFF_CACHE` for entries near the
  requested point. With per-area caches it globs only the active area's
  cache, which removes any chance of an area's forecast being served from
  another area's files.

### 4.3 Area threaded explicitly

- `pipeline.build_context` passes `area` (or its coordinates) to
  `fetch_forecast`, `fetch_archive` and `fetch_multi_point`; the
  `valley_elevation_m` parameter defaults to `None` and resolves to
  `area.reference_elevation_m`.
- `geoff/sources/weather.py`: `_STUDY_DEFAULT` becomes a function of the
  active/default area, not a module-level Manali constant; `fetch_forecast`
  takes `area=` as `fetch_archive` already does.
- `geoff/scenarios/{lab,risk,storm}.py`, `hindcast/replay.py`,
  `geoff_ui/state.py`: defaults derive from the area; signatures stay
  backward compatible (explicit values still override).
- `geoff/twin/layers.build_twin_layers`: default `study_bbox` from the active
  area; the pipeline already passes `area.bbox` explicitly.
- `geoff/sources/catalogue.py`: probe URLs and the STAC search body are built
  from the active area's centre/bbox at call time instead of `_MANALI_BBOX`
  and literal coordinates; catalogue entries about the Himalaya/western
  Himalaya stay, Manali-specific probe strings go.
- `geoff/sources/stations.py`: **redeveloped** after research. The discovery,
  GHCN parsing and download code is reused; the Rohtang divide, regime names
  and gradient conclusion are replaced by an analysis of the stations actually
  found near Gulmarg, with the same "report, do not tune" rule. For
  `area_key="manali"` the Manali station analysis remains available (kept in
  a Manali-specific branch of the module or a per-area analysis table).
- `geoff_ui/deck3d.py` / camera presets, close-ups, titles and the GEoff
  wording follow the active area.

### 4.4 What is NOT changed by the migration

- Physical constants, Jennings coefficients, lapse rates, SLR curve and
  hazard thresholds stay as they are unless research justifies a documented
  change; any change must say why and keep the old value visible.
- Road speed and closure-depth assumptions stay stated planning assumptions;
  for Gulmarg they will be reviewed against the research (steeper approach
  road, winter maintenance regime) and any revision documented in the
  methodology notes — not tuned to make results look plausible.
- POLARIS pages, tests and engine: untouched.
- Existing Manali research documents: retained.

## 5. Implementation plan in the directive's §17 order

| # | Step | State | Gate / evidence |
|---|---|---|---|
| 1 | Audit + verified backup | **Done** | 01 audit, zip verification, git tag |
| 2 | Gulmarg research | next | `03_gulmarg_research.md` with sources for every factual claim |
| 3 | Dataset inventory + retrieval | pending | `04_dataset_inventory.md`; real fetches only; provenance recorded |
| 4 | Geographical migration | pending | Manali regression facts unchanged; Gulmarg context builds; tests green |
| 5 | Forecast validation for Gulmarg | pending | replay against ERA5 + negative control; limitations stated |
| 6 | Interactive map-first workspace | pending | map ≈ 75–85 % of workspace, collapsible compact controls, no paragraph reports, every control functional |
| 7 | Risk layers | pending | observed / forecast / derived / hypothetical distinguished; no avalanche probability |
| 8 | Road accessibility | pending | class-based thresholds as assumptions; ranges not promises |
| 9 | Emergency simulation | pending | response time = preparation + travel + access transition, as ranges with assumptions and confidence; no guaranteed times |
| 10 | Pedestrian accessibility | pending | documented route assumptions; no unsafe routes |
| 11 | Helicopter feasibility | pending | only verified landing facilities; no unauthorised aviation; clearly marked feasibility study |
| 12 | Traffic modelling | pending | documented assumptions where observations are absent |
| 13 | Traffic + emergency integration | pending | incident response times respond to congestion inputs |
| 14 | Christmas / peak-tourism scenarios | pending | ordinary winter weekday/weekend, Christmas, New Year, peak tourism, heavy snow, combined scenario with adjustable demand, snowfall, road capacity; comparison updates geographically |
| 15 | Historical replay | pending | documented events only; negatives included |
| 16 | Validation | pending | Manali secondary validation retained; cross-checks reported |
| 17 | Manali–Gulmarg cross-regional experiment | pending | `17_cross_regional_experiment.md` |

Each step gets its own evidence in `research/gulmarg/` and tests in
`tests_geoff/`. Steps are not merged ahead of order.

## 6. Regression gates

1. **Manali values frozen before migration.** A snapshot of the Manali
   context's headline outputs at v1.0.0 is recorded (`research/gulmarg/manali_baseline_snapshot.json`)
   and re-checked after every migration change that touches shared code:
   forecast fingerprint, valley band, peak-24 h and total snow, saturation
   flag, closure classes, settlement bands, median on-foot minutes, closed
   road pieces, avalanche mean. Any drift is a defect.
2. `python -m pytest tests/ -q` (169 tests) stays green.
3. `python -m pytest tests_geoff/ -q` (226 tests) stays green; new tests cover
   area-aware caches, reference elevation, catalogue probes and Gulmarg
   geometry.
4. Server restarts cleanly on port 8507; `/` and the active pages return 200
   with no console errors in the headless-browser check.

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Transferred Manali assumptions leak into Gulmarg results (valley elevation, closure depth, speed) | Reference elevation is an explicit field; every Gulmarg assumption is listed in its methodology note and flagged where it is an assumption |
| Cache cross-contamination between areas | Per-area cache directories + coordinates in every cache key + tests that write two areas and assert separation |
| Gulmarg OSM coverage is thinner than Manali's (fewer mapped facilities) | Report mapped features as *unverified*; never invent missing facilities; state coverage limits in the dataset inventory and on the map |
| Gulmarg imagery/DEM availability outside expectations | Fetch first, check real coverage and resolution; if missing, show NO DATA rather than substituting |
| Breaking Manali secondary site | Tag + archive + frozen snapshot gate |
| Scope creep (all modules at once) | Strict §17 order; each step's deliverable and gate listed in §5 |
| Unsafe or misleading outputs (routes, avalanche, helicopter, response times) | Directive honesty rules enforced in UI labels and tests: scenarios labelled simulation/hypothetical; no avalanche probability; no guaranteed response times; no unsafe routes; no unauthorised aviation |

## 8. Non-negotiable honesty rules carried into every new module

- No fabricated data, integrations, facilities, traffic volumes, road
  conditions or operational availability.
- Distinguish **observed / forecast / derived / hypothetical** on every layer
  and figure; label all scenarios as simulations.
- Never infer avalanche probability, road closure or infrastructure failure
  from snowfall/terrain alone; closure thresholds stay stated assumptions and
  the risk layers say so.
- No guaranteed response times — ranges with assumptions and confidence.
- No unsafe routes; no unauthorised aviation.
- Avalanche susceptibility remains a terrain triage index, not a forecast;
  imagery remains a viewing basemap.

## 9. Rollback

- `git switch manali-baseline` (or `git checkout manali-v1.0-baseline -- .`).
- Or restore the zip archive listed in §2.1 and verify against its manifest.
- No migration step deletes or overwrites files under `datasets/manali/`.
