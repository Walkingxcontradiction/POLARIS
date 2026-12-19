"""Data freshness and provenance status, one vocabulary for every surface.

Every external or derived input that reaches a screen is classified with one of
these statuses, never a blanket "live" for a whole dashboard:

LIVE         fetched from the provider for this request window and current
RECENT       real data, fetched or observed recently but not this minute
CACHED       a stored copy that is still inside its validity window
STALE        a stored or old copy that is past its validity window
SIMULATED    produced by KangriNAV's own model (routes, closures, ETAs)
UNVERIFIED   a record whose real-world state is not known (e.g. OSM facility)
UNAVAILABLE  the source could not be reached or does not exist

The thresholds below are deliberately conservative: a forecast more than a day
old is treated as stale for "right now" purposes even if its window still
covers the present hour, because forecast skill falls quickly with lead time.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

LIVE = "LIVE"
RECENT = "RECENT"
CACHED = "CACHED"
STALE = "STALE"
SIMULATED = "SIMULATED"
UNVERIFIED = "UNVERIFIED"
UNAVAILABLE = "UNAVAILABLE"
STATUSES = (LIVE, RECENT, CACHED, STALE, SIMULATED, UNVERIFIED, UNAVAILABLE)

#: A snapshot forecast older than this is STALE for "current conditions".
SNAPSHOT_MAX_AGE_H = 24.0
#: A METAR older than these is RECENT / STALE (routine METARs are hourly or half-hourly).
OBS_LIVE_MAX_MIN = 90.0
OBS_RECENT_MAX_MIN = 6 * 60.0


def parse_utc(value: Any) -> dt.datetime | None:
    """Parse ISO-8601 (with or without zone, 'Z' allowed) or epoch seconds as UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def age_minutes(value: Any, now: dt.datetime | None = None) -> float | None:
    d = parse_utc(value)
    if d is None:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    return round((now - d).total_seconds() / 60.0, 1)


def forecast_status(
    *,
    source: str,
    retrieved_at_utc: Any,
    window_start: Any,
    window_end: Any,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Freshness of the forecast that is being shown as 'now'."""
    now = now or dt.datetime.now(dt.timezone.utc)
    age = age_minutes(retrieved_at_utc, now)
    start, end = parse_utc(window_start), parse_utc(window_end)
    in_window = bool(start and end and start <= now <= end + dt.timedelta(hours=1))
    reasons: list[str] = []
    if source == "live":
        status = LIVE if in_window else STALE
        if not in_window:
            reasons.append("the live series does not cover the present hour")
    else:
        status = CACHED
        if not in_window:
            status = STALE
            reasons.append("the present hour is outside the bundled snapshot's forecast window")
        if age is None:
            status = STALE
            reasons.append("the snapshot has no retrieval time")
        elif age > SNAPSHOT_MAX_AGE_H * 60.0:
            status = STALE
            reasons.append(f"the snapshot was fetched {age / 60.0:.0f} h ago (limit {SNAPSHOT_MAX_AGE_H:.0f} h)")
    return {
        "status": status,
        "epistemic": "forecast",
        "retrieved_at_utc": retrieved_at_utc,
        "age_minutes": age,
        "window": [window_start, window_end],
        "now_in_window": in_window,
        "reasons": reasons,
    }


def observation_status(obs: dict[str, Any] | None, error: str | None = None,
                       now: dt.datetime | None = None) -> dict[str, Any]:
    if not obs:
        return {"status": UNAVAILABLE, "epistemic": "observation", "reasons": [error or "no observation fetched"]}
    age = age_minutes(obs.get("observed_at_utc"), now)
    if age is None:
        status, reasons = STALE, ["observation has no valid time"]
    elif age <= OBS_LIVE_MAX_MIN:
        status, reasons = LIVE, []
    elif age <= OBS_RECENT_MAX_MIN:
        status, reasons = RECENT, [f"observed {age:.0f} min ago"]
    else:
        status, reasons = STALE, [f"observed {age / 60.0:.1f} h ago"]
    return {
        "status": status,
        "epistemic": "observation",
        "observed_at_utc": obs.get("observed_at_utc"),
        "age_minutes": age,
        "representativeness": "regional (Srinagar airport, valley floor) - not a Gulmarg measurement",
        "reasons": reasons,
    }


def static_statuses() -> dict[str, dict[str, Any]]:
    """Statuses that do not depend on a fetch: what the model invents and what is unknown."""
    return {
        "road_closures": {
            "status": SIMULATED, "epistemic": "simulation",
            "reasons": ["KangriNAV's own per-class snow-depth thresholds; no live road-closure feed exists for this area"],
        },
        "travel_times": {
            "status": SIMULATED, "epistemic": "simulation",
            "reasons": ["free-flow road-graph estimates with modelled snow delay; no live traffic feed"],
        },
        "snow_depth": {
            "status": SIMULATED, "epistemic": "forecast_model_output",
            "reasons": ["Open-Meteo's land-surface model output at the grid cell, not a measured depth"],
        },
        "facility_operation": {
            "status": UNVERIFIED, "epistemic": "dataset",
            "reasons": ["OpenStreetMap records prove a mapped feature, not that it is open, staffed or equipped"],
        },
        "traffic": {"status": UNAVAILABLE, "epistemic": "none", "reasons": ["no traffic feed is connected"]},
    }
