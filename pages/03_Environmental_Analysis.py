"""Page 03: Environmental Analysis."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.environmental.hazard import HAZARD_WEIGHTS, composite_hazard_index
from polaris_ui.charts import grid_heatmap, histogram, horizontal_bars, scatter_xy
from polaris_ui.state import require_pipeline, sidebar_controls
from polaris_ui.theme import inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "03 · Environmental Analysis",
    "Snow cover, precipitation, temperature, wind and terrain, and how they "
    "combine into the composite hazard index.",
)

pipe, cfg = require_pipeline()
env = pipe.environmental
static = pipe.scenario.static

# -------------------------------------------------------- feature inventory
section("Weather feature inventory",
        "What was computed, what is missing, and why missing features are absent "
        "rather than imputed.")
summary = pd.DataFrame(env.summary())
st.dataframe(summary.round(4), width="stretch", hide_index=True)

if env.missing:
    notice(
        "warning", f"{len(env.missing)} weather features could not be computed",
        "These are absent rather than filled with zeros or climatological "
        "guesses, because a zero in <code>freezing_precip_hours</code> would be a "
        "claim that no freezing rain fell, which an unavailable dataset does not "
        "support. Missing: <code>" + "</code>, <code>".join(env.missing) + "</code>",
    )

# ------------------------------------------------------------ distributions
section("Distributions", "Spatial distribution of each available weather feature.")
feat = st.selectbox("Feature", env.available_features)
arr = np.asarray(env.fields[feat], dtype=float)
a, b = st.columns([3, 2])
with a:
    st.plotly_chart(grid_heatmap(arr, pipe.grid, title=feat, height=440),
                    width="stretch")
with b:
    st.plotly_chart(histogram(arr, xaxis_title=feat, height=300),
                    width="stretch")
    finite = arr[np.isfinite(arr)]
    if finite.size:
        q = np.percentile(finite, [5, 25, 50, 75, 95])
        st.dataframe(
            pd.DataFrame({
                "statistic": ["p5", "p25", "median", "p75", "p95", "mean", "std"],
                "value": [*np.round(q, 4), round(float(finite.mean()), 4),
                          round(float(finite.std()), 4)],
            }),
            width="stretch", hide_index=True,
        )

# ---------------------------------------------------------------- terrain
section(
    "Terrain characteristics",
    "Elevation and its derivatives by Horn's third-order method. Slope computed "
    "on a multi-kilometre analysis cell is a regional descriptor, not a "
    "road-segment gradient.",
)
terr = [k for k in ("elevation_m", "slope_deg", "northness", "eastness",
                    "curvature", "tri") if k in static]
if terr:
    tcols = st.columns(min(3, len(terr)))
    for i, k in enumerate(terr[:3]):
        with tcols[i]:
            st.plotly_chart(
                grid_heatmap(static[k], pipe.grid, title=k, height=320),
                width="stretch",
            )
    if "elevation_m" in static and "t2m_mean_c" in env.fields:
        e = np.asarray(static["elevation_m"], dtype=float).ravel()
        t = np.asarray(env.fields["t2m_mean_c"], dtype=float).ravel()
        r = float(np.corrcoef(e, t)[0, 1])
        st.plotly_chart(
            scatter_xy(e, t, title="Temperature against elevation",
                       xaxis_title="elevation (m)", yaxis_title="mean temperature (°C)",
                       height=340),
            width="stretch",
        )
        st.caption(
            f"Correlation {r:+.3f}. A negative value is the expected lapse-rate "
            "signature. In synthetic mode a lapse rate of "
            f"{6.5:.1f} °C/km is applied explicitly; with real data the "
            "relationship is confounded by the synoptic pattern."
        )
else:
    st.info("No terrain layers available.")

# ------------------------------------------------------------ land cover
lc = [k for k in ("impervious_frac", "forest_frac", "population_density",
                  "nighttime_lights_mean") if k in static]
if lc:
    section("Land cover and settlement")
    lcols = st.columns(min(2, len(lc)))
    for i, k in enumerate(lc[:4]):
        with lcols[i % len(lcols)]:
            st.plotly_chart(
                grid_heatmap(static[k], pipe.grid, title=k, height=330),
                width="stretch",
            )

# ------------------------------------------------------- composite hazard
section(
    "Composite hazard index",
    "A weighted sum of robust-percentile-normalised drivers. It exists to give "
    "the cascade simulator a single exposure field. It is an expert-weighted "
    "convenience index, not a validated hazard model, and it is deliberately "
    "excluded from every supervised model.",
)
st.markdown("**Adjust the weights and watch the index respond**")
wcols = st.columns(len(HAZARD_WEIGHTS))
custom: dict[str, float] = {}
for col, (k, v) in zip(wcols, HAZARD_WEIGHTS.items()):
    with col:
        custom[k] = st.slider(k.replace("_", " "), 0.0, 0.6, float(v), 0.02)

idx, diag = composite_hazard_index(env.fields, custom)
if idx is None:
    st.warning(diag.get("note", "index could not be computed"))
else:
    h1, h2 = st.columns([3, 2])
    with h1:
        st.plotly_chart(
            grid_heatmap(idx, pipe.grid, title="Composite hazard index", height=430),
            width="stretch",
        )
    with h2:
        contrib = diag.get("contributors", {})
        st.plotly_chart(
            horizontal_bars(
                list(contrib), [round(v, 4) for v in contrib.values()],
                title="Renormalised weight per driver", value_title="share",
                height=max(230, 34 * len(contrib) + 110),
            ),
            width="stretch",
        )
        if diag.get("dropped"):
            st.caption(
                "Dropped for lack of data (weights renormalised over the rest): "
                + ", ".join(diag["dropped"])
            )
        if pipe.environmental.hazard_index is not None:
            base = np.asarray(pipe.environmental.hazard_index, dtype=float).ravel()
            cur = np.asarray(idx, dtype=float).ravel()
            ok = np.isfinite(base) & np.isfinite(cur)
            from scipy.stats import spearmanr

            rho = spearmanr(base[ok], cur[ok]).statistic
            st.metric("Rank correlation with default weights", f"{rho:.4f}",
                      help="1.0 means your reweighting did not change the ranking")
    st.caption(diag.get("note", ""))

# --------------------------------------------------------- feature coupling
section(
    "Feature coupling",
    "Weather features are not independent. Strong coupling means an apparent "
    "effect from one feature may belong to another, which is why per-feature "
    "importance must be read at block level.",
)
avail = env.available_features
if len(avail) > 1:
    M = np.column_stack([np.asarray(env.fields[k], dtype=float).ravel() for k in avail])
    C = np.corrcoef(M, rowvar=False)
    import plotly.graph_objects as go

    from polaris_ui.theme import plotly_layout

    fig = go.Figure(go.Heatmap(
        z=C, x=avail, y=avail, zmin=-1, zmax=1,
        colorscale=config.DIVERGING_COLORSCALE,
        hovertemplate="%{y} vs %{x}<br>r = %{z:.3f}<extra></extra>",
        colorbar={"thickness": 13, "len": 0.8},
    ))
    layout = plotly_layout(height=520, showlegend=False)
    layout["margin"] = {"l": 190, "r": 30, "t": 24, "b": 180}
    fig.update_layout(**layout)
    fig.update_xaxes(tickangle=-50, tickfont={"size": 9})
    fig.update_yaxes(tickfont={"size": 9})
    st.plotly_chart(fig, width="stretch")

    tri = np.triu(np.abs(C), k=1)
    i, j = np.unravel_index(np.argmax(tri), tri.shape)
    st.caption(
        f"Strongest coupling: {avail[i]} and {avail[j]} at r = {C[i, j]:+.3f}."
    )

method_note(
    "All weather features are aggregates over the whole event window, so no "
    "model built on them can distinguish a short severe episode from a long "
    "moderate one. Sub-daily dynamics are visible on page 02 but do not reach "
    "the feature table."
)
