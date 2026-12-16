# POLARIS

**Planetary Observation and Learning for Infrastructure Resilience and Incident Simulation**

An Earth-observation-driven winter emergency intelligence and infrastructure
resilience research platform. POLARIS acquires satellite and environmental
data, builds a geospatial feature grid, constructs an infrastructure
dependency network, fits and honestly evaluates vulnerability models,
simulates cascading failures, and optimises hypothetical emergency resource
allocation, behind a Streamlit research interface.

> POLARIS is a research prototype. Nothing it produces is validated emergency
> guidance.

---

## The research question

> Can the integration of multi-source satellite-derived environmental
> observations, geographical infrastructure characteristics and infrastructure
> dependency networks improve the identification and prioritisation of
> cascading winter emergency vulnerabilities compared with conventional
> weather-only approaches?

POLARIS treats this as a controlled experiment that can come out positive,
negative or inconclusive, rather than an assertion to illustrate. Four models
are cross-validated on **identical** buffered spatial folds and compared with a
**paired block bootstrap**:

| Model | Role | Features |
| --- | --- | --- |
| **A** `A_weather_only` | baseline | satellite and reanalysis weather aggregates |
| **B** `B_weather_exposure` | intermediate | A + terrain, land cover, population, infrastructure counts |
| **C** `C_polaris_integrated` | treatment | B + network topology, accessibility, fragmentation |
| **Z** `Z_exposure_confound_probe` | confound probe | population and night-lights only |

Model Z exists because the disruption labels come from a report-based archive
where reporting probability rises with population, and population is also a
model feature. Z measures how much apparent signal is really reporting
behaviour. Its score is reported next to A, B and C in every results table.

---

## Quick start

```bash
pip install -r requirements.txt

# the application (no credentials needed; runs in labelled synthetic mode)
streamlit run app.py

# the full experiment, end to end, writing a reproducible run directory
python -m experiments.runner --config experiments/configs/baseline_uri_2021.yaml

# the negative control: the evaluation engine must NOT claim an improvement
python -m experiments.runner --config experiments/configs/null_control.yaml

# the test suite, including the hypothesis controls
pytest                      # 173 tests
pytest -m "not slow"        # skip the pipeline-level controls
```

A minimal install is enough for the backend and the tests:

```bash
pip install numpy pandas scipy scikit-learn networkx pytest
POLARIS_DATA_MODE=synthetic pytest -m "not slow"
```

---

## Data modes, and the honesty rule

POLARIS cannot promise live satellite data on a machine with no credentials and
no network. Rather than degrade silently, it makes the situation explicit.

| `POLARIS_DATA_MODE` | Behaviour |
| --- | --- |
| `auto` (default) | try live providers, fall back to a labelled synthetic scenario |
| `live` | live providers only; raise rather than substitute anything |
| `synthetic` | never touch the network; generate a labelled synthetic scenario |

**Every synthetic product is tagged `access_status="synthetic"`, any product
derived from it inherits the tag, and the ledger raises if anything tries to
relabel it as observational.** Code paths that would make a claim about the
real world call `assert_observational()`, which refuses to proceed when a
synthetic product is present. The application shows a persistent banner.

Enabling live data:

```bash
pip install pystac-client planetary-computer rasterio rioxarray xarray zarr
export EARTHDATA_TOKEN=...          # only for NASA VIIRS Black Marble
export CDSAPI_KEY=...               # only for ERA5 via the Copernicus CDS
POLARIS_DATA_MODE=live streamlit run app.py
```

Most collections are served through the Microsoft Planetary Computer and need
no credentials. When a credential or library is absent, the affected dataset is
recorded as `unavailable` **with its reason** and nothing is substituted.

### Why the synthetic mode strengthens the research design

The generator takes an explicit `network_effect` parameter controlling how much
of the true disruption probability depends on infrastructure-dependency
structure. That makes the hypothesis **falsifiable under controlled
conditions**, and it is how the evaluation engine is validated:

- `network_effect = 0` removes the direct causal pathway. The engine must not
  report that the integrated model is better.
