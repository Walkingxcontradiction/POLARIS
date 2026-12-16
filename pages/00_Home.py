"""Page 00: Home. Rendered through st.navigation from app.py."""
from __future__ import annotations

import streamlit as st

import config
from polaris_ui.state import get_provider_inventory, require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, page_header, section

inject_css()
cfg = sidebar_controls()


page_header(
    "POLARIS",
    "An Earth-observation-driven winter emergency intelligence and "
    "infrastructure resilience research platform. Everything shown here is a "
    "research result under stated assumptions, not operational guidance.",
)

pipe, cfg = require_pipeline()
region = config.REGIONS[cfg.region_key]
event = config.EVENTS[cfg.event_key]

# ------------------------------------------------------------------ summary
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Analysis cells", f"{pipe.feature_table.n_rows:,}",
          help=f"{pipe.grid.n_rows} x {pipe.grid.n_cols} at {pipe.grid.resolution_m:.0f} m")
c2.metric("Positive cells", f"{pipe.feature_table.n_positive:,}",
          f"{pipe.feature_table.positive_rate:.1%} rate")
c3.metric("Graph nodes", f"{pipe.network.n_nodes:,}",
          f"{pipe.network.n_edges:,} links")
c4.metric("Features available", len(pipe.feature_table.feature_columns),
          help="across the WEATHER, EXPOSURE and NETWORK blocks")
c5.metric("Datasets tracked", len(pipe.ledger),
          help="every input, derived product and simulated output")

# -------------------------------------------------------------- orientation
st.markdown("## The research question")
st.markdown(
    "> Can the integration of multi-source satellite-derived environmental "
    "observations, geographical infrastructure characteristics and "
    "infrastructure dependency networks improve the identification and "
    "prioritisation of cascading winter emergency vulnerabilities compared "
    "with conventional weather-only approaches?"
)
st.markdown(
    "POLARIS answers this as a controlled experiment rather than an assertion. "
    "Three nested models are cross-validated on identical spatial folds and "
    "compared with a paired block bootstrap, so the outcome can be positive, "
    "negative or inconclusive. A fourth model, the confound probe, tests "
    "whether any apparent improvement is really an artefact of how disruption "
    "gets reported."
)

m1, m2, m3, m4 = st.columns(4)
with m1:
    st.markdown("#### Model A")
    st.caption("Weather only")
    st.markdown(f"**{len(pipe.feature_table.blocks['A_weather_only'])}** features")
    st.caption("The conventional approach, and the baseline to beat.")
with m2:
    st.markdown("#### Model B")
    st.caption("Weather + exposure")
    st.markdown(f"**{len(pipe.feature_table.blocks['B_weather_exposure'])}** features")
    st.caption("Adds terrain, land cover, population and infrastructure counts.")
with m3:
    st.markdown("#### Model C")
    st.caption("Integrated POLARIS")
    st.markdown(f"**{len(pipe.feature_table.blocks['C_polaris_integrated'])}** features")
    st.caption("Adds network topology, accessibility and fragmentation.")
with m4:
    st.markdown("#### Model Z")
    st.caption("Confound probe")
    st.markdown(f"**{len(pipe.feature_table.blocks['Z_exposure_confound_probe'])}** features")
    st.caption("Population only. Detects reporting bias masquerading as signal.")

method_note(
    "The blocks are strictly nested (A is a subset of B is a subset of C), which "
    "is what makes the comparison an ablation rather than a contest between "
    "unrelated models. Run the comparison on the Research Laboratory page."
)

# --------------------------------------------------------------- study area
section(
    "Study configuration",
    "Region, event window and the provenance status of every configured provider.",
)
left, right = st.columns([3, 2])
with left:
    st.markdown(f"**{region.name}**")
    st.caption(region.notes)
    st.markdown(
        f"- Bounding box `{region.bbox}` (EPSG:4326)\n"
        f"- Projected CRS `{region.projected_crs}`\n"
        f"- Cell size {pipe.grid.resolution_m:.0f} m "
        f"({pipe.grid.cell_area_km2:.1f} km² per cell)\n"
        f"- Spatial CV blocks: {pipe.feature_table.frame['spatial_block'].nunique()}"
    )
    st.markdown(f"**{event.name}**")
    st.caption(event.description)
    st.markdown(
        f"- Event window `{event.start}` to `{event.end}`\n"
        f"- Baseline window `{event.baseline_start}` to `{event.baseline_end}`"
    )
    if event.references:
        st.caption("References: " + "; ".join(event.references))
with right:
    st.markdown("**Provider status**")
    inv = get_provider_inventory()
    usable = sum(1 for r in inv if r["usable_now"])
    st.caption(f"{usable} of {len(inv)} providers usable in this session.")
    for r in inv:
        kind = "live" if r["usable_now"] else "unavailable"
        st.markdown(
            chip("ready" if r["usable_now"] else "unavailable", kind)
            + f" `{r['provider_id']}`",
            unsafe_allow_html=True,
        )
    with st.expander("Why a provider is unavailable"):
        for r in inv:
            if not r["usable_now"]:
                st.markdown(f"**{r['provider_id']}**")
                st.caption(r["status_reason"])

# ------------------------------------------------------------------ staging
section("Pipeline stages", "Wall-clock time for each stage of the last run.")
timing_cols = st.columns(len(pipe.timings_s) or 1)
for col, (stage, secs) in zip(timing_cols, pipe.timings_s.items()):
    col.metric(stage.replace("_", " "), f"{secs:.2f}s")

st.markdown("## Where to go next")
nav = st.columns(3)
with nav[0]:
    st.markdown(
        "**Inspect the data**\n\n"
        "- `02` Earth Observation Explorer: which scenes exist, and their metadata\n"
        "- `03` Environmental Analysis: the hazard fields and their distributions\n"
        "- `09` Data Provenance: every dataset, step, licence and limitation"
    )
with nav[1]:
    st.markdown(
        "**Examine the models**\n\n"
        "- `04` Infrastructure Vulnerability: predictions, uncertainty, importance\n"
        "- `08` Research Laboratory: the A/B/C comparison, ablations, calibration\n"
    )
with nav[2]:
    st.markdown(
        "**Explore the scenarios**\n\n"
        "- `05` Infrastructure Network: topology, centrality, CIVI\n"
        "- `06` Cascading Failure Simulator: configure and propagate a disruption\n"
        "- `07` Emergency Optimisation: allocation strategies and their trade-offs"
    )

st.divider()
st.caption(
    "POLARIS is a research prototype. The Cascading Infrastructure Vulnerability "
    "Index is an experimental metric defined by this project and is not an "
    "established standard. Simulated outcomes are clearly distinguished from "
    "observations throughout, and every optimisation result is decision support "
    "for a hypothetical scenario rather than authoritative emergency guidance."
)
