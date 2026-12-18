"""Shared data contracts and provenance envelope for every Kangri Core result.

Every JSON result from any endpoint carries a ``contract`` block answering the
same six questions: where the numbers come from (source), when they were made
(timestamp), over what ground (coverage), whether they are observed, forecast
or simulated (epistemic class), which model version produced them, and what
assumptions / uncertainty accompany them.

The block is additive: legacy clients that ignore unknown keys keep working,
and both front ends read the same block so they describe the same numbers the
same way.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from . import CORE_VERSION, SCHEMA_ID, SCHEMA_VERSION

#: Epistemic class of a result. Never mix these in a label or a sentence.
SOURCES = {
    "forecast": "cached external forecast product, not an observation and not live",
    "dataset": "bundled static dataset or map record, not a live feed",
    "observed": "measured observation",
    "simulation": "model simulation",
    "model_fit": "statistics of the fitted surrogate over its design box, not weather",
    "model_internals": "live state of the fitted model at one setting (weights, trees, activations)",
    "registry": "engine metadata and fitted-model facts",
}

#: Plain-language assumptions attached to each result family. Keep in sync
#: with the honesty labels the two front ends display.
ASSUMPTIONS: dict[str, list[str]] = {
    "meta": [
        "The engine is loaded from the bundled artifacts/ directory; no network access at request time.",
        "Hubs are unverified OpenStreetMap records; no fire station and no Ski Patrol base are mapped.",
    ],
    "forecast": [
        "Cached Open-Meteo forecast snapshot, not live and not observed.",
        "Snowline is the forecast freezing level; snow is only shown where the forecast puts it.",
    ],
    "situation": [
        "Cached forecast as issued, with no what-if levers.",
        "ETAs are free-flow road-network simulations, not live traffic.",
        "Hospital ranking is a simulation, not medical advice; police posts are excluded from medical ranking.",
    ],
    "hubs": [
        "Unverified OpenStreetMap records: a marker means OSM records a feature there, not that it is open or staffed.",
    ],
    "terrain": [
        "Copernicus DEM downsampled for the overlay; elevation is terrain, not snow.",
    ],
    "outlook": [
        "Surrogate of full KangriNAV road-network runs for the cached forecast; not a weather forecast.",
        "Predictions are clipped to the range seen in training; the constant output head is never reported.",
    ],
    "simulate": [
        "Lying-snow depth is the user's what-if unless omitted, in which case the surrogate's fresh-snow prediction is used.",
        "ETAs are free-flow simulation; road delay is modelled, not live traffic.",
        "Chains and off-road access are hypothetical scenario levers; off-road uses OSM tracks only.",
        "Hospital ranking is a simulation only, not medical advice; police posts are excluded.",
    ],
    "surrogate": [
        "Boosted trees are the selected outlook model; the neural network (MLP) is a real second candidate, never the outlook model.",
    ],
    "stress": [
        "All statistics are computed over the fitted surrogate's design box around the supplied storm settings.",
        "These are model probabilities and fitted-tail statistics, not weather or climate probabilities, not observed data and not operational advice.",
        "Predictions are clipped to the range seen in training; the constant output head is excluded from every statistic.",
    ],
    "scenario": [
        "A scenario record stores the exact lever inputs and seed; the same record reproduces the same outputs.",
    ],
    "impact": [
        "Geographical outcomes are point simulations at the storm's predicted fresh snow, not per-place forecasts.",
    ],
}


class Provenance:
    """Immutable facts about the loaded engine used to stamp every result."""

    def __init__(
        self,
        model_version: str,
        artifact_generated_at_utc: str | None,
        forecast: dict[str, Any] | None,
        coverage: dict[str, Any] | None,
        model_facts: dict[str, Any] | None = None,
    ) -> None:
        self.model_version = model_version
        self.artifact_generated_at_utc = artifact_generated_at_utc
        self.forecast = forecast or {}
        self.coverage = coverage or {}
        self.model_facts = model_facts or {}

    def stamp(
        self,
        kind: str,
        *,
        source: str,
        coverage: dict[str, Any] | None = None,
        assumptions: list[str] | None = None,
        uncertainty: dict[str, Any] | None = None,
        cached: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The ``contract`` block attached to one result."""
        cov = dict(self.coverage)
        if coverage:
            cov.update(coverage)
        block: dict[str, Any] = {
            "schema": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "core_version": CORE_VERSION,
            "model_version": self.model_version,
            "kind": kind,
            "source": source,
            "source_label": SOURCES.get(source, source),
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "artifact_generated_at_utc": self.artifact_generated_at_utc,
            "coverage": cov,
            "assumptions": assumptions if assumptions is not None else ASSUMPTIONS.get(kind, []),
            "uncertainty": uncertainty,
            # The cache holds the research-surface truth; a citizen projection
            # re-stamps this field in KangriCore._for_audience.
            "audience": "research",
            "cached": bool(cached),
        }
        if self.forecast:
            block["forecast"] = {
                k: self.forecast.get(k)
                for k in ("provider", "label", "fingerprint", "is_stale", "period")
                if k in self.forecast
            }
        if self.model_facts:
            block["model"] = self.model_facts
        if extra:
            block.update(extra)
        return block

    def attach(
        self,
        payload: dict[str, Any],
        kind: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Return ``payload`` with its ``contract`` block added."""
        out = dict(payload)
        out["contract"] = self.stamp(kind, **kwargs)
        return out


def contract_catalog() -> dict[str, Any]:
    """Human- and machine-readable catalogue of the versioned API contracts."""
    from .registry import ENDPOINTS, MODULES

    return {
        "schema": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "core_version": CORE_VERSION,
        "envelope": {
            "field": "contract",
            "description": (
                "Every result carries this block. Clients must read source / kind and never "
                "present simulation or model_fit results as observations or forecasts. "
                "Kangri Core serves two audiences: citizen endpoints (KangriNAV) and research-only "
                "endpoints (KangriLAB and the twin's Snow Lab) listed under endpoints[].audience."
            ),
            "fields": {
                "schema": "contract schema id",
                "core_version": "release of Kangri Core",
                "model_version": "hash-derived id of the loaded model artifacts",
                "kind": "endpoint family",
                "source": "forecast | observed | simulation | model_fit | registry",
                "source_label": "plain-language reading of source",
                "generated_at_utc": "when this result was computed (UTC, ISO 8601)",
                "artifact_generated_at_utc": "when the bundled artifacts were built",
                "coverage": "geographical / domain coverage of the numbers",
                "assumptions": "honesty labels that travel with the result",
                "uncertainty": "model uncertainty where available (candidate spread, held-out scores)",
                "audience": "citizen | research — which surface produced this payload (research-only endpoints are gated)",
                "hypothetical": "on citizen simulation results: true when the request changed the forecast conditions (what-if depth or chains), false for the forecast as issued",
                "basis": "on citizen simulation results: forecast_as_issued | forecast_depth | surrogate_fresh_snow | user_what_if",
                "cached": "true when served from the core's response cache",
                "forecast": "provenance of the cached forecast snapshot used",
                "model": "selected family, candidates and held-out fit facts",
            },
        },
        "sources": SOURCES,
        "modules": MODULES,
        "endpoints": ENDPOINTS,
    }
