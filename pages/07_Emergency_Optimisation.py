"""Page 07: Emergency Optimisation."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.optimisation import STRATEGIES, allocation_under_uncertainty, build_problem
from polaris.optimisation.allocation import DEFAULT_EMERGENCY_DEMAND_RATE
from polaris_ui.charts import (
    bar_comparison, grid_heatmap, histogram, horizontal_bars, scatter_xy,
)
from polaris_ui.state import get_allocation, require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "07 · Emergency Optimisation",
    "Allocation of hypothetical emergency resources, and the trade-off between "
    "serving the average and protecting the worst-off.",
)

pipe, cfg = require_pipeline()

notice(
    "warning", "Decision support for a hypothetical scenario, not emergency guidance",
    "Facility capacities, travel speeds and the emergency demand rate are "
    "assumptions. Travel times use free-flow speeds with no congestion and no "
    "winter speed reduction, so under the very conditions this study concerns, "
    "real response times would be longer. Do not use this to site real "
    "facilities.",
)

# ----------------------------------------------------------------- controls
section("Problem setup")
p1, p2, p3, p4 = st.columns(4)
n_fac = p1.slider("Facilities to open", 2, 16, 8)
radius = p2.slider("Coverage radius (minutes)", 10, 120, 30, 5)
max_cells = p3.select_slider(
    "Demand cells", [100, 150, 250, 400, 600], value=250,
    help=(
        "The mixed-integer programme has one binary per facility-demand pair, "
        "so the instance is capped. Excluded cells are outside every strategy's "
        "objective and the excluded demand is reported."
    ),
)
demand_rate = p4.select_slider(
    "Emergency demand rate", [0.0005, 0.001, 0.002, 0.005, 0.01],
    value=DEFAULT_EMERGENCY_DEMAND_RATE,
    format_func=lambda v: f"{v:.2%}",
    help=(
        "Share of resident population assumed to need emergency sheltering or "
        "care. This planning assumption is what makes population and bed "
        "capacity dimensionally comparable, and every result scales with it."
    ),
)
time_limit = st.slider("MILP time limit (seconds)", 5, 60, 20, 5)

out = get_allocation(
    cfg, n_facilities=int(n_fac), coverage_radius_min=float(radius),
    max_demand_cells=int(max_cells), demand_rate=float(demand_rate),
    time_limit_s=float(time_limit),
)
if not out.get("rows"):
    st.error(out.get("note", "no allocation could be computed"))
    st.stop()

prob_desc = out.get("_problem_describe", out.get("problem", {}))
d1, d2, d3, d4, d5 = st.columns(5)
d1.metric("Demand cells", f"{prob_desc.get('n_demand_cells', 0):,}")
d2.metric("Candidate facilities", prob_desc.get("n_candidate_facilities", 0))
d3.metric("Total demand", f"{prob_desc.get('total_demand', 0):,.0f}")
d4.metric("Total capacity", f"{prob_desc.get('total_capacity', 0):,.0f}")
d5.metric("Capacity / demand", f"{prob_desc.get('capacity_demand_ratio', 0):.2f}",
          "adequate" if prob_desc.get("capacity_adequate") else "INADEQUATE")

if not prob_desc.get("capacity_adequate", True):
    notice(
        "error", "Total capacity is below total demand",
        "Every strategy must leave demand unserved, so the comparison is about "
        "<em>who</em> goes unserved rather than whether anyone does. Read the "
        "fairness columns, not just the mean travel time.",
    )

# ----------------------------------------------------------- the comparison
section(
    "Strategy comparison",
    "Efficiency and equity measured for every strategy on the same instance. "
    "An exactly solved mixed-integer programme is marked 'proven'; everything "
    "else is a heuristic with no optimality guarantee.",
)
df = pd.DataFrame(out["rows"])
display_cols = [
    "strategy", "optimality", "n_opened", "mean_distance_min", "p90_distance_min",
    "max_distance_min", "covered_frac", "served_frac", "gini_distance",
    "p95_over_median", "worst_served_min", "n_unserved_cells",
]
display_cols = [c for c in display_cols if c in df.columns]
st.dataframe(df[display_cols], width="stretch", hide_index=True)

best_mean = out.get("best_mean_distance")
best_worst = out.get("best_worst_served")
best_eq = out.get("best_equity_gini")
b1, b2, b3, b4 = st.columns(4)
b1.metric("Lowest mean travel time", best_mean or "n/a")
b2.metric("Best worst-case outcome", best_worst or "n/a")
b3.metric("Most equal distribution", best_eq or "n/a")
b4.metric("Widest coverage", out.get("best_coverage") or "n/a")

if out.get("tradeoff_statement"):
    notice("warning", "Efficiency against equity", out["tradeoff_statement"])

# -------------------------------------------------------------- the charts
ch1, ch2 = st.columns(2)
with ch1:
    st.plotly_chart(
        bar_comparison(
            df["strategy"].tolist(), df["mean_distance_min"].tolist(),
            title="Mean travel time (lower is better)", value_title="minutes",
            highlight=best_mean,
        ),
        width="stretch",
    )
with ch2:
    st.plotly_chart(
        bar_comparison(
            df["strategy"].tolist(), df["gini_distance"].tolist(),
            title="Inequality in travel time (lower is more equal)",
            value_title="Gini coefficient", highlight=best_eq,
        ),
        width="stretch",
    )

st.markdown("**The trade-off surface**")
st.plotly_chart(
    scatter_xy(
        df["mean_distance_min"].tolist(), df["worst_served_min"].tolist(),
        xaxis_title="mean travel time (minutes, lower better)",
        yaxis_title="worst-served cell (minutes, lower better)",
        labels=df["strategy"].tolist(),
        colour=df["gini_distance"].tolist(), colour_title="Gini",
        height=420,
    ),
    width="stretch",
)
st.caption(
    "A strategy in the lower-left corner is better on both axes. When no "
    "strategy occupies that corner, the choice between the remaining options is "
    "a policy judgement about whether to optimise the average or the tail, not "
    "a technical question this platform can settle."
)

ch3, ch4 = st.columns(2)
with ch3:
    st.plotly_chart(
        bar_comparison(
            df["strategy"].tolist(), df["covered_frac"].tolist(),
            title=f"Demand within {radius} minutes (higher is better)",
            value_title="fraction covered", highlight=out.get("best_coverage"),
        ),
        width="stretch",
    )
with ch4:
    if "objective_vs_operational_default_pct" in df.columns:
        st.plotly_chart(
            horizontal_bars(
                df["strategy"].tolist(),
                df["objective_vs_operational_default_pct"].fillna(0).tolist(),
                title="Objective relative to the operational default (%)",
                value_title="percent change (negative is better)", diverging=True,
            ),
            width="stretch",
        )
        st.caption(
            "The operational default is 'open the largest facilities, assign "
            "everyone to the nearest with spare capacity'. An optimisation that "
            "cannot beat it is not worth running."
        )

with st.expander("What each strategy does"):
    for k, v in STRATEGIES.items():
        st.markdown(f"- **{k}**: {v}")

# ---------------------------------------------------------------- robustness
section(
    "Robustness to demand uncertainty",
    "A single allocation is optimal for exactly one realisation of a quantity "
    "nobody knows. Re-solving across perturbed demand shows whether a siting "
    "decision is robust or an artefact of the input estimate.",
)
r1, r2 = st.columns(2)
n_scen = r1.slider("Demand scenarios", 5, 40, 12)
cv = r2.slider("Demand coefficient of variation", 0.05, 0.80, 0.30, 0.05)

if st.button("Re-solve across demand scenarios"):
    demand = pipe.scenario.static.get("population")
    prob = build_problem(
        pipe.network, demand.ravel(), n_facilities=int(n_fac),
        coverage_radius_min=float(radius), max_demand_cells=int(max_cells),
        demand_rate=float(demand_rate), ledger=pipe.ledger,
    )
    with st.spinner(f"Solving {n_scen} scenarios..."):
        rob = allocation_under_uncertainty(
            prob, n_scenarios=int(n_scen), demand_cv=float(cv),
            seed=cfg.seed, ledger=pipe.ledger, time_limit_s=8.0,
        )
    rdf = pd.DataFrame(rob["rows"])
    st.dataframe(rdf, width="stretch", hide_index=True)
    rr1, rr2 = st.columns(2)
    with rr1:
        st.plotly_chart(
            bar_comparison(
                rdf["strategy"].tolist(), rdf["facility_set_stability"].tolist(),
                title="Facility-set stability (share of scenarios reproducing the modal set)",
                value_title="stability", highlight=rob.get("most_stable_facility_set"),
            ),
            width="stretch",
        )
    with rr2:
        st.plotly_chart(
            bar_comparison(
                rdf["strategy"].tolist(), rdf["mean_distance_min_sd"].tolist(),
                title="Variability of mean travel time across scenarios",
                value_title="standard deviation (minutes)",
                highlight=rob.get("most_consistent_performance"),
            ),
            width="stretch",
        )
    s1, s2 = st.columns(2)
    s1.metric("Most stable site selection", rob.get("most_stable_facility_set") or "n/a")
    s2.metric("Most consistent performance", rob.get("most_consistent_performance") or "n/a")
    st.info(rob["interpretation"])
    notice("warning", "What this does not cover", rob["note"])

# --------------------------------------------------------------- the demand
section("Demand surface")
dm1, dm2 = st.columns([3, 2])
with dm1:
    pop = pipe.scenario.static.get("population")
    if pop is not None:
        st.plotly_chart(
            grid_heatmap(np.asarray(pop, dtype=float) * float(demand_rate), pipe.grid,
                         title=f"Emergency demand at {demand_rate:.2%} of population",
                         height=400, units="demand units"),
            width="stretch",
        )
with dm2:
    st.markdown("**Assumptions behind this instance**")
    for a in out.get("assumptions", []):
        st.markdown(f"- {a}")

method_head = out.get("note", "")
if method_head:
    method_note(method_head)