- A noise control replaces the network block with spatially correlated
  Gaussian noise of matching autocorrelation. The engine must not report an
  improvement from pure noise. This is asserted in
  `tests/test_evaluation.py::test_noise_control_engine_does_not_manufacture_findings`.
- With a strong true effect, the engine must recover it.

All three are in the test suite. An engine that fails the noise control
manufactures findings, and no other result from the platform would be
trustworthy.

---

## Architecture

The layering rule is one-way and enforced by convention and tests: **the
Streamlit layer imports from `polaris`, never the reverse**. Every scientific
subsystem is independently testable and runnable headless.

```
POLARIS/
├── app.py                      # Streamlit entry point; declares navigation only
├── config.py                   # single source of truth: paths, regions, events,
│                               #   feature blocks, run defaults, theme
├── pages/                      # presentation layer, one file per page
│   ├── 00_Home.py
│   ├── 01_Global_Overview.py
│   ├── 02_Earth_Observation.py
│   ├── 03_Environmental_Analysis.py
│   ├── 04_Infrastructure_Vulnerability.py
│   ├── 05_Infrastructure_Network.py
│   ├── 06_Cascading_Simulator.py
│   ├── 07_Emergency_Optimisation.py
│   ├── 08_Research_Laboratory.py
│   └── 09_Data_Provenance.py
│
├── polaris/                    # the scientific backend. No Streamlit imports.
│   ├── pipeline.py             #   orchestration: acquisition → feature table
│   ├── acquisition/            #   STAC, NASA, Copernicus, NOAA, OSM, synthetic
│   ├── geospatial/             #   grid, CRS, raster ops, vector ops
│   ├── environmental/          #   hazard feature extraction (WEATHER block)
│   ├── infrastructure/         #   graphs, network metrics, exposure (EXPOSURE,
│   │                           #     NETWORK blocks)
│   ├── features/               #   feature-grid assembly
│   ├── modelling/              #   estimators, capacity guard, calibration,
│   │                           #     bootstrap uncertainty
│   ├── simulation/             #   CIVI, cascade propagation, recovery
│   ├── optimisation/           #   allocation MILP, fairness, robustness
│   ├── evaluation/             #   splitters, metrics, paired bootstrap,
│   │                           #     ablation, sensitivity
│   └── utilities/              #   provenance, caching, reproducibility, geometry
│
├── polaris_ui/                 # presentation helpers: theme, cached state, charts
├── experiments/                # the runner and YAML experiment configurations
├── research/                   # technical report, limitations, demo script
├── tests/                      # 173 tests across all nine subsystems
├── datasets/ models/ outputs/  # working tree (git-ignored; runs are reproducible)
└── requirements.txt
```

The build directive's suggested `core/` package maps onto `polaris/` as
follows: `data_acquisition` → `acquisition`, `geospatial` → `geospatial`,
`feature_engineering` → `features`, `modelling` → `modelling`, `simulation` →
`simulation`, `optimisation` → `optimisation`, `evaluation` → `evaluation`.
The name `polaris` was kept over `core` because `core` is a generic top-level
import name that collides easily.

---

## What makes the evaluation trustworthy

Most of the engineering effort went here, because a vulnerability map is easy
and an honest performance number is not.

**Buffered spatial cross-validation.** Neighbouring grid cells share weather,
share infrastructure and often share labels. Random k-fold puts a cell's
neighbours in the training set while testing on the cell itself, which lets a
flexible model score well by interpolating. POLARIS assigns contiguous
**blocks** to folds and additionally removes a **buffer ring** around each test
block from training. The claim is then *checked*: `leakage_report()` measures
the minimum distance from any test cell to any training cell, per fold, and the
audit table appears on page 08.

**Paired block bootstrap.** Models share folds, so their errors are correlated
and independent intervals would be wrong. POLARIS resamples whole spatial
blocks with replacement and scores both models on the identical resampled
cells. An interval containing zero is reported as **inconclusive**, not as a
point difference.

