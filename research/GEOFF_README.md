# G.E.O.F.F.

**Genuinely Elegantly Oriented Forecasting Fellow** — a digital twin, Earth
observation and human-impact platform for Manali and the upper Beas valley,
Himachal Pradesh.

GEOFF is built on [POLARIS](../README.md) and does not replace it. POLARIS is
the general research codebase for infrastructure resilience; GEOFF is a case
study and an application of it to one valley, with its own data acquisition,
forecasting, digital twin and intelligence layers. The POLARIS research pages
are preserved unchanged in the application under their own section.

> GEOFF should not simply tell us what the weather is doing. It should help us
> understand what the weather means for the people living through it.

---

## What it does

| View | Question it answers |
|---|---|
| Intelligence Dashboard | What is the situation, and what should I ask? |
| Manali Digital Twin | What does the valley actually look like, in three dimensions? |
| Snowfall Forecast | How much snow, at what elevation, and how uncertain? |
| Weather and Hazards | What conditions and hazards are flagged, and where? |
| Storm Scenario Lab | What if the storm were colder, warmer or heavier? |
| Historical Event Replay | How well does GEOFF reproduce past events? |
| Human Impact Assessment | Who is cut off from care, and when? |
| Data Observatory | What is GEOFF connected to, and what is it missing? |

---

## Quick start

```bash
pip install -r requirements.txt
streamlit run app.py
```

The first load retrieves a DEM and an OpenStreetMap extract for the study
area and caches them under `datasets/manali/cache/`. Subsequent loads are
fast. No API keys are required for anything GEOFF uses by default.

Run the tests:

```bash
python -m pytest tests_geoff/ -q      # GEOFF
python -m pytest tests/ -q            # POLARIS
```

---

## The study area

Manali is the **initial case study, not a permanent limitation**. The study
area is defined in `geoff_config.py` as a `StudyArea` with an explicit
boundary and a stated rationale; adding another valley means adding another
entry.

The boundary runs 76.95°E to 77.40°E and 32.10°N to 32.45°N, about 42 km by
39 km, spanning 1,427 m to 6,169 m. It extends well beyond the town because
the question GEOFF asks is about isolation, and isolation happens on the
corridor rather than in the town. The box therefore contains the settlements
that lose road access first, the hospitals they depend on, and the single
highway that connects them.

---

## Architecture

```
geoff_config.py             study areas, events, coefficients, thresholds
geoff/
  sources/     catalogue.py       19 sources across 14 agencies, live probing
               terrain.py         Copernicus DEM via STAC, windowed reads
               infrastructure.py  OpenStreetMap via Overpass, mirror failover
               weather.py         forecast and ERA5 reanalysis
  forecast/    phase.py           precipitation-phase partitioning
               downscale.py       elevation downscaling
               snowfall.py        depth, snow-to-liquid ratio, uncertainty
               hazards.py         cold, wind, blizzard, rain-on-snow, avalanche
  twin/        terrain_mesh.py    Terrain-RGB encoding, surface rendering
               layers.py          deck.gl layer data from OSM
  impact/      network.py         routable road graph, road conditions
               accessibility.py   Time to Essential Services
               exposure.py        who and what is exposed
               prioritisation.py  where attention should go
  scenarios/   storm.py           hypothetical inputs through the real model
  hindcast/    replay.py          event reconstruction and skill assessment
  intelligence/tools.py           the analyses GEoff can run
               agent.py           GEoff: one agent, deterministic routing
  pipeline.py                     orchestration into one context
geoff_ui/      theme.py           the visual system
               deck3d.py          the 3D twin component
               state.py           cached context for Streamlit
               vendor/            deck.gl, vendored rather than from a CDN
views/                            the eight GEOFF views
```

**Streamlit handles presentation and interaction only.** Every calculation,
model and simulation lives in independent Python modules that run headless
and are tested without a browser. This is the same architectural rule POLARIS
follows, for the same reason: it keeps the science independently testable.

---

## GEoff

GEoff is the intelligence layer and there is exactly **one** of it. The
scientific pipelines it coordinates are deterministic functions, not agents.

Its single hard constraint: **every number GEoff states comes from a tool
result.** It has no arithmetic of its own and no fallback prose containing
figures, so there is no path by which it can produce a plausible number that
no analysis generated. When an analysis has not run, GEoff says what is
missing and stops. A test asserts that answers given without data contain no
digits at all.

Routing is deterministic keyword matching, not a learned classifier, because
in an application whose argument is traceability a reader should be able to
see exactly why a question produced a particular analysis. GEoff reports its
routing reasoning with every answer.

---

## Scientific integrity

Every figure in the interface carries one of seven provenance classes, shown
as a chip rather than buried in a caption:

| Class | Meaning |
|---|---|
| OBSERVATION | Measured or directly retrieved |
| EXTERNAL FORECAST | Someone else's forecast product |
| GEOFF ESTIMATE | Derived by GEOFF from other inputs |
| MODELLED SCENARIO | A model result, not an observation |
| HYPOTHETICAL | A what-if, not a forecast |
| VALIDATED | Checked against an independent reference |
| NO DATA | Not retrievable; nothing is estimated |

**GEOFF is not an emergency-warning authority.** It declines to answer
questions about evacuation or safety, and says so rather than hedging.

See [GEOFF_LIMITATIONS.md](GEOFF_LIMITATIONS.md) for the full account of what
GEOFF cannot do, and [GEOFF_TECHNICAL.md](GEOFF_TECHNICAL.md) for methods.

---

## Data sources

21 sources across 16 agencies are catalogued with provider, dataset,
resolution, coverage, variables, units, licence, access restrictions,
retrieval timestamp and processing status. Connectivity is **tested with a
real HTTP request**, never assumed.

In active use: Copernicus DEM GLO-30 (ESA), OpenStreetMap (ODbL),
Open-Meteo forecast and ERA5-Land reanalysis, met.no Locationforecast as a
fallback provider, and NOAA GHCN-Daily ground station records.

GEOFF budgets its own requests per provider, with daily and hourly caps and
a minimum interval, after exhausting a provider's free daily quota during
development and spending a day running on a stale cache.

Catalogued but not in use: ISRO Bhoonidhi (answered HTTP 401, confirming the
service exists and needs NRSC-enabled credentials), Bhuvan and MOSDAC (no
response), NASA MODIS/VIIRS/GPM and ESA Sentinel-1/2 via Microsoft Planetary
Computer (reachable, not yet integrated), WorldPop and IMD (manual download).

---

## Licence and attribution

GEOFF's own code is under the licence in [LICENSE](../LICENSE).

- Terrain: Copernicus DEM GLO-30, ESA. Contains modified Copernicus data.
- Infrastructure: © OpenStreetMap contributors, ODbL.
- Weather and reanalysis: Open-Meteo, CC-BY 4.0; ERA5 from ECMWF/Copernicus.
- deck.gl (MIT) and MapLibre GL (BSD-3), vendored under `geoff_ui/vendor/`.
