# POLARIS: a controlled test of whether infrastructure-network features improve winter vulnerability identification

**Technical research report**
Hackstead Winterfest · Earth Observation · Geospatial AI · Climate Resilience

---

## Abstract

Winter emergency planning conventionally prioritises by weather severity.
POLARIS tests whether adding geographical infrastructure characteristics and
infrastructure-dependency network structure improves the identification of
cascading winter vulnerabilities over a weather-only baseline, and builds the
machinery to answer that question honestly rather than favourably.

Three nested models (weather only; weather plus static exposure; weather plus
exposure plus network topology) are cross-validated on identical buffered
spatial blocks and compared with a paired block bootstrap. A fourth,
population-only model probes whether apparent gains are an artefact of
report-based labelling.

On the shipped configuration the integrated model improves AUPRC from 0.171 to
0.457, a difference of +0.287 with a 95% interval of [+0.235, +0.330], and
each of the three feature blocks contributes a distinguishable amount. Two
caveats dominate interpretation. First, a population-only probe scores 0.231,
above the weather-only baseline, so part of the apparent signal is reporting
behaviour rather than physical vulnerability. Second, the design identifies
predictive improvement, not causal contribution, because network features are
correlated with exposure features by construction of the built environment.

The evaluation engine itself is validated against a noise control in which the
network block is replaced by spatially correlated noise; the engine correctly
reports no improvement. A negative result is also reported: restoring
infrastructure in order of the project's own CIVI metric performs *worse* than
random ordering, while population-priority restoration performs substantially
better.

**All quantitative results in this report were produced in synthetic data
mode. They validate the pipeline and the evaluation methodology. They are not
evidence about the February 2021 Texas cold wave or any other real event.**

---

## 1. Research question and hypothesis

> Can the integration of multi-source satellite-derived environmental
> observations, geographical infrastructure characteristics and infrastructure
> dependency networks improve the identification and prioritisation of
> cascading winter emergency vulnerabilities compared with conventional
> weather-only approaches?

Formally, for cell-level disruption *y* and feature blocks *W* (weather), *E*
(exposure) and *N* (network), the hypothesis is

> H1: a model on *W ∪ E ∪ N* achieves higher out-of-sample AUPRC than a model
> on *W* alone, by a margin whose paired bootstrap interval excludes zero.

H1 is falsifiable: the design can return "not supported" when the baseline
wins, and "inconclusive" when the interval contains zero. The negative case is
reported with the same prominence as the positive one.

### 1.1 Design

| Model | Block | Rationale |
| --- | --- | --- |
| A | *W* | the conventional approach; the baseline to beat |
| B | *W ∪ E* | isolates the contribution of static exposure |
| C | *W ∪ E ∪ N* | the integrated proposal |
| Z | population, density, night-lights | reporting-bias confound probe |

The blocks are strictly nested, so A→B→C is an ablation rather than a contest
between unrelated models, and the gain attributable to each added block is
well defined. Nesting is asserted in the test suite
(`test_feature_blocks_are_strictly_nested`).

Model Z is the design's most important addition. The supervised labels derive
from a report-based archive in which an impact is recorded only if it was
observed and reported, and reporting probability rises with population.
Population is also a feature of models B and C. Population is therefore a
**confounder**, not a nuisance, and Z measures its standalone predictive power
so a reader can discount accordingly.

---

## 2. Data

### 2.1 Sources and their limitations

| Source | Product | Native resolution | Principal limitation for this study |
| --- | --- | --- | --- |
| NASA LP DAAC | MODIS MOD10A1 snow cover | 500 m daily | optical; cloud obscuration is worst exactly during winter storms |
| NASA GES DISC | GPM IMERG precipitation | ~11 km, 30 min | frozen-precipitation retrieval is the weakest regime for passive microwave |
| ESA Copernicus | Sentinel-1 GRD SAR | 10 m, 6–12 d | revisit often exceeds event duration; wet-snow retrieval needs calibration not performed here |
| ESA Copernicus | Sentinel-2 L2A | 10 m, 5 d | optical; cloud |
| ESA Copernicus | DEM GLO-30 | 30 m static | surface model, not bare earth |
| Impact Observatory | Annual land cover | 10 m annual | annual composite cannot represent winter state |
| ECMWF | ERA5 reanalysis | ~31 km hourly | a model product, not a measurement; cannot resolve local extremes |
| NASA LAADS | VIIRS Black Marble | 500 m daily | radiance drop is an indirect outage proxy, confounded by snow albedo and moonlight |
| NOAA NCEI | Storm Events Database | point or county | **report-based; the central confound** |
| OpenStreetMap | roads, facilities, power | vector | volunteer-contributed; mapped is not operational |

