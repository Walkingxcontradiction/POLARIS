"""Manali Digital Twin: the interactive 3D terrain view."""
from __future__ import annotations

import numpy as np
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Manali Digital Twin", right="Upper Beas Valley, Kullu district")

terrain = ctx.get("terrain")
layers = ctx.get("layers")

if terrain is None or layers is None:
    state.unavailable(
        "Digital twin",
        "The terrain model or the infrastructure data could not be loaded, "
        "so there is nothing to render. Both are cached after a first "
        "successful retrieval.",
    )
    st.stop()

# ---- optional Storm Lab scenario -------------------------------------------
# The Storm Lab hands its slider setting over in session state. When one is
# present the twin stops being an observation of the forecast and becomes a
# risk assessment of that hypothetical storm: same terrain, same features,
# different colouring and words. Nothing is drawn unless the assessment could
# actually be computed.
storm_vec = st.session_state.get(state.TWIN_STORM_KEY)
risk = None
if storm_vec is not None:
    risk = state.get_storm_risk(ctx, tuple(float(v) for v in storm_vec))
    if risk is None:
        st.session_state.pop(state.TWIN_STORM_KEY, None)
        theme.caveat(
            "<b>Storm Lab setting could not be assessed.</b> The forecast "
            "series, terrain, road network or facilities are missing from "
            "this context, so the twin stays on the forecast as issued "
            "rather than drawing a partial assessment.", hard=True,
        )

if risk is not None:
    stt = risk.stats
    n_lost = stt.get("n_lost_vehicle_access", 0)
    n_scope = max(stt.get("n_settlements_in_scope", 1), 1)
    tone = "bad" if n_lost >= 0.9 * n_scope else (
        "warn" if stt.get("n_roads_closed", 0) else "")
    theme.chips("hypothetical", "modelled")
    theme.panel(
        "STORM LAB SCENARIO &middot; HYPOTHETICAL STORM INPUT",
        f"<p style='margin:0 0 .45rem'>{risk.headline()}.</p>"
        f"<p class='mini' style='margin:0'>This is the slider setting "
        f"<b>{'; '.join(risk.description)}</b>, run through the same snow, "
        "road-closure and routing chain the live forecast uses. It is a "
        "what-if on the weather inputs, not a storm simulation. Everything "
        "drawn on this page now describes that hypothetical, not the "
        "forecast as issued.</p>",
        tone=tone,
    )
    b1, b2 = st.columns([1, 1.6])
    with b1:
        if st.button("Open the Storm Lab", width="stretch",
                     help="Go back and move the sliders; the setting travels "
                          "back with you."):
            st.switch_page("views/05_scenarios.py")
    with b2:
        if st.button("Clear scenario and return to the forecast as issued",
                     width="stretch"):
            st.session_state.pop(state.TWIN_STORM_KEY, None)
            st.rerun()
    v_road, v_eff = stt.get("median_vehicle_min"), stt.get("median_effective_min")
    theme.tiles([
        theme.tile("Fresh snow, heaviest 24 h",
                   f"{risk.valley_peak24_cm:.0f}", unit=" cm",
                   note=f"valley band {risk.valley_band_m:.0f} m, scenario"),
        theme.tile("Road classes shut",
                   f"{len(stt.get('closed_classes', []))}",
                   unit=f" of {len({c['closure_class'] for c in risk.classes})}",
                   note="class-uniform thresholds",
                   tone="warn" if stt.get("closed_classes") and n_lost else ""),
        theme.tile("Vehicle access lost",
                   f"{n_lost}", unit=f" of {n_scope}",
                   note="settlements connected to the road network",
                   tone="warn" if n_lost >= 0.9 * n_scope else (
                       "amber" if n_lost else "good")),
        theme.tile("Median journey to care",
                   f"{(v_road if v_road is not None else v_eff) or 0:.0f}",
                   unit=" min",
                   note=("by road" if v_road is not None else
                         "on foot through snow; no vehicle route"),
                   tone="amber"),
    ])
    theme.guide(
        "<b>Red roads</b> are shut under this setting: the valley-band 24 h "
        "snow depth has crossed the closure threshold for that road class.",
        "<b>Settlement colours</b> are what that does to the journey to a "
        "hospital or clinic: green and amber by road, orange and red on "
        "foot, grey not connected to care within the study network.",
        "The <b>surface</b> carries this scenario's snow field and, if "
        "switched on below, the avalanche susceptibility tint. Click any "
        "feature for its verdict, or pick a camera and drag to orbit.",
    )
