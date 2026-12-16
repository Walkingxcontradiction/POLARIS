# 03 — Gulmarg research note: geography, winter hazard, infrastructure, tourism and data landscape

**Date:** 2026-12-16
**Step:** 2 of the §17 order ([02_migration_report.md](02_migration_report.md) §5).
**Companions:** [01_codebase_audit.md](01_codebase_audit.md), [04_dataset_inventory.md](04_dataset_inventory.md).
**Status:** desk research from public sources before the dataset inventory. Every factual
claim below carries a bracketed source id; the source list is in §12. Where public
sources disagree, the disagreement is shown rather than averaged away. Anything not
found in a source is marked **not verified**.

---

## 1. Why this note exists

The §17 order requires the geographic migration to be built only from documented
research on the new primary case study. This note fixes:

1. the **study-area definition** (why the bounding box in `geoff_config.py` has the
   extent it has);
2. the **reference elevation** that keys valley-band snow depth, road-closure
   readings and Storm Lab outputs (`StudyArea.reference_elevation_m`);
3. the **hazard context** the winter-emergency modules must describe honestly;
4. the **infrastructure actually documented** near Gulmarg — and, just as important,
   what is *not* documented;
5. the **tourism seasonality** that the Christmas / peak-tourism scenarios (§14 of
   the directive) are about;
6. the **data landscape** — which datasets exist to support the work and which do not.

It is not a tourism guide and contains no operational advice.

### 1.1 Source-reliability convention

| Tag | Meaning | Examples here |
|---|---|---|
| **O** | Official / statutory | IMD, Census of India, District Baramulla administration, JKDMA (as reported) |
| **R** | Reference / encyclopaedic | Wikipedia articles, used for orientation and cross-checked where possible |
| **N** | News reporting | The Hindu, Hindustan Times, Indian Express, Reuters, Greater Kashmir, etc. |
| **C** | Commercial / operator / third-party | Ski-school and travel sites, listing sites — used only for soft figures (e.g. travel time) and flagged |

A news report is evidence that something was reported or happened, not that a
condition is permanent. A commercial site's "about 13 km" is a soft figure.

---

## 2. Location and administrative setting

| Item | Value | Sources |
|---|---|---|
| State / UT | Jammu & Kashmir (India) | [S1] |
| District | Baramulla | [S1][S2] |
| Status | Hill station; notified area committee (Census town class: "Gulmarg MC") | [S1][S11] |
| Coordinates (town centre) | ≈ 34.05 °N, 74.38 °E | [S1] |
| Nearest city | Srinagar, ≈ 56 km by road | [S1] |
| Setting | Cup-shaped meadow bowl in the Pir Panjal range, Western Himalaya, inside the Gulmarg Wildlife Sanctuary; near the Line of Control | [S1] |
| Surrounding features | Apharwat ridge to the south/south-west; Kongdoori bowl between the town and the ridge; Tangmarg and the Kashmir Valley floor to the north-west | [S1][S5][S9] |

**Study-area box used by GEOFF** (`geoff_config.STUDY_AREAS["gulmarg"]`):
`74.22° E – 74.54° E`, `33.93° N – 34.26° N`, ≈ 29.5 km east–west by 36.7 km
north–south. It is deliberately larger than the resort: it spans the Pir Panjal
crest around Apharwat **and** down the Gulmarg–Tangmarg approach road to Tangmarg,
Kunzer and Baramulla town, so that the high off-road ridge, the road that closes in
heavy snow, the block-level health facilities along it, and the district hospital at
Baramulla are all inside one box.

Check against public coordinates: Gulmarg (34.05, 74.38) [S1], Tangmarg
(34.058, 74.423) [S4], Kunzer (≈ 34.08, 74.50, from the OSM extract),
Baramulla town (≈ 34.20, 74.34, district HQ [S12]) and Apharwat
(33.9995, 74.3255) [S9] all fall inside.

---

## 3. Topography and elevation

Elevations that public sources mix up:

| Place | Elevation | Sources |
|---|---|---|
| Srinagar (for scale) | ≈ 1,585 m | [S13] |
| Baramulla town | ≈ 1,580 m (Kashmir Valley floor) | [S12], GEOFF DEM (§5) |
| Tangmarg (gateway town) | ≈ 2,100–2,170 m (sources differ: 2,130 / 2,156 / 2,168 / 2,173 m) | [S4][S13][S14][S15] |
| **Gulmarg town** (IMD station 42026) | **2,650 m** (station 2,655 m) | [S1][S2][S16] |
| Kongdoori (Gondola Phase 1 top station) | 3,050–3,080 m ("2,600 m" in one encyclopaedia line is inconsistent with every other source) | [S1][S5][S6] |
| Gondola Phase 2 top station (Apharwat shoulder) | 3,950–3,980 m | [S7][S8][S6] |
| Apharwat summit | 4,200–4,390 m depending on source (4,200 / 4,267 / 4,390 m) | [S6][S9][S17] |

