"""GEOFF Intelligence Dashboard: the current situation, and GEoff."""
from __future__ import annotations

import numpy as np
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()

theme.header(
    "Intelligence Dashboard",
    right=ctx.get("forecast_period", "no forecast period"),
)

theme.guide(
    "This page shows the <b>current situation</b>: what the forecast says "
    "for the valley, and how long it takes to reach a hospital from each "
    "settlement.",
    "Use the <b>sidebar</b> to go deeper: Snowfall Forecast for the "
    "elevation profile, Weather and Hazards for conditions, Human Impact "
    "Assessment for who is exposed, Storm Lab to ask <i>what if</i>.",
    "Or just <b>ask a question</b> at the bottom of this page. The answer "
    "names the analysis it came from and the sources behind it.",
)

# Provenance of the forecast itself, stated before any number derived from
# it. The staleness used to live in a collapsed caveat below the tiles, so a
# reader saw "102 cm" long before they saw that it was 27 hours old.
prov = ctx.get("forecast_provider")
attempts = ctx.get("forecast_attempts") or []
_series_for_window = ctx.get("series")
_window_html = ""
if _series_for_window is not None and _series_for_window.times:
    # Series times are UTC (the provider is queried with timezone=UTC), so
    # the horizon can be compared with the clock without guessing an offset.
    from datetime import datetime, timezone

    try:
        _last = datetime.fromisoformat(_series_for_window.times[-1])
        if _last.tzinfo is None:
            _last = _last.replace(tzinfo=timezone.utc)
        _left_h = (_last - datetime.now(timezone.utc)).total_seconds() / 3600.0
    except ValueError:
        _left_h = None
    _n_h = len(_series_for_window.times)
    _tail = ""
    if _left_h is not None:
        if _left_h <= 0:
            _tail = " The window has ended, so nothing past its end is covered."
        elif _left_h < 48:
            _tail = (f" It ends in under {max(int(round(_left_h)), 1)} hours; "
                     "anything beyond that horizon is not in this forecast.")
        else:
            _tail = f" About {_left_h / 24:.1f} days remain."
    _window_html = (
        f"<p style='margin:.35rem 0 0'>Forecast window: "
        f"<b>{_series_for_window.times[0]} to "
        f"{_series_for_window.times[-1]}</b> UTC ({_n_h} hours).{_tail}</p>"
    )

if ctx.get("forecast_is_stale"):
    age = (ctx.get("series").cache_age_hours or 0) if ctx.get("series") else 0
    theme.panel(
        "Forecast is not current",
        f"<p style='margin:0'>Every weather figure on this page comes from a "
        f"<b>cache {age:.0f} hours old</b>, because no provider could be "
        f"reached. Providers tried: "
        + ", ".join(f"<b>{n}</b> ({st})" for n, st in attempts)
        + ". Terrain, infrastructure and the road network are unaffected.</p>"
        + _window_html,
        "bad",
    )
elif prov:
    others = [f"{n} ({st})" for n, st in attempts if n != prov]
    extra = (" Earlier in the chain: " + ", ".join(others) + "."
             if others else "")
    theme.panel(
        "Forecast source",
        f"<p style='margin:0'>Live forecast from <b>{prov}</b>.{extra}</p>"
        + _window_html,
        "accent",
    )

series = ctx.get("series")
snow = ctx.get("snowfall")
ttes = ctx.get("ttes_baseline")
deg = ctx.get("access_degradation")

# ---- the headline situation --------------------------------------------
if snow and series:
    vz = ctx["valley_band"]
    f = snow[vz]
    bands = sorted(snow)
    hi = snow[bands[-1]]
    theme.chips("external", "estimate")
    theme.tiles([
        theme.tile("Valley snowfall", f"{f.total_snow_cm:.0f}", unit=" cm",
                   note=f"at {vz:.0f} m over the forecast period"),
        theme.tile("Heaviest 24 hours", f"{f.peak_24h_cm:.0f}", unit=" cm",
                   note="the figure that loads a road",
                   tone="amber" if f.peak_24h_cm >= 15 else ""),
        theme.tile("Rain at the valley floor", f"{f.total_rain_mm:.0f}",
                   unit=" mm", note="not snow: phase partitioned by GEOFF"),
        theme.tile("High ground", f"{hi.total_snow_cm:.0f}", unit=" cm",
                   note=f"at {bands[-1]:.0f} m"),
        theme.tile(
            "Snowline",
            f"{ctx['snowline'].get('snowline_m'):.0f}"
            if ctx.get("snowline", {}).get("snowline_m") else "below valley",
            unit=" m" if ctx.get("snowline", {}).get("snowline_m") else "",
            note="rain below, snow above",
        ),
    ])
    if series.is_stale:
        theme.caveat(
            f"<b>This forecast is {series.cache_age_hours:.0f} hours old.</b> "
            "The provider could not be reached, so a cached copy is shown. "
            "It is not current.", hard=True,
        )
