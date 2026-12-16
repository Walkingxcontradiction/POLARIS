"""Page 08: Research Laboratory.

The page that decides the project's central question. Everything here is built
around one principle: a result without an uncertainty interval and a leakage
check is not a result.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.evaluation.sensitivity import one_at_a_time_caveat
from polaris.modelling.uncertainty import calibration_curve_data
from polaris.utilities.reproducibility import environment_fingerprint, list_runs
from polaris_ui.charts import (
    bar_comparison, calibration_plot, forest_plot, grid_heatmap, horizontal_bars,
    pr_curve, reliability_table,
)
from polaris_ui.state import get_comparison, require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "08 · Research Laboratory",
    "The experimental comparison that answers the research question, with "
    "leakage checks, uncertainty intervals, calibration and reproducibility "
    "information.",
)

pipe, cfg = require_pipeline()
ft = pipe.feature_table

# --------------------------------------------------------------- the design
section("Experimental design")
st.markdown(
    "Three nested models plus a confound probe, all cross-validated on "
    "**identical** buffered spatial folds and compared with a **paired block "
    "bootstrap**. The models share folds so their errors are correlated, which "
    "is exactly why the comparison must be paired."
)
design = pd.DataFrame([
    {"model": "A_weather_only", "role": "baseline",
     "features": len(ft.blocks["A_weather_only"]),
     "contents": "satellite and reanalysis weather aggregates only"},
    {"model": "B_weather_exposure", "role": "intermediate",
     "features": len(ft.blocks["B_weather_exposure"]),
     "contents": "A plus terrain, land cover, population, infrastructure counts"},
    {"model": "C_polaris_integrated", "role": "treatment",
     "features": len(ft.blocks["C_polaris_integrated"]),
     "contents": "B plus network topology, accessibility, fragmentation"},
    {"model": "Z_exposure_confound_probe", "role": "confound probe",
     "features": len(ft.blocks["Z_exposure_confound_probe"]),
     "contents": "population and lights only; detects reporting bias as signal"},
])
st.dataframe(design, width="stretch", hide_index=True)

e1, e2, e3, e4, e5 = st.columns(5)
e1.metric("Spatial folds", cfg.cv_splits)
e2.metric("Exclusion buffer", f"{cfg.cv_buffer} cells")
e3.metric("Bootstrap resamples", cfg.n_bootstrap)
e4.metric("Primary metric", "AUPRC",
          help="AUROC flatters a model under class imbalance; AUPRC does not")
e5.metric("Positive cells", f"{ft.n_positive:,}",
          f"{ft.positive_rate:.1%}")

if cfg.cv_buffer == 0:
    notice(
        "warning", "The exclusion buffer is zero",
        "Cells immediately across a block boundary stay in the training set, so "
        "these results carry the optimistic bias of ordinary block "
        "cross-validation. Raise the buffer in the sidebar to see the effect.",
    )

run = st.button("Run the experiment", type="primary", width="stretch")
if not run and "lab_done" not in st.session_state:
    st.info(
        "The comparison runs four cross-validations and several thousand "
        "bootstrap resamples, which takes tens of seconds. Press the button "
        "above to start."
    )
    st.stop()
st.session_state["lab_done"] = True

res = get_comparison(cfg)
if "error" in res:
    st.error(res["error"])
    st.stop()

# ------------------------------------------------------------- the verdict
section("Hypothesis verdict")
v = res.get("hypothesis_verdict") or {}
if not v:
    st.warning("The headline comparison could not be formed.")
else:
    verdict = v.get("verdict", "unknown")
    level = {"supported": "ok", "not supported": "error",
             "inconclusive": "warning"}.get(verdict, "warning")
    st.markdown(f"> {v['hypothesis']}")
    notice(level, f"Verdict: {verdict.upper()}", v.get("statement", ""))

    vc1, vc2, vc3, vc4 = st.columns(4)
    vc1.metric(f"Baseline {v['primary_metric']}", f"{v['baseline_value']:.4f}",
               help=v["baseline_model"])
    vc2.metric(f"Integrated {v['primary_metric']}", f"{v['treatment_value']:.4f}",
               f"{v['difference']:+.4f}", help=v["treatment_model"])
    vc3.metric(f"{int(v['ci_level'] * 100)}% interval",
               f"[{v['ci'][0]:+.4f}, {v['ci'][1]:+.4f}]",
               help="paired block bootstrap; contains zero means inconclusive")
    vc4.metric("Positive cells", f"{v['n_positive']:,}",
               f"{v['n_blocks']} spatial blocks")

    notice("warning", "What this result can and cannot establish",
           v.get("identification_caveat", ""))

# -------------------------------------------------------------- performance
section(
    "Model performance",
    "Pooled out-of-fold performance. Every figure comes from cells the model "
    "never saw in training, with a buffer ring excluded as well.",
)
mdf = pd.DataFrame(res["metrics_rows"])
st.dataframe(mdf, width="stretch", hide_index=True)

pm1, pm2 = st.columns(2)
with pm1:
    st.plotly_chart(
        bar_comparison(
            mdf["model"].tolist(), mdf["auprc"].tolist(),
            title="AUPRC (higher is better)", value_title="AUPRC",
            reference=ft.positive_rate,
            reference_label=f"prevalence {ft.positive_rate:.3f}",
            errors=[
                (r[f"auprc_fold_mean"] - r.get("auprc_fold_sd", 0) if r.get("auprc_fold_mean") else 0,
                 r[f"auprc_fold_mean"] + r.get("auprc_fold_sd", 0) if r.get("auprc_fold_mean") else 0)
                for _, r in mdf.iterrows()
            ] if "auprc_fold_sd" in mdf.columns else None,
            highlight=mdf.loc[mdf["auprc"].idxmax(), "model"] if mdf["auprc"].notna().any() else None,
        ),
        width="stretch",
    )
    st.caption(
        "The prevalence line is the only meaningful floor for AUPRC: a model "
        "predicting the base rate for every cell scores exactly there."
    )
with pm2:
    st.plotly_chart(
        bar_comparison(
            mdf["model"].tolist(), mdf["auroc"].tolist(),
            title="AUROC (higher is better)", value_title="AUROC",
            reference=0.5, reference_label="chance",
        ),
        width="stretch",
    )
    st.caption(
        "Reported for comparability with published work, but AUPRC is the "
        "primary metric because AUROC is optimistically flattering when the "
        "positive class is rare."
    )

# ------------------------------------------- the confound probe interpretation
probe_row = mdf[mdf["model"] == "Z_exposure_confound_probe"]
base_row = mdf[mdf["model"] == "A_weather_only"]
if not probe_row.empty and not base_row.empty:
    probe = float(probe_row["auprc"].iloc[0])
    base = float(base_row["auprc"].iloc[0])
    section("Reporting-bias confound probe")
    st.markdown(
        "The disruption labels come from a report-based archive, where an "
        "impact is recorded only if someone observed and reported it. Reporting "
        "probability rises with population, and population is also a model "
        "feature. Model Z uses population and night-lights **only**, so its "
        "score measures how much of the apparent signal is really reporting "
        "behaviour."
    )
    pc1, pc2 = st.columns([1, 2])
    with pc1:
        st.metric("Probe AUPRC (population only)", f"{probe:.4f}")
        st.metric("Weather-only AUPRC", f"{base:.4f}", f"{base - probe:+.4f}")
    with pc2:
        if probe > base:
            notice(
                "warning", "Population alone out-predicts weather alone",
                f"The population-only probe scores {probe:.4f} against "
                f"{base:.4f} for the weather-only baseline. Some of what looks "
                "like physical vulnerability signal is reporting behaviour. Any "
                "improvement attributed to the exposure block must be read with "
                "this in mind, and the gain of the full model over the probe, "
                "not over the weather baseline, is the more honest measure of "
                "added physical information.",
            )
        else:
            notice(
                "ok", "Weather alone out-predicts population alone",
                f"The weather-only baseline scores {base:.4f} against "
                f"{probe:.4f} for the population-only probe, so the labels are "
                "not dominated by reporting behaviour. The confound is present "
                "but not overwhelming.",
            )

# ------------------------------------------------------- pairwise forest plot
section(
    "Pairwise comparisons",
    "Point estimate with its paired block-bootstrap interval. An interval "
    "crossing zero means these data do not distinguish the two models, and "
    "POLARIS reports that as inconclusive rather than quoting the point "
    "difference as a finding.",
)
metric_pick = st.radio("Metric", ["auprc", "auroc", "brier"], horizontal=True)
comps = [c for c in res["comparisons"] if c["metric"] == metric_pick]
if comps:
    rows = [
        {**c, "label": f"{c['model_a']}  →  {c['model_b']}"}
        for c in comps if np.isfinite(c.get("observed_difference", np.nan))
    ]
    if rows:
        st.plotly_chart(
            forest_plot(
                rows, title=f"Difference in {metric_pick} (positive favours the second model)",
                value_title=f"Δ {metric_pick}",
            ),
            width="stretch",
        )
        cdf = pd.DataFrame([{
            "model A": c["model_a"], "model B": c["model_b"],
            "A": c.get("metric_a"), "B": c.get("metric_b"),
            "difference": c.get("observed_difference"),
            "ci_low": c.get("ci_low"), "ci_high": c.get("ci_high"),
            "P(B better)": c.get("p_difference_positive"),
            "verdict": c.get("verdict"),
        } for c in comps])
        st.dataframe(cdf, width="stretch", hide_index=True)
        st.caption(comps[0].get("method", ""))
        n_incon = sum(1 for c in comps if c.get("verdict") == "inconclusive")
        if n_incon:
            st.caption(
                f"{n_incon} of {len(comps)} comparisons are inconclusive at this "
                "sample size."
            )

# --------------------------------------------------------- ablation by block
section(
    "Block contribution",
    "Derived from the nested comparison: the gain from each added block, with "
    "its interval. A full cross-validated ablation is available through the "
    "experiment runner (`--ablation`).",
)
chain = ["A_weather_only", "B_weather_exposure", "C_polaris_integrated"]
abl_rows = []
for a, b in zip(chain[:-1], chain[1:]):
    c = next(
        (x for x in res["comparisons"]
         if x["metric"] == "auprc" and x["model_a"] == a and x["model_b"] == b),
        None,
    )
    if c:
        added = "exposure block" if b == "B_weather_exposure" else "network block"
        abl_rows.append({
            "added": added, "from": a, "to": b,
            "observed_difference": c["observed_difference"],
            "ci_low": c["ci_low"], "ci_high": c["ci_high"],
            "verdict": c["verdict"],
            "label": f"+ {added}",
        })
if abl_rows:
    st.plotly_chart(
        forest_plot(abl_rows, title="Gain in AUPRC from each added feature block",
                    value_title="Δ AUPRC"),
        width="stretch",
    )
    st.dataframe(pd.DataFrame(abl_rows).drop(columns="label"),
                 width="stretch", hide_index=True)

# -------------------------------------------------------------- calibration
section(
    "Calibration",
    "Whether a predicted probability of 0.3 corresponds to a 30 percent "
    "observed frequency. For emergency decision support this matters at least "
    "as much as discrimination.",
)
oof = res.get("oof", {})
model_pick = st.selectbox("Model", list(oof))
if model_pick:
    p = np.array(oof[model_pick], dtype=float)
    y = ft.y()
    ok = np.isfinite(p)
    cal = calibration_curve_data(y[ok], p[ok], n_bins=10)
    cc1, cc2 = st.columns([3, 2])
    with cc1:
        st.plotly_chart(
            calibration_plot(cal, title=f"Reliability curve, {model_pick}"),
            width="stretch",
        )
    with cc2:
        row = mdf[mdf["model"] == model_pick]
        if not row.empty:
            st.metric("Expected calibration error", f"{row['ece'].iloc[0]:.5f}")
            st.metric("Brier score", f"{row['brier'].iloc[0]:.5f}")
        st.metric("Mean prediction", f"{np.nanmean(p[ok]):.4f}")
        st.metric("Observed rate", f"{np.mean(y[ok]):.4f}")
        st.caption(
            "Marker size encodes how many cells fall in each bin. Quantile "
            "binning is used because equal-width bins are nearly empty at the "
            "top of the range for a rare event."
        )
    with st.expander("Reliability table"):
        st.dataframe(pd.DataFrame(reliability_table(cal)),
                     width="stretch", hide_index=True)

    from sklearn.metrics import precision_recall_curve

    curves = {}
    for name, arr in oof.items():
        pp = np.array(arr, dtype=float)
        m = np.isfinite(pp)
        if m.sum() > 10 and y[m].sum() > 2:
            prec, rec, _ = precision_recall_curve(y[m], pp[m])
            curves[name] = (rec, prec)
    if curves:
        st.plotly_chart(
            pr_curve(curves, prevalence=ft.positive_rate,
                     title="Precision-recall curves, out of fold"),
            width="stretch",
        )

    pmap = np.full(pipe.grid.n_cells, np.nan)
    pmap[ft.frame["cell_id"].to_numpy(dtype=int)] = p
    st.plotly_chart(
        grid_heatmap(pmap, pipe.grid,
                     title=f"Out-of-fold predictions, {model_pick}", height=420),
        width="stretch",
    )
    st.caption(
        "Unlike the map on page 04, every value here was predicted by a model "
        "that had not seen that cell or its immediate neighbours."
    )

# ------------------------------------------------------- leakage + diagnostics
section(
    "Leakage audit",
    "The claim that this cross-validation prevents spatial leakage is checked "
    "rather than asserted. For each fold, the minimum distance from any test "
    "cell to any training cell.",
)
leak = res.get("leakage", {})
if leak:
    lk_rows = []
    for model, folds in leak.items():
        for f in folds:
            lk_rows.append({
                "model": model, "fold": f.get("fold"),
                "n_train": f.get("n_train"), "n_test": f.get("n_test"),
                "identical cells": f.get("n_identical_cells"),
                "test cells with 1-cell train neighbour":
                    f.get("frac_test_with_train_neighbour_1cell"),
                "min distance (cells)": f.get("min_distance_cells"),
                "verdict": f.get("verdict", "")[:46],
            })
    ldf = pd.DataFrame(lk_rows)
    st.dataframe(ldf, width="stretch", hide_index=True)
    bad = ldf[~ldf["verdict"].str.startswith("OK")]
    if bad.empty:
        notice(
            "ok", "No leakage detected in any fold",
            "No training cell lies within one cell of any test cell, in any fold "
            "of any model.",
        )
    else:
        notice(
            "error", f"{len(bad)} folds show spatial leakage",
            "Adjacent or shared cells remain between training and test. Raise "
            "the exclusion buffer in the sidebar; these performance figures are "
            "optimistically biased until you do.",
        )

cvd = res.get("cv_diagnostics", {})
if cvd:
    with st.expander("Fold composition"):
        rows = []
        for model, diag in cvd.items():
            for f in diag.get("folds", []):
                rows.append({"model": model, **f})
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        total_buffered = sum(d.get("total_buffered_out", 0) for d in cvd.values())
        st.caption(
            f"{total_buffered:,} cell-fold combinations were excluded by the "
            "buffer across all models. Those cells are tested but never used in "
            "training for their own fold."
        )

fit_reports = res.get("fit_reports", {})
downgrades = [
    (m, r) for m, reps in fit_reports.items() for r in reps if r.get("downgraded")
]
if downgrades:
    notice(
        "warning", f"The capacity guard downgraded the estimator in {len(downgrades)} fits",
        "POLARIS refuses to fit a model the data cannot support. The requested "
        f"estimator was <code>{cfg.estimator_key}</code>; see the table below "
        "for what was used instead and why.",
    )
    st.dataframe(
        pd.DataFrame([{
            "model": m, "fold": r.get("fold"),
            "requested": r["capacity"].get("requested"),
            "selected": r["selected_estimator"],
            "positives": r["n_train_positive"],
            "events per variable": r["capacity"].get("events_per_variable"),
            "reason": r["capacity"].get("reason", "")[:90],
        } for m, r in downgrades]),
        width="stretch", hide_index=True,
    )

if res.get("warnings"):
    with st.expander(f"{len(res['warnings'])} evaluation warnings"):
        for w in res["warnings"]:
            st.markdown(f"- {w}")

# ------------------------------------------------------------ reproducibility
section("Reproducibility")
rp1, rp2 = st.columns(2)
with rp1:
    st.markdown("**This configuration**")
    st.json(cfg.as_dict())
    st.caption(
        "Re-running with these values and the same seed reproduces every number "
        "on this page. The experiment runner writes this configuration, the "
        "provenance ledger and all result tables into a run directory."
    )
with rp2:
    st.markdown("**Environment**")
    env = environment_fingerprint()
    st.markdown(
        f"- Python `{env['python']}`\n"
        f"- Platform `{env['platform']}`\n"
        f"- POLARIS `{env['polaris_version']}`\n"
        f"- Git commit `{env.get('git_commit') or 'not a git checkout'}`"
    )
    pkgs = {k: v for k, v in env["packages"].items() if v != "not installed"}
    st.dataframe(
        pd.DataFrame({"package": list(pkgs), "version": list(pkgs.values())}),
        width="stretch", hide_index=True, height=240,
    )

st.markdown("**Reproduce from the command line**")
st.code(
    f"""# this exact configuration