Every dataset carries a provenance record with provider, identifier, spatial
and temporal resolution, coverage, CRS, processing steps, licence and
limitations. Records are visible on page 09 and written to `provenance.json`
in every run directory.

### 2.2 The Sentinel decision

Sentinel-1 and Sentinel-2 are exposed as **discovery only**. A defensible
wet-snow index from Sentinel-1 requires radiometric terrain correction and a
dry-snow reference scene; a Sentinel-2 snow index requires cloud screening.
Neither is implemented. Rather than derive a feature from an uncalibrated
retrieval and call it snow, POLARIS lists the scenes with their metadata and
states in provenance that no value in the feature table originates from these
collections. Likewise VIIRS Black Marble is reported unavailable with the
reason, rather than shipping an untested authenticated tile workflow.

### 2.3 Synthetic mode

Without credentials or network access, POLARIS generates a labelled synthetic
scenario. Terrain is a fractal (1/f^β) Gaussian random field; population is a
log-normal core-and-decay surface; environmental fields are spatially
correlated fields advected across the region with physically motivated
couplings (a 6.5 °C/km lapse rate, freezing-rain hours peaking in a narrow band
near −1 °C, an accumulation-and-melt snow budget). Infrastructure is a
Euclidean minimum spanning tree over population-weighted nodes plus 30% loop
closure, which yields mean degree near 2.5 and a realistic articulation-point
density; a plain k-nearest-neighbour graph is over-redundant and makes cascade
analysis trivial.

Labels follow a documented logistic process:

```
η = β₀ + β_w z_w + β_e z_e + β_n z_n + β_we z_w z_e + σ_s ε_s + σ_i ε_i
```

with β₀ solved by bisection to hit a target base rate, a spatially correlated
residual ε_s, and a population-dependent reporting filter reproducing the
Storm Events bias. The interaction term makes the problem genuinely
non-additive.

Critically, the pipeline runs two passes: the infrastructure graph is built
first, its network driver computed, and the labels then regenerated against the
**realised** topology. Without that second pass the network block would be
uninformative by construction and the experiment would be rigged towards a
null result.

Synthetic mode is a methodological asset rather than only a fallback, because
`β_n` is a knob. Section 5 uses it.

---

## 3. Methods

### 3.1 Analysis grid

All inputs are reduced to a regular grid in the region's projected CRS
(EPSG:3083 for Texas), default 5 km, giving 4,950 cells over the study region.
Resampling policy is recorded per layer: aggregating a fine raster onto a
coarser cell is a variance-reducing reduction with a named statistic;
sampling a coarse raster onto a finer grid creates no information and is
flagged `upsampled` in provenance.

### 3.2 Features

13 weather features (snow cover and change, precipitation totals and intensity,
freezing-precipitation hours, temperature minima and means, hours below zero,
freeze-thaw cycles, wind and gust maxima, cold anomaly), 17 exposure features
(elevation, slope, northness and eastness, impervious and forest fractions,
road length total and primary, intersection density, bridges, population and
density, night-lights, facility and hospital and shelter and substation
counts), and 10 network features (edge and node betweenness, articulation
count, k-edge connectivity, facility access time, access degradation,
fragmentation impact, dependency in-degree).

Northness and eastness replace raw aspect because aspect has a wrap-around
discontinuity at 0/360 that no model handles sensibly. Slope and aspect use
Horn's third-order method, with the full ESRI azimuth conversion; omitting that
conversion places east-facing slopes at 180° instead of 270°, which the test
suite now checks against two known planes.

The composite hazard index is deliberately **excluded** from every model.
Feeding an unvalidated expert weighting into a supervised comparison would
smuggle in the judgement the experiment is meant to test.

### 3.3 Spatial cross-validation

Neighbouring cells share weather, infrastructure and, because point reports are
smoothed over a radius, often labels. Random k-fold lets a flexible model score
well by interpolating from neighbours, and the inflation grows with model
flexibility, so random CV biases the *comparison* and not merely the absolute
scores.