else:
    state.unavailable(
        "Forecast",
        "The weather provider returned nothing, most likely because it is "
        "rate limited. Terrain, infrastructure and the accessibility "
        "baseline below are unaffected.",
    )

# ---- access ------------------------------------------------------------
st.markdown("## Access to care")
if ttes:
    stt = ttes.stats()
    first = (deg or {}).get("first_to_lose_access", [])
    theme.chips("modelled")
    theme.tiles([
        theme.tile("Median time to care", f"{stt.get('median_min', 0):.0f}",
                   unit=" min", note="clear roads, free-flow"),
        theme.tile("Worst served", f"{stt.get('worst_min', 0):.0f}",
                   unit=" min", note="furthest settlement from a hospital"),
        theme.tile("Over one hour", stt.get("over_critical", 0),
                   note="settlements, on clear roads",
                   tone="amber" if stt.get("over_critical", 0) else ""),
        theme.tile("First cut off at",
                   f"{first[0]['cut_off_at_cm']:.0f}" if first else "none",
                   unit=" cm" if first else "",
                   note=first[0]["name"] if first else "across depths tested",
                   tone="warn" if first else "good"),
        theme.tile("Health facilities", len(ctx.get("facilities", [])),
                   note="hospitals and clinics, OSM, unverified"),
    ])
    theme.caveats(ttes.caveats)
else:
    state.unavailable("Accessibility", "The road network could not be built.")

# ---- GEoff -------------------------------------------------------------
st.markdown(f"## Ask {gcfg.AGENT_NAME}")
st.markdown(
    f"<p style='margin-top:-.4rem'>{gcfg.AGENT_NAME} routes a question to one "
    "of its analyses, runs it, and reports what came back. Every figure it "
    "states comes from a completed analysis; it has no way to produce one "
    "that no analysis generated.</p>", unsafe_allow_html=True,
)

from geoff.intelligence import GEoff

agent = GEoff(ctx)
examples = [
    "What is the expected snowfall in Manali?",
    "Which settlements are potentially most exposed?",
    "Which roads could become inaccessible?",
    "How long does it take to reach a hospital from Koksar?",
    "How high is Rohtang Pass?",
    "What if the storm were two degrees colder?",
    "Which data sources are connected?",
]
c1, c2 = st.columns([3, 1])
with c2:
    pick = st.selectbox("Example questions", ["(type your own)"] + examples,
                        label_visibility="collapsed")
with c1:
    q = st.text_input(
        "Question", value="" if pick == "(type your own)" else pick,
        placeholder=f"Ask {gcfg.AGENT_NAME} about snowfall, access, exposure, "
                    "hazards, scenarios or sources",
        label_visibility="collapsed",
    )

if q:
    a = agent.answer(q)
    st.markdown(f"<div class='geoff-q'>{q}</div>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='geoff-reason'>routed to <b>{a.tool or 'nothing'}</b> "
        f"&middot; {a.routed_because} &middot; confidence {a.confidence}</div>",
        unsafe_allow_html=True,
    )
    st.markdown(f"<div class='geoff-a'>{a.headline}</div>",
                unsafe_allow_html=True)
    for d in a.detail:
        st.markdown(f"<div class='geoff-a' style='color:var(--text-2)'>{d}</div>",
                    unsafe_allow_html=True)
    if a.label:
        kind = ("hypothetical" if "HYPOTHETICAL" in a.label else
                "estimate" if "ESTIMATE" in a.label else
                "modelled" if "MODELLED" in a.label else
                "validated" if "VALIDATED" in a.label else
                "observation" if "OBSERVATION" in a.label else "external")
        st.markdown(theme.chip(kind, a.label[:58]), unsafe_allow_html=True)
    if not a.answered and a.alternatives:
        st.markdown("**What I can answer instead:**")
        for alt in a.alternatives[:6]:
            st.markdown(f"- {alt}")
    if a.datasets:
        st.markdown(
            "<div class='geoff-reason'>Sources: "
            + "; ".join(a.datasets) + "</div>", unsafe_allow_html=True,
        )
    theme.caveats(a.caveats)

# ---- build report -------------------------------------------------------
with st.expander("Build report"):
    rows = "".join(
        f"<tr><td style='padding:3px 12px 3px 0'>"
        f"{theme.status_dot('available' if s['ok'] else 'error')}"
        f"{s['stage']}</td>"
        f"<td style='padding:3px 12px 3px 0;font-family:var(--mono)'>"
        f"{s['seconds']:.2f}s</td>"
        f"<td style='color:var(--faint);font-size:.74rem'>{s['note']}</td></tr>"
        for s in rep.stages
    )
    st.markdown(
        f"<table style='width:100%;font-size:.78rem'>{rows}</table>",
        unsafe_allow_html=True,
    )