else:
    theme.guide(
        "Pick an <b>opening view</b> and, if you want, a <b>surface</b>: the "
        "GEOFF hillshade or satellite imagery draped over the same terrain.",
        "Turn on <b>Snow cover overlay</b> to see the modelled forecast snow on "
        "the surface, or <b>Falling snow</b> for an illustrative animation.",
        "To test a hypothetical storm here, set it in the <b>Storm Lab</b> and "
        "press <i>Show this storm on the Digital Twin</i>.",
    )

PRESETS = ["valley_overview", "manali_town", "rohtang_corridor",
           "solang_valley", "plan_view"]
SURFACES = {
    "hillshade": "GEOFF hillshade (elevation tint)",
    "imagery": "Satellite imagery",
}

c1, c2, c3, c4 = st.columns([1.2, 1.25, 0.9, 0.9])
with c1:
    preset = st.selectbox(
        "Opening view", PRESETS,
        format_func=lambda k: k.replace("_", " ").title(),
        help="Where the camera starts. You can move it freely afterwards.",
    )
with c2:
    surface = st.selectbox(
        "Surface", list(SURFACES), format_func=SURFACES.get, index=0,
        help=(
            "The hillshade is GEOFF's own tint keyed to elevation. Satellite "
            "imagery is Esri World Imagery warped onto the same 30 m grid."
        ),
    )
with c3:
    if risk is not None:
        # A separate key so the scenario's locked, ticked box never shares
        # state with the forecast-mode toggle (which stays as the user left
        # it and comes back when the scenario is cleared).
        snow_overlay = st.checkbox(
            "Snow cover overlay", value=True, disabled=True,
            key="twin_snow_overlay_scenario",
            help="Always on under a Storm Lab scenario: the surface carries "
                 "the scenario's snow field rather than the forecast's.",
        )
    else:
        snow_overlay = st.checkbox(
            "Snow cover overlay", value=False,
            help="Shows the modelled forecast snowfall on the surface.",
        )
with c4:
    animate = st.checkbox(
        "Falling snow (illustrative)", value=False,
        help="Animation only. It is not a simulation of anything.",
    )

hazard_field = None
hazard_key = "none"
hazard_label = ""
scenario_key = ""
if risk is not None:
    scenario_key = "_".join(f"{v:.3f}" for v in risk.params_vector)

snow_field = None
snow_rate = 0.0
labels = ["COPERNICUS DEM GLO-30", "OSM / ODBL"]

if risk is not None:
    snow_overlay = True
    snow_field = risk.snow_field_total
    snow_rate = max(risk.valley_peak24_cm, 0.0) / 24.0
    labels += ["STORM LAB: HYPOTHETICAL", "SNOW: HYPOTHETICAL FIELD"]
    if animate:
        labels.append("ANIMATION: ILLUSTRATIVE")
elif snow_overlay or animate:
    fc = ctx.get("snowfall")
    if not fc:
        theme.caveat(
            "No snowfall estimate is available, so the snow overlay cannot "
            "be driven by data and is left off rather than drawn from "
            "nothing.", hard=True,
        )
        snow_overlay = animate = False
    else:
        from geoff.forecast.snowfall import spatial_snowfall_field

        snow_field = spatial_snowfall_field(terrain.elevation, fc, "total")
        snow_rate = max(f.peak_24h_cm for f in fc.values()) / 24.0
        labels.append("SNOW: MODELLED FIELD")
        if animate:
            labels.append("ANIMATION: ILLUSTRATIVE")

# ---- optional satellite drape ----------------------------------------------
drape = None
drape_key = "none"
drape_opacity = 0.0
drape_label = "satellite imagery drape"
extra_attribution = ""
basemap = None