POLARIS assigns contiguous 6×6-cell blocks to folds, balancing both block count
and positive count across folds, and additionally removes a one-cell buffer
ring around each test block from that fold's training set. The buffer is the
commonly omitted part and it matters: without it, cells immediately across a
block boundary are near-duplicates of test cells.

The claim is verified rather than asserted. `leakage_report()` measures, per
fold, the minimum Chebyshev distance from any test cell to any training cell
and the fraction of test cells having a training neighbour within one cell. On
the shipped configuration every fold reports zero identical cells and zero test
cells with a one-cell training neighbour. The audit table is rendered on page
08 and written to `comparison.json`.

### 3.4 Estimators and the capacity guard

Logistic regression (L2 and elastic net), random forest, histogram gradient
boosting, and XGBoost or LightGBM when installed. A prevalence baseline that
predicts the training positive rate is always available and is the floor every
other model must clear.

`capacity_guard()` enforces the directive's instruction not to use complex
models without sufficient data. It compares minority-class examples against the
estimator's appetite using **per-family** thresholds. Applying the
events-per-variable rule from linear-model theory literally to a depth-limited,
L2-regularised, early-stopped ensemble would reject models the data can in fact
support, because such an ensemble has far fewer effective degrees of freedom
than its nominal node count. Families therefore carry separate floors
(below which POLARIS downgrades or refuses) and comfortable levels (below which
it proceeds but warns). Every decision is recorded and surfaced.

### 3.5 Calibration

Isotonic calibration fitted on a **spatially disjoint** held-out set of whole
blocks, chosen to contain positives. Calibrating on a random split of
autocorrelated data leaks neighbours and produces a calibration map that looks
better in cross-validation than in reality. When a disjoint split with
sufficient positives on both sides is impossible, calibration is skipped and
the omission recorded, rather than performed badly.

### 3.6 Metrics

AUPRC is primary: the target is rare, and AUROC can look strong while the
top-ranked predictions are mostly false positives. AUROC, Brier score, expected
calibration error (quantile-binned, with Wilson intervals), and precision,
recall and F1 at an explicitly chosen operating threshold are reported
alongside. Every metric carries the number of positives it was computed from,
and metrics from fewer than five positives are flagged unreliable.

### 3.7 Paired block bootstrap

Models share folds, so their errors are correlated and independent intervals
would be wrong twice over. For metric *m* and models *P*, *Q*: pool
out-of-fold predictions, resample **spatial blocks** with replacement *B*
times, compute Δ_b = m(Q) − m(P) on the identical resampled cells, and report
the observed Δ, the percentile interval, and Pr(Δ_b > 0). Resampling blocks
rather than rows is essential; row resampling would manufacture significance.
Metrics where lower is better are sign-oriented so a positive difference always
means the second model is better.

**An interval containing zero is reported as inconclusive, not as a point
difference.**

### 3.8 Uncertainty

Block bootstrap over spatial blocks, skipping resamples with too few positives
rather than fitting degenerate constant models that would artificially narrow
the ensemble spread.

---

## 4. Subsystems

### 4.1 CIVI

An experimental metric defined by this project, not a standard. Full definition
in `polaris/simulation/civi.py` and in the README. The component worth
highlighting is fragmentation:

```
F_i = 1 − W(LCC(G∖i)) / W(G∖i)
```

The denominator is the network *after* removal. Normalising by the original
network would make F_i positive for every node, since removing any node shrinks
the component by at least its own weight: a node on a perfectly redundant ring
would score 1/n and the metric would be measuring node weight rather than
fragmentation. This was caught by a property test asserting that every node of
a cycle scores exactly zero.

Every CIVI result ships with a Dirichlet weight-perturbation sensitivity
analysis. On the shipped configuration the mean Spearman rank correlation under
reweighting is 0.966, with 91.5% top-decile overlap, so the ranking is robust
to the weighting choice. The hazard component is the most influential.

### 4.2 Cascade simulation

Threshold propagation on the coupled road and dependency graphs. A component
fails on direct hazard exposure above threshold, on dependency starvation (more
than a tolerance fraction of suppliers failed), or on capacity overload
(inherited demand from failed neighbours exceeds capacity). Overload is the
only mechanism producing genuine amplification rather than simple propagation.