**Elevation range of the study box:** the Copernicus GLO-30 terrain sampled for the
cache runs from **1,516.5 m** (valley floor near Baramulla, north-west corner) to
**4,326.2 m** (Apharwat ridge), see [04_dataset_inventory.md](04_dataset_inventory.md)
§3.1. `geoff_config` records the planning range as 1,550–4,700 m.

**Reference elevation for GEOFF:** **2,650 m** — Gulmarg town / the IMD station
elevation, not the Tangmarg valley floor. This is the elevation the forecast is
requested for, the elevation whose snow depth is "the valley band" for closure
thresholds, and the default reading elevation for Storm Lab.

---

## 4. Winter climate and snowfall

### 4.1 IMD station normals and extremes (station 42026, Gulmarg)

| Indicator | Value | Source |
|---|---|---|
| January normal (1981–2010): average daily maximum | 0.5 °C | [S16] |
| January normal (1981–2010): average daily minimum | −7.7 °C | [S16] |
| January normal (1981–2010): monthly rainfall | 158.2 mm | [S16] |
| January record high | 11.5 °C (8 Jan 1971) | [S16] |
| January record low | −19.8 °C (4 Jan 1991) | [S16] |
| Wettest January on record | 391.2 mm (1992) | [S16] |
| Wettest January day on record | 270.3 mm (27 Jan 1957) | [S16] |
| Recent January monthly totals | 2017: 383.4 mm · 2020: 255.2 mm · 2021: 135.0 mm · 2018: 16.8 mm | [S16] |

IMD's table reports **precipitation** (rain-gauge equivalent), not fresh-snow
depth. 158.2 mm of January precipitation is not "158 cm of snow" and must not be
presented as such; the snow-to-liquid ratio is exactly what `geoff/forecast/`
models.

### 4.2 Snowfall — what is and is not documented

* Commercial ski sources put average annual snowfall at roughly **10–15 m**
  (≈ 14 m widely quoted, 20 m in 2004–05), while conceding the figure is "not
  well documented" [S18][S13]. These are resort-side estimates, not a station
  record; treat as soft context only.
* A 2026 review of "Gulmarg snowfall by year" found no clean official full-season
  snowfall table and explicitly lists why online totals differ (different
  measurement periods: 130 cm is a January estimate, not a season total) [S19].
* Documented event figures that are traceable: ≈ 5 feet (≈ 1.5 m) of snow in the
  week before 22 Feb 2024 [S20]; 150–200 cm of new snow onto a weak snowpack
  between 3,000 and 4,000 m in late January 2026 (Gulmarg Avalanche Centre
  advisory, 27 Jan 2026) [S21].
* Winter season: snow accumulation is generally **December–March**; the ski season
  on the upper mountain runs roughly January–March [S6][S18].

**Modelling consequence:** the forecast chain must rely on forecast/reanalysis
data (Open-Meteo, ERA5), not on an assumed "average snowfall". Snow depth is a
state estimate, not an observed measurement, unless a real station is cited.

---

## 5. Access: the road, winter restrictions and closure practice

### 5.1 Geometry

* Gulmarg is reached by a single main road from **Tangmarg**, ≈ **13 km** of
  climbing switchbacks through pine forest (local sources give 11–16 km depending
  on where you start); 30–45 minutes in clear weather [S4][S13][S22].
* Tangmarg is ≈ 38–39 km from Srinagar and ≈ 49 km from Srinagar airport [S4].
* The road passes **Baba Reshi** between Tangmarg and Gulmarg [S22]; Kunzer lies
  west of Tangmarg on the Kushal Nagar–Tangmarg road (OSM: way through 34.084,
  74.501).
* There is **no alternate paved road** into Gulmarg in the OSM extract; the OSM
  network inside the box contains the approach road, local Gulmarg lanes, and
  tracks/water channels/trails leading toward the ridge (see §5.4 and
  [04_dataset_inventory.md](04_dataset_inventory.md)).

### 5.2 Winter traffic regime (documented, repeated every winter)

Traffic Police / district administration advisories in 2025 and 2026 show a
consistent winter regime on the Tangmarg–Gulmarg road:

| Measure | Documented 2024–26 | Source |
|---|---|---|
| Heavy vehicles barred (tempo travellers, public-service vehicles, any vehicle with > 10 seats) from the Tangmarg–Gulmarg stretch in snow conditions | Dec 2025, Mar 2025 | [S23][S24][S25] |
| Passengers staged at designated holding/parking areas (Tangmarg, or Kunzar at times) and transferred to light motor vehicles | Dec 2025, Mar 2025 | [S23][S24] |
| **Anti-skid chains mandatory** for any vehicle continuing beyond Tangmarg/Kunzar; 4×4 with chains recommended, hatchbacks/sedans discouraged (Jan 2025 advisory) | Jan 2025, Dec 2025, Mar 2025 | [S23][S25][S26] |
| Restrictions imposed when snow is falling/expected and lifted "till improvement in weather and road conditions" | Dec 2025 | [S23] |
| Road-clearance by Mechanical & Hospital Engineering Department with Border Roads Organisation support; on 12 Mar 2025 the town was described as temporarily isolated from Tangmarg and Baramulla | Mar 2025 | [S27] |
| Traffic congestion and stranded vehicles after fresh snowfall — reports in Jan, Mar, Feb and Dec 2025/26 (e.g. Chandilora–Gulmarg jam, 30 Dec 2025) | multiple | [S28][S29][S30][S31] |

