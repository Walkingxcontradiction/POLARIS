# What GEOFF cannot do

> **Correction, 14 December 2026.** Two entries in an earlier version of
> this document were wrong, and wrong in the worst way: they asserted that
> data was unavailable without anyone having checked. Both have been
> corrected below and the sources are now in use. The habit that produced
> them is worth naming, because a limitations document that invents
> limitations is as misleading as a results page that invents results.
>
> | Claimed | Actually |
> |---|---|
> | "No ground weather station in the upper Beas valley is reachable" | Three NOAA GHCN stations sit in the study area and download freely with no key. Their records end in 1970, which is a real but much narrower limitation |
> | "No calibrated orographic gradient exists for this valley" | Those stations give one: winter precipitation falls about 16% across the Rohtang divide, roughly −21% per kilometre |


This document exists because a resilience tool that overstates its own
reach is worse than no tool. Everything below was found by building and
testing GEOFF, not anticipated in advance, and several items were
discovered only because a result looked wrong and was investigated.

---

## 1. GEOFF is not an emergency-warning authority

It declines questions about evacuation and safety outright rather than
hedging. Operational guidance for this valley comes from the India
Meteorological Department and the Himachal Pradesh State Disaster
Management Authority. GEOFF is a research and planning tool.

---

## 2. It does not forecast the weather

GEOFF takes an external forecast and transforms it. The precipitation and
temperature come from Open-Meteo's national NWP models; GEOFF adds
elevation downscaling, independent precipitation-phase partitioning,
temperature-dependent depth conversion, and everything downstream of that.

**The precipitation uncertainty of the driving forecast is not quantified
anywhere in GEOFF and is very likely the largest single source of error in
any snowfall figure it reports.** A single deterministic run carries no
information about its own spread. GEOFF reports phase-method spread and
snow-to-liquid spread, which it can compute, and says plainly that it is
not reporting the term that probably dominates.

---

## 3. It does not simulate storms

There is no atmospheric dynamics, moisture transport, orographic lifting or
cloud microphysics anywhere in GEOFF. The Storm Scenario Lab changes the
weather **inputs** and pushes them through the same downstream model as the
live forecast. The downstream chain is real; the weather assumption is an
assumption, and every scenario is labelled HYPOTHETICAL.

---

## 4. Orographic precipitation gradient: partly answered, and not in the direction assumed

GEOFF applies **no** orographic enhancement. An earlier version of this
document justified that by saying no calibrated gradient existed. One does,
and GEOFF now derives it from the station records in §11b.

Observed winter (December to March) mean monthly precipitation:

| Station | Elevation | Side of Rohtang | Winter mean | Samples |
|---|---|---|---|---|
| Kothi | 2,438 m | south, Beas valley | 199 mm | 15 to 16 per month |
| Koksar | 3,204 m | **north, Lahaul** | 169 mm | 13 to 14 per month |

Precipitation **falls** by about 16% over 766 m of ascent, roughly **−21%
per kilometre**, across the Pir Panjal crest.

Two consequences:

1. Applying no enhancement is better supported than it was presented as
   being. For the upper study area it is close to what the observations show.
2. The scenario lab's +40%/km case, which raises the peak-band total from
   370 cm to 876 cm, is **wrong in the wrong direction** north of Rohtang.
   It remains in the lab as a sensitivity bound, now labelled as
   contradicted by local observations rather than as a plausible
   alternative.

What is still genuinely missing is a gradient *within* the Beas valley
south of the pass. The Manali station has only seven complete winter
months, too few to anchor the low-elevation end, so GEOFF excludes it from
the fit and says so.

A caution on the observations themselves: high-altitude gauges under-catch
snow in wind, often by tens of percent. The Koksar figure is therefore more
likely understated than overstated, and the real cross-divide contrast may
be smaller than 16%.

---

## 5. Constant lapse rates cannot represent inversions

Temperature is lapsed at a fixed 6.0 °C/km and dew point at 2.0 °C/km.
During clear, calm winter nights the valley floor is frequently **colder**
than the slopes above it, which is the exact opposite of what a constant
lapse rate predicts. Valley cold pools, inversions and wind channelling are
all unrepresented.

Above about 3,000 m the downscaled relative humidity saturates at 100% and
stops carrying information into the phase calculation.

---

## 6. The access model has a ceiling, and a floor

**Ceiling.** Road closure is modelled by class against a snow-depth
threshold. Once fresh 24-hour snowfall reaches the trunk-road threshold of
40 cm, every class is shut and the whole network is at walking pace. Above
that point GEOFF cannot distinguish a 50 cm storm from a 115 cm one: both
produce identical access figures. The useful discriminating range is
roughly 0 to 40 cm of 24-hour snowfall.

