"""Human Impact Assessment: the central purpose."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Human Impact Assessment",
             right="time to essential services, exposure, priority")

ttes = ctx.get("ttes_baseline")
deg = ctx.get("access_degradation")
exp = ctx.get("exposure")
prio = ctx.get("priority")

if not ttes:
    state.unavailable(
        "Impact assessment",
        "The road network could not be built, so no accessibility analysis "
        "is possible.",
    )
    st.stop()

theme.guide(
    "Start with the tabs, left to right: <b>Time to services</b> is the "
    "base picture (clear roads), <b>Access under snow</b> shows what "
    "snowfall does to it, <b>Exposure</b> and <b>Priority</b> say who is "
    "affected first.",
    "The last tab, <b>Critical roads</b>, finds the single segments whose "
    "loss would cut settlements off. It runs on demand, in about half a "
    "minute.",
    "Every table can be sorted and searched. Population figures are lower "
    "bounds: only some settlements carry an OSM population tag.",
)

tabs = st.tabs(["Time to services", "Access under snow", "Exposure",
                "Priority", "Critical roads"])

# ---- TTES ----------------------------------------------------------------
with tabs[0]:
    theme.chips("modelled")
    s = ttes.stats()
    theme.tiles([
        theme.tile("Median", f"{s['median_min']:.0f}", unit=" min",
                   note="to a hospital or clinic, clear roads"),
        theme.tile("90th percentile", f"{s['p90_min']:.0f}", unit=" min",
                   note="one in ten settlements is worse than this"),
        theme.tile("Worst served", f"{s['worst_min']:.0f}", unit=" min",
                   note="the furthest settlement", tone="amber"),
        theme.tile("Over one hour", s["over_critical"],
                   note=f"of {s['n_reachable']} reachable settlements"),
        theme.tile("Not routable", s["n_isolated"],
                   note=f"{s['n_edge_effect']} boundary, "
                        f"{s['n_off_network']} off-network"),
    ])

    bands = ttes.banded()
    fig = go.Figure(go.Bar(
        x=list(bands.keys()), y=list(bands.values()),
        marker_color=["#4ade80", "#a3e635", "#fbbf24", "#fb923c",
                      "#f87171", "#dc2626", "#64748b", "#64748b", "#64748b"
                      ][:len(bands)],
    ))
    fig.update_layout(**theme.plotly_layout(
        300, yaxis_title="settlements", xaxis_tickangle=-24))
    st.plotly_chart(fig, width="stretch")

    st.markdown("### Furthest from care")
    worst = sorted(ttes.reachable, key=lambda r: -r["ttes_min"])[:15]
    st.dataframe(
        pd.DataFrame([{
            "settlement": w["name"], "minutes": round(w["ttes_min"], 1),
            "elevation_m": w["elevation_m"], "population": w["population"],
        } for w in worst]), width="stretch", hide_index=True,
    )

    st.markdown("### Every settlement")
    theme.mini(
        "Type in the box to find a place. <b>Effective time</b> allows "
        "movement on foot over a closed road segment; it is the number "
        "that still discriminates once every road is shut."
    )
    search = st.text_input(
        "Filter settlements", value="", key="impact_settlement_filter",
        placeholder="e.g. Koksar, Solang, Rohtang",
        label_visibility="collapsed",
    ).strip().lower()
    table_rows = []
    for r in ttes.rows:
        eff = r.get("ttes_effective_min")
        table_rows.append({
            "settlement": r["name"],
            "status": r["status"],
            "minutes_clear": (round(r["ttes_min"], 1)
                              if r["reachable"] else None),
            "minutes_effective": (
                round(eff, 1)
                if eff is not None and np.isfinite(eff) else None
            ),
            "nearest_road_m": r.get("nearest_road_m"),
            "elevation_m": r.get("elevation_m"),
            "population": r.get("population"),
        })
    if search:
        table_rows = [t for t in table_rows
                      if search in (t["settlement"] or "").lower()]
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)
    if search and not table_rows:
        theme.mini(f"No settlement name contains \u201c{search}\u201d.")
    theme.caveats(ttes.caveats)

# ---- degradation ----------------------------------------------------------
with tabs[1]:
    if not deg:
        state.unavailable("Access degradation", "Not computed.")
    else:
        theme.chips("modelled")
        traj = deg["trajectory"]
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=[t["snow_cm"] for t in traj],
            y=[t["median_effective_min"] for t in traj],
            name="median journey (effective)", mode="lines+markers",
            line=dict(color="#7dd3fc", width=2.4),
        ))
        fig.add_trace(go.Scatter(
            x=[t["snow_cm"] for t in traj],
            y=[t["p90_effective_min"] for t in traj],
            name="90th percentile", mode="lines+markers",
            line=dict(color="#fbbf24", width=1.8, dash="dot"),
        ))
        fig.update_layout(**theme.plotly_layout(
            340, xaxis_title="fresh snow on the road (cm)",
            yaxis_title="journey to care (min)"))
        st.plotly_chart(fig, width="stretch")

        st.markdown("### First to lose vehicle access")
        fl = deg["first_to_lose_access"]
        if fl:
            st.dataframe(pd.DataFrame(fl), width="stretch",
                         hide_index=True)
        else:
            st.markdown("<p>No settlement loses vehicle access across the "
                        "depths tested.</p>", unsafe_allow_html=True)
        if deg.get("excluded_never_reachable"):
            theme.caveat(
                "Excluded as never reachable at baseline (a boundary "
                "artefact, not isolation): "
                + ", ".join(deg["excluded_never_reachable"][:10])
            )
        for sat in deg.get("saturation", []):
            theme.caveat(
                f"<b>At {sat['snow_cm']:.0f} cm:</b> {sat['note']}", hard=True
            )
        theme.caveat(deg["interpretation"])

# ---- exposure -------------------------------------------------------------
with tabs[2]:
    if not exp:
        state.unavailable("Exposure", "Not computed.")
    else:
        theme.chips("observation", "estimate")
        theme.tiles([
            theme.tile("Settlements exposed", len(exp.exposed_settlements),
                       note="in bands over the 24-hour threshold"),
            theme.tile("Health facilities exposed",
                       len(exp.exposed_facilities),
                       note="hospitals and clinics in those bands"),
            theme.tile("Known population", f"{exp.known_population_lower_bound:,}",
                       note="a LOWER BOUND, not an estimate", tone="amber"),
            theme.tile("Without population data",
                       exp.settlements_without_population,
                       note="of the exposed settlements", tone="warn"),
        ])
        st.dataframe(pd.DataFrame(exp.by_elevation_band),
                     width="stretch", hide_index=True)
        if exp.accommodation_distribution:
            st.markdown("### Where visitors concentrate")
            st.dataframe(pd.DataFrame(exp.accommodation_distribution),
                         width="stretch", hide_index=True)
        theme.caveats(exp.caveats)

# ---- priority --------------------------------------------------------------
with tabs[3]:
    if not prio:
        state.unavailable("Prioritisation", "Not computed.")
    else:
        theme.chips("modelled")
        theme.tiles([
            theme.tile("Rank stability", prio.rank_stability,
                       note="mean correlation under perturbed weights",
                       tone="good" if (prio.rank_stability or 0) > 0.85
                       else "amber"),
            theme.tile("Settlements ranked", len(prio.rows)),
        ])
        top = prio.top(15)
        st.dataframe(pd.DataFrame([{
            "settlement": r["name"],
            "score": r["priority_score"],
            "elevation_m": r["elevation_m"],
            "baseline_min": r["effective_baseline_min"],
            "storm_min": r["effective_storm_min"],
            "access": r["components"]["access"],
            "deterioration": r["components"]["deterioration"],
            "hazard": r["components"]["hazard"],
            "fragility": r["components"]["fragility"],
            "missing": ", ".join(r["missing_inputs"]) or "-",
        } for r in top]), width="stretch", hide_index=True)

        comps = ["access", "deterioration", "hazard", "fragility"]
        fig = go.Figure()
        for j, c in enumerate(comps):
            fig.add_trace(go.Bar(
                x=[r["name"] for r in top], y=[r["components"][c] for r in top],
                name=c, marker_color=theme.SERIES_COLORS[j],
            ))
        fig.update_layout(**theme.plotly_layout(
            340, barmode="stack", yaxis_title="component contribution",
            xaxis_tickangle=-34))
        st.plotly_chart(fig, width="stretch")
        theme.caveats(prio.caveats)

# ---- critical roads ---------------------------------------------------------
with tabs[4]:
    st.markdown(
        "<p>Each candidate segment is removed in turn and the settlements "
        "left without a route to care are counted. Only segments that are "
        "bridges in the road graph are tested, because removing any other "
        "segment leaves every route intact; the sweep covers the bridges "
        "and trunk, primary and secondary segments that carry through "
        "traffic.</p>",
        unsafe_allow_html=True,
    )
    if st.button("Run the critical-segment sweep"):
        st.session_state["run_iso"] = True
    if st.session_state.get("run_iso"):
        with st.spinner("Splitting the network at each bridge"):
            iso = state.get_isolation(ctx)
        if iso:
            theme.chips("modelled")
            theme.tiles([
                theme.tile("Bridges tested", iso["segments_tested"],
                           note=f"of {iso['candidate_segments']} through-route "
                                "segments"),
                theme.tile("Critical segments", iso["n_critical"],
                           note="isolate at least one settlement",
                           tone="amber" if iso["n_critical"] else "good"),
            ])
            if iso["critical_segments"]:
                st.dataframe(pd.DataFrame([{
                    "road": s["name"], "class": s["road_class"],
                    "bridge": s["is_bridge"],
                    "settlements_cut_off": s["n_settlements"],
                    "known_population": s["known_population_affected"],
                    "which": ", ".join(s["settlements_isolated"][:4]),
                } for s in iso["critical_segments"]]),
                    width="stretch", hide_index=True)
            else:
                st.markdown(
                    "<p>No single tested segment isolates a settlement on "
                    "its own, which means the through route has more "
                    "redundancy than a corridor valley usually does.</p>",
                    unsafe_allow_html=True,
                )
            theme.caveat(iso["note"])