The restriction wording is evidence that GeoFF's "has chains" lever is aligned
with an actual administrative practice — while remaining a **scenario lever**, not
a regulator. Chain advisories name the stretch as far as **Baba Reshi** as the steep
one (the January 2025 advisory says "snowing … on the Gulmarg-Tangmarg road"), and
the Greater Kashmir report of 30 Dec 2025 locates the worst jam "from Chandilora
to Gulmarg" [S31].

### 5.3 Weather-driven disruption (recent examples)

* 11–12 Dec 2026: heavy snowfall in Gulmarg two consecutive days; medium avalanche
  warning above 2,400 m in Bandipora/Ganderbal/Kupwara; mountain passes closed
  elsewhere [S32][S33].
* Feb 2026: fresh snowfall; traffic congestion reported on Tangmarg–Gulmarg road;
  JKDMA high-danger (red) avalanche warning above 2,500 m including Gulmarg [S30].
* 22 Dec 2025: first major spell of the season; restrictions on Tangmarg–Gulmarg
  road [S34].
* Feb 2024: heavy snowfall from 17 Feb; medium avalanche warning for Baramulla
  district on 21 Feb; fatal avalanche on 22 Feb (see §7) [S20][S35].

### 5.4 Off-road tracks toward the ridge

The Gondola carries passengers only 10:00–17:00 IST and **does not operate in
adverse weather**, and Phase 2 closes in high wind/bad weather [S7][S13]. Above the
Phase 2 top station the terrain toward Apharwat is open snow/rock; "access" is by
ski touring, hiking or helicopter — not by road [S9][S17]. The OSM extract holds
**no mapped aerialway (gondola/chairlift) geometry** and the summer tracks up the
Apharwat ridge are unpaved mountain tracks; `geoff/impact/network.py` therefore
treats points beyond 1,500 m from the drivable network as off-road (see
[04_dataset_inventory.md](04_dataset_inventory.md) §3.2 and the backend README).

---

## 6. Critical infrastructure inventory (documented features)

### 6.1 Health facilities