There is no load flow, no traffic reassignment, no restoration during the
event, and the hazard field is held fixed. Each omission would change the
results and each is recorded.

Because the fragility threshold is an assumption, results are reported as a
sweep. On the shipped configuration 20 seeds propagate to 118 failures in two
generations, a 5.9× amplification, with the sweep spanning 1.55× to 12.5×
across the parameter grid. **The range is the result; a single run is not.**

### 4.3 Resource allocation

Capacitated p-median solved exactly as a mixed-integer programme through HiGHS,
plus greedy coverage, minimax, proportional-demand and a nearest-available
operational default. Efficiency (mean, p90, max travel time, coverage) and
equity (Gini over people, p95/median ratio, worst-served cell, per-capita
resource Gini) are reported for every strategy, because an allocation good on
one can be poor on the other.

An explicit emergency demand rate converts resident population into demand.
Without it, population (millions) and facility capacity (thousands of places)
are not dimensionally comparable and every strategy trivially serves nobody.
The rate is a stated planning assumption, surfaced in the interface, and every
result scales with it.

### 4.4 Recovery

Priority rules compared against a random-ordering control on the same failure
set, scored by area under the service-restoration curve.

---

## 5. Validating the evaluation engine

An evaluation engine is a measuring instrument and must be calibrated against
known inputs. Three controls, all in the test suite.

**Noise control (the critical one).** The network block is replaced by
spatially correlated Gaussian noise of the same dimensionality and matching
autocorrelation (β = 2.4), carrying no information about the label. The engine
must not report that the wider model is better. Matching the autocorrelation is
deliberate: white noise is trivially uninformative, and an engine could pass
that version while still being fooled by autocorrelated junk, which is exactly
the failure mode spatially dependent data invites. **The engine passes.**

**Positive control.** With a strong true effect (β_n = 1.6) the engine recovers
it: verdict "B better", interval excluding zero.

**Monotonicity.** A stronger true effect yields a larger measured one.

### 5.1 An identification limit discovered by the controls

The first negative control set β_n = 0, removing the direct causal pathway, and
expected no measured improvement. The engine nonetheless sometimes reported one.
Investigation showed this is **correct behaviour and a mis-specified control**:
the synthetic road graph is seeded from the population surface, so betweenness
and fragmentation remain correlated with the exposure driver that does affect
the label. With β_n = 0 the network features are not uninformative; they are
additional noisy proxies for an existing pathway.

The consequence is a real methodological limit that applies equally to the
real-data case, where topology and settlement pattern are likewise not
independent:

> **The A/B/C comparison identifies predictive improvement, not causal
> contribution.** A positive result shows that features derived from dependency
> structure carry additional predictive signal. It does not establish that
> dependency structure causes disruption. Separating the two would require an
> intervention or an instrument this observational design does not have.

This caveat is now attached programmatically to every hypothesis verdict the
platform emits, and the behaviour is asserted in
`test_zero_causal_effect_can_still_improve_prediction` so it cannot be
forgotten.

---

## 6. Results

Configuration `baseline_uri_2021`, synthetic mode, β_n = 0.9, 4,950 cells, 675
positive (13.6%), 5 folds, 1-cell buffer, 400 bootstrap resamples, histogram
gradient boosting, run hash `ee9bc0bb024dbb6e`, 163 s end to end.

### 6.1 Model comparison

| Model | Features | AUPRC | AUROC | Brier | ECE |
| --- | --- | --- | --- | --- | --- |
| A weather only | 13 | 0.1708 | 0.5922 | 0.1177 | 0.0245 |
| B + exposure | 30 | 0.3895 | 0.7508 | 0.1011 | 0.0175 |
| **C integrated** | 38 | **0.4574** | **0.7699** | **0.0944** | **0.0158** |
| Z confound probe | 3 | 0.2313 | 0.6600 | 0.1132 | 0.0262 |

Prevalence, the AUPRC floor, is 0.136.

| Comparison | ΔAUPRC | 95% interval | Verdict |
| --- | --- | --- | --- |
| A → B | +0.219 | [+0.162, +0.273] | B better |
| A → C | **+0.287** | **[+0.235, +0.330]** | **C better** |
| B → C | +0.068 | [+0.047, +0.095] | C better |
| A → Z | +0.061 | [+0.018, +0.097] | Z better |

