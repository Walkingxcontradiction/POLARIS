"""Page 05: Infrastructure Network."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.simulation import CIVI_DEFINITION
from polaris_ui.charts import (
    grid_heatmap, histogram, horizontal_bars, network_map, scatter_xy,
)
from polaris_ui.state import get_civi, require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "05 · Infrastructure Network",
    "Road topology, critical facilities, dependency structure, centrality and "
    "the experimental CIVI metric.",
)

pipe, cfg = require_pipeline()
net = pipe.network
metrics = pipe.network_metrics

notice(
    "warning", "Mapped is not verified",
    "Every facility and power asset shown here is <strong>mapped</strong> "
    "infrastructure with operational status <code>unverified</code>. POLARIS "
    "never describes these as confirmed in-service assets, and counts of "
    "substations or hospitals are counts of mapped features only.",
)

# ------------------------------------------------------------ graph summary
d = net.describe()
g1, g2, g3, g4, g5, g6 = st.columns(6)
g1.metric("Nodes", f"{d['n_nodes']:,}")
g2.metric("Links", f"{d['n_edges']:,}")
g3.metric("Mean degree", f"{d['mean_degree']:.2f}",
          help="real road networks sit near 2.5 to 3")
g4.metric("Total length", f"{d['total_length_km']:,.0f} km")
g5.metric("Components", d["n_components"])
g6.metric("Articulation points", metrics.graph_summary["n_articulation_points"],
          help="nodes whose removal disconnects the network")

st.caption(
    "Source: " + chip(net.source, "synthetic" if net.source == "synthetic" else "derived")
    + f" · verification breakdown: {d['verification_breakdown']}",
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------ the map
section("Network topology")
colour_options = {
    "betweenness": "Betweenness centrality",
    "degree": "Degree",
    "closeness": "Closeness centrality",
    "fragmentation_impact": "Fragmentation impact",
    "facility_access_time_min": "Access time to nearest facility (min)",
    "access_time_degradation_min": "Access degradation under worst-node loss (min)",
    "is_articulation": "Articulation point (1 = yes)",
    "dependency_in_degree": "Dependency in-degree",
}
available_colours = {k: v for k, v in colour_options.items() if k in metrics.node_metrics}
ckey = st.selectbox("Colour nodes by", list(available_colours),
                    format_func=lambda k: available_colours[k])
vals = metrics.node_series(ckey)
vals = np.where(np.isfinite(vals), vals, np.nan)

st.plotly_chart(
    network_map(net, node_values=vals, node_ids=metrics.node_ids,
                value_title=available_colours[ckey], height=600),
    width="stretch",
)
st.caption(
    "Node size encodes degree. Dotted violet links are connectivity repairs "
    "added so shortest paths are defined; they are not mapped roads and are "
    "excluded from every road-length feature."
)

# -------------------------------------------------------- metric inventory
section(
    "Centrality and connectivity",
    "Centrality on a road graph measures topological position under a "
    "shortest-travel-time assumption. It is not observed traffic flow and it "
    "ignores capacity and congestion entirely.",
)
rows = []
for name, arr in metrics.node_metrics.items():
    a = np.asarray(arr, dtype=float)
    finite = a[np.isfinite(a)]
    rows.append({
        "metric": name,
        "mean": round(float(finite.mean()), 5) if finite.size else None,
        "median": round(float(np.median(finite)), 5) if finite.size else None,
        "p90": round(float(np.percentile(finite, 90)), 5) if finite.size else None,
        "max": round(float(finite.max()), 5) if finite.size else None,
        "n_nonfinite": int((~np.isfinite(a)).sum()),
    })
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

if metrics.approximations:
    with st.expander(f"{len(metrics.approximations)} declared approximations"):
        for a in metrics.approximations:
            st.markdown(f"- {a}")
        st.caption(
            "An approximation that is not declared is indistinguishable from a bug, "
            "so POLARIS records every one in provenance."
        )

acc1, acc2 = st.columns(2)
with acc1:
    acc = metrics.node_series("facility_access_time_min")
    finite = acc[np.isfinite(acc)]
    if finite.size:
        st.plotly_chart(
            histogram(finite, title="Travel time to nearest hospital or shelter",
                      xaxis_title="minutes", height=320),
            width="stretch",
        )
        st.caption(
            f"Mean {finite.mean():.1f} min, 90th percentile "
            f"{np.percentile(finite, 90):.1f} min, worst {finite.max():.1f} min. "
            f"{int((~np.isfinite(acc)).sum())} nodes cannot reach any facility."
        )
with acc2:
    frag = metrics.node_series("fragmentation_impact")
    st.plotly_chart(
        histogram(frag[frag > 0] if (frag > 0).any() else frag,
                  title="Fragmentation impact (non-zero nodes)",
                  xaxis_title="share of remaining demand isolated", height=320),
        width="stretch",
    )
    st.caption(
        f"{int((frag > 0.01).sum())} nodes isolate more than 1% of remaining "
        f"demand when removed; the worst isolates {frag.max():.1%}."
    )

# -------------------------------------------------------------- dependency
section(
    "Infrastructure dependencies",
    "A directed 'requires' graph: substations supply facilities and powered road "
    "assets, facilities serve demand. Direction matters for the cascade, which "
    "is why this is kept separate from the undirected road graph.",
)
dg = net.dependency_graph
layer_counts: dict[str, int] = {}
for _, data in dg.nodes(data=True):
    L = data.get("layer", "unknown")
    layer_counts[L] = layer_counts.get(L, 0) + 1
rel_counts: dict[str, int] = {}
for _, _, data in dg.edges(data=True):
    r = data.get("relation", "unknown")
    rel_counts[r] = rel_counts.get(r, 0) + 1

dd1, dd2 = st.columns(2)
with dd1:
    st.plotly_chart(
        horizontal_bars(list(layer_counts), list(layer_counts.values()),
                        title="Dependency nodes by layer", value_title="nodes"),
        width="stretch",
    )
with dd2:
    st.plotly_chart(
        horizontal_bars(list(rel_counts), list(rel_counts.values()),
                        title="Dependency edges by relation", value_title="edges"),
        width="stretch",
    )

notice(
    "warning", "The dependency structure is inferred, not published",
    "Real supply topology is not public for most networks, so facility-to-"
    "substation dependency is inferred from proximity. This is the largest "
    "structural assumption in the whole model and every cascade result is "
    "conditional on it.",
)
with st.expander(f"{len(net.assumptions)} structural assumptions"):
    for a in net.assumptions:
        st.markdown(f"- {a}")

# --------------------------------------------------------------------- CIVI
section("Cascading Infrastructure Vulnerability Index (CIVI)")
st.markdown(
    chip("experimental metric", "experimental")
    + " <strong>CIVI is defined by this project.</strong> "
    + CIVI_DEFINITION["not_a_standard"],
    unsafe_allow_html=True,
)

with st.expander("Mathematical definition, components and assumptions"):
    st.latex(r"\mathrm{CIVI}_i = w_h \tilde{N}_i + w_c \tilde{C}_i + w_f \tilde{F}_i + w_a \tilde{A}_i")
    st.markdown("**Components**")
    for k, v in CIVI_DEFINITION["components"].items():
        st.markdown(f"- $\\tilde{{{k}}}$: {v}")
    st.markdown(f"**Normalisation.** {CIVI_DEFINITION['normalisation']}")
    st.markdown("**Assumptions**")
    for a in CIVI_DEFINITION["assumptions"]:
        st.markdown(f"- {a}")
    st.markdown("**Fragility multipliers**")
    st.json(CIVI_DEFINITION["fragility_multipliers"])

st.markdown("**Weights**")
wc = st.columns(4)
weights: dict[str, float] = {}
for col, (k, v) in zip(wc, config.CIVI_WEIGHTS.items()):
    with col:
        weights[k] = st.slider(k, 0.0, 1.0, float(v), 0.05, key=f"civi_{k}")

civi = get_civi(cfg, weights)
s = civi.summary()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Mean CIVI", f"{s['mean']:.4f}")
c2.metric("90th percentile", f"{s['p90']:.4f}")
c3.metric("Maximum", f"{s['max']:.4f}")
c4.metric("Rank stability", f"{s['rank_stability']:.4f}",
          help="mean Spearman correlation with the base ranking under reweighting")

cm1, cm2 = st.columns([3, 2])
with cm1:
    st.plotly_chart(
        network_map(net, node_values=civi.civi, node_ids=civi.node_ids,
                    title="CIVI by node", value_title="CIVI", height=540),
        width="stretch",
    )
with cm2:
    st.plotly_chart(
        grid_heatmap(civi.cell_civi, pipe.grid,
                     title="CIVI aggregated to cells (demand-weighted)", height=340),
        width="stretch",
    )
    st.plotly_chart(
        horizontal_bars(
            list(civi.components), [float(np.mean(v)) for v in civi.components.values()],
            title="Mean normalised component value", value_title="mean", height=240,
        ),
        width="stretch",
    )

st.markdown("**Weight sensitivity**")
sens = civi.sensitivity
sc1, sc2 = st.columns([2, 3])
with sc1:
    st.metric("Mean rank correlation", f"{sens['rank_stability']:.4f}")
    st.metric("5th percentile", f"{sens['rank_stability_p05']:.4f}")
    st.metric("Top-decile overlap", f"{sens['top_decile_overlap_mean']:.1%}")
    st.metric("Most influential", sens["most_influential_component"] or "n/a")
with sc2:
    el = sens["drop_one_elasticity"]
    st.plotly_chart(
        horizontal_bars(
            list(el), [round(v, 5) for v in el.values()],
            title="Drop-one elasticity (how much the ranking moves without each component)",
            value_title="1 minus rank correlation", height=250,
        ),
        width="stretch",
    )
st.caption(sens.get("method", ""))
if sens["rank_stability"] < 0.8:
    notice(
        "warning", "CIVI rankings are sensitive to the weighting",
        f"Mean rank correlation {sens['rank_stability']:.2f} under reweighting. "
        "Conclusions that depend on the exact ordering of nodes are not robust "
        "and should not be reported as such.",
    )

st.markdown("**Highest-CIVI nodes**")
st.dataframe(pd.DataFrame(civi.top_nodes(15)).round(4),
             width="stretch", hide_index=True)

st.markdown("**Do the components agree?**")
cnames = list(civi.components)
pc1, pc2 = st.columns(2)
with pc1:
    xk = st.selectbox("Horizontal axis", cnames, index=1)
with pc2:
    yk = st.selectbox("Vertical axis", cnames, index=2)
st.plotly_chart(
    scatter_xy(civi.components[xk], civi.components[yk],
               xaxis_title=f"{xk} (normalised)", yaxis_title=f"{yk} (normalised)",
               colour=civi.civi, colour_title="CIVI",
               labels=[f"node {int(n)}" for n in civi.node_ids], height=400),
    width="stretch",
)
r = float(np.corrcoef(civi.components[xk], civi.components[yk])[0, 1])
st.caption(
    f"Correlation {r:+.3f}. Components that agree closely make the weighting "
    "almost irrelevant; components that disagree are where the weighting "
    "decides the answer."
)

method_note(
    "CIVI has not been validated against observed cascade outcomes, because no "
    "suitable labelled cascade dataset was acquired. Treat it as a "
    "hypothesis-generating ranking, not a risk score."
)