if surface == "imagery":
    from geoff.sources.imagery import resample_to_grid

    dz1, dz2, dz3 = st.columns([1.4, 1, 1])
    with dz1:
        zoom = st.select_slider(
            "Imagery detail", options=[11, 12, 13, 14], value=13,
            format_func=lambda z: {
                11: "11 · whole valley, coarse",
                12: "12 · whole valley",
                13: "13 · whole valley, sharp",
                14: "14 · highest available for the full extent",
            }[z],
            help=(
                "Tile zoom. Higher zooms need more requests; for a full-valley "
                "view the stored drape is capped at 2,200 pixels on its long "
                "side, so 13 and 14 give the same stored resolution. For "
                "metre-scale detail use the close-up panel below."
            ),
        )
    with dz2:
        drape_opacity = st.slider(
            "Imagery opacity", 0.3, 1.0, 0.85, 0.05,
            help="How much of the photograph shows through the elevation tint.",
        )
    with dz3:
        st.markdown("<div style='height:1.9rem'></div>", unsafe_allow_html=True)
        if st.button("Refresh imagery", width="stretch",
                     help="Re-fetch tiles, ignoring the local cache."):
            state.get_basemap.clear()

    with st.spinner("Fetching satellite imagery for the study area"):
        basemap = state.get_basemap(tuple(terrain.bbox), zoom=int(zoom))

    if basemap is None:
        theme.caveat(
            "<b>Satellite imagery unavailable.</b> No tiles could be "
            "retrieved, so the hillshade surface is shown instead. Nothing "
            "is drawn in its place.", hard=True,
        )
        surface = "hillshade"
    else:
        drape = resample_to_grid(
            basemap.rgb, basemap.bbox, tuple(terrain.bbox),
            terrain.elevation.shape,
        )
        drape_key = f"imagery_{basemap.zoom}_{basemap.bbox}_{drape_opacity:.2f}"
        drape_label = (
            f"satellite imagery drape ({basemap.attribution.split('(')[0].strip()}, "
            f"zoom {basemap.zoom})"
        )
        extra_attribution = basemap.attribution
        labels.append(f"IMAGERY: {basemap.attribution.split('(')[0].strip().upper()}")
        theme.mini(
            f"Imagery: {basemap.attribution}. Tile zoom {basemap.zoom}, about "
            f"{basemap.resolution_m:.0f} m per stored pixel over the full "
            f"valley ({basemap.n_tiles} tiles"
            + (f", {basemap.seconds:.0f} s" if not basemap.cached else ", cached")
            + "). It is a viewing basemap: the photograph carries no "
            "date-of-acquisition layer, so it is not evidence of current "
            "surface conditions, and it is not the Sentinel imagery the "
            "Data Observatory lists for analysis."
        )

if risk is not None:
    shade_hazard = st.checkbox(
        "Shade terrain by avalanche susceptibility (triage index, not a forecast)",
        value=True, key="twin_hazard_shade",
        help=(
            "Tints steep, high ground by the terrain susceptibility index "
            "under this scenario's snow load. It is a relative 0–1 triage "
            "score for where to look, not an avalanche danger rating, and it "
            "carries no snowpack information."
        ),
    )
    if shade_hazard:
        hazard_field = risk.avalanche_index
        hazard_key = f"av_{scenario_key}"
        hazard_label = "terrain avalanche susceptibility index (triage only)"
        labels.append("AVALANCHE: TRIAGE INDEX")
        theme.mini(
            "The warm tint on steep slopes is the <b>terrain avalanche "
            "susceptibility index</b> under this scenario's snow load, a "
            "relative 0–1 triage score. It is not an avalanche forecast: no "
            "snowpack stratigraphy, weak layers or bonding are represented, "
            "and its snow-loading term stops rising at 30 cm of fresh snow in "
            "24 h, so at valley depths above that the tint mostly shows "
            "slope angle and altitude."
        )

textures = state.get_textures(
    terrain, snow_overlay, snow_field,
    key=f"snow{bool(snow_overlay)}_{scenario_key}",
    drape_key=drape_key, _drape=drape,
    drape_opacity=drape_opacity if drape is not None else 0.0,
    drape_label=drape_label, extra_attribution=extra_attribution,
    hazard_key=hazard_key, _hazard_field=hazard_field,
    hazard_label=hazard_label,
)

from geoff_ui.deck3d import build_twin_html

html = build_twin_html(
    textures, layers, height=720, initial_preset=preset,
    snowfall_rate_cm_h=snow_rate if animate else 0.0,
    terrain=terrain, data_labels=labels,
    risk=risk.to_payload() if risk is not None else None,
)


def _embed(html: str, height: int) -> None:
    """Render the twin in an iframe, on old and new Streamlit alike.

    ``st.iframe`` replaces ``streamlit.components.v1.html``, but only exists
    in newer releases, so the older call stays as a fallback rather than
    raising ``AttributeError`` on a pinned install.
    """
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
        return
    import streamlit.components.v1 as components   # pragma: no cover

    components.html(html, height=height, scrolling=False)


_embed(html, 726)

if risk is None:
    theme.chips("observation", "estimate" if snow_overlay else "observation")

if drape is not None:
    st.markdown(
        "<p>The terrain is the Copernicus 30 m elevation model rendered as a "
        "GPU mesh at full resolution. The surface is a satellite basemap "
        "warped onto that same grid, blended with GEOFF's elevation tint at "
        "the opacity you set. A photograph already carries its own sunlight, "
        "so the analytical hillshade is eased back underneath it; snow and "
        "hazard layers are composite on top, not baked in.</p>",
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        "<p>The terrain is the Copernicus 30 m elevation model rendered as a "
        "GPU mesh at full resolution, not a decimated approximation. The "
        "surface colouring is GEOFF's own: a hypsometric tint keyed to "
        "absolute elevation, multiplied by a multi-azimuth hillshade and a "
        "terrain-occlusion term. No satellite basemap is used, so nothing on "
        "the surface is a photograph that could be mistaken for current "
        "conditions. Switch the surface to <b>Satellite imagery</b> to see "
        "a photograph draped on the same mesh.</p>",
        unsafe_allow_html=True,
    )

