"""Storm Lab: continuous storm controls, an event reading and an impact estimate."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state
from geoff.scenarios.lab import (
    FEATURES, PARAM_SPECS, TARGETS, TARGET_LABELS, LabParams, ceiling,
    detect_event, exact_run, load_surrogate, one_at_a_time, response_sweep,
    save_surrogate, series_fingerprint, train_surrogate,
)

theme.inject()
ctx, rep = state.get_context()
theme.header("Storm Lab", right="sliders in, model out, nothing simulated")

series = ctx.get("series")
net, setts, facs = ctx.get("network"), ctx.get("settlements"), ctx.get("facilities")
if series is None:
    state.unavailable(
        "Storm Lab",
        "The lab starts from a live forecast, and none is available. Every "
        "slider moves a real forecast, so without one there is nothing to move.",
    )
    st.stop()

VALLEY_M = float(getattr(ctx.get("area"), "reference_elevation_m", 2000.0) or 2000.0)

theme.chips("hypothetical", "modelled")
st.markdown(
    "<p>The presets elsewhere in GEOFF answer <i>what if it were twice as "
    "wet</i>. This answers <i>what if it were this wet</i>. Move the sliders: "
    "the <b>reading</b> on the right names the kind of event those numbers "
    "describe and states the threshold it used. The <b>impact estimate</b> "
    "comes from a small model fitted to real runs of the road network, so it "
    "answers as you drag rather than after ten seconds. Press "
    "<b>Run the full model</b> to check it against the exact calculation at "
    "any setting.</p>", unsafe_allow_html=True,
)

# ---- presets as starting points --------------------------------------------
STARTING_POINTS: dict[str, LabParams] = {
    "Forecast as issued": LabParams(),
    "Two degrees colder": LabParams(temperature_offset_c=-2),
    "Two degrees warmer": LabParams(temperature_offset_c=2),
    "Twice the precipitation": LabParams(precip_multiplier=2.0),
    "Heavy and cold": LabParams(precip_multiplier=2.0, temperature_offset_c=-4),
    "Rain on snow": LabParams(precip_multiplier=1.6, temperature_offset_c=4,
                              humidity_offset_pct=8),
    "Orographic dump": LabParams(orographic_gradient_pct_per_km=40),
}


def _apply(p: LabParams) -> None:
    for k in PARAM_SPECS:
        st.session_state[f"lab_{k}"] = getattr(p, k)


for k in PARAM_SPECS:
    st.session_state.setdefault(f"lab_{k}", PARAM_SPECS[k]["default"])

st.markdown("<div class='eyebrow'>Start from</div>", unsafe_allow_html=True)
cols = st.columns(len(STARTING_POINTS))
for col, (name, p) in zip(cols, STARTING_POINTS.items()):
    with col:
        st.button(name, width="stretch", on_click=_apply, args=(p,),
                  key=f"start_{name}")

left, right = st.columns([1.05, 1], gap="large")

with left:
    st.markdown("### Storm controls")
    # Each slider carries its unit and sign in the value itself (×2.00,
    # +3.0 °C, −7.0 °C, +8 %, 40 %/km) so a bare number can never be read
    # without knowing what it is relative to or which way it moves.
    params = LabParams(
        precip_multiplier=st.slider(
            PARAM_SPECS["precip_multiplier"]["slider_label"], 0.3, 3.0,
            step=0.05, format=PARAM_SPECS["precip_multiplier"]["format"],
            key="lab_precip_multiplier",
            help=PARAM_SPECS["precip_multiplier"]["help"]),
        temperature_offset_c=st.slider(
            PARAM_SPECS["temperature_offset_c"]["slider_label"], -8.0, 8.0,
            step=0.5, format=PARAM_SPECS["temperature_offset_c"]["format"],
            key="lab_temperature_offset_c",
            help=PARAM_SPECS["temperature_offset_c"]["help"]),
        humidity_offset_pct=st.slider(
            PARAM_SPECS["humidity_offset_pct"]["slider_label"], -15.0, 15.0,
            step=1.0, format=PARAM_SPECS["humidity_offset_pct"]["format"],
            key="lab_humidity_offset_pct",
            help=PARAM_SPECS["humidity_offset_pct"]["help"]),
        duration_multiplier=st.slider(
            PARAM_SPECS["duration_multiplier"]["slider_label"], 0.5, 2.0,
            step=0.05, format=PARAM_SPECS["duration_multiplier"]["format"],
            key="lab_duration_multiplier",
            help=PARAM_SPECS["duration_multiplier"]["help"]),
        orographic_gradient_pct_per_km=st.slider(
            PARAM_SPECS["orographic_gradient_pct_per_km"]["slider_label"],
            0.0, 60.0, step=1.0,
            format=PARAM_SPECS["orographic_gradient_pct_per_km"]["format"],
            key="lab_orographic_gradient_pct_per_km",
            help=PARAM_SPECS["orographic_gradient_pct_per_km"]["help"]),
    )
    st.markdown(
        "<p style='color:var(--muted);font-size:.78rem'>"
        + " &middot; ".join(p.capitalize() for p in params.describe())
        + "</p>", unsafe_allow_html=True,
    )
    theme.mini(
        "<b>Reading the numbers:</b> ×1.00 precipitation is the forecast as "
        "issued, ×2.00 is twice as much. A temperature of +3.0 °C is 3 °C "
        "warmer than the forecast (more falls as rain); −7.0 °C is 7 °C "
        "colder (more falls as snow). Humidity and the orographic gradient "
        "are shifts from the forecast, in percentage points and % per km. "
        "Duration ×0.50 keeps only the first half of the forecast window."
    )

    # ---- cheap half of the chain: snowfall, no routing ----
    reading = detect_event(params, series, valley_elevation_m=VALLEY_M)

with right:
    st.markdown("### Reading")
    tone = "bad" if reading["confidence"] == "high" and any(
        h["severity"] == "high" for h in reading["hazards"]) else (
        "warn" if reading["hazards"] else "")
    theme.panel(
        f"{reading['kind'].upper()} &middot; {reading['confidence']} confidence",
        f"<p style='margin:.2rem 0 .5rem'>{reading['headline']}</p>"
        + "".join(f"<p class='mini'>&middot; {b}</p>" for b in reading["basis"]),
        tone=tone,
    )
    if reading["hazards"]:
        for h in reading["hazards"]:
            sev = "bad" if h["severity"] == "high" else "warn"
            theme.panel(f"{h['name']} &middot; {h['severity']}", 
                        f"<p style='margin:0'>{h['why']}</p>", tone=sev)
    else:
        st.markdown(
            "<p style='color:var(--muted)'>No hazard threshold is crossed at "
            "these settings.</p>", unsafe_allow_html=True)

# ---- hand this setting to the Digital Twin as a risk assessment --------------
st.markdown("## See what this storm does on the Digital Twin")
tw1, tw2 = st.columns([1, 2.2])
with tw1:
    show_on_twin = st.button(
        "Show this storm on the Digital Twin", type="primary",
        width="stretch",
        help=(
            "Opens the 3D twin with this slider setting applied: scenario "
            "snow on the terrain, roads shut by the closure thresholds drawn "
            "red, each settlement coloured by how reachable hospital care "
            "is, and avalanche susceptibility shading."
        ),
    )
with tw2:
    st.markdown(
        "<p class='mini' style='margin:.6rem 0 0'>Turns this slider setting "
        "into a physical risk assessment on the 3D terrain: the snow it "
        "produces, which road classes the thresholds shut, how long each "
        "settlement then takes to reach hospital care (by road, or on foot "
        "through snow), and where the slopes are avalanche-susceptible under "
        "that load. The setting travels with you, so you can go back and "
        "drag the sliders again.</p>", unsafe_allow_html=True,
    )
if show_on_twin:
    st.session_state[state.TWIN_STORM_KEY] = params.as_vector().tolist()
    st.switch_page("views/02_twin.py")

# ---- the learned fast path --------------------------------------------------
fp = series_fingerprint(series)
if net is None or not setts or not facs:
    st.markdown(
        "<p class='mini'>The road network is not loaded in this context, so "
        "impacts cannot be estimated. The reading above still holds.</p>",
        unsafe_allow_html=True)
    st.stop()

# The cached model belongs to one forecast. When the forecast refreshes its
# fingerprint changes, and a model fitted to the previous numbers is stale.
model = st.session_state.get("lab_model")
if model is None or getattr(model, "fingerprint", None) != fp:
    model = load_surrogate(gcfg.DEFAULT_STUDY_AREA, fp)
    st.session_state["lab_model"] = model

st.markdown("## Impact estimate")
if model is None:
    theme.caveat(
        "<b>Fitting the fast model.</b> The impact estimate needs a small "
        f"model fitted to this forecast: {gcfg.APP_NAME} runs the road "
        "network at 160 slider positions (about half a minute, once per "
        "forecast) and fits a regression to the results. It is running now "
        "rather than waiting for a button press, because nothing below can "
        "answer without it.", hard=True,
    )
    bar = st.progress(0.0, text="starting the fit")

    def _progress(frac: float, msg: str) -> None:
        bar.progress(min(max(float(frac), 0.0), 1.0), text=msg)

    model = train_surrogate(
        series, net, setts, facs, n_samples=160, progress=_progress,
    )
    save_surrogate(model, gcfg.DEFAULT_STUDY_AREA)
    st.session_state["lab_model"] = model
    bar.empty()

if model is not None:
    pred = model.predict(params)
    acc = model.accuracy()
    cap = ceiling(pred)
    if cap is not None:
        theme.caveat(f"<b>Model ceiling.</b> {cap['text']}", hard=True)
    theme.tiles([
        theme.tile("Fresh snow, heaviest 24 h",
                   f"{pred['loading_snow_cm']:.0f}", unit=" cm",
                   note=f"valley band {reading['stats']['valley_band']:.0f} m"),
        theme.tile("Median journey to care",
                   f"{pred['median_effective_min']:.0f}", unit=" min",
                   note="walking allowed over closed segments",
                   tone="amber" if pred["median_effective_min"] > 60 else "good"),
        theme.tile("Settlements over 2 h",
                   f"{pred['n_over_2h']:.0f}", unit=" of 132",
                   note="from the nearest hospital or clinic"),
        theme.tile("Vehicle access lost",
                   f"{pred['n_losing_access']:.0f}", unit=" of 132",
                   note="saturates near 132 by design"),
    ])
    st.markdown(
        f"<p class='mini'>Fitted on {model.n_samples} exact runs of this "
        f"forecast &middot; {model.family} &middot; held-out error: "
        f"median journey {acc['mae']['median_effective_min']:.0f} min, "
        f"fresh snow {acc['mae']['loading_snow_cm']:.0f} cm &middot; "
        f"mean R&sup2; {acc['mean_r2']:.2f}</p>", unsafe_allow_html=True)

# ---- exact run, and the comparison -----------------------------------------
run_key = "lab_exact"
c1, c2 = st.columns([1, 3])
with c1:
    run = st.button("Run the full model here", type="secondary",
                    width="stretch")
with c2:
    st.markdown(
        "<p class='mini' style='margin:.6rem 0 0'>The exact calculation takes "
        "about half a second at one setting and is what the estimate is "
        "checked against.</p>", unsafe_allow_html=True)

if run:
    with st.spinner("Running the full chain at this setting"):
        # The exact result is stored together with the slider positions it
        # was computed at. Without that, moving a slider afterwards left the
        # old "exact" column sitting beside an estimate for a different
        # setting, and the error column compared two different storms.
        st.session_state[run_key] = {
            "params": params.as_vector().tolist(),
            "result": exact_run(
                series, params, net, setts, facs, valley_elevation_m=VALLEY_M
            ),
        }

exact_state = st.session_state.get(run_key)
if exact_state:
    computed_at = np.asarray(exact_state["params"], dtype=float)
    if not np.allclose(computed_at, params.as_vector(), atol=1e-9):
        prev = LabParams.from_vector(computed_at)
        theme.mini(
            "The last exact run was at different settings ("
            + "; ".join(prev.describe())
            + "). Press <b>Run the full model here</b> to recompute for the "
            "current sliders; the estimate above always follows the sliders."
        )
    else:
        exact = exact_state["result"]
        rows = []
        for k in TARGETS:
            row = {"quantity": TARGET_LABELS[k], "exact": round(exact[k], 1)}
            if model is not None:
                row["estimate"] = round(model.predict(params)[k], 1)
                row["error"] = round(row["estimate"] - row["exact"], 1)
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

# ---- two charts: the profile, and what access does across the slider --------
st.markdown("## What the setting does")
ch1, ch2 = st.columns(2)
with ch1:
    snow = reading["snowfall"]
    bands = sorted(snow)
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=bands, y=[snow[z].total_snow_cm for z in bands],
        name="snow (cm)", marker_color="#7dd3fc"))
    fig.add_trace(go.Bar(
        x=bands, y=[snow[z].total_rain_mm for z in bands],
        name="rain (mm)", marker_color="#fbbf24"))
    fig.update_layout(**theme.plotly_layout(
        320, barmode="group", title="Precipitation by elevation band",
        xaxis_title="elevation (m)", yaxis_title="period total"))
    st.plotly_chart(fig, width="stretch", key="lab_profile")

with ch2:
    if model is not None:
        swept = st.selectbox(
            "Response curve: which slider to sweep", FEATURES, index=0,
            format_func=lambda f: PARAM_SPECS[f]["label"],
            key="lab_sweep_feature",
            help=(
                "The chart sweeps this one slider from its lowest to its "
                "highest setting, holds the other four where you have them, "
                "and plots what the fitted model predicts."
            ),
        )
        xs, ys = response_sweep(model, params, swept, "median_effective_min")
        _, snow_ys = response_sweep(model, params, swept, "loading_snow_cm")
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", line=dict(color="#7dd3fc", width=2.2),
            name="median journey (min)"))
        fig2.add_trace(go.Scatter(
            x=xs, y=snow_ys, mode="lines", name="fresh snow, 24 h (cm)",
            line=dict(color="#c4b5fd", width=1.6, dash="dot"), yaxis="y2"))
        fig2.add_vline(
            x=float(getattr(params, swept)), line_dash="dot",
            line_color="#fbbf24",
            annotation_text="you are here",
            annotation_font=dict(size=9, color="#fbbf24"),
        )
        spec = PARAM_SPECS[swept]
        fig2.update_layout(**theme.plotly_layout(
            340,
            title=f"Holding the other sliders: {spec['label'].lower()}",
            xaxis_title=f"{spec['label']} ({spec['unit']})",
            yaxis_title="median journey to care (min)",
            yaxis2=dict(title="fresh snow (cm)", overlaying="y", side="right",
                        showgrid=False, gridcolor="rgba(0,0,0,0)"),
            margin=dict(l=52, r=52, t=46, b=42),
        ))
        st.plotly_chart(fig2, width="stretch", key="lab_curve")
    else:
        st.markdown(
            "<p class='mini'>The fitted model is not available, so there is "
            "no response curve to draw. The reading at the top still holds "
            "and the exact run still works.</p>",
            unsafe_allow_html=True)

# ---- which control matters ---------------------------------------------------
if model is not None:
    st.markdown("## Which control matters here")
    theme.mini(
        "Each slider is moved from its lowest to its highest setting with "
        "the other four held where you have them, and the fitted model is "
        "asked what happens. The bar is the change in the predicted median "
        "journey to care across that slider's whole range, so it depends on "
        "where the other sliders currently sit."
    )
    sens = one_at_a_time(model, params)
    fig_s = go.Figure(go.Bar(
        x=[r["median_effective_min_swing"] for r in reversed(sens)],
        y=[r["label"] for r in reversed(sens)],
        orientation="h", marker_color="#7dd3fc",
        text=[f"{r['median_effective_min_swing']:.0f} min"
              for r in reversed(sens)],
        textposition="outside", cliponaxis=False,
    ))
    fig_s.update_layout(**theme.plotly_layout(
        250, xaxis_title="change in predicted median journey (min)",
        margin=dict(l=150, r=60, t=18, b=42),
    ))
    st.plotly_chart(fig_s, width="stretch", key="lab_sensitivity")
    with st.expander("Sensitivity table, including fresh snow"):
        st.dataframe(pd.DataFrame([{
            "slider": r["label"],
            "at lowest": round(r["median_effective_min_low"], 1),
            "at highest": round(r["median_effective_min_high"], 1),
            "journey swing (min)": round(r["median_effective_min_swing"], 1),
            "fresh snow at lowest (cm)": round(r["loading_snow_cm_low"], 1),
            "fresh snow at highest (cm)": round(r["loading_snow_cm_high"], 1),
        } for r in sens]), width="stretch", hide_index=True)

# ---- comparison with the forecast ------------------------------------------
base = detect_event(LabParams(), series, valley_elevation_m=VALLEY_M)
if not params.is_baseline():
    st.markdown("## Against the forecast as issued")
    st.dataframe(pd.DataFrame([{
        "": "forecast", "event": base["kind"],
        "valley temp (C)": round(base["stats"]["valley_temp_c"], 1),
        "snow at floor (cm)": round(base["stats"]["valley_snow_cm"], 1),
        "rain at floor (mm)": round(base["stats"]["valley_rain_mm"], 1),
        "peak 24 h (cm)": round(base["stats"]["valley_peak_24h_cm"], 1),
    }, {
        "": "this setting", "event": reading["kind"],
        "valley temp (C)": round(reading["stats"]["valley_temp_c"], 1),
        "snow at floor (cm)": round(reading["stats"]["valley_snow_cm"], 1),
        "rain at floor (mm)": round(reading["stats"]["valley_rain_mm"], 1),
        "peak 24 h (cm)": round(reading["stats"]["valley_peak_24h_cm"], 1),
    }]), width="stretch", hide_index=True)

theme.caveats([
    "This is a what-if on the weather inputs, not a storm simulation. There "
    "is no atmospheric dynamics, moisture transport, orographic lifting or "
    "cloud microphysics in GEOFF.",
    "The reading is a threshold table, not a forecast or a warning. Every "
    f"statement in it tests a number against a stated limit: "
    f"{reading['rules']['heavy_24h_cm']:.0f} cm for heavy snow, "
    f"{reading['rules']['extreme_24h_cm']:.0f} cm for extreme, "
    f"{reading['rules']['rain_on_snow_mm']:.0f} mm of rain for the "
    "rain-on-snow case.",
    "The impact estimate is a regression fitted to exact runs of this "
    "forecast. It exists to answer while a slider moves, and it carries the "
    "error printed above. The exact run is always one button away.",
    "Vehicle access saturates: every settlement reaches the network through "
    "a local street, and local streets close well below any storm worth "
    "asking about, so that count is near 132 for every setting. The graded "
    "effective time is the number that discriminates.",
], "What this does not tell you")
