# GEOFF: methods

Companion to [GEOFF_README.md](GEOFF_README.md) and
[GEOFF_LIMITATIONS.md](GEOFF_LIMITATIONS.md). This document records what
GEOFF computes and why, with the numbers it produced on the Manali study
area so results can be reproduced and disagreed with.

---

## 1. Precipitation phase

### The problem

Calling precipitation snow below 0 °C is wrong in both directions. Jennings
et al. (2018), from 17.8 million Northern Hemisphere observations, found the
temperature at which rain and snow fall with equal frequency averages
**1.0 °C**, ranging **−0.4 to 2.4 °C** across 95% of stations. Snow falls at
+2 °C in dry air; rain falls below 0 °C in humid air.

Humidity is why: a falling hydrometeor cools towards the wet-bulb
temperature through evaporation. In the upper Beas valley this matters
acutely, because winter air during a western disturbance is often dry ahead
of the front and saturated behind it, so the rain-snow line moves hundreds
of metres within one storm.

### Implementation

Four methods, all available in the interface:

| Method | Form |
|---|---|
| **bivariate** (default) | `p_snow = 1/(1 + exp(−10.04 + 1.41·Ta + 0.09·RH))` |
| trivariate | adds `+ 0.03·Ps`, intercept −12.80, **Ps in kPa** |
| wet_bulb | Stull (2011) approximation, linear mixed band about 1.0 °C |
| threshold | single air-temperature threshold, included **as the baseline to argue against** |

Partitioning is **probabilistic, not binary**: an hour with `p_snow = 0.6`
contributes 60% of its precipitation as snow water equivalent. Over a storm
this reproduces mixed-phase behaviour near the rain-snow line far better
than flipping whole hours, and avoids a discontinuity exactly where the
uncertainty is greatest.

### Verification against published values

The 50% crossover temperature is the quantity Jennings et al. map, so it can
be checked directly:

| RH | GEOFF 50% threshold | In published 95% range (−0.4 to 2.4 °C) |
|---|---|---|
| 80% | +2.01 °C | yes |
| 90% | +1.38 °C | yes |
| 95% | +1.05 °C | yes (near the 1.0 °C published mean) |

Pressure sensitivity: the paper reports the threshold falling about
**0.3 °C per 10 kPa**. GEOFF's `−d/b` gives **0.21 °C per 10 kPa** — same
sign and order, weaker magnitude. This discrepancy is **recorded rather than
tuned away**: the published figure comes from binned observations and the
coefficient from the pooled regression, and GEOFF uses the published
coefficient unmodified.

### Method spread is reported, not hidden

On one Manali storm at 790 hPa the four methods give 93.5, 97.0, 103.6 and
88.1 mm of snow water equivalent from identical inputs: a **15% spread**.
That is method uncertainty, and it is usually larger than users expect.

> A note on getting this wrong: feeding **hectopascals** to a coefficient
> fitted in **kilopascals** makes the pressure term about 30, saturates the
> logistic, and returns **zero snow at every temperature**. The spread
> looked like 100% until the unit error was found. A regression test now
> guards it.

---

## 2. Elevation downscaling

Temperature is lapsed at **6.0 °C/km**, the saturated rate, because
precipitating air is near-saturated and the dry adiabatic 9.8 °C/km would
badly overstate cooling with height during exactly the storms of interest.
Dew point is lapsed at **2.0 °C/km**.

Because the two lapse at different rates, **relative humidity rises with
elevation**, and that is the physically important consequence: the phase
calculation aloft sees both colder and more humid air, and both push towards
snow.

Measured on a live Manali forecast (reference 2,050 m):

| Band | Mean T | Mean RH | Pressure |
|---|---|---|---|
| 1,500 m | +5.2 °C | 48% | 849 hPa |
| 2,000 m | +2.2 °C | 55% | 799 hPa |
| 3,000 m | −3.8 °C | 69% | 705 hPa |
| 4,000 m | −9.8 °C | 80% | 620 hPa |
| 5,500 m | −18.8 °C | 93% | 509 hPa |

---

## 3. Snow depth

Snow-to-liquid ratio varies with temperature through a piecewise-linear
curve peaking near −15 °C in the dendritic growth zone, clipped to 6:1–25:1:

| T | 0 °C | −5 | −10 | −15 | −20 | −30 |
|---|---|---|---|---|---|---|
| SLR | 7.0 | 12.0 | 16.0 | 20.0 | 18.0 | 13.0 |

A fixed 10:1 would be wrong by about a factor of two across the temperature
range of a single storm, and depth is the quantity that determines whether a
road closes.

