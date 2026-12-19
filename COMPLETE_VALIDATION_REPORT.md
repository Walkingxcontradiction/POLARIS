# KangriNAV / Kangri Core: validation report

Date: 19 December 2026. Branch `gulmarg-migration`, base commit `7623baf`.
Machine-readable results: [VALIDATION_RESULTS.json](VALIDATION_RESULTS.json). Detail per area:
[SCIENTIFIC_VALIDATION.md](SCIENTIFIC_VALIDATION.md), [DATA_SOURCE_AUDIT.md](DATA_SOURCE_AUDIT.md),
[INFRASTRUCTURE_VALIDATION.md](INFRASTRUCTURE_VALIDATION.md), [ROUTING_VALIDATION.md](ROUTING_VALIDATION.md),
[SOFTWARE_QA_REPORT.md](SOFTWARE_QA_REPORT.md), [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md).

## Verdict

KangriNAV is a defensible **simulation prototype**. Its weather input is a real, independently checked forecast product;
its routing is internally consistent under controlled experiments; its terrain agrees with an independent DEM to 7 m
MAE. It is not an operational emergency system: snow depth at Gulmarg, facility availability and road closures cannot
be verified from any public source, and the app says so on every screen.

## Totals

| | Count |
|---|---|
| Tests and experiments executed | 124 (115 offline pytest, 2 live pytest, 7 scientific experiments) plus 99 subtests |
| PASS | 120 (117 tests, experiments E4, E6, E7) |
| PARTIAL | 4 (experiments E1, E2, E3, E5) |
| FAIL | 0 |
| BLOCKED | 0 (every public source answered on 19 Dec 2026) |
| Defects found | 14 |
| Defects fixed | 14 (D7's production effect is UNVERIFIED until redeployed) |

The 25 pre-existing tests and 99 subtests still pass after every fix.

## Scientific metrics (independent data)

| Experiment | Data | Result | Status |
|---|---|---|---|
| E1 temperature skill | VISR METAR (IEM archive), Open-Meteo previous runs, Nov 2025–Mar 2026 + Nov–Dec 2026 | MAE 2.42 °C (day 0) rising to 2.69 °C (day 5); bias within ±0.08 °C; r 0.86→0.82 | PARTIAL: Srinagar, not Gulmarg |
| E2 precipitation occurrence | VISR present weather | day 1: POD 0.86, FAR 0.62, F1 0.53, HSS 0.49 | PARTIAL: over-forecasts hourly occurrence |
| E3 snow on ground | MODIS Terra/Aqua NDSI (NASA GIBS), 132 clear-sky days | ≥5 cm: F1 0.90, HSS 0.80; ≥1 cm: FAR 0.25 | PARTIAL: presence only, not depth |
| E4 terrain | SRTM 30 m (OpenTopoData), 91 points | MAE 7.2 m, bias −0.9 m; Gulmarg Market 2,644 m vs 2,642 m | PASS |
| E5 surrogate fidelity | 30 fresh storms, full road-network model | R² 0.76–0.95; MAE 4.2–8.3× better than mean predictor | PARTIAL: one head at 0.755 |
| E6 routing | controlled depths, 30 m pin jitter, SOS | ETA monotonic in depth; p95 jitter 2.3 min; SOS → Hospital 12/12 | PASS |
| E7 snow physics | Jennings et al. 2018 phase, SLR curve | all 6 plausibility checks hold | PASS |

## What is operational, simulated, unverified

**Operational (works against real data today):** live Open-Meteo forecast fetch with a labelled fallback; METAR cross-check
(two routes); OSM presence check of 49 hubs; Call 112 / 108 dialler links; GPS acquisition with accuracy reporting;
offline cache of the last situation, labelled as cached.

**Simulation:** road closures (per-class snow thresholds), travel times (free-flow plus modelled delay), hospital ranking,
the valley outlook, the surrogate, snow chains, off-road foot approaches, every ETA.

**Unverified:** snow depth at Gulmarg; forecast skill at Gulmarg's elevation; whether any hospital, clinic, ski patrol or
fire station is open, staffed or equipped; road condition on any day.

## Remaining limitations

1. No public weather station at Gulmarg; forecast skill there is inferred from Srinagar only.
2. The provider's snow model keeps residual snow for weeks after MODIS shows bare ground (E3).
3. Walking over snow is a constant 3 km/h at any depth, so ETAs stop rising once a road class closes.
4. The valley outlook runs on the bundled snapshot fetched 2026-12-16 (window ends 2026-12-22). It is STALE by the
   24 h rule and needs a re-fetch and surrogate refit.
5. No machine-readable road-closure or traffic feed exists for the study area.
6. Android was not assessed: the APK step was dropped.
7. All fixes are local until pushed and redeployed.

## Reproduce

```
cd backend
python -m pytest tests -m "not live"          # offline: 115 tests + 99 subtests
python -m pytest tests/validation -m live     # live APIs; skips as BLOCKED if a source is down
python validation/run_validation.py           # E1-E7; inputs cached in validation/data/
```
