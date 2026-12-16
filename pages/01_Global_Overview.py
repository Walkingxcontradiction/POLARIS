"""Page 01: Global Research Overview."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris_ui.charts import grid_heatmap, histogram
from polaris_ui.state import require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, page_header, section

inject_css()
sidebar_controls()

page_header(
    "01 · Global Research Overview",
    "Current state of the study: what was acquired, what was derived, and the "
    "headline model outputs.",
)

pipe, cfg = require_pipeline()
ft = pipe.feature_table
region = config.REGIONS[cfg.region_key]
event = config.EVENTS[cfg.event_key]

# ------------------------------------------------------------ research state
section("Research progress")
stages = [
    ("Data acquisition", True, f"{len(pipe.ledger)} datasets tracked"),
    ("Geospatial processing", True,
     f"{pipe.grid.n_cells:,} cells at {pipe.grid.resolution_m:.0f} m"),
    ("Environmental features", bool(pipe.environmental.fields),
     f"{len(pipe.environmental.available_features)} of "
     f"{len(config.WEATHER_FEATURES)} available"),
    ("Infrastructure graph", pipe.network.n_nodes > 0,
     f"{pipe.network.n_nodes:,} nodes, {pipe.network.n_edges:,} links"),
    ("Exposure features", bool(pipe.exposure.fields),
     f"{len(pipe.exposure.available_features)} of "
     f"{len(config.EXPOSURE_FEATURES)} available"),
    ("Network metrics", bool(pipe.network_metrics.cell_metrics),
     f"{len(pipe.network_metrics.cell_metrics)} cell features"),
    ("Feature grid", ft.n_rows > 0,
     f"{len(ft.feature_columns)} features, {ft.n_positive} positive cells"),
    ("Model comparison", False, "run it on page 08 Research Laboratory"),
]
rows = []
for name, done, detail in stages:
    rows.append({
        "stage": name,
        "status": "complete" if done else "not run in this session",
        "detail": detail,
    })
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

# --------------------------------------------------------- key observations
section(
    "Environmental conditions over the event window",
    "Event-window aggregates on the analysis grid. In synthetic mode these are "
    "generated fields, not measurements.",
)
env = pipe.environmental.fields
pick = [
    ("snow_cover_frac_max", "Peak snow cover fraction", ""),
    ("freezing_precip_hours", "Freezing precipitation", "hours"),
    ("t2m_min_c", "Minimum temperature", "°C"),
    ("wind_gust_max_ms", "Maximum gust", "m/s"),
]
available = [(k, lab, u) for k, lab, u in pick if k in env]
if available:
    tabs = st.tabs([lab for _, lab, _ in available])
    for tab, (key, lab, units) in zip(tabs, available):
        with tab:
            a, b = st.columns([3, 1])
            with a:
                st.plotly_chart(
                    grid_heatmap(env[key], pipe.grid, units=units, height=430),
                    width="stretch",
                )
            with b:
                arr = np.asarray(env[key], dtype=float)
                st.metric("minimum", f"{np.nanmin(arr):.2f}")
                st.metric("mean", f"{np.nanmean(arr):.2f}")
                st.metric("maximum", f"{np.nanmax(arr):.2f}")
                st.plotly_chart(
                    histogram(arr, xaxis_title=units or lab, height=210),
                    width="stretch",
                )
else:
    st.warning(
        "No environmental features were acquired. Check the Data Provenance "
        "page for which providers failed and why."
    )

# ------------------------------------------------------------ hazard + label
section(
    "Composite hazard and observed disruption",
    "The composite hazard index is an expert-weighted convenience index for the "
    "simulation layer. It is deliberately NOT a model feature, because feeding "
    "an unvalidated weighting into a supervised comparison would smuggle in a "
    "judgement the experiment is supposed to test.",
)
h1, h2 = st.columns(2)
with h1:
    if pipe.environmental.hazard_index is not None:
        st.plotly_chart(
            grid_heatmap(pipe.environmental.hazard_index, pipe.grid,
                         title="Composite hazard index (0 to 1)", height=420),
            width="stretch",
        )
        d = pipe.environmental.diagnostics
        st.caption(
            f"{d.get('n_contributors', 0)} contributing drivers. "
            + ", ".join(f"{k} {v:.0%}" for k, v in d.get("contributors", {}).items())
        )
    else:
        st.info("No hazard drivers available, so the index was not computed.")
with h2:
    st.plotly_chart(
        grid_heatmap(
            ft.to_grid(config.TARGET_COLUMN), pipe.grid,
            title="Disruption label (1 = reported disruption)", height=420,
            colorscale=[[0.0, config.THEME["panel"]], [1.0, config.THEME["amber"]]],
        ),
        width="stretch",
    )
    st.caption(
        f"{ft.n_positive:,} of {ft.n_rows:,} cells positive "
        f"({ft.positive_rate:.1%}). "
        + (
            "Labels come from the synthetic generator's documented stochastic "
            "process." if pipe.is_synthetic else
            "Labels come from NOAA Storm Events reports rasterised onto the grid."
        )
    )

# ------------------------------------------------------------- correlations
section(
    "Univariate association with disruption",
    "Point-biserial correlation between each feature and the label. This is a "
    "screening view only: it ignores interactions and confounding, and a "
    "feature with near-zero univariate correlation can still matter in a "
    "multivariate model.",
)
corrs = []
y = ft.y()
for c in ft.feature_columns:
    x = ft.frame[c].to_numpy(dtype=float)
    if np.std(x) < 1e-12:
        continue
    r = float(np.corrcoef(x, y)[0, 1])
    block = (
        "weather" if c in config.WEATHER_FEATURES
        else "exposure" if c in config.EXPOSURE_FEATURES
        else "network" if c in config.NETWORK_FEATURES else "other"
    )
    corrs.append({"feature": c, "block": block, "correlation": round(r, 4),
                  "abs": abs(r)})
cdf = pd.DataFrame(corrs).sort_values("abs", ascending=False).drop(columns="abs")
st.dataframe(cdf.head(18), width="stretch", hide_index=True)

by_block = (
    pd.DataFrame(corrs).assign(a=lambda d: d["correlation"].abs())
    .groupby("block")["a"].agg(["mean", "max", "count"]).round(4)
    .rename(columns={"mean": "mean |r|", "max": "max |r|", "count": "features"})
)
st.dataframe(by_block, width="stretch")
method_note(
    "A block with a high maximum correlation is not necessarily the block that "
    "improves prediction: correlated features share signal, and the only way to "
    "attribute improvement is the cross-validated ablation on page 08."
)

# ----------------------------------------------------------------- findings
section("Key experimental findings")
st.info(
    "Model comparison is not run automatically, because the buffered "
    "cross-validation and paired bootstrap take tens of seconds and should be "
    "an explicit act. Open **08 Research Laboratory** to run it, then return "
    "here for the summary."
)
if pipe.is_synthetic:
    truth = pipe.scenario.truth
    if truth:
        st.markdown("**Synthetic ground truth available for this run**")
        st.caption(
            "In synthetic mode the true data-generating process is known, so the "
            "platform can be checked against it. This is how the evaluation "
            "engine is validated; it is not available with real data."
        )
        g1, g2, g3 = st.columns(3)
        g1.metric("True network effect", f"{cfg.network_effect:.2f}",
                  help="0 removes the direct causal pathway entirely")
        g2.metric("True positive rate",
                  f"{float(np.mean(truth['occurred_before_reporting'])):.1%}",
                  help="before the reporting filter")
        g3.metric("Reported positive rate", f"{ft.positive_rate:.1%}",
                  help="after population-dependent under-reporting")
        st.plotly_chart(
            grid_heatmap(truth["probability"], pipe.grid,
                         title="True disruption probability (known only in synthetic mode)",
                         height=380),
            width="stretch",
        )