**Floor.** The same class-uniform rule shuts residential streets at 15 cm.
Because nearly every settlement reaches the network through a local street,
vehicle access to all 132 settlements fails at once somewhere around 25 to
30 cm. That cliff is a property of the thresholds, not of Manali. GEOFF
therefore reports an **effective** journey time that allows movement over a
closed road at walking pace, and that is the metric that discriminates. A
saturation guard fires automatically and says so when the vehicle metric
has stopped carrying information.

The closure thresholds themselves are **GEOFF planning assumptions**. The
Border Roads Organisation's actual criteria and clearance rates are not
published in any retrievable form.

---

## 7. Travel times are optimistic in absolute terms

Free-flow times on an unrestricted graph: no junction delays, no turn
restrictions, no one-way handling, no traffic, and ploughing represented
only as a class-wide speed factor. **The change between conditions and the
order in which places lose access are the trustworthy outputs; the absolute
minutes are not.**

---

## 8. The study boundary creates artefacts, which are reported separately

Twelve settlements sit beside a road whose connection to a hospital runs
outside the bounding box. An earlier version reported these as isolated,
which was a finding about GEOFF's bounding box presented as a finding about
the valley. They are now a distinct state, excluded from the "first to lose
access" table and named explicitly.

One settlement, Joling, has no motorable road within 1.5 km. In Himachal
many hamlets are genuinely reached on foot, so this may be real; GEOFF
cannot distinguish a genuine footpath village from an OSM gap.

---

## 9. GEOFF cannot say how many people are affected

Three of 132 settlements carry a population tag in OpenStreetMap. GEOFF
therefore counts **settlements**, which is exact, and reports known
population as an explicit **lower bound**. It does not estimate the rest.

A single "people affected" figure would be the most quoted number GEOFF
produced and the least defensible. WorldPop gridded population would supply
one and is catalogued as manual-download-only, so the gap is identified
rather than papered over.

**Residents and visitors cannot be separated**, as the brief asks, because
no visitor-occupancy data exists for Manali in any reachable source.
Accommodation counts (207 OSM features) show where visitors concentrate,
not how many are present.

---

## 10. Avalanche susceptibility is not an avalanche forecast

A danger rating requires snowpack stratigraphy: layer structure, weak
layers, bonding history. None of that is observable from any data GEOFF can
obtain. What terrain supports is a **susceptibility index**: which slopes
can avalanche and whether recent weather has loaded them. It is a filter for
attention. It must not be converted to a European danger scale value, used
for route selection, or treated as a substitute for an avalanche bulletin.

---

## 11a. The negative control FAILS

This is the most important negative result GEOFF produced about itself, so
it is stated before the methodology rather than after it.

Over the dry-period control window GEOFF produced snow on **3 of 11 days**
that ERA5-Land records as dry: a false-alarm rate of 0.27 against a pass
threshold of 0.09. Across the two scorable events GEOFF detected every snow
day the reference records (hit rate 1.0) but **half the days it called
snowy, the reference calls dry** (false-alarm ratio 0.5), with a systematic
bias of **+1.36 cm/day**.

On this evidence **GEOFF over-produces snow on marginal days.**

The failure cannot be cleanly attributed, and both readings are live:

- GEOFF's phase model may be too eager. The Jennings bivariate form puts the
  50% rain-snow threshold near +1.4 °C at 90% humidity, so marginal days are
  partitioned towards snow more readily than a threshold scheme would.
- ERA5-Land may under-report snowfall at this elevation. In the January 2024
  window the same reference reports 255 mm of precipitation, **zero**
  snowfall and a **rising** snow depth simultaneously. Those statements
  cannot all be true.

Settling this needs station observations from the upper Beas valley, which
GEOFF cannot obtain. It stands as an open question, and anyone using GEOFF's
snowfall figures should treat marginal-day snow as more likely to be
over-stated than under-stated.

---

## 11b. Station observations exist, but not for the right years

Three NOAA GHCN-Daily stations sit in or beside the study area and download
freely with no API key:

| Station | Elevation | Distance from centre | Record | Winter months |
|---|---|---|---|---|
| MANALI | 2,039 m | 3.7 km | 1968-1970 | 7 |
| KOTHI OBSY | 2,438 m | 8.9 km | 1951-1970 | 62 |
| KOKSAR OBSY | 3,204 m | 20.3 km | 1951-1970 | 54 |

They hold **precipitation only** and their records **end in 1970**. So:

- they cannot validate a 2024 or 2025 hindcast, which is what the original
  "no station is reachable" claim was reaching for, and the hindcast
  remains model against model;
- they cannot constrain the lapse rate, because there is no temperature;
- they say nothing directly about snowfall, because gauge totals are water
  equivalent with no phase;
- they **can** establish an observed winter climatology and the
  cross-divide gradient in §4, which is a real gain.

---

## 11. The hindcast is model against model