| Facility | Location | Evidence | Notes |
|---|---|---|---|
| **PHC Gulmarg** | Gulmarg (OSM: ≈ 34.0496, 74.3957; east side of the resort) | OSM [S36]; district/news [S37][S38] | Government Primary Health Centre. Pre-G20 upgrade: "X-ray, ECG … beds … oxygen" were stated to have been provided [S37]. 2016 reporting described serious gaps (single doctor, no ambulance, defunct X-ray) [S38]; 2013 reporting similar [S39]. **Current staffing, ambulance and bed availability: not verified.** |
| **CHC Tangmarg / Sub-District Hospital, Tangmarg** | Tangmarg (OSM: ≈ 34.0639, 74.4269; SDH ≈ 34.0632, 74.4266) | OSM [S36]; news [S37] | Block-level hospital on the approach road; also upgraded before G20 [S37]. In 2024 avalanche reporting the injured skier was "taken to a hospital in Srinagar" (not Tangmarg) [S40]. |
| **Sub-District Hospital Magam** | Magam/Kunzer area (in study box, NW) | news [S37] | Upgraded before G20 [S37]. |
| **District hospital (GMC & Hospital Baramulla, District Hospital Baramulla)** | Baramulla town (≈ 34.20, 74.34, inside study box) | District website [S12]; OSM [S36] | The district referral point, ≈ 40–50 km by road from Gulmarg via Tangmarg. |
| Private hospitals in Baramulla town (St Joseph's, North End, etc.) | Baramulla / Tapper / Pattan, inside or just at the box edge | District website [S12]; OSM [S36] | Nearest definitive care outside the valley. |
| Ambulances | — | — | Emergency number **108** (ambulance), **112** (ERSS) [S41][S12]. **Number and locations of ambulances serving Gulmarg: not verified.** |

The OSM extract returns **9 hospitals, 36 clinics (many tagged `healthcare=centre`),
2 doctors, 1 pharmacy** in the bounding box; most are in Baramulla town and
Tangmarg, with only PHC Gulmarg in the resort itself [S36] (own fetch, §3.2 of 04).
Each OSM record is **unverified**.

### 6.2 Police, fire, disaster management

| Function | Evidence |
|---|---|
| **Gulmarg Police** station | OSM node ≈ 34.0486, 74.3859 [S36] |
| Other OSM police records in box | 4 records total, two unnamed; none in Tangmarg town centre with a verified name [S36] |
| PCR Baramulla | 9596767768 (district website [S12]; advisory also cites SDPO Tangmarg 9596767705, SHO Tangmarg 9596767713, SHO Gulmarg 9596767715 [S26]) |
| District Emergency Operation Centre Baramulla | 01952234343 [S12] |
| J&K Tourism Helpline | 9560788884 (district site) / 1363 (national tourist helpline) [S12][S41] |
| **Fire station** | **None mapped inside the study box.** The district fire-service structure is not documented in any source located; a third-party listing places "Firestation Pattan" ≈ 19 km away [S41] and is **unverified**. GEOFF must show *no fire station in the study area* rather than invent one. |
| JKDMA avalanche warnings | Issued as district/altitude-banded bulletins (medium/high danger); reported in press with altitude bands, e.g. "high danger above 2,500 m including Gulmarg" (7 Feb 2026) [S30]; "medium above 2,400 m" (11 Dec 2026) [S32]. No public machine-readable feed located. |
| NDRF / SDRF | Not reported as the first responder in the incidents found; not modelled. |

### 6.3 Mountain rescue and snow safety

| Actor | Role per reporting | Source |
|---|---|---|
| **Gulmarg Ski Patrol** (Department of Tourism, J&K) | Patrolling and rescuing inside the ski area; first responder in the Feb 2024 avalanche | [S20][S42][S43] |
| **Gulmarg Avalanche Centre (GAC)** | Avalanche forecasting for the ski area; set up 2007; daily advisories through the season (archive shows advisories ending 26 Apr 2026, reopening December) | [S42][S21] |
| **J&K Police** | Joint rescue with Ski Patrol | [S20][S42] |
| **Indian Army** (Gulmarg Battalion Avalanche Rescue Team; High Altitude Warfare School teams) | Rescue near the ridge; the Army's ART reached the Feb 2024 victims | [S44][S45] |
| **Jawahar Institute of Mountaineering (JIM)** | Part of rescue teams | [S43] |
| **Helicopters** | Pressed into service in the Feb 2024 rescue (reported as IAF helicopters; "civilian helicopter" also described in visuals) | [S46][S43][S45] |

**No Ski Patrol base or GAC building is mapped in the OSM extract**, so the map is
explicit that these exist but their locations/response resources are not in the
data (honesty rule: show "not mapped", do not invent markers) [S36].

**Helicopter landing facilities:** no helipad is mapped in the OSM extract [S36];
no official helipad location or availability was found in public sources. News
reports confirm helicopters have been used for rescue in this terrain [S46][S43],
and heli-skiing is reported to operate from mid-January [S47]. The helicopter
module (§11 of the directive) must therefore be a **documented-facilities-only**
feasibility study; it may not place a landing site it cannot source.

### 6.4 Gondola (J&K Cable Car Corporation)

| Item | Value | Source |
|---|---|---|
| Operator | Jammu & Kashmir Cable Car Corporation | [S7] |
| Builder | Pomagalski (Poma), France | [S7] |
| Phase 1 | Gulmarg (2,650 m) → Kongdoori (~3,050–3,080 m); opened 1998 | [S7][S5][S6] |
| Phase 2 | Kongdoori → Apharwat shoulder (3,950–3,980 m); opened 28 May 2005 | [S7][S8] |
| Ride time | ≈ 9–10 min (Phase 1), ≈ 12 min (Phase 2) | [S7][S5] |
| Capacity | ≈ 600 passengers/hour (commonly quoted for the system) | [S8][S7] |
| Operating hours | 10:00–17:00 IST, weather-dependent; Phase 2 closes in high wind / bad weather | [S7][S13] |
| Queues / throughput under peak | "around 15,000 tourists enjoyed the Gondola ride" over Monday–Tuesday, 29–30 Dec 2025 (GDA CEO) | [S31] |

The Gondola is **not** a road and is **not** an emergency vehicle route; it is a
passenger ropeway that stops in the conditions when emergencies are most likely.
GEOFF may mention it as context (it is the only mechanised access to Kongdoori /
Apharwat), never as a dispatch route.

---

## 7. Hazard and emergency history (documented events)

| Date | Event | Sources |
|---|---|---|
| 2023 (winter) | Avalanche in a non-ski zone at Gulmarg killed two Polish skiers (reported by The Hindu as 2023) | [S42] |
| 17–22 Feb 2024 | Heavy snowfall from 17 Feb; medium-danger avalanche warning for Baramulla district on 21 Feb; **22 Feb 2024 avalanche at Army Ridge / Kongdoori** caught 8 people (7 Russian skiers + local guide), killing one 50-year-old Russian skier; 6 rescued by Ski Patrol, Police and Army; helicopters used; rescue took about an hour; Khelo India Winter Games were on at Kongdoori at the same time | [S20][S35][S42][S43][S40][S44][S45][S46] |
| 2017– | GAC advisories are daily in season; e.g. Jan 2026: 150–200 cm new snow onto a weak snowpack → "large naturally triggered avalanches on all aspects between 3,000–4,000 m" | [S21] |
| 7 Feb 2026 | JKDMA high-danger (red) warning above 2,500 m including Gulmarg; traffic congestion on Tangmarg–Gulmarg road | [S30] |
| 11–12 Dec 2026 | Heavy snowfall in Gulmarg two consecutive days; passes closed in J&K | [S32][S33] |
| Dec 2025 | First major snow spell of the season on 22 Dec; restrictions on the approach road; heavy New-Year week traffic | [S34][S23][S31] |
| Seasonal background | Prolonged dry spells happen (e.g. dry start Dec 2023 – mid-Jan 2024; "exceptionally dry" mid-Jan 2018) | [S20][S19] |

**Framing rule.** These are *incidents and warnings*, not a probabilistic risk
surface. GEOFF's hazard layers must not infer avalanche probability from terrain or
snowfall; the GAC and JKDMA produce advisories and are the only documented
authorities for them. Where GEOFF shows an avalanche susceptibility layer it is a
terrain triage index, labelled as such.

---

## 8. Tourism seasonality and peak periods

This is the empirical basis for the directive's Christmas / peak-tourism scenarios
(§14).

| Period | Documented figures | Source |
|---|---|---|
| **Christmas day 2025** (25 Dec) | 82 foreigners and 8,000 domestic tourists visited Gulmarg; hotel occupancy jumped from ≈ 20% to ≈ 70% on Christmas Eve | [S47][S48] |
| **Last week of Dec 2025** | > 50,000 tourists to Gulmarg including > 500 foreigners; "full hotel occupancy" | [S47] |
| **29–30 Dec 2025** | ≈ 15,000 tourists took the Gondola ride over two days; "all hotels running on 100 percent occupancy … booked till 31 January" (hotelier); massive jam on Chandilora–Gulmarg stretch; police staggered vehicle movement | [S31] |
| **31 Dec 2025** | > 8,000 tourists + 25 foreigners in Gulmarg; 100% occupancy of Gulmarg's **≈ 2,300 beds** in hotels and huts; average hotel occupancy up 60–70% vs Oct–Nov | [S47][S49][S50] |
| Season start (Dec 2025) | Before the first big snowfall: "comparatively low footfall"; hoteliers' bookings had collapsed after the 22 April 2025 Pahalgam attack (context for how volatile demand is) | [S31][S49] |
| Wider Kashmir | ≈ 10.47 lakh (1.047 million) domestic tourists in 2025 vs ≈ 26 lakh (2.6 million) in 2024 — a year shaped by the April 2025 attack and the subsequent recovery in December | [S49][S50] |
| Ski / heli-ski season | Season 1 Jan – 31 Mar (may extend); foreigners rise from mid-January; heli-skiing reported to begin mid-January | [S18][S47] |

**What this supports in the model.** Peak-winter demand is concentrated in the
**last week of December** and **1–2 January**, with a second foreign-skier season
from mid-January. On a peak day the resort holds roughly 2,300 formal beds plus
day visitors (8,000–15,000 people-day range from press reports), all arriving on
**one road** and leaving through **one road**, with a Gondola carrying at most
≈ 600 passengers/hour [S7]. Demand multipliers in scenarios are therefore
**ranges with stated assumptions**, derived from these reported counts — not exact
counts.

---

## 9. Population and exposure

* Census 2011: **Gulmarg (MC) — 1,965 residents in 77 households, 8.1 km² area**
  [S11]; the count is 1,957 male and 8 female (seasonal-worker settlement
  pattern), with no under-six children recorded [S11].
* The resident count is old and reflects a tiny permanent population; the
  year-round served population of the resort corridor (Tangmarg, Kunzer, villages
  in the box) is larger and is **not** given by this figure.
* The OSM extract carries **52 settlements** (1 city, 3 towns, 45 villages,
  3 hamlets) in the box [S36].
* No open, current gridded population dataset for this box was acquired (WorldPop
  is global but was not fetched and must not be assumed). Any exposure layer must
  say which population basis it uses.

---

## 10. Data landscape — what exists to support GEOFF

| Dataset / source | Status for this workspace | Notes |
|---|---|---|
| Copernicus DEM GLO-30 (via MPC STAC) | **Acquired** | 30 m native, resampled to the 500 m working grid; §3.1 of 04 |
| OpenStreetMap (Overpass + mirrors) | **Acquired** | Roads, settlements, health, police, accommodation, peaks, passes, waterways; §3.2 of 04 |
| Open-Meteo operational forecast | **Acquired snapshot** | 216 hourly records, 14–22 Dec 2026 at 2,650 m; §3.3 of 04 |
| Open-Meteo ERA5 archive (reanalysis) | Available via the same API, **not yet fetched for Gulmarg** | Needed for hindcast/replay validation (step 5 of §17) |
| NOAA GHCN daily stations | Global inventory available via tools already in `geoff/sources/stations.py`; **no Gulmarg analysis done yet** | Needs a station-inventory run for the box (step 13 D in audit) |
| IMD station data (Gulmarg 42026) | Public monthly extremes page only; **no machine-readable daily data located** | Cite the extremes page [S16]; do not present as a series |
| Gulmarg Avalanche Centre advisories | Public HTML archive [S21]; **no API** | Could be archived by hand for replay; advisories are guidance, not probability forecasts |
| JKDMA warnings | News-reported only; **no feed located** | Record as events with source URL |
| Traffic counts, parking capacity, vehicle volumes | **Not acquired — no open dataset located** | Traffic module must be assumption-driven until a real count is sourced |
| Hotel/bed capacity and occupancy time series | Only press snapshots (2,300 beds; 100% on 31 Dec 2025) | Use as documented scenario inputs with citations |
| Road closure / clearance log | **None located** | Restrictions reported in advisories only |
| Ambulance/fire/NDRF resource locations | **None located** (fire station: none in box) | Model must not invent facilities; show "not mapped" |
| Helipad / helicopter availability | **None located** | Facility inventory is empty; no claim of availability |
| Population (gridded, current) | Not acquired | Use Census 2011 with its caveat, or state "no exposure basis" |
| Historical event catalogue (Gulmarg) | **Not yet defined** in `geoff_config.HISTORICAL_EVENTS`; Manali events remain there | Only events in §7 with sources may be added; each needs a negative control |

---

## 11. What this means for the model (and what it must not claim)

1. **Study area:** box `74.22–74.54 E, 33.93–34.26 N` is justified by the
   nearest-facility chain (Gulmarg → Tangmarg → Baramulla) and the ridge. Do not
   shrink it to the resort meadow.
2. **Reference elevation = 2,650 m** (Gulmarg town / IMD station). Tangmarg
   (~2,100–2,170 m) is inside the box but is the *approach*, not the valley key.
3. **Forecast elevation** is requested at 2,650 m (as the existing forecast cache
   shows); lapse-rate downscaling handles the ridge up to ≈ 4,300 m.
4. **Road closure thresholds remain assumptions.** Public sources document the
   *administrative practice* (heavy vehicles held, chains mandatory, 4×4 advised,
   road occasionally closed for clearance), not a snow-depth threshold for each
   road class. The class-based thresholds in `geoff_config` stay stated planning
   assumptions unless a source says otherwise.
5. **Chains lever** matches a real policy tool (mandatory anti-skid chains beyond
   Tangmarg) but remains a hypothetical scenario lever in GEOFF (assumed speed
   factor, not fitted).
6. **Emergency-response numbers are simulations.** No public source gives
   observed response times for Gulmarg; the 2024 avalanche rescue "about one hour"
   [S46] involved helicopters and specialist teams at a known site and is not a
   response-time benchmark.
7. **Facilities shown must exist in the dataset** (OSM, unverified). No fire
   station, no Ski Patrol base, no GAC building, no helipad in the extract → the
   map shows those as *not mapped*, not as absent in reality and not as invented
   points.
8. **Avalanche:** GAC/JKDMA issue warnings; GEOFF never computes avalanche
   probability. If a susceptibility index is shown, it is a terrain triage layer
   labelled as such.
9. **Tourism scenarios** are anchored on the reported counts in §8 and always
   labelled simulated; demand multipliers are assumptions.

---

## 12. Sources

**Official / statutory (O)**

- [S2] / [S16] India Meteorological Department, station 42026 Gulmarg — January
  normals and extremes: <https://city.imd.gov.in/citywx/extreme/JAN/gulmarg2.htm>
- [S11] Census of India 2011, Baramula district handbook (village and town
  directory, Gulmarg MC row) — town area, households, population:
  <https://www.censusindia.gov.in/nada/index.php/catalog/497/download/1636/DH_2011_0108_PART_B_DCHB_BARAMULA.pdf>
  ; town profile: <https://www.censusindia2011.com/jammu-kashmir/baramula/tangmarg/gulmarg-mc-population.html>
- [S12] District Baramulla official website — health facilities:
  <https://baramulla.nic.in/public-utility-category/hospitals/> ; emergency
  contacts (District Emergency Operation Centre 01952234343, Police Control Room
  9596767768, Tourism Helpline 9560788884, ERSS 112): <https://baramulla.nic.in/>

**Reference / encyclopaedic (R)**

- [S1] Wikipedia, "Gulmarg": <https://en.wikipedia.org/wiki/Gulmarg>
- [S4] Wikipedia, "Tangmarg": <https://en.wikipedia.org/wiki/Tangmarg>
- [S7] Wikipedia, "Gulmarg Gondola": <https://en.wikipedia.org/wiki/Gulmarg_Gondola>
- [S9] Wikipedia, "Apharwat Peak": <https://en.wikipedia.org/wiki/Apharwat_Peak>

**News reporting (N)**

- [S20] Reuters, 22 Feb 2024 — avalanche kills Russian skier; 5 feet of snow in the
  week before: <https://www.reuters.com/world/india/avalanche-indian-kashmir-kills-one-foreign-skier-traps-several-others-2024-02-22/>
- [S23] Hindustan Times, 22 Dec 2025 — first major snow spell; tempo travellers/PSVs/>10 seaters halted Tangmarg–Gulmarg; anti-skid chains mandatory:
  <https://www.hindustantimes.com/india-news/snowfall-hits-kashmir-as-40-day-harshest-phase-of-winter-begins-101766345196556.html>
- [S24] Rising Kashmir, 29 Dec 2025 — restrictions from 31 Dec 2025; holding areas at Tangmarg; chains mandatory:
  <https://risingkashmir.com/traffic-police-kashmir-issues-advisory-amid-snowfall-forecast/>
- [S25] Kashmir Patriot, 4 Mar 2025 — restrictions beyond Kunzar; anti-skid chains:
  <https://www.kashmirpatriot.com/traffic-advisory-issued-for-gulmarg-route-amid-slippery-road-conditions/>
- [S26] Kashmir Square, 19 Jan 2025 — 4×4 with anti-skid chains advisory; control-room phone numbers:
  <https://kashmirsquare.com/gulmarg-snowfall-advisory-issued-for-travellers>
- [S27] Kashmir Ahead, 12 Mar 2025 — snow-clearance operations; temporary isolation from Tangmarg and Baramulla; BRO support:
  <https://kashmirahead.com/gulmarg-snow-clearance-operations-strengthen-to-restore-connectivity/>
- [S28] Kashmir Ahead, 15 Mar 2025 — fresh snowfall triggers traffic jams:
  <https://kashmirahead.com/snow-chaos-in-gulmarg-fresh-snowfall-triggers-traffic-jams-on-highway/>
- [S30] Zee News, 7 Feb 2026 — JKDMA high-danger warning above 2,500 m including Gulmarg; traffic congestion Tangmarg–Gulmarg road:
  <https://zeenews.india.com/india/j-k-fresh-snowfall-blankets-kashmir-hills-avalanche-warnings-issued-in-several-districts-3014639.html>
- [S31] Greater Kashmir, 30 Dec 2025 — ~15,000 Gondola riders in two days; 100% occupancy booked to 31 Jan; Chandilora–Gulmarg jam:
  <https://www.greaterkashmir.com/front-page-2/fresh-snow-sparks-tourism-revival/>
- [S32] Greater Kashmir, 11 Dec 2026 — medium-danger avalanche warning (Bandipora, Ganderbal, Kupwara above 2,400 m):
  <https://www.greaterkashmir.com/jammu-kashmir/medium-danger-avalanche-warning-issued-for-three-jk-districts-12899774>
- [S33] Kashmir Media Service, 11 Dec 2026 — Gulmarg heavy snowfall second consecutive day:
  <https://kmsnews.org/kms/2026/12/11/heavy-snowfall-rain-lash-iiojk-avalanche-warning-issued-in-three-districts.html>
- [S34] Hindustan Times, 22 Dec 2025 — (see [S23])
- [S35] The Hindu, 22 Feb 2024 — avalanche on Kongdoori slopes; helicopters; ~1 hour rescue; medium warning on 21 Feb:
  <https://www.thehindu.com/news/national/avalanche-hits-gulmarg-ski-slopes-one-dead-one-missing/article67874056.ece>
- [S37] Medical Buyer, 15 May 2023 — G20 preparatory upgrades: SDH Magam, SDH Tangmarg, PHC Gulmarg; X-ray, ECG, beds, oxygen:
  <https://medicalbuyer.co.in/g20-several-hospitals-upgraded-in-jk/>
- [S38] Kashmir Observer, 3 Feb 2016 — PHC Gulmarg described as lacking medicines, ambulance, working X-ray:
  <https://kashmirobserver.net/2016/02/03/phc-at-ski-resort-gulmarg-in-shambles/>
- [S39] Kashmir Life, 14 Jul 2013 — "Band-Aid Tourism" (Gulmarg health services):
  <https://kashmirlife.net/band-aid-tourism-36518/>
- [S40] Rising Kashmir, 22 Feb 2024 — avalanche at Army Ridge; injured skier taken to Srinagar:
  <https://risingkashmir.com/russian-skier-died-in-gulmarg-avalanche-six-others-rescued/>
- [S42] The Hindu, 23 Feb 2024 — Gulmarg Avalanche Centre (set up 2007); avalanche triggered by skiers in non-ski zone; 2023 avalanche killed two Polish skiers; GAC advisories:
  <https://www.thehindu.com/news/national/russian-skiers-triggered-avalanche-paid-no-heed-to-advisory-gulmarg-avalanche-centre/article67878830.ece>
- [S43] The Statesman, 22 Feb 2024 — Army, Tourist Ski Patrol Police, Jawahar Institute of Mountaineering, IAF helicopters; Khelo India Winter Games:
  <https://www.thestatesman.com/india/one-russian-skier-killed-in-gulmarg-avalanche-six-rescued-1503272174.html>
- [S44] NDTV, 22 Feb 2024 — Army Avalanche Rescue Team (Gulmarg Battalion), HAWS teams:
  <https://www.ndtv.com/india-news/many-skiers-including-foreigners-missing-after-massive-avalanche-in-j-ks-gulmarg-5106023>
- [S45] Indian Express, 22 Feb 2024 — Ski Patrol + J&K Police rescued 5 Russian skiers and a guide at Army Ridge; medium warning 21 Feb:
  <https://indianexpress.com/article/india/one-foreigner-dead-another-missing-in-gulmarg-avalanche-9175206/>
- [S46] The Hindu, 22 Feb 2024 — (see [S35]) helicopters pressed into service
- [S47] Hindustan Times, 9 Jan 2026 — >50,000 tourists in last week of Dec 2025 (>500 foreigners); Christmas 8,000 domestic + 82 foreigners; 31 Dec 8,000 + 25; heli-skiing from mid-Jan:
  <https://www.hindustantimes.com/cities/chandigarh-news/white-healer-snow-brought-back-tourists-to-kashmir-101767900105588.html>
- [S48] The Hindu, 25 Dec 2025 — occupancy jumped from ~20% to ~70% on Christmas Eve; ~2,300 beds:
  <https://www.thehindu.com/news/national/jammu-and-kashmir/this-winter-christmas-festivities-liftspirit-of-moribund-kashmir-tourism/article70437521.ece>
- [S49] The Hindu, 1 Jan 2026 — Gulmarg 2,300 beds 100% occupancy on 31 Dec 2025; 10.47 lakh domestic tourists in 2025 vs 26 lakh in 2024:
  <https://www.thehindu.com/news/national/jammu-and-kashmir/kashmir-golden-triangle-tourist-spots-register-100-hotel-occupancy-on-new-years-eve-officials/article70461170.ece>
- [S50] The Hindu BusinessLine, 30 Dec 2025 — hotel occupancy up 60–70% vs Oct–Nov; 1.58 crore tourist arrivals 2025 vs 2.36 crore 2024:
  <https://www.thehindubusinessline.com/news/national/gulmarg-turns-into-new-year-hotspot-as-fresh-snow-looms/article70453203.ece>

**Commercial / operator / third-party (C)**

- [S5] Directorate of Kashmir Tourism, "Gulmarg" — altitude 2,650 m; Phase 2 3,980 m; snow December–March:
  <https://www.kashmirtourismofficial.com/gulmarg.html>
- [S6] Incredible India, "Thrilling adventure experiences in Gulmarg":
  <https://www.incredibleindia.gov.in/en/jammu-and-kashmir/gulmarg/thrilling-adventure-experiences-in-gulmarg>
- [S8] WorldAtlas, "Gulmarg, India" — first stage Kongdoori 3,080 m; second stage 3,950 m; ~600 passengers/hour:
  <https://www.worldatlas.com/cities/gulmarg-india.html>
- [S13] Gulmarg Ski Resort, "Getting here / getting around" — Srinagar 1,585 m, Tangmarg 2,130 m, 13 km switchbacks:
  <https://gulmargskiresort.com/getting-here-getting-around/>
- [S14] PeakVisor, "Tangmarg" — 2,168 m: <https://peakvisor.com/poi/tangmarg.html>
- [S15] Grokipedia, "Tangmarg" — 2,173 m (third-party encyclopaedia, low weight):
  <https://grokipedia.com/page/tangmarg>
- [S17] Bout India, Gulmarg — Apharwat 4,267 m:
  <https://www.boutindia.com/destinations/north-india-1/jammu--kashmir/gulmarg>
- [S18] SkiGulmarg FAQ, "Snow & skiing" — annual snowfall ~14 m (not well documented); Jan/Feb/Mar mean −6.4/−3.4/−1.6 °C; ski season Jan 1–Mar 31:
  <https://skigulmarg.com/faq/snow-and-skiing>
- [S19] Skiing in Gulmarg, "Gulmarg snowfall data by year" (22 Aug 2026) — no single official season-total table; 2024 dry start then ~5 ft in a week; 2018 dry January:
  <https://skiingingulmarg.in/gulmarg-snowfall-data-by-year/>
- [S21] Gulmarg Avalanche Center — archived advisories (season runs to late April; 27 Jan 2026 advisory 150–200 cm new snow):
  <https://gulmargac.in/archive>
- [S22] Skiing in Gulmarg, "Tangmarg to Gulmarg distance" — ~13 km, 30–45 min, route via Baba Reshi:
  <https://skiingingulmarg.in/tangmarg-to-gulmarg-distance/>
- [S29] Kashmir Ahead, 15 Mar 2025 — (see [S28])
- [S41] JanWatchdog, "Safety and help in Gulmarg" — third-party helpline listing (112, 108, 1363); nearest fire station "Pattan ~19 km" **unverified**:
  <https://www.janwatchdog.in/tourism/jammu-and-kashmir/gulmarg/help>
- [S36] OpenStreetMap extract fetched 2026-12-16 by this workspace — primary record in
  [04_dataset_inventory.md](04_dataset_inventory.md) §3.2 (not a web citation).

Some ids in the list above are referenced more than once; ids not used in the text
are omitted rather than renumbered, so cross-references stay stable if the note is
extended.

---

## 13. Open questions carried into the dataset work

1. Which GHCN/IMD stations in or near the box have actual daily records, and is ERA5
   a credible substitute for replay validation at 2,650 m? (step 5 of §17)
2. Is there any machine-readable source for road status/closure on the
   Tangmarg–Gulmarg road (district police / traffic Twitter-X handle / PWD)? None
   located so far.
3. Hotel/bed counts per settlement (2,300 beds in Gulmarg is a press figure; does
   the Tourism Department publish a register?).
4. Any documented helipad coordinates near Gulmarg (the extract has none).
5. Confirm whether the "Sub District Hospital" OSM node near Tangmarg is SDH
   Tangmarg (names in OSM are inconsistent: "Sub District Hospital", "CHC TANGMARG").
