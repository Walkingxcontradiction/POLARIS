"""Weather and Hazard Forecasting."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Weather and Hazards", right=ctx.get("forecast_period", ""))

prof, series, hz = ctx.get("profile"), ctx.get("series"), ctx.get("hazards")
if not prof or not series:
    state.unavailable("Weather", "No forecast is available for this session.")
    st.stop()

theme.guide(
    "Choose an <b>elevation band</b> to see conditions there. The valley "
    "floor is 1,500–2,000 m; Rohtang Pass is 3,978 m.",
    "The <b>heat map</b> shows where the 0 °C line sits through the "
    "forecast. Below it, precipitation falls as snow.",
    "The <b>avalanche index</b> at the bottom is a triage score for where "
    "to look, not a forecast. It is labelled as such.",
)

theme.chips("external", "estimate")

z = st.select_slider(
    "Elevation band", options=[float(b) for b in prof.bands_m],
    value=float(ctx["valley_band"]), format_func=lambda v: f"{v:.0f} m",
    help="Move this to see the conditions at different altitudes.",
)
i = prof.band_index(z)
times = pd.to_datetime(prof.times)

t = prof.temperature_c[i]
rh = prof.relative_humidity_pct[i]
theme.tiles([
    theme.tile("Mean temperature", f"{t.mean():+.1f}", unit=" °C",
               note=f"min {t.min():+.1f}, max {t.max():+.1f}"),
    theme.tile("Mean humidity", f"{rh.mean():.0f}", unit=" %",
               note="rises with elevation as dew point lapses more slowly"),
    theme.tile("Max gust", f"{np.nanmax(series.var('wind_gusts_10m')):.0f}",
               unit=" m/s", note="not downscaled: no terrain wind model",
               tone="amber"),
    theme.tile("Freezing level",
               f"{np.nanmean(series.var('freezing_level_height')):.0f}",
               unit=" m", note="provider's own, period mean"),
])

# ---- time series --------------------------------------------------------
st.markdown("## Conditions through the period")
fig = go.Figure()
fig.add_trace(go.Scatter(x=times, y=t, name="temperature (°C)",
                         line=dict(color="#fbbf24", width=1.8)))
fig.add_trace(go.Scatter(x=times, y=prof.precipitation_mm[i],
                         name="precipitation (mm/h)", yaxis="y2",
                         line=dict(color="#7dd3fc", width=1.3)))
fig.add_hline(y=0, line=dict(color="rgba(200,220,255,.3)", width=1,
                             dash="dot"))
fig.update_layout(**theme.plotly_layout(
    340, xaxis_title="", yaxis_title="temperature (°C)",
    yaxis2=dict(title="precip (mm/h)", overlaying="y", side="right",
                gridcolor="rgba(0,0,0,0)", showgrid=False),
))
st.plotly_chart(fig, width="stretch")

# ---- elevation heat map -------------------------------------------------
st.markdown("## Temperature across elevation and time")
fig2 = go.Figure(go.Heatmap(
    z=prof.temperature_c, x=times, y=prof.bands_m,
    colorscale=[[0, "#1e3a5f"], [0.35, "#3b82a6"], [0.5, "#dbeafe"],
                [0.65, "#fcd34d"], [1, "#dc2626"]],
    zmid=0, colorbar=dict(title="°C", thickness=11, len=0.85,
                          tickfont=dict(size=9)),
))
fig2.update_layout(**theme.plotly_layout(330, yaxis_title="elevation (m)"))
st.plotly_chart(fig2, width="stretch")
st.markdown(
    "<p>The 0 °C contour between the blue and warm bands is the freezing "
    "level moving through the period. Where it dips below a settlement's "
    "elevation, precipitation there turns to snow.</p>",
    unsafe_allow_html=True,
)

# ---- hazards ------------------------------------------------------------
st.markdown("## Hazards flagged")
if hz:
    rows = []
    for h in hz:
        s = h.summary()
        rows.append({
            "elevation_m": s["elevation_m"],
            "active": ", ".join(s["active_hazards"]) or "none",
            **{k: v for k, v in s["severity"].items()},
        })
    st.dataframe(pd.DataFrame(rows), width="stretch",
                 hide_index=True)
    allnotes = sorted({n for h in hz for n in h.notes})
    for n in allnotes[:3]:
        theme.caveat(n)
else:
    state.unavailable("Hazards", "No hazard assessment was computed.")

# ---- avalanche ----------------------------------------------------------
st.markdown("## Avalanche susceptibility")
terrain = ctx.get("terrain")
snow = ctx.get("snowfall")
if terrain is not None and snow:
    from polaris.geospatial.raster_ops import terrain_derivatives
    from geoff.forecast.hazards import avalanche_susceptibility
    from geoff.forecast.snowfall import spatial_snowfall_field

    cell = 30.0
    deriv = terrain_derivatives(np.asarray(terrain.elevation, float), cell)
    recent = spatial_snowfall_field(terrain.elevation, snow, "peak_24h")
    av = avalanche_susceptibility(
        deriv["slope_deg"], np.asarray(terrain.elevation, float), recent
    )
    idx = av["index"]
    theme.chips("modelled")
    theme.tiles([
        theme.tile("Mean index", f"{np.nanmean(idx):.3f}",
                   note="relative 0 to 1, for triage only"),
        theme.tile("Area above 0.5",
                   f"{100 * np.mean(idx > 0.5):.1f}", unit=" %",
                   note="of the study area", tone="amber"),
        theme.tile("Slopes 30–50°",
                   f"{100 * np.mean((deriv['slope_deg'] > 30) & (deriv['slope_deg'] < 50)):.0f}",
                   unit=" %", note="the release-prone angle band"),
    ])
    theme.caveat(f"<b>{av['label']}.</b> {av['must_not_be_used_for']}",
                 hard=True)
    with st.expander("Why this is not an avalanche forecast"):
        for a in av["assumptions"]:
            theme.caveat(a)
else:
    state.unavailable("Avalanche susceptibility",
                      "Terrain or snowfall data is missing.")

theme.caveats(prof.assumptions, "Downscaling assumptions")
