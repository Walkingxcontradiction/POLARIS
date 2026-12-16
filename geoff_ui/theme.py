r"""The GEOFF visual system.

The brief asks for something between premium aerospace mission-control
software and a geospatial intelligence platform, and is specific about what
to avoid: default Streamlit, rounded cards everywhere, gratuitous gradients,
emoji, oversized text, clutter. That rules out most of what a Streamlit app
looks like by default, so nearly all of it is replaced here.

The decisions behind the system
-------------------------------
**Dark, and specifically midnight blue rather than grey.** A neutral grey
dark theme makes map data look washed out, because the terrain's own cool
shadows have nothing to sit against. The background runs from near-black at
the edges to a faint blue lift behind the content, which gives depth without
a visible gradient.

**Square corners, hairline borders.** Rounded cards read as consumer
software. One pixel of a low-opacity cool border reads as an instrument.
Radius is 2px throughout, never 0, because true square corners alias badly
on non-retina displays.

**Monospace for anything measured.** Every number, status, label and axis
tick is monospace. It makes figures line up in columns, it visually
separates measurement from prose, and it is the single strongest cue that
this is an instrument rather than an article.

**Type that gets out of the way.** One sans family at four sizes. Headings
are small and letter-spaced rather than large and bold, which keeps the data
the largest thing on screen.

**Colour carries meaning, never decoration.** Ice blue is interactive, cyan
is active state, amber is where human attention should go, red is a failure
or a refusal. Nothing is coloured to look nice; if a colour appears, it is
saying something.

**Provenance has its own visual language.** Four chip styles, one per
evidence class, so a reader can tell an observation from an estimate without
reading the caption. This is the directive's scientific-integrity
requirement expressed as CSS rather than as a disclaimer nobody reads.
"""
from __future__ import annotations

from typing import Any

import geoff_config as gcfg

#: Evidence classes, as the directive defines them. Each has a chip.
EVIDENCE_CLASSES = {
    "observation": ("OBSERVATION", "Measured or directly retrieved."),
    "external": ("EXTERNAL FORECAST", "Someone else's forecast product."),
    "estimate": ("GEOFF ESTIMATE", "Derived by GEOFF from other inputs."),
    "modelled": ("MODELLED SCENARIO", "A model result, not an observation."),
    "hypothetical": ("HYPOTHETICAL", "A what-if, not a forecast."),
    "validated": ("VALIDATED", "Checked against an independent reference."),
    "unavailable": ("NO DATA", "Not retrievable; nothing is estimated."),
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap');

:root {
  --ink-900:#060a13; --ink-850:#080d19; --ink-800:#0b1220; --ink-750:#0e1726;
  --ink-700:#111b2e; --ink-600:#18243a; --ink-500:#1f2f49;
  --line:rgba(140,170,210,.15);
  --line-2:rgba(150,200,255,.30);
  --text:#dde6f2; --text-2:#aebdd0; --muted:#8095ae; --faint:#5e7084;
  --ice:#7dd3fc; --cyan:#22d3ee; --amber:#fbbf24;
  --warn:#f87171; --good:#4ade80; --violet:#c4b5fd;
  --mono:'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,monospace;
  --sans:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
  --r:2px;
}

/* ---- shell ------------------------------------------------------- */
.stApp {
  background:
    radial-gradient(120% 80% at 50% -10%, #12203a 0%, transparent 60%),
    var(--ink-900);
  color: var(--text);
  font-family: var(--sans);
  -webkit-font-smoothing: antialiased;
}
.main .block-container {
  padding: 1.1rem 2.1rem 4rem; max-width: 1560px;
}
#MainMenu, footer, header[data-testid="stHeader"] { visibility:hidden; height:0; }
[data-testid="stDecoration"] { display:none; }

/* ---- sidebar ----------------------------------------------------- */
section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, var(--ink-850), var(--ink-900));
  border-right: 1px solid var(--line);
}
section[data-testid="stSidebar"] .block-container { padding-top: 1.3rem; }
section[data-testid="stSidebar"] * { font-family: var(--sans); }

/* ---- typography -------------------------------------------------- */
h1, h2, h3, h4 { font-family: var(--sans); color: var(--text);
  letter-spacing:-.012em; font-weight:600; }
h1 { font-size:1.44rem; margin:0 0 .18rem; }
h2 { font-size:1.08rem; margin:1.5rem 0 .55rem; font-weight:600; }
h3 { font-size:.9rem; margin:1.1rem 0 .4rem; color:var(--text-2); }
p, li, .stMarkdown { color: var(--text-2); font-size:.875rem; line-height:1.62; }
code, pre, .mono { font-family: var(--mono) !important; }
a { color: var(--ice); text-decoration:none; }
a:hover { text-decoration: underline; }

