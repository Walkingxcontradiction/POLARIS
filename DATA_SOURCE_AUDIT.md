# Data source audit

Freshness vocabulary (implemented in `backend/kangri_core/freshness.py`, returned as `data_status` on `/v1/forecast` and
`/v1/situation`): LIVE, RECENT, CACHED, STALE, SIMULATED, UNVERIFIED, UNAVAILABLE.

## Runtime sources (used by the deployed app)

| Provider / dataset | Endpoint | Class | Coverage | Units | Refresh | Cache | Status rule | Notes |
|---|---|---|---|---|---|---|---|---|
| Open-Meteo forecast (national NWP blend) | api.open-meteo.com/v1/forecast | forecast | point at Gulmarg Market, 2,650 m; 1 day back, 7 ahead, hourly | °C, mm, cm, m, m/s | per request | 15 min in process (60 s after a failure); 4 s timeout | LIVE if the series covers now; else STALE | keyless |
| Bundled Open-Meteo snapshot | `backend/artifacts/forecast.json` | forecast (cached) | 2026-12-14 00:00 to 2026-12-22 23:00 UTC, retrieved 2026-12-16 05:41 UTC | same | at build | file | CACHED within window and < 24 h old; else STALE | **STALE on 19 Dec 2026** (72 h old); used as fallback and as the outlook baseline |
| METAR VISR (route 1) | aviationweather.gov/api/data/metar | observation, regional | Srinagar airport 33.987 N 74.774 E, 1,655 m, 35.9 km from Gulmarg | °C, kt | hourly / half-hourly | 15 min | LIVE ≤ 90 min, RECENT ≤ 6 h, else STALE; UNAVAILABLE on failure | times out from Vercel |
| METAR VISR (route 2, added) | tgftp.nws.noaa.gov/data/observations/metar/stations/VISR.TXT | observation, regional | same station | °C, kt | same | same | same | used when route 1 fails |
| OSM hubs and responders | Overpass mirror maps.mail.ru | dataset | study box 74.22–74.54 E, 33.93–34.26 N; fire stations in a wider box | – | at build (19 Dec 2026) | file | UNVERIFIED for operation | existence only |
| Copernicus DEM GLO-30 | Microsoft Planetary Computer | dataset | study box, 928 × 900 | m | at build | file | static | slope recomputed at load |
| OSM road graph | Overpass | dataset | study box | m, min | at build | file | static | closures SIMULATED |
| Road closures, ETAs, ranking | KangriNAV model | simulation | study area | cm, min | per request | 5 min result cache | SIMULATED | no live feed exists |
| Traffic | none | – | – | – | – | – | UNAVAILABLE | – |

API failures never return old data as current: a failed live fetch is reported in `live_error`, the snapshot is labelled,
and its status is computed (tested by `test_live_fetch_failure_is_reported_not_hidden` and the snapshot-age tests).

## Validation-only sources (not used at runtime)

| Provider | Endpoint | Used for | Retrieved |
|---|---|---|---|
| Iowa Environmental Mesonet ASOS/METAR archive | mesonet.agron.iastate.edu/cgi-bin/request/asos.py | VISR observations, E1–E2 | 19 Dec 2026 |
| Open-Meteo previous-runs archive | previous-runs-api.open-meteo.com | forecast by lead day, E1–E2 | 19 Dec 2026 |
| Open-Meteo historical-forecast archive | historical-forecast-api.open-meteo.com | Gulmarg snow depth, E3 | 19 Dec 2026 |
| NASA GIBS MODIS Terra/Aqua NDSI Snow Cover | gibs.earthdata.nasa.gov/wmts (500 m, level 7) | snow presence, E3 | 19 Dec 2026 |
| SRTM 30 m via OpenTopoData | api.opentopodata.org/v1/srtm30m | elevation check, E4 | 19 Dec 2026 |

## Sources looked at and not usable

- **Observations at Gulmarg:** no public routine station found; the Srinagar METAR is the nearest routine observation.
- **ERA5 / ERA5-Land snow:** a reanalysis (model), so not independent evidence of snow depth; not used for scoring.
- **Sentinel-2 / MODIS via NASA Earthdata:** needs an Earthdata login; GIBS imagery was used instead, keyless.
- **Road closures and traffic:** no machine-readable feed for the area.

## Interface labels checked

- Phone forecast chip now reads Core's status (Live / Cached / Stale forecast) and shows the stale reason.
- No screen labels a whole dashboard "live". The twin's header line reads "Simulation only · modelled delay, not live
  traffic · no live road closures".
- Forecast and observation times are shown in UTC with the zone.