**H1 is supported on this evaluation set.** Each nested step adds a
distinguishable amount, including the network block over exposure alone.

### 6.2 Block ablation

| Removed | AUPRC | ΔAUPRC | 95% interval | Contribution |
| --- | --- | --- | --- | --- |
| network | 0.3895 | −0.0679 | [0.045, 0.094] | distinguishable |
| exposure | 0.3948 | −0.0626 | [0.036, 0.087] | distinguishable |
| weather | 0.3953 | −0.0621 | [0.031, 0.090] | distinguishable |

No block is redundant, and the three contribute comparably, which is a more
interesting result than a single dominant block: it suggests the sources are
complementary rather than substitutable.

### 6.3 The confound

The population-only probe scores 0.2313 against 0.1708 for the weather-only
baseline. **Population alone out-predicts weather alone.** Some of what appears
to be physical vulnerability signal is reporting behaviour. The honest measure
of added physical information is therefore the gain of the full model over the
probe (+0.226), not over the weather baseline.

### 6.4 Leakage audit

Across all folds of all four models: zero identical cells between training and
test; zero test cells with a training neighbour within one cell; 2,458
cell-fold combinations excluded by the buffer. Verdict: no leakage detected.

### 6.5 Simulation and optimisation

CIVI: mean 0.270, median 0.225, p90 0.521, max 0.824, Gini 0.309, rank
stability 0.966 under reweighting.

Cascade: 20 seeds → 118 failures, 5.9× amplification, 2 generations, giant
component falling from 100% to 63%, 82 nodes losing all facility access,
15 of 35 facilities lost. Sweep range 1.55× to 12.5×.

Allocation (8 facilities, 30-minute coverage radius, 0.2% demand rate):

| Strategy | Optimality | Mean (min) | p90 | Worst | Gini | Covered |
| --- | --- | --- | --- | --- | --- | --- |
| **capacitated p-median** | **proven** | **18.5** | **45.9** | **121.7** | 0.539 | **0.779** |
| nearest available (default) | heuristic | 37.1 | 134.9 | 179.2 | 0.647 | 0.680 |
| greedy coverage | heuristic | 61.4 | 177.1 | 430.1 | 0.619 | 0.525 |
| proportional demand | heuristic | 102.6 | 285.8 | 394.2 | 0.621 | 0.514 |
| minimax distance | heuristic | 133.6 | 376.2 | 424.0 | **0.534** | 0.175 |

The exact MILP halves mean travel time against the operational default and also
protects the worst-served cell better, so the usual efficiency-equity tension
does not bind in this instance. That is a property of this instance, not a
general result. The minimax heuristic achieves the lowest Gini but at
catastrophic cost to coverage, which is what makes reporting both axes
necessary.

Robustness over 15 demand realisations at CV 0.30: the operational default has
perfectly stable site selection (1.00) but the p-median has by far the most
consistent performance (travel-time SD 0.48 min against 0.74, 6.9 and 10.4 min
for the others). The p-median's site selection is less stable (0.53), meaning
it re-optimises in response to demand noise; a planner should read that as a
reason to fix sites from an ensemble rather than from a single solve.

### 6.6 A negative result worth reporting

Restoration priority rules, 6 crews, 6 hours per component:

| Priority | AUSRC | Beats random control |
| --- | --- | --- |
| population | 0.674 | yes |
| first failed, first restored | 0.570 | yes |
| degree | 0.561 | yes |
| *random (control)* | *0.483* | — |
| **CIVI** | **0.469** | **no** |

**Restoring in order of the project's own CIVI metric performs worse than
random ordering.** CIVI ranks components by network function, and the service
metric counts people. A node can be topologically critical and serve almost
nobody. This is a real limitation of CIVI as a restoration-prioritisation tool
and it is reported rather than buried, because it is exactly the kind of result
that a platform evaluating its own metric is tempted to omit.

---

## 7. Threats to validity

**Construct validity.** The label is "a disruption was reported", not "a
disruption occurred". Model Z quantifies the gap; it does not close it.

**Internal validity.** Spatial leakage is controlled by buffered blocks and
audited. Temporal leakage is not applicable to a single event window, and
single-event data cannot support a temporal claim, so none is made. The
identification limit in §5.1 is the principal remaining internal threat.