/* ---- page header ------------------------------------------------- */
.geoff-head {
  display:flex; align-items:baseline; gap:14px;
  padding:0 0 .85rem; margin-bottom:1.15rem;
  border-bottom:1px solid var(--line);
}
.geoff-head .eyebrow {
  font-family:var(--mono); font-size:.6rem; letter-spacing:.3em;
  text-transform:uppercase; color:var(--ice);
}
.geoff-head .sub { font-size:.78rem; color:var(--faint); margin-left:auto;
  font-family:var(--mono); }

/* ---- panels ------------------------------------------------------ */
.panel {
  background: linear-gradient(180deg, rgba(17,27,46,.62), rgba(11,18,32,.62));
  border:1px solid var(--line); border-radius:var(--r);
  padding:.95rem 1.1rem; margin-bottom:.85rem;
}
.panel.accent { border-left:2px solid var(--ice); }
.panel.warn   { border-left:2px solid var(--amber); }
.panel.bad    { border-left:2px solid var(--warn); }
.panel-title {
  font-family:var(--mono); font-size:.6rem; letter-spacing:.21em;
  text-transform:uppercase; color:var(--faint); margin-bottom:.6rem;
}

/* ---- metric tiles ------------------------------------------------ */
.tiles { display:grid; gap:.6rem; margin:.3rem 0 1rem;
  grid-template-columns:repeat(auto-fit,minmax(152px,1fr)); }
.tile {
  background:linear-gradient(180deg, rgba(20,32,54,.72), rgba(11,18,32,.72));
  border:1px solid var(--line); border-radius:var(--r);
  padding:.7rem .85rem; position:relative; overflow:hidden;
}
.tile::after {
  content:""; position:absolute; left:0; top:0; width:2px; height:100%;
  background:var(--ice); opacity:.55;
}
.tile.amber::after { background:var(--amber); }
.tile.warn::after  { background:var(--warn); }
.tile.good::after  { background:var(--good); }
.tile .k {
  font-family:var(--mono); font-size:.57rem; letter-spacing:.17em;
  text-transform:uppercase; color:var(--faint); margin-bottom:.3rem;
  display:block; line-height:1.4;
}
.tile .v {
  font-family:var(--mono); font-size:1.35rem; font-weight:500;
  color:var(--text); line-height:1.08;
}
.tile .v small { font-size:.72rem; color:var(--muted); margin-left:3px;
  letter-spacing:.02em; }
.tile .n {
  /* block, not inline: inline ran the note straight on from the unit and
     produced "102 cmat 2000 m over the forecast period" */
  display:block; font-size:.66rem; color:var(--faint); margin-top:.32rem;
  line-height:1.45;
}

/* ---- provenance chips -------------------------------------------- */
.chip {
  display:inline-block; font-family:var(--mono); font-size:.57rem;
  letter-spacing:.14em; text-transform:uppercase; padding:.18rem .5rem;
  border-radius:var(--r); border:1px solid; margin:0 .3rem .3rem 0;
  white-space:nowrap;
}
.chip.observation  { color:var(--good);   border-color:rgba(74,222,128,.35); }
.chip.external     { color:var(--ice);    border-color:rgba(125,211,252,.35); }
.chip.estimate     { color:var(--cyan);   border-color:rgba(34,211,238,.35); }
.chip.modelled     { color:var(--violet); border-color:rgba(196,181,253,.35); }
.chip.hypothetical { color:var(--amber);  border-color:rgba(251,191,36,.38); }
.chip.validated    { color:var(--good);   border-color:rgba(74,222,128,.35); }
.chip.unavailable  { color:var(--warn);   border-color:rgba(248,113,113,.38); }

/* ---- caveats ----------------------------------------------------- */
.caveat {
  border-left:2px solid rgba(251,191,36,.42);
  background:rgba(251,191,36,.045);
  padding:.52rem .8rem; margin:.3rem 0; border-radius:0 var(--r) var(--r) 0;
  font-size:.74rem; line-height:1.56; color:var(--muted);
}
.caveat.hard {
  border-left-color:rgba(248,113,113,.5);
  background:rgba(248,113,113,.05);
}
.caveat b { color:var(--text-2); font-weight:500; }

