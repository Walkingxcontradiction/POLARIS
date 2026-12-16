"""G.E.O.F.F. — Genuinely Elegantly Oriented Forecasting Fellow.

Digital twin, Earth observation, weather intelligence and human impact for
Manali and the upper Beas valley.

Streamlit entry point. This module and everything under ``views/`` and
``pages/`` form the presentation layer only: they read results from the
``geoff`` and ``polaris`` packages and render them. No scientific
computation lives here, which is what keeps the backend independently
testable and runnable headless.

GEOFF is built on POLARIS and does not replace it. The POLARIS research
pages are preserved below under their own section, unchanged, because they
are a working research codebase in their own right and the brief asks that
working functionality be kept rather than rewritten.

Navigation is declared explicitly rather than auto-discovered, so pages
carry readable labels and a fixed order. No icon fonts are used: Material
symbol names render as literal text wherever the font fails to load, which
looks broken in exactly the offline environments this tool is meant for.

Run with:
    streamlit run app.py
"""
from __future__ import annotations

import streamlit as st

import geoff_config as gcfg

st.set_page_config(
    page_title=f"{gcfg.APP_NAME} | Manali",
    page_icon="◇",
    layout="wide",
    initial_sidebar_state="expanded",
)

GEOFF_VIEWS = [
    ("views/01_dashboard.py", "Intelligence Dashboard"),
    ("views/02_twin.py", "Manali Digital Twin"),
    ("views/03_snowfall.py", "Snowfall Forecast"),
    ("views/04_hazards.py", "Weather and Hazards"),
    ("views/05_scenarios.py", "Storm Scenario Lab"),
    ("views/06_replay.py", "Historical Event Replay"),
    ("views/07_impact.py", "Human Impact Assessment"),
    ("views/08_observatory.py", "Data Observatory"),
]

POLARIS_PAGES = [
    ("pages/00_Home.py", "POLARIS Home"),
    ("pages/01_Global_Overview.py", "Global Overview"),
    ("pages/02_Earth_Observation.py", "Earth Observation"),
    ("pages/03_Environmental_Analysis.py", "Environmental Analysis"),
    ("pages/04_Infrastructure_Vulnerability.py", "Infrastructure Vulnerability"),
    ("pages/05_Infrastructure_Network.py", "Infrastructure Network"),
    ("pages/06_Cascading_Simulator.py", "Cascading Simulator"),
    ("pages/07_Emergency_Optimisation.py", "Emergency Optimisation"),
    ("pages/08_Research_Laboratory.py", "Research Laboratory"),
    ("pages/09_Data_Provenance.py", "Data Provenance"),
]

nav = st.navigation({
    gcfg.APP_NAME: [
        st.Page(path, title=title, default=(i == 0))
        for i, (path, title) in enumerate(GEOFF_VIEWS)
    ],
    "POLARIS Research": [
        st.Page(path, title=title) for path, title in POLARIS_PAGES
    ],
})

with st.sidebar:
    st.markdown(
        f"<div style='font-family:ui-monospace,monospace;font-size:.68rem;"
        f"letter-spacing:.28em;color:#7dd3fc;padding:.1rem 0 .1rem'>"
        f"{gcfg.APP_NAME}</div>"
        f"<div style='font-size:.72rem;color:#5e7084;margin-bottom:.9rem;"
        f"line-height:1.5'>{gcfg.AGENT_NAME} &middot; "
        f"Manali, Upper Beas Valley<br>v{gcfg.VERSION}</div>",
        unsafe_allow_html=True,
    )

nav.run()

with st.sidebar:
    st.markdown(
        "<div style='margin-top:1.4rem;padding-top:.8rem;"
        "border-top:1px solid rgba(140,170,210,.15);font-size:.66rem;"
        "color:#5e7084;line-height:1.6'>"
        "GEOFF is a research and planning tool. It is <b>not</b> an "
        "operational emergency-warning authority, and nothing in it should "
        "be used in place of guidance from the India Meteorological "
        "Department or the District Disaster Management Authority."
        "</div>", unsafe_allow_html=True,
    )
