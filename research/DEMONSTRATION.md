# POLARIS demonstration

## About the video deliverable

**No demonstration video is included in this package.** The build was produced
in a headless environment with no screen recording capability, and shipping a
file described as a demonstration video that does not exist would violate the
project's own integrity rules.

What is provided instead: a complete recording script with timings and exact
commands, plus a verified runbook, so the video can be recorded in one pass by
anyone with the repository.

The application has been verified end to end in a headless browser: all ten
pages render without exceptions, the Research Laboratory experiment completes
and produces its verdict, and the allocation MILP proves optimality. The
screenshots in that verification were taken from the running application.

---

## Recording script (5 minutes)

### 0:00 – 0:30 · The problem and the question

> "Winter emergency planning prioritises by weather severity. POLARIS tests
> whether adding infrastructure geography and dependency-network structure
> actually improves on that, and is built so the answer can come out negative."

Show page **00 Home**: the research question, the four nested models, and the
synthetic-mode banner. Say plainly that this run is synthetic and that the
banner is permanent and enforced in code.

### 0:30 – 1:15 · Data and provenance

Open **09 Data Provenance**.

> "Eleven datasets tracked. Every one carries provider, resolution, coverage,
> CRS, processing steps, licence and limitations."

Click a synthetic dataset to show the `SYNTHETIC` chip and the inherited
notice. Then show an unavailable provider:

> "VIIRS Black Marble is reported unavailable with the reason, rather than
> substituted. Nothing in POLARIS can report a failed acquisition as a
> successful one, because the provenance record is the only route by which data
> reaches a feature table."

### 1:15 – 2:00 · The science pipeline

**03 Environmental Analysis**: adjust the composite hazard weights live and
point at the rank-correlation readout.

> "This index feeds the simulator. It is deliberately excluded from every
> supervised model, because feeding an unvalidated expert weighting into the
> comparison would smuggle in the judgement the experiment is meant to test."

**05 Infrastructure Network**: colour nodes by fragmentation impact.

> "320 junctions, mean degree 2.5, 186 articulation points. Every facility is
> marked unverified. CIVI is defined by this project, is not a standard, and
> ships with a weight-sensitivity analysis: rank stability 0.97."

### 2:00 – 3:00 · The experiment

**08 Research Laboratory**. Press **Run the experiment**.

> "Four models, identical buffered spatial folds, paired block bootstrap."

When it completes:

> "Verdict: supported. AUPRC rises from 0.171 to 0.457, interval [+0.235,
> +0.330], excluding zero."

Scroll to the confound probe:

> "But population alone scores 0.231, above the weather-only baseline. Some of
> the apparent signal is reporting behaviour, not physical vulnerability. The
> platform says so itself."

Scroll to the leakage audit:

> "And the claim that this cross-validation prevents leakage is checked, not
> asserted: zero test cells have a training neighbour within one cell, in every
> fold of every model."

### 3:00 – 3:45 · Simulation and optimisation

**06 Cascading Simulator**: propagate.

> "20 seeded components become 118 failures in two generations. But the
> threshold is an assumption, so the honest report is the sweep: amplification
> between 1.6 and 12.5 times."

**07 Emergency Optimisation**:

> "The exactly solved p-median halves mean travel time against the operational
> default and protects the worst-served cell better. Both efficiency and equity
> are reported, because an allocation good on one can be poor on the other."

Then the recovery comparison:

> "And a negative result: restoring in order of our own CIVI metric performs
> *worse* than random ordering. Population priority wins. Network criticality
> is not the same as serving people, and we report that rather than hide it."

### 3:45 – 4:30 · Validating the evaluator

Terminal:

```bash
pytest tests/test_evaluation.py -m slow -v
```

> "The engine is a measuring instrument, so it is calibrated. The network block
> is replaced by spatially correlated noise carrying no information. The engine
> must not report an improvement, and it does not. A positive control confirms
> it still detects a real effect. If the noise control failed, nothing else
> here would be trustworthy."

### 4:30 – 5:00 · Reproducibility and close

```bash
python -m experiments.runner --config experiments/configs/baseline_uri_2021.yaml
```

Show the run directory.

> "Manifest, provenance ledger, every result table, config hash. Same config
> and seed, same numbers. 173 tests. The contribution is not a vulnerability
> map; it is a reproducible apparatus for this class of question, with controls
> that make it hard to fool yourself."

---

## Verified runbook

```bash
# 1. install
pip install -r requirements.txt

# 2. tests (about 45 seconds)
pytest -q

# 3. the application
streamlit run app.py
#    then: 00 Home → 09 Provenance → 03 Environmental → 05 Network
#          → 08 Research Laboratory (press Run) → 06 Cascade → 07 Optimisation

# 4. the full experiment (about 165 seconds, writes outputs/runs/<run_id>/)
python -m experiments.runner --config experiments/configs/baseline_uri_2021.yaml

# 5. the negative control
python -m experiments.runner --config experiments/configs/null_control.yaml

# 6. live data, if credentials are available
POLARIS_DATA_MODE=live streamlit run app.py
```

## Talking points, if asked

**Why synthetic by default?** Because the alternative is a demonstration that
fails on the judge's machine. The synthetic mode is labelled in code, enforced
by the provenance ledger, and it carries a methodological benefit: the true
effect size is a parameter, which is how the evaluation engine gets validated.

**What is the single most important design decision?** Buffered spatial
cross-validation with a verified leakage audit. Without it, every number would
be inflated, and inflated in a way that favours the more complex model, which
would bias the comparison the project exists to make.

**What would you do with another week?** Run it against the live February 2021
data, add a second event for temporal validation, and either validate CIVI
against observed cascade severity or retire it. The recovery result already
suggests retirement is on the table.
