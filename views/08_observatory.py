"""Data Observatory: what GEOFF is connected to, and what it is not."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import geoff_config as gcfg
from geoff_ui import theme, state

theme.inject()
ctx, rep = state.get_context()
theme.header("Data Observatory", right="sources, status, provenance")

from geoff.sources.catalogue import (
    SOURCE_CATALOGUE as SOURCES, STATUS_MEANING, cached_probe_results,
    probe_all,
)

theme.guide(
    "Each row is a data source GEOFF knows about. <b>Status</b> is the "
    "result of a real HTTP request made when the page was built, with the "
    "code and time it took.",
    "Green means reachable, amber means it needs a key or manual step, red "
    "means it failed. <b>Re-test all sources</b> runs every probe again now.",
)

st.markdown(
    "<p>Every status here comes from an actual HTTP request to the service, "
    "with the response code and round-trip time recorded. GEOFF does not "
    "display a connection as working unless the connection has been "
    "tested.</p>", unsafe_allow_html=True,
)

probes = ctx.get("source_probes") or cached_probe_results()
c1, c2 = st.columns([1, 3])
with c1:
    if st.button("Re-test all sources"):
        with st.spinner("Probing every source"):
            probes = probe_all()
        st.cache_resource.clear()

if probes:
    counts: dict[str, int] = {}
    for p in probes.values():
        counts[p["status"]] = counts.get(p["status"], 0) + 1
    theme.tiles([
        theme.tile(k.replace("_", " "), v,
                   tone=("good" if k == "available" else
                         "amber" if k in ("auth_required", "rate_limited",
                                          "manual_only") else "warn"))
        for k, v in sorted(counts.items())
    ])

st.markdown("## Sources")
rows = []
for key, src in SOURCES.items():
    p = (probes or {}).get(key, {})
    rows.append({
        "": "",
        "source": src.name,
        "agency": src.agency,
        "status": p.get("status", "unknown"),
        "http": p.get("http_code"),
        "ms": (round(p["latency_ms"]) if p.get("latency_ms") is not None else None),
        # the probe record field is last_probe_utc; reading a key that
        # does not exist left this column blank on every row
        "tested_at": (p.get("last_probe_utc") or "")[:19],
        "resolution": src.spatial_resolution,
        "temporal": src.temporal_resolution,
        "licence": src.licence,
    })
df = pd.DataFrame(rows)
st.dataframe(df, width="stretch", hide_index=True)

st.markdown("### What each status means")
for k, v in STATUS_MEANING.items():
    st.markdown(
        f"{theme.status_dot(k)}<span style='font-family:var(--mono);"
        f"font-size:.72rem;color:var(--text-2)'>{k}</span>"
        f"<span style='font-size:.76rem;color:var(--faint)'> — {v}</span>",
        unsafe_allow_html=True,
    )

st.markdown("## Datasets in use")
used = []
for name, obj, label in [
    ("Terrain", ctx.get("terrain"), "Copernicus DEM GLO-30"),
    ("Infrastructure", ctx.get("infrastructure"), "OpenStreetMap"),
    ("Forecast", ctx.get("series"), "Open-Meteo forecast API"),
]:
    if obj is None:
        used.append({"dataset": name, "status": "NOT RETRIEVED",
                     "detail": "unavailable this session", "source": label})
        continue
    if name == "Terrain":
        s = obj.stats()
        detail = (f"{obj.shape[0]}x{obj.shape[1]} cells, "
                  f"{s['min_m']:.0f}–{s['max_m']:.0f} m")
    elif name == "Infrastructure":
        detail = f"{len(obj.features)} features via {obj.mirror_used}"
    else:
        detail = (f"{obj.n_hours} hours"
                  + (f", STALE {obj.cache_age_hours:.0f} h" if obj.is_stale
                     else ""))
    used.append({"dataset": name, "status": "in use", "detail": detail,
                 "source": label})
st.dataframe(pd.DataFrame(used), width="stretch", hide_index=True)

st.markdown("## Request budget")
st.markdown(
    "<p>GEOFF exhausted a provider's free daily quota during development, "
    "which left the application running on a day-old cache. It now counts "
    "its own requests and stops with headroom rather than discovering a "
    "limit by hitting it.</p>", unsafe_allow_html=True,
)
from geoff.sources import budget as _budget

bst = _budget.status()
theme.tiles([
    theme.tile(
        prov, f"{v['used_today']}/{v['daily_cap']}",
        note=f"today; {v['remaining_today']} left"
             + (f"; {v['provider_refusals']} refusals by the provider"
                if v["provider_refusals"] else ""),
        tone=("warn" if v["remaining_today"] == 0
              else "amber" if v["remaining_today"] < v["daily_cap"] * 0.2
              else "good"),
    )
    for prov, v in bst.items()
])

st.markdown("## Ground station observations")
try:
    from geoff.sources.stations import (
        observed_precipitation_gradient, valley_stations,
    )

    _sts = valley_stations()
except Exception as _exc:          # network or parse failure
    _sts = []
    theme.caveat(f"Station records could not be loaded: {_exc}", hard=True)

if _sts:
    theme.chips("observation")
    st.dataframe(pd.DataFrame([x.summary() for x in _sts]),
                 width="stretch", hide_index=True)
    grad = observed_precipitation_gradient(_sts)
    cd = grad.get("cross_divide")
    if cd:
        theme.tiles([
            theme.tile("Observed change", f"{cd['change_pct']:+.0f}", unit=" %",
                       note=f"over {cd['delta_m']} m of ascent"),
            theme.tile("Gradient", f"{cd['gradient_pct_per_km']:+.0f}",
                       unit=" %/km", note="across the Rohtang divide"),
        ])
        theme.caveat(cd["interpretation"])
    theme.caveat(f"<b>{grad['conclusion']}</b>")
    for l in grad.get("limitations", []):
        theme.caveat(l)
    for ex in grad.get("stations_excluded_thin_record", []):
        theme.caveat(
            f"<b>{ex['name'].strip()}</b> excluded from the gradient: "
            f"{ex['why']}."
        )

st.markdown("## Known gaps")
gaps = [
    ("Modern station observations", "Three GHCN stations sit in the study "
     "area and are freely downloadable: Manali at 2,039 m, Kothi at 2,438 m "
     "and Koksar at 3,204 m. Their records hold precipitation only and end "
     "in 1970, so they establish a climatology but cannot validate a "
     "present-day forecast, which is why the hindcast still compares model "
     "against model. GEOFF previously claimed no station was reachable at "
     "all; that was wrong and had never been checked."),
    ("Gridded population", "WorldPop's India raster is directly "
     "downloadable, but it is a national file and GEOFF has not yet "
     "windowed it to the study area. Until then GEOFF counts settlements "
     "rather than people, and only 3 of 132 settlements carry a population "
     "tag in OpenStreetMap."),
    ("Visitor occupancy", "No source gives visitor numbers for Manali, so "
     "residents and visitors cannot be separated as the brief asks. "
     "Accommodation counts show where visitors concentrate, not how many."),
    ("Snowpack stratigraphy", "No layer structure or weak-layer data exists "
     "for this area in any reachable source, so avalanche danger cannot be "
     "forecast; only terrain susceptibility can be indexed."),
    ("Road clearance and ploughing", "The Border Roads Organisation's "
     "actual closure criteria and clearance rates are not published in a "
     "retrievable form. GEOFF's thresholds are stated planning assumptions."),
    ("Orographic precipitation gradient", "Now partly answered by the "
     "station records above. Across the Rohtang divide winter precipitation "
     "FALLS by about 16%, roughly -21% per kilometre, so GEOFF applying no "
     "enhancement is better supported than a positive one would be, and a "
     "positive enhancement would be wrong in the wrong direction north of "
     "the pass. What is still missing is a within-valley gradient south of "
     "Rohtang: the Manali station has too few complete winter months to "
     "anchor the low end."),
    ("ISRO imagery", "Bhoonidhi answered with HTTP 401, confirming the "
     "service exists but needs credentials and NRSC enablement. Bhuvan and "
     "MOSDAC did not respond. Indian EO data is therefore catalogued but "
     "not in use."),
]
for title, text in gaps:
    theme.caveat(f"<b>{title}.</b> {text}")

st.markdown("## Limitations GEOFF records about itself")
lim = sum((list(s.limitations) for s in SOURCES.values()), [])
with st.expander(f"All {len(lim)} recorded source limitations"):
    for key, src in SOURCES.items():
        if src.limitations:
            st.markdown(f"**{src.name}**")
            for l in src.limitations:
                st.markdown(f"- {l}")