m1, m2 = st.columns(2)
with m1:
    s = terrain.stats()
    theme.tiles([
        theme.tile("Elevation range",
                   f"{s['min_m']:.0f}–{s['max_m']:.0f}", unit=" m",
                   note=f"relief {s['relief_m']:.0f} m"),
        theme.tile("Grid", f"{textures.shape[0]}×{textures.shape[1]}",
                   note=f"{textures.cell_size_m:.0f} m effective sampling"),
    ])
with m2:
    theme.tiles([
        theme.tile("Features drawn", len(layers.points),
                   note=f"{len(layers.roads)} roads, {len(layers.rivers)} rivers"),
        theme.tile("Encoding error",
                   f"{textures.roundtrip_max_error_m}", unit=" m",
                   note="elevation image round trip, verified each build",
                   tone="good"),
    ])

# ---- high-resolution close-ups ---------------------------------------------
st.markdown("## Close-up imagery")
theme.mini(
    "The full-valley drape is stored at about 19 m per pixel. For the places "
    "that decide this valley's access, this fetches zoom-17 tiles instead: "
    "about 1.4 m per pixel, where individual buildings, the road corridor and "
    "the river bank are distinguishable. These are Esri World Imagery tiles "
    "and inherit the same caveats: a viewing basemap, not a dated Sentinel "
    "observation."
)
CLOSEUPS = {
    "Manali town (77.189 E, 32.230 N)": (77.1892, 32.2300),
    "Solang valley (77.160 E, 32.310 N)": (77.1600, 32.3100),
    "Rohtang corridor (77.230 E, 32.325 N)": (77.2300, 32.3250),
}
k1, k2 = st.columns([1.6, 1])
with k1:
    place = st.selectbox("Place", list(CLOSEUPS), key="closeup_place")
    span = st.slider(
        "Width of view", 1.0, 8.0, 3.0, 0.5,
        help="Kilometres across. Smaller areas download fewer tiles.",
    )
with k2:
    lm_zoom = st.select_slider(
        "Close-up detail", options=[15, 16, 17, 18], value=17,
        format_func=lambda z: {
            15: "15 · ~4 m per pixel",
            16: "16 · ~2 m per pixel",
            17: "17 · ~1.4 m per pixel",
            18: "18 · ~0.7 m per pixel (fewer tiles; might be blurred)",
        }[z],
    )

lon, lat = CLOSEUPS[place]
with st.spinner("Fetching high-resolution imagery"):
    lm = state.get_landmark(lon, lat, span_km=float(span), zoom=int(lm_zoom))

if lm is None:
    theme.caveat(
        "<b>Close-up unavailable.</b> The imagery server did not answer, so "
        "nothing is shown rather than a stale or placeholder picture.",
        hard=True,
    )
else:
    st.image(
        lm.rgb, width="stretch",
        caption=(
            f"{place.split(' (')[0]} · {span:.1f} km across · {lm.resolution_m:.1f} m "
            f"per pixel · zoom {lm.zoom} · {lm.n_tiles} tiles"
            + (" (cached)" if lm.cached else f" ({lm.seconds:.0f} s)")
            + f" · {lm.attribution}"
        ),
    )
    if lm.notes:
        theme.mini("; ".join(lm.notes))

from geoff.twin.layers import cross_check_elevations

cc = cross_check_elevations(layers)
if cc.get("n"):
    st.markdown("### Independent check on the terrain")
    g = cc["gentle_relief"]
    sh = cc["sharp_relief"]
    st.markdown(
        f"<p>Where OpenStreetMap records an elevation of its own, it can be "
        f"compared with the DEM. Across {cc['n']} tagged features the median "
        f"difference is {cc['median_difference_m']:+.0f} m. Summits and cols "
        f"({sh['n']} features, median {sh['median_difference_m']:+.0f} m) are "
        f"separated from gentle ground ({g['n']} features), because a 30 m "
        f"cell averages the terrain around a sharp feature and reads low "
        f"there by construction.</p>", unsafe_allow_html=True,
    )
    if cc.get("caveat"):
        theme.caveat(cc["caveat"])
    with st.expander("Largest disagreements"):
        import pandas as pd

        st.dataframe(pd.DataFrame(cc["largest_disagreements"]),
                     width="stretch", hide_index=True)

theme.caveats(
    list(layers.disclosures) + ([
        "The satellite drape is Esri World Imagery, a composite basemap "
        "without acquisition dates. It is shown for orientation and context; "
        "it is not used in any calculation and should not be read as "
        "current conditions.",
    ] if drape is not None else []),
    "What the markers do and do not mean",
)