**Uncertainty is an envelope around the temperature-dependent curve**
(0.65× to 1.50×), not a sweep of the global bounds. Sweeping 6:1 to 25:1
regardless of temperature quotes a 25:1 upper bound for snow falling at
+2 °C, which does not happen; on the live forecast it widened the valley
range from a defensible [63, 146] cm to a meaningless [57, 302] cm.

### Live result

| Band | Snow | Rain | Peak 24 h | Mean SLR | Plausible range |
|---|---|---|---|---|---|
| 1,500 m | 62 cm | 135 mm | 26 cm | 7.2 | 33–104 cm |
| 2,000 m | 102 cm | 101 mm | 40 cm | 8.1 | 63–146 cm |
| 3,000 m | 219 cm | 30 mm | 66 cm | 11.0 | 137–295 cm |
| 5,000 m | 370 cm | 0 mm | 113 cm | 16.9 | 230–499 cm |

Snowline **2,208 m**, against the provider's own mean freezing level of
2,851 m. The snowline sitting a few hundred metres **below** the freezing
level is correct: snow survives some distance of fall below the 0 °C
isotherm. The two figures come from independent sources and agree in the
physically expected direction, which is a useful cross-check.

### GEOFF against the provider

For the same period the provider reports 61 cm of snow and GEOFF 102 cm at
2,000 m. The difference decomposes cleanly:

- **Phase**: the provider assigns 28 mm of water equivalent to snow (13% of
  209 mm total); GEOFF assigns 108 mm (52%), from a humidity-aware partition
  at the stated elevation. With the mean freezing level 800 m **above** the
  valley floor, a large rain fraction at the valley floor is expected.
- **Ratio**: the provider's implied ratio is 21.7:1, GEOFF's 8.1:1.

