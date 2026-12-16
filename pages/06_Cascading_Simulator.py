"""Page 06: Cascading Failure Simulator."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.simulation import CascadeConfig, RecoveryConfig
from polaris.simulation.cascade import CASCADE_LIMITATIONS
from polaris.simulation.recovery import PRIORITY_RULES
from polaris_ui.charts import (
    grid_heatmap, horizontal_bars, line_chart, network_map, service_curve,
)
from polaris_ui.state import (
    get_cascade, get_cascade_sweep, get_civi, get_hazard_at_nodes, get_recovery,
    require_pipeline, sidebar_controls,
)
from polaris_ui.theme import chip, inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "06 · Cascading Failure Simulator",
    "Configure a hypothetical disruption and propagate it through the "
    "dependency network.",
)

pipe, cfg = require_pipeline()

notice(
    "warning", "Everything on this page is a simulated scenario",
    "These failures did not occur. They are the output of a threshold "
    "propagation model under stated assumptions: no electrical load flow, no "
    "traffic reassignment, no restoration during the event, and a dependency "
    "structure inferred from proximity rather than published supply topology. "
    "Simulated outcomes must never be presented as observations.",
)

civi = get_civi(cfg)
hz = get_hazard_at_nodes(cfg)

# -------------------------------------------------------------- the controls
section("Initial disruption")
with st.form("cascade_cfg"):
    a, b, c = st.columns(3)
    with a:
        seed_strategy = st.selectbox(
            "Seeding strategy", ["hazard", "civi", "random"],
            help=(
                "hazard seeds components whose hazard exposure times fragility "
                "exceeds the threshold; civi seeds the highest-CIVI components; "
                "random is the control."
            ),
        )
        threshold = st.slider("Fragility threshold", 0.20, 0.95, 0.62, 0.01)
    with b:
        tolerance = st.slider(
            "Dependency loss tolerance", 0.0, 0.95, 0.50, 0.05,
            help=(
                "A component fails when more than this fraction of its suppliers "
                "has failed. At 0.5 a facility fed by two substations survives "
                "one loss and fails on both, which is N-1 redundancy."
            ),
        )
        overload = st.slider("Capacity overload factor", 1.0, 3.0, 1.25, 0.05)
    with c:
        starvation_on = st.toggle("Dependency starvation rule", value=True)
        overload_on = st.toggle("Capacity overload rule", value=True)
        st.caption(
            "Disable both and the cascade cannot propagate: the failure set "
            "equals the seed set, which is a useful sanity check."
        )
    run = st.form_submit_button("Propagate cascade", width="stretch")

cas_cfg = CascadeConfig(
    fragility_threshold=float(threshold),
    dependency_loss_tolerance=float(tolerance),
    capacity_overload_factor=float(overload),
    enable_dependency_starvation=bool(starvation_on),
    enable_capacity_overload=bool(overload_on),
    seed_strategy=seed_strategy,
    random_seed=cfg.seed,
)
cas = get_cascade(cfg, cas_cfg)

# -------------------------------------------------------------- the outcome
section("Propagation outcome")
s = cas.summary()
o1, o2, o3, o4, o5 = st.columns(5)
o1.metric("Seeded components", s["n_seeds"])
o2.metric("Total failed", s["n_failed"])
o3.metric("Amplification", f"{s['amplification']:.2f}x",
          help="failed components per seed; above 1 means propagation occurred")
o4.metric("Generations", s["n_generations"])
o5.metric("Fixed point reached", "yes" if cas.converged else "NO")

if not cas.converged:
    notice(
        "error", "The cascade did not reach a fixed point",
        f"Propagation was still spreading after {cas_cfg.max_generations} "
        "generations, so the failure set is a lower bound under this model's own "
        "rules.",
    )

gen_counts = cas.generation_counts()
if gen_counts:
    gc1, gc2 = st.columns([2, 3])
    with gc1:
        st.plotly_chart(
            horizontal_bars(
                [f"generation {k}" + (" (seeds)" if k == 0 else "") for k in gen_counts],
                list(gen_counts.values()),
                title="Failures by propagation generation",
                value_title="components", height=max(220, 36 * len(gen_counts) + 110),
            ),
            width="stretch",
        )
    with gc2:
        by_layer = cas.failures_by_layer(pipe.network.dependency_graph)
        st.plotly_chart(
            horizontal_bars(list(by_layer), list(by_layer.values()),
                            title="Failures by infrastructure layer",
                            value_title="components",
                            height=max(220, 36 * len(by_layer) + 110)),
            width="stretch",
        )
    st.caption(
        "Generations are propagation steps, not wall-clock time. The model does "
        "not represent how long each step takes."
    )

# ------------------------------------------------------------------- reasons
section(
    "Why each component failed",
    "Every failure carries an explicit reason. A cascade model whose failures "
    "cannot be explained is not a model, it is a random number generator.",
)
reason_counts = s["reasons"]
collapsed: dict[str, int] = {}
for text, n in reason_counts.items():
    if text.startswith("direct"):
        key = "direct hazard exposure above threshold"
    elif text.startswith("dependency starvation"):
        key = "dependency starvation"
    elif text.startswith("capacity overload"):
        key = "capacity overload"
    elif text.startswith("manual"):
        key = "manual seed"
    else:
        key = text[:60]
    collapsed[key] = collapsed.get(key, 0) + n
st.plotly_chart(
    horizontal_bars(list(collapsed), list(collapsed.values()),
                    title="Failure mechanism", value_title="components",
                    height=max(220, 40 * len(collapsed) + 110)),
    width="stretch",
)
with st.expander("Full per-component failure log"):
    log_rows = [
        {"component": n, "generation": cas.failure_generation.get(n),
         "layer": pipe.network.dependency_graph.nodes.get(n, {}).get("layer"),
         "reason": cas.failure_reason.get(n, "")}
        for n in sorted(cas.failed_nodes,
                        key=lambda x: cas.failure_generation.get(x, 0))
    ]
    st.dataframe(pd.DataFrame(log_rows), width="stretch", hide_index=True)

# ------------------------------------------------------------ consequences
section("Network consequences")
conn = cas.connectivity
cc1, cc2, cc3, cc4 = st.columns(4)
cc1.metric("Road nodes removed", conn["nodes_removed"])
cc2.metric("Components before", conn["n_components_before"])
cc3.metric("Components after", conn["n_components_after"])
cc4.metric("Giant component",
           f"{conn['giant_component_frac_after']:.1%}",
           f"{-conn['fragmentation_increase']:.1%}")

st.plotly_chart(
    network_map(pipe.network, node_values=civi.civi, node_ids=civi.node_ids,
                title="Failed components over the network (red rings)",
                value_title="CIVI", failed_nodes=cas.road_nodes_failed, height=600),
    width="stretch",
)

if cas.accessibility:
    section(
        "Accessibility impact",
        "Travel time from every node to its nearest surviving hospital or "
        "shelter, before and after the simulated failures.",
    )
    acc = cas.accessibility
    ac1, ac2, ac3, ac4 = st.columns(4)
    ac1.metric("Mean travel time", f"{acc['mean_min_after']:.1f} min",
               f"{acc.get('mean_delay_min', 0):+.1f} min")
    ac2.metric("90th percentile", f"{acc['p90_min_after']:.1f} min",
               f"{acc['p90_min_after'] - acc['p90_min_before']:+.1f} min")
    ac3.metric("Unreachable nodes", acc["n_unreachable_after"],
               f"{acc['n_unreachable_after'] - acc['n_unreachable_before']:+d}")
    ac4.metric("Facilities lost", acc["n_facilities_lost"],
               f"{acc['n_facilities_surviving']} surviving")
    if acc["n_unreachable_after"] > acc["n_unreachable_before"]:
        notice(
            "warning", "Some areas lose all access in this scenario",
            f"{acc['n_unreachable_after'] - acc['n_unreachable_before']} nodes "
            "can no longer reach any surviving facility. Note that the 90th "
            "percentile can fall while this happens, because cut-off nodes drop "
            "out of the finite distribution entirely. That is a measurement "
            "artefact, not an improvement.",
        )

if cas.service_loss:
    sl = cas.service_loss
    sl1, sl2 = st.columns([1, 3])
    sl1.metric("Population at failed components",
               f"{sl['population_at_failed_components']:,.0f}",
               f"{sl['population_frac']:.1%} of region")
    sl2.caption(sl["note"])

# ------------------------------------------------------------ parameter sweep
section(
    "Parameter sweep",
    "A single cascade run tells you very little, because the threshold is an "
    "assumption. The honest report is the response surface.",
)
if st.button("Sweep fragility threshold and dependency tolerance"):
    sweep = get_cascade_sweep(cfg)
    sw = pd.DataFrame(sweep["runs"])
    s1, s2, s3 = st.columns(3)
    s1.metric("Minimum amplification", f"{sweep['amplification_min']:.2f}x")
    s2.metric("Median", f"{sweep['amplification_median']:.2f}x")
    s3.metric("Maximum", f"{sweep['amplification_max']:.2f}x")
    pivot = sw.pivot_table(index="fragility_threshold",
                           columns="dependency_loss_tolerance",
                           values="amplification")
    import plotly.graph_objects as go

    from polaris_ui.theme import plotly_layout

    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=[f"{c:.2f}" for c in pivot.columns],
        y=[f"{i:.2f}" for i in pivot.index],
        colorscale=config.SEQUENTIAL_COLORSCALE,
        hovertemplate="tolerance %{x}<br>threshold %{y}<br>amplification %{z:.2f}x<extra></extra>",
        colorbar={"title": {"text": "amplification", "side": "right"}, "thickness": 13},
    ))
    fig.update_layout(**plotly_layout(
        height=380, showlegend=False,
        xaxis_title="dependency loss tolerance",
        yaxis_title="fragility threshold",
    ))
    st.plotly_chart(fig, width="stretch")
    st.dataframe(sw, width="stretch", hide_index=True)
    notice("warning", "Read the range, not a single run", sweep["note"])

# ---------------------------------------------------------------- recovery
section(
    "Recovery scenarios",
    "Given this failure set and a crew constraint, which restoration order "
    "serves people fastest? The objective is contested, so POLARIS compares "
    "rules rather than claiming an optimum.",
)
rc1, rc2, rc3 = st.columns(3)
n_crews = rc1.slider("Repair crews", 1, 40, 6)
hours_each = rc2.slider("Hours per component", 1.0, 24.0, 6.0, 0.5)
horizon = rc3.select_slider("Horizon (hours)", [72, 168, 336, 720], value=336)

if st.button("Compare restoration priorities"):
    rec = get_recovery(cfg, cas_cfg,
                       RecoveryConfig(n_crews=int(n_crews),
                                      hours_per_component=float(hours_each),
                                      horizon_hours=float(horizon)))
    if not rec.get("rows"):
        st.info("No components failed, so there is nothing to restore.")
    else:
        st.plotly_chart(
            service_curve(rec["curves"], title="Service restoration curves"),
            width="stretch",
        )
        df = pd.DataFrame(rec["rows"]).sort_values("ausrc", ascending=False)
        st.dataframe(df, width="stretch", hide_index=True)
        b1, b2, b3 = st.columns(3)
        b1.metric("Best rule", rec["best_priority"] or "n/a")
        b2.metric("Best AUSRC", f"{rec['best_ausrc']:.4f}" if rec["best_ausrc"] else "n/a")
        b3.metric("Random control", f"{rec['random_baseline_ausrc']:.4f}"
                  if rec["random_baseline_ausrc"] else "n/a")
        if not rec.get("any_rule_beats_random"):
            notice(
                "warning", "No priority rule beats random ordering here",
                "With this crew constraint and failure set, the ordering does not "
                "matter. That is a finding, not a failure of the analysis.",
            )
        if rec.get("truncated_priorities"):
            notice(
                "warning", "Restoration did not complete within the horizon",
                "AUSRC for " + ", ".join(rec["truncated_priorities"]) + " is "
                "computed over a truncated curve and understates performance. "
                "The comparison between rules stays valid because all face the "
                "same horizon.",
            )
        st.caption(rec["note"])
        with st.expander("What each priority rule does"):
            for k, v in PRIORITY_RULES.items():
                st.markdown(f"- **{k}**: {v}")

with st.expander("Model limitations in full"):
    for lim in CASCADE_LIMITATIONS:
        st.markdown(f"- {lim}")
method_note(
    "The capacity-overload rule is the only mechanism here that produces "
    "genuine cascade amplification rather than simple propagation: a surviving "
    "facility inherits the demand of failed neighbours and fails if the "
    "inherited load exceeds its capacity."
)