/* ---- small print -------------------------------------------------- */
.mini { font-size:.74rem; line-height:1.6; color:var(--muted); margin:.35rem 0; }
.mini b { color:var(--text-2); font-weight:500; }
.guide {
  border:1px solid var(--line); border-left:2px solid rgba(34,211,238,.5);
  background:rgba(34,211,238,.04); border-radius:0 var(--r) var(--r) 0;
  padding:.6rem .85rem; margin:.4rem 0 1rem;
  font-size:.78rem; line-height:1.65; color:var(--text-2);
}
.guide b { color:var(--ice); font-weight:500; }
.step { display:inline-block; min-width:1.25rem; height:1.25rem; padding:0 .3rem;
  margin-right:.5rem; border-radius:999px; background:rgba(34,211,238,.14);
  border:1px solid rgba(34,211,238,.35); color:var(--ice);
  font-family:var(--mono); font-size:.66rem; line-height:1.15rem; text-align:center; }

/* ---- status dots -------------------------------------------------- */
.sdot { display:inline-block; width:7px; height:7px; border-radius:50%;
  margin-right:7px; vertical-align:middle; }
.sdot.ok   { background:var(--good);  box-shadow:0 0 7px rgba(74,222,128,.6); }
.sdot.warn { background:var(--amber); box-shadow:0 0 7px rgba(251,191,36,.6); }
.sdot.bad  { background:var(--warn);  box-shadow:0 0 7px rgba(248,113,113,.6); }
.sdot.idle { background:var(--faint); }

/* ---- tables ------------------------------------------------------- */
[data-testid="stDataFrame"] { border:1px solid var(--line);
  border-radius:var(--r); }
[data-testid="stDataFrame"] * { font-family:var(--mono) !important;
  font-size:.74rem !important; }

/* ---- controls ----------------------------------------------------- */
.stButton > button {
  background:rgba(34,211,238,.10); color:var(--ice);
  border:1px solid rgba(34,211,238,.30); border-radius:var(--r);
  font-family:var(--mono); font-size:.68rem; letter-spacing:.09em;
  text-transform:uppercase; padding:.42rem 1rem; transition:.15s;
  font-weight:500;
}
.stButton > button:hover {
  background:rgba(34,211,238,.19); border-color:rgba(34,211,238,.55);
  color:#bdf0ff;
}
.stSelectbox div[data-baseweb="select"] > div,
.stTextInput input, .stNumberInput input {
  background:var(--ink-750) !important; border:1px solid var(--line) !important;
  border-radius:var(--r) !important; color:var(--text) !important;
  font-family:var(--mono) !important; font-size:.78rem !important;
}
.stSlider [data-baseweb="slider"] div[role="slider"] { background:var(--cyan); }
.stTabs [data-baseweb="tab-list"] { gap:2px; border-bottom:1px solid var(--line); }
.stTabs [data-baseweb="tab"] {
  background:transparent; border:0; border-radius:0; color:var(--muted);
  font-family:var(--mono); font-size:.68rem; letter-spacing:.11em;
  text-transform:uppercase; padding:.5rem .95rem;
}
.stTabs [aria-selected="true"] {
  color:var(--cyan); border-bottom:2px solid var(--cyan);
  background:rgba(34,211,238,.055);
}
[data-testid="stExpander"] {
  border:1px solid var(--line); border-radius:var(--r);
  background:rgba(17,27,46,.42);
}
[data-testid="stExpander"] summary { font-family:var(--mono);
  font-size:.7rem; letter-spacing:.1em; text-transform:uppercase;
  color:var(--muted); }

/* ---- GEoff conversation ------------------------------------------- */
.geoff-q {
  font-family:var(--mono); font-size:.76rem; color:var(--ice);
  border-left:2px solid var(--ice); padding:.42rem .8rem;
  background:rgba(125,211,252,.05); margin-bottom:.55rem;
}
.geoff-a { font-size:.9rem; line-height:1.68; color:var(--text);
  margin-bottom:.5rem; }
.geoff-reason {
  font-family:var(--mono); font-size:.6rem; color:var(--faint);
  letter-spacing:.05em; margin-bottom:.55rem;
}

/* ---- Material icon fallback ----------------------------------------
   Streamlit renders several of its own controls as Material symbol
   ligatures. Where the icon font cannot load, which is the offline and
   restricted case GEOFF is built for, the ligature name appears as literal
   text: the sidebar collapse control showed "keyboard_double_" across the
   top of every page. Hiding the glyph is the only fix available from here,
   since the control belongs to Streamlit. The controls remain usable; they
   simply lose a decorative icon GEOFF never wanted. */
span[data-testid="stIconMaterial"] {
  visibility: hidden !important; font-size: 0 !important;
  width: 0 !important; overflow: hidden !important;
}
[data-testid="stSidebarCollapseButton"],
[data-testid="stSidebarCollapsedControl"] { opacity: .5; }

/* ---- scrollbars ---------------------------------------------------- */
::-webkit-scrollbar { width:8px; height:8px; }
::-webkit-scrollbar-track { background:transparent; }
::-webkit-scrollbar-thumb { background:rgba(125,160,200,.19);
  border-radius:4px; }
