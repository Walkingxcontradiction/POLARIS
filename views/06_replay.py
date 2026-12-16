"""Historical Event Replay and skill assessment."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Historical Event Replay", right="hindcast against reanalysis")

theme.guide(
    "Press <b>Run the hindcast</b> below. It replays past snow events and "
    "checks GEOFF's estimate against reanalysis.",
    "Read the <b>negative control</b> first: it is the test GEOFF is "
    "supposed to be able to fail, and it currently does.",
)

st.markdown(
    "<p>Documented events are replayed with their historical inputs and "
    "GEOFF's estimate is set against the reanalysis's own snowfall field. "
    "This is a <b>model-against-model</b> comparison: agreeing with ERA5 "
    "shows GEOFF reproduces ERA5, not that either is right. There is no "
    "station network in this valley GEOFF can reach.</p>",
    unsafe_allow_html=True,
)

if st.button("Run the hindcast"):
    st.session_state["run_hindcast"] = True

if not st.session_state.get("run_hindcast"):
    st.markdown(
        "<p style='color:var(--faint)'>The hindcast downloads a reanalysis "
        "window per event, so it runs on request rather than on every page "
        "load.</p>", unsafe_allow_html=True,
    )
    st.stop()

with st.spinner("Replaying events"):
    v = state.get_validation()

if v.get("headline_finding"):
    tone = "bad" if (v.get("negative_control") or {}).get("passes") is False \
        else "accent"
    theme.panel("Headline finding",
                f"<p style='margin:0'>{v['headline_finding']}</p>", tone)

theme.chips("validated")
rows = v["rows"]
if rows:
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

if v.get("failed"):
    for k, why in v["failed"].items():
        theme.caveat(f"<b>{k}</b>: {why}", hard=True)

agg = v.get("aggregate_on_events") or {}
if agg.get("n_events_scored"):
    c = agg.get("contingency", {})
    theme.tiles([
        theme.tile("Events scored", agg["n_events_scored"],
                   note=f"{agg['n_days']} days"),
        theme.tile("Mean absolute error", f"{agg['mae_cm']:.1f}", unit=" cm",
                   note="per day against the reanalysis"),
        theme.tile("Bias", f"{agg['bias_cm']:+.1f}", unit=" cm",
                   note="GEOFF minus reference; correctable if systematic",
                   tone="amber" if abs(agg["bias_cm"]) > 2 else "good"),
        theme.tile("Hit rate", c.get("pod"), note="snow days detected"),
        theme.tile("False alarm ratio", c.get("far"),
                   note="of predicted snow days"),
    ])
    if agg.get("events_excluded_no_reference_snow"):
        theme.caveat(
            "Excluded because the reference reports no snow at all: "
            + ", ".join(agg["events_excluded_no_reference_snow"])
            + ". Scoring against an all-zero reference gives a false-alarm "
              "ratio of 1.0 by construction, which would say nothing about "
              "GEOFF."
        )
else:
    theme.caveat(
        f"<b>No skill score can be reported.</b> {agg.get('note', '')}",
        hard=True,
    )

nc = v.get("negative_control")
if nc:
    st.markdown("## Negative control")
    theme.tiles([
        theme.tile("False alarms", nc["false_alarms"],
                   note=f"over {nc['days']} dry-period days",
                   tone="good" if nc["passes"] else "warn"),
        theme.tile("Verdict", "passes" if nc["passes"] else "fails",
                   note="a tuned model would betray itself here",
                   tone="good" if nc["passes"] else "warn"),
    ])
    if nc.get("verdict"):
        theme.caveat(f"<b>{nc['verdict']}</b>",
                     hard=not nc.get("passes", True))
    if nc.get("attribution"):
        theme.caveat(nc["attribution"])
    theme.caveat(nc["interpretation"])

st.markdown("## Event by event")
for key, r in v["results"].items():
    if r.failed:
        continue
    with st.expander(
        f"{r.event_name} ({r.start} to {r.end})"
        + ("  [negative control]" if r.is_negative_control else "")
    ):
        if r.geoff_daily_cm.size:
            fig = go.Figure()
            x = r.times or list(range(len(r.geoff_daily_cm)))
            fig.add_trace(go.Bar(x=x, y=r.geoff_daily_cm, name="GEOFF",
                                 marker_color="#7dd3fc"))
            fig.add_trace(go.Bar(x=x, y=r.reference_daily_cm,
                                 name="ERA5-Land", marker_color="#fbbf24"))
            fig.update_layout(**theme.plotly_layout(
                280, barmode="group", yaxis_title="daily snowfall (cm)"))
            st.plotly_chart(fig, width="stretch")
        for n in r.notes:
            theme.caveat(n)

theme.caveats([v["leakage_statement"], v["what_this_does_not_show"]],
              "What this does and does not establish")