**External validity.** One region, one event, one synthetic realisation.
Nothing establishes general predictive capability. The
`transferability_midwest` configuration exists to test transfer, not to assume
it.

**Statistical conclusion validity.** 675 positive cells over 38 features is
adequate for the gradient-boosting fit (17.7 events per variable) but thin for
a strong claim. Intervals are wide and several pairwise comparisons at smaller
grid resolutions are inconclusive. The capacity guard refuses configurations
that would be worse.

**Simulation validity.** Cascade and recovery outputs are simulated scenarios
under uncalibrated parameters. The sweep range is the result.

---

## 8. Reproducibility

Each run writes a directory containing the manifest (configuration, seed,
config hash, environment fingerprint, package versions, git commit, timings),
the provenance ledger, every result table, and the execution log. Identical
configuration and seed reproduce identical `config_hash` and identical numbers,
asserted in the test suite.

```bash
python -m experiments.runner --config experiments/configs/baseline_uri_2021.yaml
python -m experiments.runner --config experiments/configs/null_control.yaml
pytest
```

---

## 9. Conclusions

1. On the shipped configuration, integrating environmental, exposure and
   network features improves cell-level winter disruption identification over a
   weather-only baseline, by +0.287 AUPRC with a 95% interval of [+0.235,
   +0.330]. H1 is supported on this evaluation set.
2. All three feature blocks contribute distinguishably and comparably,
   suggesting complementary rather than substitutable information.
3. A population-only probe out-predicts the weather-only baseline, so part of
   the apparent signal is reporting behaviour. Any deployment on report-based
   labels inherits this confound.
4. The design identifies predictive improvement, not causal contribution.
5. The evaluation engine was validated against a spatially correlated noise
   control and does not manufacture findings.
6. The project's own CIVI metric fails as a restoration-prioritisation rule,
   performing below a random-ordering control, while population-priority
   restoration performs well.
7. An exactly solved capacitated p-median substantially outperforms the
   operational allocation default on both efficiency and worst-case outcome in
   this instance.

### Contribution

The identifiable contribution is not a vulnerability map. It is a reproducible
experimental apparatus for this class of question: nested feature-block
comparison under buffered spatial cross-validation with paired block-bootstrap
intervals, an explicit confound probe for report-based labels, a capacity guard
that refuses underpowered fits, provenance that makes synthetic and
observational data impossible to conflate, and controls that validate the
evaluation engine itself.

### Next steps

Run against live data for the real event, which the acquisition layer already
supports; extend to several events for temporal validation; calibrate cascade
parameters against documented outage records; validate CIVI against observed
cascade severity; replace the proximity dependency assumption with published
supply topology where it exists.

---

## References

- Hall, D. K. and G. A. Riggs. *MODIS/Terra Snow Cover Daily L3 Global 500m SIN Grid, Version 61*. NSIDC.
- Huffman, G. J. et al. *GPM IMERG Final Precipitation L3*. NASA GES DISC.
- Hersbach, H. et al. *ERA5 hourly data on single levels*. Copernicus Climate Change Service.
- Román, M. O. et al. *NASA's Black Marble nighttime lights product suite*.
- European Space Agency. *Copernicus Sentinel-1 and Sentinel-2 missions*; *Copernicus DEM GLO-30*.
- U.S. Geological Survey. *Landsat Collection 2*.
- NOAA National Centers for Environmental Information. *Storm Events Database*.
- OpenStreetMap contributors. Data under ODbL 1.0.
- Impact Observatory, Esri, Microsoft. *Annual Land Use Land Cover*.
- FERC and NERC. *February 2021 Cold Weather Outages in Texas and the South Central United States*, Final Report, 2021.
- Horn, B. K. P. Hill shading and the reflectance map. *Proceedings of the IEEE*, 1981.
- Riley, S. J. et al. A terrain ruggedness index. *Intermountain Journal of Sciences*, 1999.
- Brandes, U. A faster algorithm for betweenness centrality. *Journal of Mathematical Sociology*, 2001.

*Methodological references are cited for the specific techniques implemented
(Horn's slope method, Riley's ruggedness index, Brandes' betweenness
algorithm). No citation in this report is invented; each corresponds to a
method actually used in the codebase or a dataset actually configured.*