Reconstructing the provider's implied ratio requires `precipitation − rain −
showers`; omitting showers gives 3.4:1, below any physical snow density.
GEOFF checks the derived ratio against physical bounds and reports "not
reconcilable" rather than printing an impossible number.

---

## 4. The digital twin

### Terrain

The DEM is encoded as a **Terrain-RGB** image and the mesh built on the GPU
by deck.gl's `TerrainLayer`, so the full 699×900 grid renders at native
resolution without megabytes of vertex data. Direct triangulation would be
1.25 million triangles.

Vertical quantisation is **1 m**, not the Mapbox convention's 0.1 m. At
0.1 m the blue channel wraps every 25.6 m of elevation and becomes
high-frequency noise PNG cannot compress: 862 KB against 602 KB for the same
grid. Half a metre of vertical error is far below a 30 m DEM's own
uncertainty. The round trip is **verified on every build** (max error
0.50 m) because a silent encoding error would deform the terrain in a way
that still looks like mountains.

### Surface rendering

- **Hypsometric tint keyed to absolute elevation**, not the normalised range
  of whatever grid is loaded. Normalising would repaint the same mountain
  differently whenever the boundary moved.
- **Multi-azimuth hillshade** from four sun positions, stretched to the full
  0–1 range. A single light source leaves slopes facing away from it
  unreadable; the weighted mean of four spans only 0.19–0.75 unstretched,
  which renders washed out.
- **Terrain occlusion**: how far each cell sits below its neighbourhood.
  Hillshade alone cannot express this, because a flat valley floor and a
  flat summit plateau have identical slope and aspect.
- **Cool shadows, warm light.** Neutral grey shading reads as flat however
  strong it is; the eye takes the hue shift as depth.

Shading input is lightly blurred first: the DEM is quantised to 1 m, and on
gentle mid-slopes that step produces contour-following terracing that looks
like landforms. The mesh geometry is never smoothed.

Measured: luminance mean 91, standard deviation 44, **no clipped
highlights**. Before tuning, contrast was 28 and the high ground was blown
to flat white.

### Camera

deck.gl's map camera positions itself by zoom from sea level and knows
nothing about terrain. Over a 1,900 m valley floor exaggerated 1.5×, a
close-in preset put the camera **below ground**. Each preset therefore
carries the DEM elevation beneath it and sets the view state's `position`
offset, rescaled whenever exaggeration changes.

The camera is **tracked, not driven**: an earlier controlled-`viewState`
version pushed each interpolated frame back through `setProps`, replacing
the transition's own target so every preset flight stopped at its first
step.

---

## 5. Road network and accessibility

A routable graph built from OSM ways, split at shared coordinates rounded to
five decimal degrees (about 1 m). Without that rounding the network is a
pile of disconnected ways and every result is meaningless.

**19,779 nodes, 19,831 edges, 458 km, 23 components** with 93% in the
largest. Footways and steps are excluded: an ambulance cannot use them.

### Time to Essential Services

`TTES(s) = min over facilities h of T(s, h)` through the network under a
stated road condition. Computed with **one multi-source Dijkstra** outward
from all facilities at once via a zero-cost super-source, rather than one
search per settlement.

Live result on clear roads, 132 settlements and 10 facilities: median
**18.5 min**, 90th percentile **41.7 min**, worst **81.0 min** (Chhatru, at
3,306 m). Two settlements exceed one hour.

### Three states, not two

"Unreachable" is three different things and merging them produces findings
about the bounding box dressed up as findings about the valley:

| State | Count | Meaning |
|---|---|---|
| reachable | 119 | a route exists |
| road leaves study extent | 12 | a road is within 1.5 km but is not connected to a hospital inside the box |
| no motorable road nearby | 1 | genuinely off the network |

Settlements are snapped to the **routable core** — the components that
actually contain a facility — within 2 km. Snapping to the nearest node of
any component put Solang Valley on a seven-node service loop 43 m away and
reported one of the valley's best-known destinations as having no road
access.

### Two time metrics

`travel_time_min` is vehicle time; a closed class is infinite.
`effective_time_min` allows movement over a closed segment at 3 km/h.

The second exists because the first saturates. Measured:

| Fresh snow | Vehicle median | Effective median | Vehicle access lost |
|---|---|---|---|
| 0 cm | 18.5 min | 18.5 min | 13 |
| 10 cm | 37.1 min | 39.8 min | 26 |
| 20 cm | 55.2 min | 88.9 min | 106 |
| 30 cm | — | 130.4 min | 132 (saturated) |
| 45 cm | — | 187.4 min | 132 (saturated) |

A saturation guard fires automatically above 30 cm and explains that the
cliff is a property of the thresholds, not of Manali.

---

## 6. Prioritisation

Four named components, reported separately as well as combined, because in
an emergency the reason a place ranks high matters as much as the rank:
**access**, **deterioration**, **hazard**, **fragility**.

Components are built on **effective** times. Built on vehicle times they
were 1.0 for all 132 settlements, giving a rank stability of 1.0 that was
entirely spurious. After the fix: component spreads 0.32 / 0.31 / 0.35 and
rank stability **0.988** under Dirichlet-perturbed weights, meaning the
ordering reflects the valley rather than the weighting.

Top of the live ranking: Koksar (49 → 796 min), Dhundi (24 → 383), Gulaba
(34 → 362), Chhatru (81 → 1,244).

---

## 7. Hindcast

Four documented events including a **dry-period negative control**. GEOFF
reruns its own phase partition and depth conversion on ERA5-Land
precipitation and temperature and compares with ERA5's own snowfall field.

Metrics: MAE, RMSE, bias, a contingency table (POD, FAR, CSI) at a 1 cm/day
threshold, and Spearman rank correlation. Degenerate windows where the
reference reports no snow at all are **excluded from the aggregate** and
named, because any non-zero estimate scores FAR = 1.0 against an all-zero
reference by construction.

### Result

| Event | GEOFF | ERA5 | MAE | Bias | POD | FAR |
|---|---|---|---|---|---|---|
| Jan 2024 western disturbance | 45.4 cm | 0.0 cm | 5.04 | +5.04 | — | — |
| Feb 2024 snowfall spell | 12.1 cm | 1.3 cm | 1.54 | +1.54 | 1.0 | 0.5 |
| Jan 2025 cold spell | 19.2 cm | 5.4 cm | 1.25 | +1.25 | 1.0 | 0.5 |
| Dec 2023 dry (control) | 13.6 cm | 0.0 cm | 1.23 | +1.23 | — | — |

Aggregate over the two scorable events (18 days): MAE **1.36 cm**, RMSE
2.63 cm, bias **+1.36 cm**, POD **1.0**, FAR **0.5**, CSI 0.5. The January
2024 window is excluded because the reference reports no snow at all.

**The negative control fails**: 3 false alarms over 11 dry days. GEOFF
over-produces snow on marginal days relative to this reference. This is
reported prominently in the interface rather than buried, and the
attribution is genuinely open — see
[GEOFF_LIMITATIONS.md §11a](GEOFF_LIMITATIONS.md).

There is no leakage because nothing is fitted. See
[GEOFF_LIMITATIONS.md §11](GEOFF_LIMITATIONS.md).

---

## 8. Reproducing this

```bash
python -m pytest tests_geoff/ -q        # 124 tests
python -c "
import sys; sys.path.insert(0,'.')
from geoff.pipeline import build_context
ctx, rep = build_context()
print(rep.summary())
"
```

A full context build takes about 19 s from cache: terrain 0.5 s,
infrastructure 0.1 s, twin layers 0.2 s, snowfall 0.01 s, road network
0.5 s, accessibility 7.6 s, prioritisation 1.2 s, scenarios 8.7 s.