**A capacity guard.** `capacity_guard()` compares minority-class examples
against the estimator's appetite, using per-family thresholds rather than
applying linear-model events-per-variable theory to regularised ensembles. It
downgrades or refuses, and records why. A boosted ensemble fitted to 40
positive cells is a memorisation, not a result.

**Calibration on spatially disjoint data.** Probability calibration is fitted
on held-out whole blocks. Calibrating on a random split of autocorrelated data
leaks neighbours and flatters the calibration map.

**AUPRC as the primary metric.** The target is a rare event. AUROC can look
strong while the top-ranked predictions are mostly false positives. AUROC is
reported alongside, for comparability.

---

## Headline results

From `experiments/configs/baseline_uri_2021.yaml` in synthetic mode
(`network_effect = 0.9`), 4,950 cells, 675 positive, five folds, one-cell
buffer, 400 bootstrap resamples. **These validate the pipeline, not the
hypothesis about any real event.**

| Model | Features | AUPRC | AUROC | Brier | ECE |
| --- | --- | --- | --- | --- | --- |
| A weather only | 13 | 0.171 | 0.592 | 0.1177 | 0.0245 |
| B + exposure | 30 | 0.390 | 0.751 | 0.1011 | 0.0175 |
| **C integrated** | 38 | **0.457** | **0.770** | **0.0944** | **0.0158** |
| Z confound probe | 3 | 0.231 | 0.660 | 0.1132 | 0.0262 |

Verdict: **supported**, ΔAUPRC +0.287, 95% interval [+0.235, +0.330].

Block ablation, each removing one block from the full model:

| Removed | ΔAUPRC | 95% interval | Contribution |
| --- | --- | --- | --- |
| network | −0.068 | [0.045, 0.094] | distinguishable |
| exposure | −0.063 | [0.036, 0.087] | distinguishable |
| weather | −0.062 | [0.031, 0.090] | distinguishable |

Two findings worth stating plainly:

1. **The confound probe beats the weather baseline** (0.231 against 0.171).
   Population alone out-predicts weather alone. Some of the apparent signal is
   reporting behaviour, not physical vulnerability.
2. **Predictive improvement is not causal contribution.** Network features
   correlate with exposure features because topology and settlement pattern are
   not independent. A positive result shows the network block carries
   additional predictive signal; it does not establish that dependency
   structure *causes* disruption. This caveat is attached to every verdict the
   platform emits.

Other subsystem results from the same run:

- **CIVI**: mean 0.270, p90 0.521, Gini 0.309, weight rank-stability 0.966.
- **Cascade**: 20 seeds propagate to 118 failures in 2 generations
  (5.9× amplification); the parameter sweep spans 1.55× to 12.5×.
- **Allocation**: the exactly solved capacitated p-median reaches 18.5 min mean
  travel time against 37.1 min for the operational default, and leads on the
  worst-served cell too (122 min against 179 min).
- **Recovery, a negative result**: CIVI-priority restoration scores AUSRC
  0.469, *below* the random-ordering control at 0.483. Population-priority wins
  at 0.674. Optimising network function is not the same as serving people, and
  in this scenario the network-centric rule is not worth using.

---

## The CIVI metric

The **Cascading Infrastructure Vulnerability Index** is an **experimental
metric defined by this project**. It is not a published standard and has not
been validated against observed cascade outcomes.

For node *i*:

```
CIVI_i = w_h·Ñ_i + w_c·C̃_i + w_f·F̃_i + w_a·Ã_i,    w_h+w_c+w_f+w_a = 1
```

- **Ñ** hazard exposure at the node times a fragility multiplier
- **C̃** criticality: 0.75 · betweenness + 0.25 · normalised degree
- **F̃** fragmentation: `1 − W(LCC(G∖i)) / W(G∖i)`, the demand-weighted share of
  the *remaining* network cut off by removing *i*. The denominator is the
  network after removal, which is what makes a node on a redundant ring score
  exactly zero rather than 1/n.
- **Ã** accessibility degradation: mean increase in travel time to the nearest
  facility when *i* is removed, with disconnection charged a penalty of twice
  the worst finite time

