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
import uuid
from typing import Any

from . import CORE_VERSION, SCHEMA_ID, SCHEMA_VERSION

#: Epistemic class of a result. Never mix these in a label or a sentence.
SOURCES = {
    "forecast": (
        "external forecast product (model output), fetched live from Open-Meteo when reachable "
        "and otherwise a clearly labelled cached snapshot; never an observation"
    ),
    "observation": "real weather-station observation (regional METAR cross-check, not at Gulmarg)",
    "dataset": "bundled or OpenStreetMap map record, checked against OSM (community data, not an official register)",
    "simulation": "model simulation",
    "model_fit": "statistics of the fitted surrogate over its design box, not weather",
    "model_internals": "live state of the fitted model at one setting (weights, trees, activations)",
    "registry": "engine metadata and fitted-model facts",
}

#: Plain-language assumptions attached to each result family. Keep in sync
#: with the honesty labels the two front ends display.
ASSUMPTIONS: dict[str, list[str]] = {
    "meta": [
        "The engine loads bundled artifacts; the weather is fetched live from Open-Meteo when reachable and falls back to the bundled snapshot (labelled).",
        "Hubs are OpenStreetMap community records checked against OSM; Mapped Ski Patrol and fire-station records are listed separately and are not in the routing model.",
    ],
    "forecast": [
        "Live Open-Meteo forecast when reachable, otherwise the bundled snapshot (labelled source and live_error). A forecast (model output), not an observation.",
        "Snow depth is modelled by the forecast provider, not measured at Gulmarg.",
        "The observation cross-check is a real METAR from Srinagar airport (1,655 m), a regional check only, not Gulmarg.",
        "snowline_m is the forecast freezing level; snow_level_m sits 300 m below it (melting-layer rule of thumb, not fitted). Snow is only shown where the forecast puts it.",
        "data_status classifies each input as LIVE, RECENT, CACHED, STALE, SIMULATED, UNVERIFIED or UNAVAILABLE; a snapshot more than 24 h old or outside its window is STALE.",
    ],
    "situation": [
        "Current forecast as issued (live Open-Meteo when reachable, else the labelled cached snapshot), with no what-if levers.",
        "ETAs are free-flow road-network simulations, not live traffic.",
        "Hospital ranking is a simulation, not medical advice; police posts are excluded from medical ranking.",
    ],
    "hubs": [
        "OpenStreetMap community records checked against live OSM: a present record means OSM has the feature, not that it is open, staffed or equipped.",
        "Mapped Ski Patrol / fire / ambulance records are informational and are not in the routing model or the hospital ranking.",
    ],
    "terrain": [
        "Copernicus DEM downsampled for the overlay; elevation is terrain, not snow.",
    ],
    "outlook": [
        "Valley-wide outlook from the full road-network model: forecast physics at the lever settings, then multi-source Dijkstra from mapped health facilities over the drivable graph to mapped settlements.",
        "The fitted surrogate (boosted trees, 131 training runs) is reported beside it as an emulator comparison and is the labelled fallback if the road-network run is unavailable.",
        "Not a weather forecast, not observed road conditions, and ETAs are free-flow simulation.",
    ],
    "simulate": [
        "Lying-snow depth is the user's what-if unless omitted, in which case fresh snow from the full road-network valley outlook is used (surrogate fallback only if labelled so).",
        "ETAs are free-flow simulation; road delay is modelled, not live traffic.",
        "Chains and off-road access are hypothetical scenario levers; off-road uses OSM tracks only.",
        "Hospital ranking is a simulation only, not medical advice; police posts are excluded.",
    ],
    "surrogate": [
        "Boosted trees are the selected surrogate; the neural network (MLP) is a real second candidate on the same 131 runs, never the surrogate.",
        "The surrogate is an emulator of full road-network runs: /v1/outlook reports the full road-network run as primary and the surrogate as a comparison.",
    ],
    "validation": [
        "Cross-validation scores measure the surrogate's fidelity to the full road-network model over its 131-run design box; they are not forecast skill and not validation against observations.",
        "No independent Gulmarg observation series is bundled; the report says so explicitly and lists what would close the gap.",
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
        "Geographical outcomes are point simulations at the storm's fresh snow from the full road-network valley outlook, not per-place forecasts.",
        "A labelled surrogate fallback is reported if the road-network run is unavailable.",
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
        mode: str | None = None,
        inputs_key: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The ``contract`` block attached to one result."""
        cov = dict(self.coverage)
        if coverage:
            cov.update(coverage)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        block: dict[str, Any] = {
            "schema": SCHEMA_ID,
            "schema_version": SCHEMA_VERSION,
            "core_version": CORE_VERSION,
            "model_version": self.model_version,
            "kind": kind,
            "source": source,
            "source_label": SOURCES.get(source, source),
            "generated_at_utc": now,
            "artifact_generated_at_utc": self.artifact_generated_at_utc,
            "coverage": cov,
            "assumptions": assumptions if assumptions is not None else ASSUMPTIONS.get(kind, []),
            "uncertainty": uncertainty,
            # The cache holds the research-surface truth; a citizen projection
            # re-stamps this field in KangriCore._for_audience.
            "audience": "research",
            "cached": bool(cached),
            # Explicit execution metadata: whether this response was computed for
            # this request, served from a cache, and under which mode.
            "execution": {
                "execution_id": uuid.uuid4().hex,
                "status": "ok",
                "mode": mode or kind,
                "computed": True,
                "cached": bool(cached),
                "model_version": self.model_version,
                "inputs_key": inputs_key,
                "computed_at_utc": now,
                "elapsed_ms": None,
            },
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
                "basis": "on citizen simulation results: forecast_as_issued | forecast_depth | road_network_fresh_snow | surrogate_fresh_snow | user_what_if",
                "cached": "true when served from the core's response cache",
                "execution": (
                    "explicit execution metadata: execution_id, status, mode, computed (true when computed "
                    "for the request, false on a cache hit or stored-record read), cached, model_version, "
                    "inputs_key (hash of the canonical request), computed_at_utc, elapsed_ms"
                ),
                "forecast": "provenance of the cached forecast snapshot used",
                "model": "selected family, candidates and held-out fit facts",
            },
        },
        "sources": SOURCES,
        "modules": MODULES,
        "endpoints": ENDPOINTS,
    }
