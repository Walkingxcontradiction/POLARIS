# Development log: validation round, 19 Dec 2026

Base: `7623baf`. Each fix has a test; details and evidence in [VALIDATION_RESULTS.json](VALIDATION_RESULTS.json).

## Backend

- `kangri_core/freshness.py` (new): LIVE / RECENT / CACHED / STALE / SIMULATED / UNVERIFIED / UNAVAILABLE classifier.
- `engine.py`
  - `forecast_public`: computed `data_status` and `is_stale` (snapshot older than 24 h or outside its window is STALE);
    `snow_level_m` = freezing level − 300 m and `snow_possible` from it; daily weather picks 12 UTC by timestamp and
    says "Unknown" instead of defaulting to "Clear sky".
  - `situation_public`: carries `data_status`, `is_stale` and the snow level.
  - `horn_slope_deg`: slope with true cell size per axis, recomputed at load (was 30 m square: median +2.4°).
  - `_refresh_graph_warnings`: connectivity checked at load; stale "52 components" warning removed.
  - `point_terrain`: `outside_dem` flag instead of silent edge clamping.
  - `responders_public`: `operational_status: unverified`, `co_located_with` for records under 50 m apart.
- `kangri_core/weather.py`: second METAR route (NOAA tgftp raw file) and `parse_metar`.
- `kangri_core/service.py`: the contract's forecast block describes the forecast actually served.
- `kangri_core/contracts.py`: assumptions updated for snow level and status vocabulary.
- `build_artifacts.py`: uses `horn_slope_deg` for future builds.
- `.vercelignore`, `.gitignore`: tests, validation and MODIS tiles kept out of the deploy / repo.

## Phone app (kangrinav-app)

- Forecast chip reads Core's status: Live / Cached / Stale forecast, with the stale reason.
- "Snow level" tile replaces "Snowline" (freezing level).
- Forecast and METAR times both in UTC; stale METAR noted.
- GPS accuracy warning above 250 m in SOS and "Use my GPS".

## All three apps

- 124 lines of UI prose rewritten without em dashes (placeholders kept); a few sentences rebuilt by hand.
- 51 multi-sentence notes moved from 7.5–9 px uppercase monospace to 11–12 px sentence case.

## Validation

- `backend/tests/validation/`: 90 new tests (offline) + 2 live.
- `backend/validation/run_validation.py`: experiments E1–E7 against IEM METAR, Open-Meteo archives, NASA GIBS MODIS
  and SRTM; cached inputs in `backend/validation/data/`.
- Reports at the repository root.

## Not changed, on purpose

- Over-snow walking speed (constant 3 km/h): no calibrated depth relation to replace it.
- Bundled snapshot and surrogate: refitting needs a fresh forecast and a 131-run rebuild; labelled STALE instead.
- Backend text containing "—" that the frontends split on (capability strings), to avoid breaking parsing.