Components are normalised to [0, 1] by 2nd-to-98th percentile scaling. Every
CIVI result ships with a Dirichlet weight-perturbation sensitivity analysis,
because an index built on judgement weights is only as meaningful as its
stability under alternative judgements.

Assumptions: static topology, no load flow, no traffic reassignment,
proximity-inferred dependency, single-node removal, equal default weights, no
validation against outcomes.

---

## Reproducibility

Every experiment writes a run directory under `outputs/runs/<run_id>/`:

```
manifest.json      configuration, seed, config hash, environment fingerprint,
                     package versions, git commit, timings
provenance.json    the complete dataset ledger
pipeline.json      grid, network and feature-table description
comparison.json    metrics, pairwise bootstraps, verdict, leakage audit,
                     fold composition, capacity-guard decisions
civi.json cascade.json recovery.json optimisation.json robustness.json
ablation.json sensitivity.json
results.json       everything above, combined
run.log            full execution log
```

The same configuration and seed reproduce the same `config_hash` and the same
numbers. Page 08 prints the exact command line that reproduces what is on
screen.

---

## Testing

```
173 tests, ~42 s
  test_provenance.py           11   integrity rules enforced in code
  test_geospatial.py           18   grid, CRS, resampling, terrain
  test_acquisition.py          16   generator determinism, labelling, degradation
  test_modelling.py            18   capacity guard, calibration, uncertainty
  test_infrastructure.py       17   graph construction, metrics, exposure
  test_simulation.py           20   CIVI, cascade, recovery
  test_optimisation.py         18   MILP, strategies, fairness, robustness
  test_evaluation.py           28   splitters, metrics, bootstrap, controls
  test_pipeline_integration.py 23   end to end and reproducibility
```

Several tests encode properties rather than values: fragmentation is zero on a
ring and 0.5 on a node joining equal halves; a cascade with both propagation
rules disabled cannot exceed its seed count; removing nodes cannot improve
accessibility; cross-validated scores must be worse than in-sample; a
mismatched-length paired comparison must raise rather than silently compare
different cells.

---

## Known limitations

The full list lives in `research/LIMITATIONS.md` and, per dataset, on page 09.
The ones that most constrain interpretation:

1. **Single region, single event.** Nothing here establishes general
   predictive capability. The `transferability_midwest` configuration exists to
   test, not to assume, that a conclusion travels.
2. **Report-based labels.** NOAA Storm Events records an impact only if it was
   observed and reported, and reporting rises with population. Model Z
   quantifies the confound; it does not remove it.
3. **Predictive, not causal.** See above.
4. **Inferred dependency topology.** Real supply topology is not public, so
   facility-to-substation dependency is inferred from proximity. Every cascade
   result is conditional on that assumption.
5. **Free-flow travel times.** No congestion, no winter speed reduction, no
   closures. Under the very conditions studied, real response times would be
   longer.
6. **Window aggregates.** Features cannot distinguish a severe hour from a
   prolonged moderate episode.
7. **Uncalibrated cascade parameters.** Report the sweep range, not a run.
8. **CIVI is unvalidated.**

---

## Command-line reference

```bash
python -m experiments.runner --help

  --config PATH          YAML or JSON experiment configuration
  --region KEY           tx_triangle | upper_midwest | scotland_central
  --event KEY            uri_2021 | midwest_2019 | scotland_2021
  --estimator KEY        logreg | random_forest | hist_gbm | xgboost | lightgbm
  --seed N               random seed
  --resolution M         grid resolution in metres
  --bootstrap N          bootstrap resamples
  --network-effect F     synthetic true effect; 0 makes the hypothesis false
  --ablation             run the block ablation stage
  --sensitivity          sweep analytical choices
  --quick                fast smoke-test settings
  --no-optimisation      skip allocation and robustness
```

Shipped configurations: `baseline_uri_2021`, `null_control`, `full_study`,
`transferability_midwest`.

---

## Licence

MIT for the code. Retrieved data remains under its provider's terms, recorded
per dataset in the provenance ledger. See `LICENSE`.