POLARIS_DATA_MODE={config.DATA_MODE} python -m experiments.runner \\
    --region {cfg.region_key} --event {cfg.event_key} \\
    --estimator {cfg.estimator_key} --seed {cfg.seed} \\
    --resolution {cfg.resolution_m:.0f} --bootstrap {cfg.n_bootstrap} \\
    --ablation

# the negative control: no causal network effect, so the engine must not
# report an improvement
python -m experiments.runner --config experiments/configs/null_control.yaml""",
    language="bash",
)

runs = list_runs()
if runs:
    section("Previous runs", f"{len(runs)} run directories found under outputs/runs.")
    st.dataframe(
        pd.DataFrame([{
            "run_id": r["run_id"], "experiment": r["experiment_name"],
            "region": r["region_key"], "event": r["event_key"],
            "config_hash": r.get("config_hash"), "status": r.get("status"),
            "duration_s": r.get("duration_s"), "started": r.get("started_at_utc"),
        } for r in runs]),
        width="stretch", hide_index=True,
    )

method_note(
    "Sensitivity analysis over analytical choices (grid resolution, buffer "
    "width, estimator, calibration) runs through the experiment runner with "
    "<code>--sensitivity</code>, because each configuration re-runs the whole "
    "pipeline. " + one_at_a_time_caveat()
)
