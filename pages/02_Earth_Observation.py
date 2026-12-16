"""Page 02: Earth Observation Explorer."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st


import config
from polaris.acquisition import StacDiscovery, available_collections
from polaris_ui.charts import grid_heatmap, histogram
from polaris_ui.state import require_pipeline, sidebar_controls
from polaris_ui.theme import chip, inject_css, method_note, notice, page_header, section

inject_css()
sidebar_controls()

page_header(
    "02 · Earth Observation Explorer",
    "Which satellite observations exist for this region and window, what POLARIS "
    "can interpret, and what reached the analysis grid.",
)

pipe, cfg = require_pipeline()
region = config.REGIONS[cfg.region_key]
event = config.EVENTS[cfg.event_key]

# ----------------------------------------------------------- catalogue view
section(
    "Supported collections",
    "The collections POLARIS knows how to interpret, with their native "
    "resolutions and the limitations that matter for a winter-storm study.",
)
coll = available_collections()
rows = []
for key, spec in coll.items():
    res = spec.get("spatial_resolution_m")
    rows.append({
        "collection": key,
        "variable": spec.get("variable"),
        "provider": spec.get("provider", "").split(" / ")[0],
        "native resolution": f"{res:.0f} m" if res else "unknown",
        "temporal": spec.get("temporal_resolution"),
        "licence": spec.get("licence", "")[:42],
        "limitations": len(spec.get("limitations", [])),
    })
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

sel = st.selectbox("Inspect a collection", list(coll))
spec = coll[sel]
c1, c2 = st.columns([2, 3])
with c1:
    st.markdown(f"**{spec['title']}**")
    st.markdown(
        f"- Provider: {spec['provider']}\n"
        f"- Catalogue: `{spec['catalogue']}`\n"
        f"- Variable: `{spec['variable']}`\n"
        f"- Assets: {', '.join(f'`{a}`' for a in spec['assets'])}\n"
        f"- Licence: {spec['licence']}"
    )
    if spec.get("citation"):
        st.caption(f"Citation: {spec['citation']}")
with c2:
    st.markdown("**Known limitations**")
    for lim in spec.get("limitations", []):
        st.markdown(f"- {lim}")

# ----------------------------------------------------------- live discovery
section(
    "Live scene discovery",
    "A STAC search returns scene metadata only, with no pixels moved. It is the "
    "honest way to see what coverage exists before committing to a download.",
)
disc = StacDiscovery(spec.get("catalogue", "planetary_computer"))
usable, reason = disc.availability()
if not usable:
    notice(
        "warning", "STAC discovery unavailable",
        f"{reason} No scene list can be shown. In synthetic mode this is "
        "expected: POLARIS refuses to contact the network, and it will not "
        "fabricate a scene list to fill the gap.",
    )
else:
    with st.form("stac_search"):
        a, b, c = st.columns(3)
        start = a.text_input("Start date", event.start)
        end = b.text_input("End date", event.end)
        limit = c.number_input("Max items", 5, 200, 40, step=5)
        max_cloud = st.slider("Maximum cloud cover (%)", 0, 100, 100)
        go = st.form_submit_button("Search STAC catalogue")
    if go:
        items = disc.search(
            sel, region.bbox, f"{start}/{end}", int(limit),
            max_cloud=float(max_cloud) if max_cloud < 100 else None,
        )
        if not items:
            notice("warning", "No items found",
                   "The search returned nothing for this bounding box and window.")
        else:
            st.success(f"{len(items)} items discovered.")
            st.dataframe(pd.DataFrame([i.to_row() for i in items]),
                         width="stretch", hide_index=True)
            rec = disc.collection_provenance(sel, items, region.bbox, f"{start}/{end}")
            with st.expander("Provenance record for this search"):
                st.json(rec.to_dict())

# ------------------------------------------------- what reached the grid
section(
    "Layers that reached the analysis grid",
    "Only these layers influence any result. Everything else was either not "
    "acquired or is listed for inspection without deriving a feature.",
)
layers = {}
layers.update({f"environmental · {k}": v for k, v in pipe.environmental.fields.items()})
layers.update({
    f"static · {k}": v for k, v in pipe.scenario.static.items()
    if not k.startswith("_") and np.shape(v) == pipe.grid.shape
})

if not layers:
    st.warning("No gridded layers are present.")
else:
    lname = st.selectbox("Layer", sorted(layers))
    arr = np.asarray(layers[lname], dtype=float)
    stat = st.radio("Display", ["Map", "Distribution", "Both"], horizontal=True, index=2)
    if stat in ("Map", "Both"):
        st.plotly_chart(
            grid_heatmap(arr, pipe.grid, title=lname, height=470),
            width="stretch",
        )
    if stat in ("Distribution", "Both"):
        d1, d2 = st.columns([2, 1])
        with d1:
            st.plotly_chart(histogram(arr, xaxis_title=lname, height=300),
                            width="stretch")
        with d2:
            finite = arr[np.isfinite(arr)]
            st.metric("valid cells", f"{finite.size:,} / {arr.size:,}")
            if finite.size:
                st.metric("mean", f"{finite.mean():.4g}")
                st.metric("std", f"{finite.std():.4g}")
                st.metric("range", f"{finite.min():.4g} to {finite.max():.4g}")

# ------------------------------------------------------ temporal comparison
if pipe.scenario.daily:
    section(
        "Temporal comparison",
        "Daily fields across the event window. The vulnerability models see only "
        "window aggregates, so they cannot distinguish a single severe hour from "
        "a prolonged moderate episode. This view shows what the aggregation "
        "discards.",
    )
    dname = st.selectbox("Daily variable", sorted(pipe.scenario.daily))
    stack = np.asarray(pipe.scenario.daily[dname], dtype=float)
    n_days = stack.shape[0]
    day = st.slider("Day of event window", 1, n_days, min(2, n_days))
    t1, t2 = st.columns(2)
    with t1:
        st.plotly_chart(
            grid_heatmap(stack[day - 1], pipe.grid, title=f"{dname}, day {day}",
                         height=400),
            width="stretch",
        )
    with t2:
        last = stack[day - 1] - stack[max(day - 2, 0)]
        st.plotly_chart(
            grid_heatmap(last, pipe.grid, title=f"change since previous day",
                         height=400, colorscale=config.DIVERGING_COLORSCALE, zmid=0.0),
            width="stretch",
        )
    series = {
        "spatial mean": [float(np.nanmean(stack[i])) for i in range(n_days)],
        "spatial maximum": [float(np.nanmax(stack[i])) for i in range(n_days)],
    }
    from polaris_ui.charts import line_chart

    st.plotly_chart(
        line_chart(list(range(1, n_days + 1)), series,
                   title=f"{dname} through the event window",
                   xaxis_title="day of window", yaxis_title=dname, height=320),
        width="stretch",
    )

method_note(
    "Resolution policy: aggregating a fine source raster onto a coarser "
    "analysis cell reduces variance and does not create information. Sampling a "
    "coarse source onto a finer grid creates no detail either, and such layers "
    "are flagged as upsampled in their provenance record. See page 09."
)
