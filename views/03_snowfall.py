"""Snowfall Forecast: how much, where, and how uncertain."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Snowfall Forecast", right=ctx.get("forecast_period", ""))

snow = ctx.get("snowfall")
prof = ctx.get("profile")
series = ctx.get("series")

if not snow or not prof:
    state.unavailable(
        "Snowfall forecast",
        "The weather provider returned nothing, so there is no forecast to "
        "downscale. This is usually a rate limit and clears on its own.",
    )
    st.stop()

theme.guide(
    "The tiles at the top are the <b>valley-floor totals</b>. The "
    "shaded band on the chart is the plausible range, not an error bar.",
    "Switch the <b>phase method</b> above to see how much the rain/snow "
    "split depends on the method chosen.",
    "The <b>day-by-day</b> chart below shows when the snow arrives; the "
    "<b>When roads close</b> chart turns that into the hour each class of "
    "road is expected to shut.",
)

method = st.radio(
    "Precipitation-phase method", ["bivariate", "trivariate", "wet_bulb",
                                   "threshold"],
    horizontal=True,
    format_func=lambda m: {
        "bivariate": "Jennings bivariate (default)",
        "trivariate": "Jennings trivariate (+ pressure)",
        "wet_bulb": "Wet-bulb",
        "threshold": "Temperature threshold (baseline)",
    }[m],
    help=(
        "How precipitation is split into rain and snow. The default is the "
        "standard method for mountain forecasting; the others are there so "
        "you can see how much the choice matters."
    ),
)
if method != "bivariate":
    from geoff.forecast.snowfall import forecast_snowfall_profile

    snow = forecast_snowfall_profile(prof, method=method,
                                     provider_series=series)

bands = sorted(snow)
vz = ctx["valley_band"]
theme.chips("external", "estimate")

f = snow[vz]
theme.tiles([
    theme.tile("Valley total", f"{f.total_snow_cm:.0f}", unit=" cm",
               note=f"at {vz:.0f} m"),
    theme.tile("Plausible range",
               f"{f.uncertainty['plausible_total_cm'][0]:.0f}–"
               f"{f.uncertainty['plausible_total_cm'][1]:.0f}", unit=" cm",
               note="phase and snow-to-liquid spread"),
    theme.tile("Heaviest 24 h", f"{f.peak_24h_cm:.0f}", unit=" cm",
               note="loads the road", tone="amber"),
    theme.tile("Rain", f"{f.total_rain_mm:.0f}", unit=" mm",
               note="partitioned out of the same precipitation"),
    theme.tile("Mean snow-to-liquid", f"{np.nanmean(f.slr):.1f}:1",
               note="temperature dependent, not a fixed 10:1"),
])

# ---- elevation profile chart -------------------------------------------
st.markdown("## Snowfall against elevation")
totals = [snow[z].total_snow_cm for z in bands]
rains = [snow[z].total_rain_mm for z in bands]
lo = [snow[z].uncertainty["plausible_total_cm"][0] for z in bands]
hi = [snow[z].uncertainty["plausible_total_cm"][1] for z in bands]

fig = go.Figure()
fig.add_trace(go.Scatter(
    x=hi + lo[::-1], y=bands + bands[::-1], fill="toself",
    fillcolor="rgba(125,211,252,.13)", line=dict(width=0),
    name="plausible range", hoverinfo="skip",
))
fig.add_trace(go.Scatter(
    x=totals, y=bands, mode="lines+markers", name="snow (cm)",
    line=dict(color="#7dd3fc", width=2.4), marker=dict(size=7),
))
fig.add_trace(go.Scatter(
    x=rains, y=bands, mode="lines+markers", name="rain (mm)",
    line=dict(color="#fbbf24", width=1.8, dash="dot"), marker=dict(size=5),
))
sl = ctx.get("snowline", {}).get("snowline_m")
if sl:
    fig.add_hline(y=sl, line=dict(color="#c4b5fd", width=1.4, dash="dash"),
                  annotation_text=f"snowline {sl:.0f} m",
                  annotation_font=dict(size=10, color="#c4b5fd"))
fig.update_layout(**theme.plotly_layout(
    420, xaxis_title="snow (cm) / rain (mm)", yaxis_title="elevation (m)"))
st.plotly_chart(fig, width="stretch")

if sl:
    tb = ctx["snowline"].get("transition_band_m") or []
    band_txt = (
        f" The transition from mostly rain to mostly snow spans roughly "
        f"{tb[0]:.0f} to {tb[1]:.0f} m."
        if len(tb) == 2 and all(t is not None for t in tb) else ""
    )
    st.markdown(
        f"<p>The rain-snow line sits near <b>{sl:.0f} m</b>.{band_txt} "
        "It is below the provider's own freezing level because snow "
        "survives a few hundred metres of fall below the 0 °C isotherm, "
        "which is the behaviour a temperature threshold misses.</p>",
        unsafe_allow_html=True,
    )

# ---- when the snow falls ---------------------------------------------------
st.markdown("## When the snow falls")
theme.mini(
    "When the snow arrives matters as much as how much falls: the same "
    "total spread over a week loads a road very differently from one "
    "24-hour dump. Bars are consecutive 24-hour blocks at the valley band, "
    "the line the same blocks at the highest band. The dashed line is the "
    "depth at which the trunk route closes."
)


def _daily_blocks(fc):
    n = (len(fc.snow_depth_cm) // 24) * 24
    return (fc.snow_depth_cm[:n].reshape(-1, 24).sum(axis=1)
            if n else np.zeros(0))


valley_days = _daily_blocks(f)
hi_band = bands[-1]
hi_days = _daily_blocks(snow[hi_band])
blocks = [f"block {i + 1}" for i in range(len(valley_days))]
if len(valley_days):
    fig_d = go.Figure()
    fig_d.add_trace(go.Bar(
        x=blocks, y=valley_days,
        name=f"snow at {vz:.0f} m (cm per 24 h)", marker_color="#7dd3fc",
    ))
    fig_d.add_trace(go.Scatter(
        x=blocks[:len(hi_days)], y=hi_days, mode="lines+markers",
        name=f"snow at {hi_band:.0f} m (cm per 24 h)",
        line=dict(color="#c4b5fd", width=1.8), marker=dict(size=5),
        yaxis="y2",
    ))
    trunk = float(gcfg.ROAD_CLOSURE_SNOW_CM.get("trunk", 40.0))
    fig_d.add_hline(
        y=trunk, line=dict(color="#f87171", width=1.2, dash="dash"),
        annotation_text=f"trunk route closes ({trunk:.0f} cm / 24 h)",
        annotation_font=dict(size=9, color="#f87171"),
    )
    fig_d.update_layout(**theme.plotly_layout(
        310, yaxis_title=f"cm per 24 h at {vz:.0f} m",
        yaxis2=dict(title=f"cm per 24 h at {hi_band:.0f} m", overlaying="y",
                    side="right", showgrid=False, gridcolor="rgba(0,0,0,0)"),
    ))
    st.plotly_chart(fig_d, width="stretch", key="snow_blocks")
else:
    theme.mini("The forecast window is shorter than 24 hours, so there are "
               "no daily totals to show.")

# ---- when roads close ------------------------------------------------------
from geoff.impact.timeline import closure_timeline, timeline_rows_for_display

tl = closure_timeline(f.snow_depth_cm, times=f.times)
st.markdown("## When roads close")
if tl["first_closure"] is not None:
    fc = tl["first_closure"]
    theme.mini(
        f"At the {vz:.0f} m band the trailing 24-hour load first reaches a "
        f"closure threshold for <b>{fc['label']}</b> "
        f"({fc['threshold_cm']:.0f} cm per 24 h) at hour "
        f"<b>{fc['first_hour']}</b> of the forecast. "
        f"{tl['n_classes_closed']} of {tl['n_classes']} road classes close "
        f"at some point in the {len(tl['load_cm'])}-hour window; the peak "
        f"24-hour load is {tl['peak_load_cm']:.0f} cm."
    )
else:
    theme.mini(
        f"At the {vz:.0f} m band the trailing 24-hour load peaks at "
        f"{tl['peak_load_cm']:.0f} cm and never reaches a closure threshold "
        f"for any road class in this window."
    )

_show = [c for c in ("trunk", "primary", "secondary", "residential", "track")
         if c in gcfg.ROAD_CLOSURE_SNOW_CM]
if len(tl["load_cm"]):
    _x = np.arange(1, len(tl["load_cm"]) + 1)
    fig_tl = go.Figure()
    fig_tl.add_trace(go.Scatter(
        x=_x, y=tl["load_cm"], mode="lines",
        name="snow load on the road (cm per 24 h)",
        line=dict(color="#7dd3fc", width=2.4), fill="tozeroy",
        fillcolor="rgba(125,211,252,.10)",
        customdata=f.times if len(f.times) == len(_x) else None,
        hovertemplate=("hour %{x}<br>load %{y:.1f} cm / 24 h"
                       + ("<br>%{customdata}" if len(f.times) == len(_x) else "")
                       + "<extra></extra>"),
    ))
    _colours = {"trunk": "#f87171", "primary": "#fbbf24",
                "secondary": "#a3e635", "residential": "#c4b5fd",
                "track": "#94a3b8"}
    for _c in _show:
        _limit = float(gcfg.ROAD_CLOSURE_SNOW_CM[_c])
        fig_tl.add_hline(
            y=_limit,
            line=dict(color=_colours.get(_c, "#94a3b8"), width=1.1,
                      dash="dash"),
            annotation_text=f"{_c} closes ({_limit:.0f} cm)",
            annotation_font=dict(size=9,
                                 color=_colours.get(_c, "#94a3b8")),
        )
    fig_tl.update_layout(**theme.plotly_layout(
        350, xaxis_title="hour of the forecast",
        yaxis_title="trailing 24 h snowfall (cm)",
        margin=dict(l=52, r=18, t=28, b=42),
    ))
    st.plotly_chart(fig_tl, width="stretch", key="road_closure_timeline")

    with st.expander("Closure timeline as a table"):
        st.dataframe(pd.DataFrame(timeline_rows_for_display(tl)),
                     width="stretch", hide_index=True)
        theme.mini(
            "The thresholds are GEOFF planning assumptions applied "
            "uniformly to each road class, not a road authority's closure "
            "criteria: a ploughed and an unploughed stretch of the same "
            "class close together here. The load is the forecast at "
            f"{vz:.0f} m, so roads higher up the valley reach their "
            "threshold sooner than this shows."
        )

with st.expander("All elevation bands as a table"):
    st.dataframe(pd.DataFrame([{
        "elevation_m": z,
        "total_snow_cm": round(snow[z].total_snow_cm, 1),
        "peak_24h_cm": round(snow[z].peak_24h_cm, 1),
        "total_rain_mm": round(snow[z].total_rain_mm, 1),
        "plausible_low_cm": round(snow[z].uncertainty["plausible_total_cm"][0], 1),
        "plausible_high_cm": round(snow[z].uncertainty["plausible_total_cm"][1], 1),
        "mean_slr": round(float(np.nanmean(snow[z].slr)), 1),
    } for z in bands]), width="stretch", hide_index=True)

# ---- method comparison ---------------------------------------------------
st.markdown("## Does the phase method matter?")
from geoff.forecast.phase import compare_methods

cmp = compare_methods(
    prof.precipitation_mm[prof.band_index(vz)],
    prof.temperature_c[prof.band_index(vz)],
    prof.relative_humidity_pct[prof.band_index(vz)],
    prof.pressure_hpa[prof.band_index(vz)],
)
st.dataframe(pd.DataFrame(cmp["rows"]), width="stretch",
             hide_index=True)
st.markdown(
    f"<p>The four methods disagree by <b>{cmp['snow_swe_spread_mm']:.1f} mm "
    f"of water equivalent</b> ({cmp['spread_pct_of_max']:.0f}% of the "
    f"largest) on identical inputs. GEOFF's default differs from a plain "
    f"temperature threshold by {cmp['bivariate_vs_threshold_mm']:+.1f} mm. "
    "That spread is method uncertainty, and it is usually larger than "
    "people expect.</p>", unsafe_allow_html=True,
)

# ---- GEOFF against the provider ------------------------------------------
if series:
    st.markdown("## GEOFF against the provider")
    from geoff.forecast.snowfall import compare_with_provider

    cw = compare_with_provider(series, snow[vz])
    a, b = st.columns(2)
    with a:
        theme.chips("external")
        theme.tiles([
            theme.tile("Provider depth", f"{cw['provider_depth_cm']:.0f}",
                       unit=" cm", note="Open-Meteo's own snowfall field"),
            theme.tile("Provider implied ratio",
                       f"{cw['provider_implied_slr']}:1"
                       if cw["provider_implied_slr"] else "not reconcilable",
                       note="depth against its own snow water equivalent"),
        ])
    with b:
        theme.chips("estimate")
        theme.tiles([
            theme.tile("GEOFF depth", f"{cw['geoff_depth_cm']:.0f}",
                       unit=" cm", note="independent phase and ratio"),
            theme.tile("GEOFF ratio", f"{cw['geoff_mean_slr']}:1",
                       note="from forecast temperature"),
        ])
    for d in cw["differences"]:
        theme.caveat(d)
    if cw.get("provider_budget_note"):
        theme.caveat(cw["provider_budget_note"], hard=True)

theme.caveats(
    prof.assumptions + [f.uncertainty.get("uncertainty_note", "")],
    "Assumptions and what is not included",
)
