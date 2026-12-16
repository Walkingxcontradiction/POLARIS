"""Cached access to GEOFF's analysis context from the Streamlit layer.

Streamlit reruns the whole script on every interaction, so the context must
be built once and reused. The expensive stages are cached separately from
the cheap ones, so toggling a checkbox does not refetch a DEM.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

import geoff_config as gcfg

#: Session-state key carrying a Storm Lab slider setting from the Storm Lab
#: to the Digital Twin: a list of five floats in LabParams order.
TWIN_STORM_KEY = "twin_storm_params"


@st.cache_resource(show_spinner=False)
def get_context(
    area_key: str = gcfg.DEFAULT_STUDY_AREA,
    forecast_days: int = 7,
    with_isolation: bool = False,
    with_scenarios: bool = True,
    with_validation: bool = False,
) -> tuple[dict[str, Any], Any]:
    from geoff.pipeline import build_context

    return build_context(
        area_key=area_key, forecast_days=forecast_days,
        with_isolation=with_isolation, with_scenarios=with_scenarios,
        with_validation=with_validation,
    )


@st.cache_resource(show_spinner=False)
def get_textures(_terrain, snow_overlay: bool = False,
                 _snow_field=None, key: str = "base",
                 drape_key: str = "none", _drape=None, drape_opacity: float = 0.8,
                 drape_label: str = "satellite imagery drape",
                 extra_attribution: str = "",
                 hazard_key: str = "none", _hazard_field=None,
                 hazard_label: str = ""):
    from geoff.twin.terrain_mesh import build_terrain_textures

    return build_terrain_textures(
        _terrain, snow_depth_cm=_snow_field if snow_overlay else None,
        hazard_field=_hazard_field if hazard_key != "none" else None,
        hazard_label=hazard_label or "hazard field",
        drape_rgb=_drape if drape_key != "none" and _drape is not None else None,
        drape_opacity=drape_opacity, drape_label=drape_label,
        extra_attribution=extra_attribution,
    )


@st.cache_resource(show_spinner=False)
def get_storm_risk(_ctx: dict[str, Any], params_vector: tuple[float, ...]):
    """Storm Lab setting assessed on the terrain, cached per setting.

    The context is private (leading underscore) because it is a session-wide
    singleton; the slider vector is the cache key.
    """
    from geoff.scenarios.lab import LabParams
    from geoff.scenarios.risk import assess_storm_risk

    return assess_storm_risk(_ctx, LabParams.from_vector(params_vector))


@st.cache_resource(show_spinner=False)
def get_basemap(bbox: tuple[float, float, float, float], zoom: int = 13,
                max_tiles: int = 420):
    """Valley-wide satellite basemap, cached on disk and in memory."""
    from geoff.sources.imagery import fetch_basemap

    return fetch_basemap(bbox, zoom=zoom, max_tiles=max_tiles)


@st.cache_resource(show_spinner=False)
def get_landmark(lon: float, lat: float, span_km: float = 3.0,
                 zoom: int = 17):
    """High-resolution close-up of one place, cached on disk and in memory."""
    from geoff.sources.imagery import fetch_landmark

    return fetch_landmark(lon, lat, span_km=span_km, zoom=zoom)


@st.cache_resource(show_spinner=False)
def get_isolation(_ctx: dict[str, Any], key: str = "clear"):
    from geoff.impact.accessibility import isolation_report
    from geoff.impact.network import RoadCondition

    net = _ctx.get("network")
    if net is None:
        return None
    return isolation_report(
        net, _ctx["settlements"], _ctx["facilities"], RoadCondition.clear()
    )


@st.cache_resource(show_spinner=False)
def get_validation(elevation_m: float = 2050.0):
    from geoff.hindcast import validate_events

    return validate_events(elevation_m=elevation_m)


def unavailable(what: str, why: str) -> None:
    """A view that cannot render says why, and shows nothing invented."""
    from geoff_ui import theme

    st.markdown(
        f"<div class='panel bad'><div class='panel-title'>"
        f"{what} unavailable</div>"
        f"<p style='margin:0'>{why}</p></div>",
        unsafe_allow_html=True,
    )
    theme.caveat(
        "GEOFF shows nothing here rather than a placeholder or an estimate. "
        "An empty panel with a reason is information; a plausible-looking "
        "number with no data behind it is not.",
        hard=True,
    )
