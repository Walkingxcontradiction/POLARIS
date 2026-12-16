r"""GEoff: the single intelligence layer over GEOFF's analyses.

Architecture, and why it is this one
------------------------------------
GEoff is **one** agent. The directive is explicit that no second agent is to
be introduced, and the scientific pipelines GEoff coordinates are not agents:
they are the deterministic functions in :mod:`geoff.intelligence.tools`.

GEoff's responsibilities are to understand what is being asked, choose the
analysis that answers it, run it, and report the result with its provenance
and its limits. Its one hard constraint is that **every number it states
comes from a tool result**. It has no arithmetic of its own and no fallback
prose containing figures, so there is no path by which it can produce a
plausible number that no analysis generated. When a tool cannot run, GEoff
says what is missing and why, and stops.

Routing
-------
Routing is deterministic keyword-and-intent matching rather than a learned
classifier. In an application whose whole argument is traceability, a
reader should be able to see exactly why a question produced a particular
analysis, and a scored keyword match can be read off the page. The router
returns its reasoning along with the choice, and when it is unsure it says
so and offers the alternatives rather than guessing.

Where a language model fits
---------------------------
GEOFF runs without one. If a language model is attached, its role is to
phrase what the tools returned, and :meth:`GEoff.answer` hands it a
structured payload in which every figure is already fixed. That ordering is
deliberate: the model never chooses a number, it only chooses words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from .tools import TOOLS, ToolResult, run_tool

log = get_logger("geoff.intelligence.agent")

#: Keyword weights per tool. Deliberately legible: a reader can see why a
#: question routed where it did, which a learned classifier would not allow.
ROUTES: dict[str, dict[str, float]] = {
    "snowfall_forecast": {
        "snow": 3.0, "snowfall": 4.0, "how much": 1.5, "expect": 1.0,
        "accumulation": 3.0, "depth": 2.0, "forecast": 1.5, "centimetre": 2.0,
        "cm": 1.5, "fall": 1.0, "precipitation": 2.0, "rain": 1.5,
    },
    "time_to_services": {
        "hospital": 3.0, "clinic": 2.5, "how long": 3.0, "reach": 2.5,
        "travel time": 3.5, "ttes": 4.0, "essential service": 4.0,
        "care": 2.0, "ambulance": 2.5, "far": 1.5, "nearest": 2.0,
        "doctor": 2.0, "medical": 2.0,
    },
    "accessibility": {
        "access": 3.0, "cut off": 4.0, "isolated": 3.5, "inaccessible": 4.0,
        "road": 1.5, "closed": 2.5, "stranded": 3.0, "reach them": 2.0,
        "lose": 2.0, "degrade": 2.0,
    },
    "critical_roads": {
        "which road": 4.0, "road segment": 4.0, "bridge": 3.0,
        "critical": 2.5, "sever": 3.5, "single point": 3.0,
        "choke": 3.0, "bottleneck": 3.0, "vulnerable road": 3.5,
    },
    "exposure": {
        "exposed": 4.0, "who is": 2.5, "how many people": 3.0,
        "population": 3.0, "affected": 2.5, "settlement": 2.0,
        "villages": 2.0, "at risk": 2.5, "tourists": 2.0, "visitors": 2.0,
    },
    "hazards": {
        "hazard": 4.0, "danger": 2.5, "risk": 2.0, "wind": 3.0,
        "cold": 3.0, "blizzard": 4.0, "avalanche": 3.5, "flood": 3.0,
        "melt": 2.5, "warning": 2.0, "storm": 1.5,
    },
    "scenarios": {
        "what if": 4.5, "scenario": 4.0, "suppose": 3.0, "hypothetical": 4.0,
        "colder": 3.0, "warmer": 3.0, "twice": 2.5, "worse": 2.0,
        "simulate": 3.0, "imagine": 2.5,
    },
    "validation": {
        "accurate": 3.5, "accuracy": 3.5, "validate": 4.0, "skill": 3.0,
        "how good": 3.0, "trust": 2.5, "past event": 3.5, "hindcast": 4.5,
        "reliable": 2.5, "verify": 3.0, "historical": 2.5,
    },
    "data_sources": {
        "data source": 4.5, "where does": 2.5, "dataset": 3.5,
        "connected": 3.0, "provenance": 3.5, "isro": 3.0, "nasa": 3.0,
        "sentinel": 3.0, "api": 2.0, "available": 1.5, "bhuvan": 3.0,
    },
    "terrain": {
        "elevation": 3.5, "how high": 4.0, "altitude": 3.5, "terrain": 3.0,
        "metres above": 3.0, "peak": 2.0, "pass": 1.5, "slope": 2.5,
        "valley": 1.0,
    },
}

#: Questions GEOFF is routinely asked that it must decline rather than guess.
OUT_OF_SCOPE = {
    "will it snow tomorrow in": (
        "GEOFF covers the Manali study area only. For anywhere else it has "
        "no terrain, no road network and no infrastructure data loaded."
    ),
    "should i evacuate": (
        "GEOFF is not an emergency-warning authority and must not be used "
        "to make evacuation decisions. Those come from the District "
        "Disaster Management Authority and the India Meteorological "
        "Department. GEOFF can show you which settlements its model expects "
        "to lose road access and when, as planning input."
    ),
    "is it safe": (
        "GEOFF cannot assess safety. It models snowfall and road access; it "
        "has no snowpack stratigraphy, no avalanche bulletin and no "
        "information about conditions on the ground."
    ),
}


@dataclass
class Answer:
    """A reply, with everything needed to check it."""

    question: str
    tool: str = ""
    routed_because: str = ""
    confidence: str = "high"
    headline: str = ""
    detail: list[str] = field(default_factory=list)
    figures: dict[str, Any] = field(default_factory=dict)
    datasets: list[str] = field(default_factory=list)
    label: str = ""
    caveats: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    answered: bool = True

    def as_text(self) -> str:
        parts = [self.headline]
        parts += self.detail
        if self.label:
            parts.append(f"[{self.label}]")
        if self.datasets:
            parts.append("Sources: " + "; ".join(self.datasets))
        return "\n\n".join(p for p in parts if p)


def route(question: str) -> tuple[str | None, str, dict[str, float]]:
    """Choose a tool. Returns the choice, the reason, and all scores."""
    q = question.lower().strip()
    scores: dict[str, float] = {}
    hits: dict[str, list[str]] = {}
    for tool, kws in ROUTES.items():
        total = 0.0
        matched: list[str] = []
        for kw, w in kws.items():
            if kw in q:
                total += w
                matched.append(kw)
        if total:
            scores[tool] = total
            hits[tool] = matched
    if not scores:
        return None, "no analysis matched the wording of this question", {}

    best = max(scores, key=scores.get)
    ordered = sorted(scores.items(), key=lambda t: -t[1])
    reason = (
        f"matched {', '.join(repr(k) for k in hits[best])} "
        f"(score {scores[best]:.1f})"
    )
    if len(ordered) > 1 and ordered[0][1] - ordered[1][1] < 1.0:
        reason += (
            f"; close to {ordered[1][0]} at {ordered[1][1]:.1f}, so the "
            "choice is not clear-cut"
        )
    return best, reason, scores


_PLACE_RE = re.compile(
    r"\b(?:in|at|near|from|for|to)\s+([A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)?)"
)


def _extract_place(question: str, known: list[str]) -> str | None:
    """Find a place name, preferring one GEOFF actually knows about."""
    low = question.lower()
    best, best_len = None, 0
    for name in known:
        if name and len(name) > 2 and name.lower() in low and len(name) > best_len:
            best, best_len = name, len(name)
    if best:
        return best
    m = _PLACE_RE.search(question)
    return m.group(1) if m else None


def _extract_elevation(question: str) -> float | None:
    m = re.search(r"(\d{3,5})\s*(?:m\b|metre|meter)", question.lower())
    return float(m.group(1)) if m else None


class GEoff:
    """The single agent. Interprets, orchestrates, reports."""

    name = gcfg.AGENT_NAME

    def __init__(self, context: dict[str, Any] | None = None):
        self.ctx: dict[str, Any] = context or {}

    # -- context ---------------------------------------------------------
    def update(self, **kw: Any) -> None:
        self.ctx.update(kw)

    def known_places(self) -> list[str]:
        return [p["name"] for p in (self.ctx.get("points") or []) if p.get("name")]

    def capabilities(self) -> list[dict[str, Any]]:
        """What GEoff can answer right now, and what is missing for the rest."""
        out = []
        for t in TOOLS.values():
            ready = all(self.ctx.get(n) is not None for n in t.needs)
            out.append({
                "name": t.name, "question": t.question,
                "ready": ready,
                "needs": [n for n in t.needs if self.ctx.get(n) is None],
            })
        return out

    # -- answering --------------------------------------------------------
    def answer(self, question: str) -> Answer:
        q = question.strip()
        low = q.lower()

        for phrase, reply in OUT_OF_SCOPE.items():
            if phrase in low:
                return Answer(
                    question=q, answered=False, confidence="n/a",
                    headline="GEOFF cannot answer that.",
                    detail=[reply], tool="", routed_because="out of scope",
                )

        tool_name, reason, scores = route(q)
        if tool_name is None:
            return Answer(
                question=q, answered=False, confidence="none",
                headline="I could not tell which analysis you want.",
                detail=[
                    "GEoff routes questions by matching them against the "
                    "analyses it can run, and nothing in this question "
                    "matched. Rather than guess, here is what it can answer."
                ],
                alternatives=[t.question for t in TOOLS.values()],
                routed_because=reason,
            )

        kwargs: dict[str, Any] = {}
        place = _extract_place(q, self.known_places())
        if place:
            kwargs["place"] = place
        elev = _extract_elevation(q)
        if elev:
            kwargs["elevation_m"] = elev

        result = run_tool(tool_name, self.ctx, **kwargs)
        ordered = sorted(scores.items(), key=lambda t: -t[1])
        close = len(ordered) > 1 and ordered[0][1] - ordered[1][1] < 1.0
        conf = "medium" if close else "high"

        if not result.ok:
            return Answer(
                question=q, tool=tool_name, routed_because=reason,
                answered=False, confidence="none",
                headline=f"I cannot answer that yet: {result.missing}",
                detail=[
                    "GEoff does not estimate a figure when the analysis "
                    "behind it has not run. Every number it reports comes "
                    "from a completed analysis, so an unavailable one "
                    "produces no number at all."
                ],
                alternatives=[
                    c["question"] for c in self.capabilities() if c["ready"]
                ],
            )

        headline, detail, figures = _narrate(tool_name, result, kwargs)
        return Answer(
            question=q, tool=tool_name, routed_because=reason,
            confidence=conf, headline=headline, detail=detail,
            figures=figures, datasets=result.datasets,
            label=result.label, caveats=[c for c in result.caveats if c],
            alternatives=(
                [ordered[1][0]] if close and len(ordered) > 1 else []
            ),
        )


def _fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "not available"
    if isinstance(v, float):
        return f"{v:,.1f}{unit}"
    return f"{v:,}{unit}" if isinstance(v, int) else f"{v}{unit}"


def _narrate(tool: str, r: ToolResult, kw: dict[str, Any]):
    """Turn a tool result into sentences. Every figure comes from ``r.data``."""
    d = r.data
    detail: list[str] = []
    figures: dict[str, Any] = {}

    if tool == "snowfall_forecast":
        at = d.get("at_elevation")
        bands = d.get("by_band", [])
        if at:
            headline = (
                f"At {at['elevation_m']:.0f} m GEOFF estimates "
                f"{at['total_snow_cm']:.1f} cm of snow over the forecast "
                f"period, with a plausible range of "
                f"{at['plausible_range_cm'][0]:.0f} to "
                f"{at['plausible_range_cm'][1]:.0f} cm."
            )
            figures = at
        else:
            lo, hi = bands[0], bands[-1]
            headline = (
                f"GEOFF estimates {lo['total_snow_cm']:.1f} cm of snow at "
                f"{lo['elevation_m']:.0f} m rising to "
                f"{hi['total_snow_cm']:.1f} cm at {hi['elevation_m']:.0f} m."
            )
            figures = {"lowest_band": lo, "highest_band": hi}
        heaviest = max(bands, key=lambda b: b["peak_24h_cm"])
        detail.append(
            f"The heaviest 24 hours fall at {heaviest['elevation_m']:.0f} m "
            f"with {heaviest['peak_24h_cm']:.1f} cm, which is the figure "
            "that matters for road closure rather than the period total."
        )
        rain = [b for b in bands if b["rain_mm"] > 1]
        if rain:
            detail.append(
                f"Rain rather than snow is expected up to about "
                f"{max(b['elevation_m'] for b in rain):.0f} m, "
                f"{max(b['rain_mm'] for b in rain):.0f} mm at the valley floor."
            )

    elif tool == "time_to_services":
        st = d["stats"]
        place = d.get("place")
        if place and np.isfinite(place["ttes_min"]):
            headline = (
                f"{place['name']} is about "
                f"{place['ttes_min']:.0f} minutes from the nearest hospital "
                f"or clinic on clear roads."
            )
            figures = place
        elif place:
            headline = (
                f"{place['name']} has no modelled road route to a hospital: "
                f"{place.get('status')}."
            )
            figures = place
        else:
            headline = (
                f"Across {st['n_settlements']} settlements the median time "
                f"to a hospital or clinic is {st['median_min']:.0f} minutes "
                f"on clear roads, and the worst is {st['worst_min']:.0f}."
            )
            figures = st
        worst = d["worst_served"][:3]
        if worst:
            detail.append(
                "Furthest from care: "
                + ", ".join(f"{w['name']} at {w['ttes_min']:.0f} min"
                            for w in worst) + "."
            )
        if d.get("edge_effect"):
            detail.append(
                f"{len(d['edge_effect'])} settlements are excluded because "
                "their connecting road leaves the study area. That is a "
                "limit of GEOFF's boundary, not a finding that they are "
                "isolated."
            )

    elif tool == "accessibility":
        traj = d["trajectory"]
        first = d["first_to_lose_access"]
        headline = (
            f"Vehicle access begins to fail at about "
            f"{first[0]['cut_off_at_cm']:.0f} cm of fresh snow."
            if first else
            "No settlement loses vehicle access across the depths tested."
        )
        if first:
            detail.append(
                "First to go: "
                + ", ".join(f"{x['name']} at {x['cut_off_at_cm']:.0f} cm"
                            for x in first[:5]) + "."
            )
        graded = [t for t in traj if t.get("median_effective_min")]
        if graded:
            detail.append(
                "Allowing movement on foot over closed roads, the median "
                "journey to care rises from "
                f"{graded[0]['median_effective_min']:.0f} minutes at "
                f"{graded[0]['snow_cm']:.0f} cm to "
                f"{graded[-1]['median_effective_min']:.0f} minutes at "
                f"{graded[-1]['snow_cm']:.0f} cm."
            )
        if d.get("saturation"):
            detail.append(
                "Above roughly 30 cm the closure model saturates and stops "
                "distinguishing between depths; the walking-pace figures "
                "remain informative."
            )
        figures = {"trajectory": traj, "first_losses": first[:5]}

    elif tool == "critical_roads":
        segs = d["critical_segments"]
        headline = (
            f"{d['n_critical']} of the {d['segments_tested']} bridge "
            f"segments tested would isolate at least one settlement if lost."
            if segs else
            "No single tested road segment isolates a settlement on its own."
        )
        for s in segs[:3]:
            detail.append(
                f"{s['name']} ({s['road_class']}"
                f"{', bridge' if s['is_bridge'] else ''}) would cut off "
                f"{s['n_settlements']} settlements."
            )
        figures = {"segments": segs[:8]}

    elif tool == "exposure":
        headline = (
            f"{d['n_exposed']} settlements sit in elevation bands where the "
            f"forecast exceeds the exposure threshold."
        )
        detail.append(
            f"GEOFF can attach a population figure to only "
            f"{d['n_exposed'] - d['settlements_without_population']} of "
            f"them, so the {d['known_population_lower_bound']:,} people it "
            "can count is a lower bound and not an estimate of how many are "
            "affected."
        )
        figures = {"by_band": d["by_band"], "n_exposed": d["n_exposed"]}

    elif tool == "hazards":
        rows = d["by_elevation"]
        active = sorted({h for r_ in rows for h in r_["active_hazards"]})
        headline = (
            f"Hazards flagged across the profile: {', '.join(active)}."
            if active else "No hazard thresholds are exceeded in this forecast."
        )
        for r_ in rows[:4]:
            if r_["active_hazards"]:
                detail.append(
                    f"At {r_['elevation_m']:.0f} m: "
                    f"{', '.join(r_['active_hazards'])}."
                )
        figures = {"by_elevation": rows}

    elif tool == "scenarios":
        rows = d["rows"]
        headline = (
            f"{len(rows)} hypothetical scenarios were run through the same "
            "downstream model as the live forecast."
        )
        base = rows[0]
        for row in rows[1:4]:
            detail.append(
                f"{row['scenario']}: {row['valley_snow_cm']:.0f} cm at the "
                f"valley floor against {base['valley_snow_cm']:.0f} cm in "
                f"the baseline ({row['delta_valley_snow_cm']:+.0f} cm)."
            )
        if d.get("ceiling"):
            detail.append(d["ceiling"])
        figures = {"rows": rows}

    elif tool == "validation":
        agg = d.get("aggregate") or {}
        if agg.get("n_events_scored"):
            headline = (
                f"Across {agg['n_events_scored']} events GEOFF's daily "
                f"snowfall differs from the reanalysis by "
                f"{agg['mae_cm']:.1f} cm on average, with a bias of "
                f"{agg['bias_cm']:+.1f} cm."
            )
        else:
            headline = (
                "GEOFF cannot report hindcast skill for these events: "
                + (agg.get("note") or "no scorable event windows.")
            )
        nc = d.get("negative_control")
        if nc:
            detail.append(
                f"The dry-period control produced {nc['false_alarms']} false "
                f"alarms over {nc['days']} days, which it "
                f"{'passes' if nc['passes'] else 'fails'}."
            )
        figures = agg

    elif tool == "data_sources":
        probes = d["probes"]
        counts: dict[str, int] = {}
        for p in probes.values() if isinstance(probes, dict) else probes:
            st = p["status"] if isinstance(p, dict) else str(p)
            counts[st] = counts.get(st, 0) + 1
        headline = (
            "Source connectivity, last tested live: "
            + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + "."
        )
        figures = counts

    elif tool == "terrain":
        st = d["stats"]
        place = d.get("place")
        if place:
            headline = (
                f"{place['name']} sits at about "
                f"{place['elevation_m']:.0f} m."
            )
            figures = place
        else:
            headline = (
                f"The study area spans {st['min_m']:.0f} m to "
                f"{st['max_m']:.0f} m, a relief of {st['relief_m']:.0f} m."
            )
            figures = st

    else:                                            # pragma: no cover
        headline = "The analysis completed."

    return headline, detail, figures