::-webkit-scrollbar-thumb:hover { background:rgba(125,160,200,.34); }
</style>
"""


def inject() -> None:
    """Apply the stylesheet. Called once per page render."""
    import streamlit as st

    st.markdown(CSS, unsafe_allow_html=True)


def header(title: str, eyebrow: str = "", right: str = "") -> None:
    import streamlit as st

    st.markdown(
        f"<div class='geoff-head'>"
        f"<span class='eyebrow'>{eyebrow or gcfg.APP_NAME}</span>"
        f"<h1 style='margin:0'>{title}</h1>"
        f"<span class='sub'>{right}</span></div>",
        unsafe_allow_html=True,
    )


def chip(kind: str, text: str | None = None) -> str:
    label = text or EVIDENCE_CLASSES.get(kind, (kind.upper(), ""))[0]
    return f"<span class='chip {kind}'>{label}</span>"


def chips(*kinds: str) -> None:
    import streamlit as st

    st.markdown("".join(chip(k) for k in kinds), unsafe_allow_html=True)


def tile(label: str, value: Any, note: str = "", unit: str = "",
         tone: str = "") -> str:
    v = "not available" if value is None else value
    u = f"<small>{unit}</small>" if unit else ""
    n = f"<span class='n'>{note}</span>" if note else ""
    return (f"<div class='tile {tone}'><span class='k'>{label}</span>"
            f"<span class='v'>{v}{u}</span>{n}</div>")


def tiles(items: list[str]) -> None:
    import streamlit as st

    st.markdown(f"<div class='tiles'>{''.join(items)}</div>",
                unsafe_allow_html=True)


def panel(title: str, body_html: str, tone: str = "") -> None:
    import streamlit as st

    st.markdown(
        f"<div class='panel {tone}'><div class='panel-title'>{title}</div>"
        f"{body_html}</div>", unsafe_allow_html=True,
    )


def guide(*steps: str) -> None:
    """A short numbered "what to do here" block.

    Views accumulate panels over time, and a reader arriving at one for the
    first time has no way to know which control matters. Three numbered
    steps answer that faster than any amount of prose.
    """
    import streamlit as st

    body = "".join(
        f"<div style='margin:.15rem 0'><span class='step'>{i}</span>{s}</div>"
        for i, s in enumerate(steps, 1)
    )
    st.markdown(f"<div class='guide'>{body}</div>", unsafe_allow_html=True)


def mini(text: str) -> None:
    """One line of small muted explanation under a control or table."""
    import streamlit as st

    st.markdown(f"<p class='mini'>{text}</p>", unsafe_allow_html=True)


def caveat(text: str, hard: bool = False) -> None:
    import streamlit as st

    st.markdown(
        f"<div class='caveat{' hard' if hard else ''}'>{text}</div>",
        unsafe_allow_html=True,
    )


def caveats(items: list[str], title: str = "What this does not tell you") -> None:
    import streamlit as st

    if not items:
        return
    with st.expander(title):
        for c in items:
            if c:
                caveat(c)


def status_dot(state: str) -> str:
    cls = {"available": "ok", "auth_required": "warn", "rate_limited": "warn",
           "manual_only": "idle", "unreachable": "bad", "error": "bad",
           "unknown": "idle"}.get(state, "idle")
    return f"<span class='sdot {cls}'></span>"


def plotly_layout(height: int = 330, **kw) -> dict[str, Any]:
    """Shared Plotly styling, so every chart belongs to the same system."""
    base = {
        "height": height,
        "margin": dict(l=52, r=18, t=28, b=42),
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(14,23,38,.45)",
        "font": dict(family="JetBrains Mono, monospace", size=11,
                     color="#aebdd0"),
        "xaxis": dict(gridcolor="rgba(140,170,210,.10)", zeroline=False,
                      linecolor="rgba(140,170,210,.22)"),
        "yaxis": dict(gridcolor="rgba(140,170,210,.10)", zeroline=False,
                      linecolor="rgba(140,170,210,.22)"),
        "legend": dict(bgcolor="rgba(0,0,0,0)", font=dict(size=10),
                       orientation="h", yanchor="bottom", y=1.01),
        "hoverlabel": dict(bgcolor="#0b1220", bordercolor="rgba(150,200,255,.3)",
                           font=dict(family="JetBrains Mono, monospace",
                                     size=11, color="#dde6f2")),
    }
    base.update(kw)
    return base


SERIES_COLORS = ["#7dd3fc", "#fbbf24", "#c4b5fd", "#4ade80",
                 "#f87171", "#22d3ee", "#f0abfc", "#94a3b8"]