GEOFF's snowfall estimate is compared with ERA5-Land's own snowfall field.
**Agreement shows GEOFF reproduces ERA5, not that either is right.** There
is no ground station in the upper Beas valley that GEOFF can reach, so
observational validation is simply not available and no claim of forecast
accuracy is made.

Two further honest notes:

- For some windows ERA5-Land reports substantial precipitation, **zero**
  snowfall and a **rising** snow depth simultaneously. Those statements
  cannot all be right. GEOFF detects the degenerate case, declines to
  report hit rate and false-alarm ratio (which would be 1.0 by construction
  against an all-zero reference), and says why. This inconsistency is part
  of what motivated independent phase repartitioning.
- There is **no data leakage**, because nothing is fitted. The Jennings
  coefficients are published, the lapse rate is a physical constant, and the
  snow-to-liquid curve is a fixed empirical relationship. No parameter was
  chosen by looking at the validation events, so there is no training set
  for a test set to leak from. A dry-period negative control is included so
  that a tuned model would betray itself.

---

## 12. Terrain limitations

The Copernicus DEM has 30 m posts and is a **surface** model. It averages
the ground around sharp features, so summits read low: Indrasan is tagged
6,221 m in OSM and reads 6,095 m in the DEM, and Rohtang Pass is documented
at 3,978 m and reads 3,962 m. Against 67 OSM elevation tags the median
difference is −14 m, but 65 of those tags are on summits and cols, so the
check mostly measures how a 30 m DEM samples sharp relief rather than
whether it is correctly registered. Only two tagged features sit on gentle
ground, which is too few to estimate a georeferencing bias.

Road gradients are left **undefined** on edges shorter than the 30 m DEM
baseline. Filling them in produced 444 edges above 60% and a maximum of
178%, which is a 60-degree road. Of the gradients that are resolved, 3.3%
still exceed 40%, mostly on tracks whose OSM geometry is too coarse to
capture switchbacks.

---

## 13. Infrastructure is unverified

Every feature is as recorded in OpenStreetMap. A hospital marker means OSM
records a hospital there. It is not a confirmation that the facility exists,
is open, is staffed, or has capacity. Seventy-two road segments are tagged
as bridges and are drawn distinctly because they are where a corridor is
severed first, but GEOFF has no data on their condition, load rating or
flood clearance.

---

## 14. Indian Earth observation is catalogued but not in use

- **Bhoonidhi (NRSC/ISRO)** answered HTTP 401 in 1,941 ms, which confirms
  the service exists and requires registration plus NRSC enablement.
- **Bhuvan** timed out after 21.9 s. **MOSDAC** reset the connection after
  18.5 s.
- **CartoDEM, VIIRS, IMD and HP-SDMA** are manual download only.

This is reported as it is. The directive asked for the actual availability
of each source to be investigated rather than assumed, and for several
Indian services the honest answer is that they are not programmatically
reachable from here.

---

## 15. Known failure modes found during development

Recorded because they are instructive, and because each is now guarded by a
regression test.

| Failure | Consequence if unguarded |
|---|---|
| Jennings pressure coefficient fed hPa instead of kPa | The logistic saturates and the trivariate method returns **zero snow at every temperature** |
| Stale-cache fallback matched on location only | A request for the February 2024 storm was served **December 2023** data, under the February event's name |
| `(lon, lat)` passed as `(lat, lon)` | Manali's coordinates are both valid when swapped; GEOFF forecast the **Arctic Ocean** and nothing in the numbers looked wrong |
| Settlements snapped to the nearest road node of any component | Solang Valley snapped to a seven-node fragment 43 m away and was reported as having **no road access** |
| Structural isolation test run under snow conditions | Every snow-closed settlement was relabelled a boundary artefact, silently **disabling the saturation guard** |
| Aspect NaN on flat ground | A flat valley floor or lake renders as a **hole** in the terrain texture |
| Nearest-neighbour sampling along a profile | 228 m of **phantom ascent** over a 15.6 km corridor, on the metric a route assessment turns on |
| Cumulative period total fed to the road-closure model | All seven storm scenarios produced **identical** access results |
| Probe records stored `last_probe_utc`, the view read `checked_at` | The "tested at" column was **blank on every row** of the Data Observatory, so a user could not tell whether a status was minutes or days old |
| No request accounting against a provider's free quota | A retry loop and per-build refetches **exhausted a whole day's quota**, after which the application ran silently on a 27-hour-old cache |
| A single weather provider with no fallback | That quota exhaustion took every weather-derived view down with it |
| Hazard code assumed every provider supplies wind gusts | The fallback provider has none, producing an all-NaN warning and a NaN severity, where the correct answer is **unassessable** |
| Limitations asserted without checking | Two documented "gaps" were not gaps at all; see the correction at the top of this document |

The guards are in `tests_geoff/`, which holds 124 tests.
