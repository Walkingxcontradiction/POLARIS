"""Audience policy: who may call which Kangri Core surface.

Kangri Core serves two audiences, and the boundary is enforced here rather
than left to a front-end convention:

* **citizen** — KangriNAV (residents, travellers). Reads the forecast, the
  forecast-as-issued situation, point simulations and the public metadata.
  It never receives research controls and cannot post hypothetical storms.
* **research** — KangriLAB (researchers, emergency planners) and the twin
  dashboard's Snow Lab. May post hypothetical storms, run the stress bench,
  inspect model internals and evaluation, record and compare scenarios, and
  read the reference-place impact of a designed storm.

How the audience is established
-------------------------------
Browsers always send ``Origin`` on cross-origin requests. A request is treated
as **research** only when the caller claims it with ``X-Kangri-Audience:
research`` *and* its origin (when one is present) is a known research front
end or a local development origin. Every other caller — including the citizen
app, an unknown website, or a request with no audience header — gets the
**citizen** surface. ``/v1/contracts`` lists the audience of every endpoint.

This is an application boundary, not a secret: a static front end cannot keep
a key, so the gate is honest about being routing discipline plus contract
separation. A determined caller can still spoof a header; what it guarantees is
that the citizen app has no path to research controls and that the two apps
receive appropriately shaped payloads from the same engine.
"""
from __future__ import annotations

import os

#: Origins allowed to identify as the research interface.
DEFAULT_RESEARCH_ORIGINS = (
    "https://kangrilab.vercel.app",
    "https://kangrinav-twin.vercel.app",
    "https://geoff-dashboard.vercel.app",
)
#: Origins that are always the citizen surface, even if they claim otherwise.
CITIZEN_ORIGINS = (
    "https://kangrinav.vercel.app",
    "https://kangrinav-app.vercel.app",
)

AUDIENCE_HEADER = "X-Kangri-Audience"
RESEARCH = "research"
CITIZEN = "citizen"


def research_origins() -> set[str]:
    raw = os.environ.get("KANGRI_RESEARCH_ORIGINS")
    if raw:
        return {o.strip().lower().rstrip("/") for o in raw.split(",") if o.strip()}
    return set(DEFAULT_RESEARCH_ORIGINS)


def _is_local(origin: str) -> bool:
    return origin.startswith(("http://localhost:", "http://127.0.0.1:", "http://[::1]:", "http://localhost", "http://127.0.0.1"))


def resolve_audience(headers: dict[str, str] | Any) -> str:
    """Return ``"research"`` or ``"citizen"`` for one request's headers."""
    get = headers.get if hasattr(headers, "get") else (lambda k, d=None: None)
    claimed = str(get(AUDIENCE_HEADER) or get(AUDIENCE_HEADER.lower()) or "").strip().lower()
    origin = str(get("origin") or get("Origin") or "").strip().lower().rstrip("/")
    # A citizen origin never gets the research surface, whatever it claims.
    if origin and origin in CITIZEN_ORIGINS:
        return CITIZEN
    if claimed != RESEARCH:
        return CITIZEN
    # No Origin: CLI, tests, server-to-server. The header is the only signal.
    if not origin:
        return RESEARCH
    if origin in research_origins() or _is_local(origin):
        return RESEARCH
    return CITIZEN


#: Keys that are research controls or research read-outs. A citizen payload is
#: a projection of the research payload with these removed, so the two apps see
#: the same science without NAV ever receiving LAB's levers or diagnostics.
RESEARCH_ONLY_KEYS = frozenset({
    "storm_params",
    "params",
    "candidates",
    "candidate_predictions",
    "candidate_spread",
    "sobol",
    "prcc",
    "gev",
    "fragility",
    "matrix",
    "reliability",
    "features",
    "param_specs",
    "surrogate",
    "comparison",
    "design_point",
    "band",
    "box",
})


def citizen_project(obj: Any) -> Any:
    """Recursively drop research-only keys from a payload for the citizen surface."""
    if isinstance(obj, dict):
        return {k: citizen_project(v) for k, v in obj.items() if k not in RESEARCH_ONLY_KEYS}
    if isinstance(obj, list):
        return [citizen_project(v) for v in obj]
    return obj
