"""Visual identity: dark scientific interface, restrained accents.

The design brief asks for deep navy and graphite backgrounds with restrained
cyan, blue and amber accents, and for the maps, charts and experimental results
to be the primary visual elements. So the CSS here is deliberately sparse: it
removes Streamlit's default chrome and sets type and spacing, and it does not
add decorative cards or gradients that would compete with the data.
"""
from __future__ import annotations

from typing import Any, Sequence

import streamlit as st

import config

PALETTE = dict(config.THEME)

CSS = f"""
<style>
:root {{
  --pol-bg: {PALETTE['bg']};
  --pol-panel: {PALETTE['panel']};
  --pol-panel-alt: {PALETTE['panel_alt']};
  --pol-grid: {PALETTE['grid']};
  --pol-text: {PALETTE['text']};
  --pol-muted: {PALETTE['muted']};
  --pol-cyan: {PALETTE['cyan']};
  --pol-blue: {PALETTE['blue']};
  --pol-amber: {PALETTE['amber']};
  --pol-red: {PALETTE['red']};
  --pol-green: {PALETTE['green']};
}}

.stApp {{ background: var(--pol-bg); }}
#MainMenu, footer {{ visibility: hidden; }}
header[data-testid="stHeader"] {{ background: transparent; }}

.block-container {{ padding-top: 2.1rem; padding-bottom: 3rem; max-width: 1500px; }}

h1, h2, h3, h4 {{
  color: var(--pol-text);
  letter-spacing: -0.015em;
  font-weight: 600;
}}
h1 {{ font-size: 1.85rem; margin-bottom: 0.2rem; }}
h2 {{ font-size: 1.22rem; margin-top: 1.9rem; border-bottom: 1px solid var(--pol-grid);
      padding-bottom: 0.45rem; }}
h3 {{ font-size: 1.02rem; margin-top: 1.3rem; color: var(--pol-cyan); }}

p, li, label, .stMarkdown {{ color: var(--pol-text); }}

/* page subtitle under the H1 */
.pol-sub {{
  color: var(--pol-muted);
  font-size: 0.9rem;
  margin: 0.1rem 0 1.4rem 0;
  line-height: 1.55;
}}

/* metric tiles: flat, bordered, no gradient */
div[data-testid="stMetric"] {{
  background: var(--pol-panel);
  border: 1px solid var(--pol-grid);
  border-radius: 4px;
  padding: 0.75rem 0.9rem;
}}
div[data-testid="stMetricLabel"] {{
  color: var(--pol-muted) !important;
  font-size: 0.72rem !important;
  text-transform: uppercase;
  letter-spacing: 0.07em;
}}
div[data-testid="stMetricValue"] {{
  color: var(--pol-text) !important;
  font-size: 1.42rem !important;
  font-variant-numeric: tabular-nums;
}}
div[data-testid="stMetricDelta"] {{ font-size: 0.78rem !important; }}

/* sidebar */
section[data-testid="stSidebar"] {{
  background: var(--pol-panel);
  border-right: 1px solid var(--pol-grid);
}}
section[data-testid="stSidebar"] .block-container {{ padding-top: 1.4rem; }}

/* notice bars, used for the data-integrity banner */
.pol-notice {{
  border-left: 3px solid var(--pol-cyan);
  background: var(--pol-panel);
  padding: 0.75rem 1rem;
  border-radius: 3px;
  margin: 0.5rem 0 1.1rem 0;
  font-size: 0.86rem;
  line-height: 1.5;
}}
.pol-notice.warn {{ border-left-color: var(--pol-amber); }}
.pol-notice.error {{ border-left-color: var(--pol-red); }}
.pol-notice.ok {{ border-left-color: var(--pol-green); }}
.pol-notice > strong:first-child {{ display: block; margin-bottom: 0.2rem; letter-spacing: 0.01em; }}
.pol-notice strong {{ color: var(--pol-text); }}

/* inline status chips */
.pol-chip {{
  display: inline-block; padding: 0.12rem 0.5rem; border-radius: 10px;
  font-size: 0.7rem; font-weight: 600; letter-spacing: 0.04em;
  text-transform: uppercase; margin-right: 0.35rem;
  border: 1px solid var(--pol-grid); color: var(--pol-muted);
}}
.pol-chip.live {{ color: var(--pol-green); border-color: var(--pol-green); }}
.pol-chip.synthetic {{ color: var(--pol-amber); border-color: var(--pol-amber); }}
.pol-chip.unavailable {{ color: var(--pol-red); border-color: var(--pol-red); }}
.pol-chip.derived {{ color: var(--pol-blue); border-color: var(--pol-blue); }}
.pol-chip.experimental {{ color: var(--pol-amber); border-color: var(--pol-amber); }}

/* dataframes */
div[data-testid="stDataFrame"] {{ border: 1px solid var(--pol-grid); border-radius: 4px; }}

/* tabs */
button[data-baseweb="tab"] {{ color: var(--pol-muted); }}
button[data-baseweb="tab"][aria-selected="true"] {{ color: var(--pol-cyan); }}

/* expanders */
div[data-testid="stExpander"] {{
  border: 1px solid var(--pol-grid); border-radius: 4px; background: var(--pol-panel);
}}

/* small print for method notes */
.pol-method {{
  color: var(--pol-muted); font-size: 0.78rem; line-height: 1.5;
  border-top: 1px dashed var(--pol-grid); padding-top: 0.6rem; margin-top: 0.8rem;
}}
code {{ color: var(--pol-cyan); background: var(--pol-panel-alt); }}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def section(title: str, subtitle: str | None = None) -> None:
    st.markdown(f"## {title}")
    if subtitle:
        st.markdown(f"<div class='pol-sub'>{subtitle}</div>", unsafe_allow_html=True)


def page_header(title: str, subtitle: str) -> None:
    st.markdown(f"# {title}")
    st.markdown(f"<div class='pol-sub'>{subtitle}</div>", unsafe_allow_html=True)


def notice(level: str, headline: str, detail: str) -> None:
    cls = {"ok": "ok", "warning": "warn", "error": "error"}.get(level, "")
    st.markdown(
        f"<div class='pol-notice {cls}'><strong>{headline}</strong>{detail}</div>",
        unsafe_allow_html=True,
    )


def chip(label: str, kind: str = "") -> str:
    return f"<span class='pol-chip {kind}'>{label}</span>"


def method_note(text: str) -> None:
    st.markdown(f"<div class='pol-method'>{text}</div>", unsafe_allow_html=True)


def metric_row(items: Sequence[tuple[str, Any, str | None]]) -> None:
    """Render a row of metrics as (label, value, delta_or_help) triples."""
    cols = st.columns(len(items))
    for col, item in zip(cols, items):
        label, value, extra = (item + (None,))[:3] if len(item) < 3 else item
        with col:
            if extra and extra.startswith(("+", "-")):
                st.metric(label, value, extra)
            else:
                st.metric(label, value, help=extra)


def plotly_layout(
    height: int = 420,
    showlegend: bool = True,
    title: str | None = None,
    xaxis_title: str | None = None,
    yaxis_title: str | None = None,
    margin: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Consistent Plotly layout for every chart in the application."""
    return {
        "height": height,
        "title": title,
        "showlegend": showlegend,
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": PALETTE["panel"],
        "font": {"color": PALETTE["text"], "size": 12,
                 "family": "ui-sans-serif, system-ui, sans-serif"},
        "margin": margin or {"l": 62, "r": 26, "t": 44 if title else 18, "b": 50},
        "xaxis": {
            "gridcolor": PALETTE["grid"], "zerolinecolor": PALETTE["grid"],
            "linecolor": PALETTE["grid"], "title": xaxis_title,
            "tickfont": {"size": 11},
        },
        "yaxis": {
            "gridcolor": PALETTE["grid"], "zerolinecolor": PALETTE["grid"],
            "linecolor": PALETTE["grid"], "title": yaxis_title,
            "tickfont": {"size": 11},
        },
        "legend": {
            "bgcolor": "rgba(0,0,0,0)", "bordercolor": PALETTE["grid"],
            "borderwidth": 1, "font": {"size": 11},
        },
        "hoverlabel": {
            "bgcolor": PALETTE["panel_alt"], "bordercolor": PALETTE["grid"],
            "font": {"color": PALETTE["text"], "size": 11},
        },
    }


SERIES_COLORS = [
    PALETTE["cyan"], PALETTE["amber"], PALETTE["blue"], PALETTE["green"],
    PALETTE["violet"], PALETTE["red"],
]
