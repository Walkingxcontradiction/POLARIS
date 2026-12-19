# Scientific validation

All experiments are in `backend/validation/run_validation.py`; inputs are cached in `backend/validation/data/`
(MODIS tiles are re-fetched, 14 MB, git-ignored). Results: `backend/validation/results/experiments.json`.
No synthetic data is used as evidence. No KangriNAV model was fitted to any observation used here.

## What each quantity is

| Quantity | Class | Source |
|---|---|---|
| Temperature, precipitation, snowfall, freezing level, wind | forecast (model output) | Open-Meteo, live or bundled snapshot |
| Snow depth at Gulmarg | forecast model output, never measured | Open-Meteo land-surface model |
| Snow level | derived: freezing level − 300 m | rule of thumb (melting layer; Minder et al. 2011) |
| Fresh snow, valley rain, ETAs, closures | simulation | KangriNAV forecast physics + road graph |
| Valley outlook (fast path) | ML emulator of the simulation | gradient-boosted trees, 131 runs |
| Srinagar METAR | observation (regional) | NOAA/NWS |
| Elevation, slope | dataset / derived | Copernicus GLO-30 DEM |

## E1: forecast temperature by lead time

Open-Meteo previous-runs archive at Srinagar airport (33.987 N, 74.774 E, 1,655 m) against VISR METAR from the Iowa
Environmental Mesonet archive, 1 Nov 2025–31 Mar 2026 and 1 Nov–17 Dec 2026. 1,029 reports, 1,026 matched to the nearest hour.

| Lead | MAE °C | RMSE °C | Bias °C | r |
|---|---|---|---|---|
| day 0 | 2.42 | 2.99 | +0.02 | 0.856 |
| day 1 | 2.54 | 3.10 | −0.04 | 0.844 |
| day 2 | 2.59 | 3.13 | +0.01 | 0.843 |
| day 3 | 2.64 | 3.17 | +0.08 | 0.838 |
| day 5 | 2.69 | 3.32 | +0.07 | 0.822 |

Skill decays slowly with lead time and the bias is near zero. Limits: valley floor, ~35 km and 1,000 m below Gulmarg;
METAR temperatures are whole degrees; the IEM archive holds about 5 reports a day for VISR, not 24 or 48.
**Status: PARTIAL.** Gulmarg skill: UNVERIFIED.

## E2: precipitation occurrence

Event = forecast hourly precipitation ≥ 0.1 mm; observed = METAR present weather with RA/SN/DZ/SG/PL/GR/GS/SH/TS
(vicinity excluded). Observed base rate 6 %.

| Lead | POD | FAR | F1 | CSI | HSS |
|---|---|---|---|---|---|
| day 1 | 0.86 | 0.62 | 0.53 | 0.36 | 0.49 |
| day 2 | 0.81 | 0.62 | 0.51 | 0.35 | 0.47 |
| day 3 | 0.77 | 0.66 | 0.47 | 0.31 | 0.42 |

The forecast catches most precipitation hours but raises about 1.6 false alarms per hit. **Status: PARTIAL.**

## E3: snow on the ground vs MODIS

NASA GIBS MODIS Terra and Aqua NDSI snow cover (500 m, palette decoded: index 0 no snow, 1–100 NDSI, 106 cloud),
3×3 window on Gulmarg Market, cloud/night/missing excluded; 132 clear-sky days across both winters. Forecast:
Open-Meteo historical-forecast snow depth at 06 UTC.

| Forecast threshold | Accuracy | POD | FAR | F1 | HSS |
|---|---|---|---|---|---|
| depth ≥ 1 cm | 0.81 | 0.94 | 0.25 | 0.83 | 0.62 |
| depth ≥ 5 cm | 0.90 | 0.91 | 0.10 | 0.90 | 0.80 |

The false alarms at 1 cm are mostly 1–2 cm of residual model snow for weeks after MODIS shows bare ground
(Nov 2025, 16–27 Nov 2026), plus 14–18 cm on 13–24 Mar 2026 when MODIS saw none: the provider's melt is too slow.
Satellite cover is presence, not depth; canopy can hide snow; clear days under-sample storms. **Status: PARTIAL.**
Snow depth accuracy: UNVERIFIED.

## E4: terrain

91 points (90 random in the study box plus Gulmarg Market) against SRTM 30 m via OpenTopoData: MAE 7.2 m,
RMSE 10.3 m, bias −0.9 m, r 1.00. Grid: 928 × 900 cells, EPSG:4326, cell 32.8 m E–W × 39.4 m N–S.

**Defect found and fixed:** the slope layer assumed 30 m square cells. Against a re-implementation with true cell sizes
it overstated slope by a median 2.4° (p95 7.0°); 64,055 cells were on the wrong side of the 30° steep-slope warning.
The engine now recomputes slope at load (`engine.horn_slope_deg`). **Status: PASS.** No field survey exists.

## E5: surrogate fidelity

30 storms from a fresh Latin hypercube (seed 777, not the training design) through the full road-network model
and the selected surrogate.

| Target | MAE | R² | Mean-predictor MAE |
|---|---|---|---|
| Fresh snow, heaviest 24 h (cm) | 3.9 | 0.948 | 20.4 |
| Valley snow (cm) | 8.3 | 0.911 | 35.5 |
| Valley rain (mm) | 5.3 | 0.951 | 31.6 |
| Median journey to care (min) | 3.8 | 0.911 | 18.2 |
| Slowest tenth (min) | 13.8 | 0.851 | 51.3 |
| Settlements over 2 h | 0.69 | 0.808 | 2.8 |
| Settlements losing vehicle access | 6.0 | 0.755 | 20.4 |

Runtime: 184 ms per network run vs 44 ms per surrogate call (4.1×). The surrogate is only valid inside its lever box;
the API rejects levers outside it (HTTP 422) and outputs are clipped to the training range. It never routes: route and
ETA come from the road graph (tested). This is fidelity to KangriNAV's own model, not accuracy against real storms.
**Status: PARTIAL.**

## E7: snow physics plausibility

Snow-to-liquid ratio stays in 3–30 and is lower at 0 °C than at −12 °C; Jennings et al. (2018) snow probability falls
monotonically with temperature, is >0.95 at −10 °C and <0.05 at +8 °C, and favours snow in dry air at +2 °C. Lever
monotonicity (more precipitation never less snow; warmer never more snow) holds in `tests/validation/test_snow.py`.
**Status: PASS** as plausibility; no Gulmarg snowfall observations exist to score amounts.
