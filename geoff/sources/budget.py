r"""Request budgeting for rate-limited external APIs.

Why this exists
---------------
GEOFF exhausted Open-Meteo's **daily** quota during development. The API
began returning

    {"reason": "Daily API request limit exceeded. Please try again tomorrow."}

and the application fell back to a 27-hour-old cached forecast. Everything
still rendered, with the staleness labelled, but to anyone looking at it the
honest conclusion was that nothing was working.

The cause was not one greedy call. It was the absence of any accounting at
all: a retry loop that reissued four archive windows fourteen times, a
pipeline that refetched on every build, and a test suite that fetched live.
No single one of those was unreasonable; together they spent a day's quota
in an afternoon.

What this does
--------------
A persistent per-provider counter with three limits, enforced *before* a
request is issued rather than discovered from a 429 afterwards:

* a **daily cap**, set well below the provider's own, so GEOFF stops with
  headroom left for the user rather than consuming the last request itself;
* a **minimum interval** between calls, so a loop cannot burst;
* an **hourly cap**, because most providers limit per hour as well as per
  day and the daily figure alone hides a burst.

State lives in a JSON file so it survives process restarts, which matters
because Streamlit reruns the script constantly and an in-memory counter
would reset on every interaction.

Being a good citizen is the point. A research tool that exhausts a free
public service's quota is taking that service away from everyone else using
it, and it will deserve the block it eventually gets.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.sources.budget")


class BudgetExhausted(RuntimeError):
    """Raised instead of issuing a request that would exceed a budget."""

    def __init__(self, provider: str, reason: str, resets_in_s: float | None = None):
        self.provider = provider
        self.reason = reason
        self.resets_in_s = resets_in_s
        super().__init__(f"{provider}: {reason}")


@dataclass(frozen=True)
class Budget:
    """Limits for one provider.

    Deliberately conservative. Open-Meteo's free tier documents roughly
    10,000 calls a day, but GEOFF needs a few dozen for a full build and has
    no reason to approach the ceiling. Stopping at 400 leaves the user's
    quota essentially intact even after a day of heavy use.
    """

    daily: int
    hourly: int
    min_interval_s: float
    note: str = ""


BUDGETS: dict[str, Budget] = {
    "open-meteo": Budget(
        daily=400, hourly=120, min_interval_s=0.6,
        note=("Free tier documents about 10,000 calls a day. GEOFF caps far "
              "below that: a full build needs a few dozen, and the point of "
              "the cap is to leave the quota for the user rather than spend "
              "it on retries."),
    ),
    "met.no": Budget(
        daily=300, hourly=60, min_interval_s=1.0,
        note=("met.no asks for a descriptive User-Agent and reasonable use "
              "rather than publishing a hard number. These limits are "
              "GEOFF being a good guest."),
    ),
    "overpass": Budget(
        daily=60, hourly=20, min_interval_s=3.0,
        note=("Overpass instances are donated infrastructure and a valley "
              "query is expensive. GEOFF caches aggressively and should "
              "need one call per study area per session at most."),
    ),
    "noaa-ghcn": Budget(
        daily=40, hourly=20, min_interval_s=1.0,
        note=("Bulk static files from a government archive. GEOFF needs the "
              "11 MB station inventory once and one small file per station, "
              "all of which are cached permanently because a 1970 record "
              "does not change."),
    ),
    "planetary-computer": Budget(
        daily=500, hourly=200, min_interval_s=0.2,
        note="STAC search is cheap; the windowed COG reads are the cost.",
    ),
}

_DEFAULT = Budget(daily=200, hourly=60, min_interval_s=1.0,
                  note="default budget for an uncatalogued provider")

_STATE_PATH = gcfg.GEOFF_CACHE / "request_budget.json"


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _hour() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")


def _load() -> dict[str, Any]:
    try:
        return json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(state: dict[str, Any]) -> None:
    try:
        _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _STATE_PATH.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass        # budgeting must never be the reason a run fails


def budget_for(provider: str) -> Budget:
    return BUDGETS.get(provider, _DEFAULT)


def check(provider: str) -> None:
    """Raise :class:`BudgetExhausted` if a request now would break a limit."""
    b = budget_for(provider)
    state = _load()
    rec = state.get(provider, {})

    if rec.get("day") == _today() and rec.get("day_count", 0) >= b.daily:
        raise BudgetExhausted(
            provider,
            f"GEOFF's own daily cap of {b.daily} requests is reached. This "
            f"is GEOFF stopping itself, not the provider refusing. It "
            f"resets at midnight UTC. {b.note}",
        )
    if rec.get("hour") == _hour() and rec.get("hour_count", 0) >= b.hourly:
        raise BudgetExhausted(
            provider,
            f"GEOFF's own hourly cap of {b.hourly} requests is reached. "
            "This usually means something is retrying in a loop.",
        )
    last = rec.get("last_ts", 0.0)
    wait = b.min_interval_s - (time.time() - last)
    if wait > 0:
        time.sleep(min(wait, b.min_interval_s))


def record(provider: str, *, refused: bool = False) -> None:
    """Count a request that was actually issued."""
    state = _load()
    rec = state.get(provider, {})
    if rec.get("day") != _today():
        rec["day"], rec["day_count"] = _today(), 0
    if rec.get("hour") != _hour():
        rec["hour"], rec["hour_count"] = _hour(), 0
    rec["day_count"] = rec.get("day_count", 0) + 1
    rec["hour_count"] = rec.get("hour_count", 0) + 1
    rec["last_ts"] = time.time()
    if refused:
        # The provider itself refused. Record it so the Data Observatory can
        # distinguish "GEOFF stopped itself" from "the provider said no",
        # which are different problems with different remedies.
        rec["provider_refusals"] = rec.get("provider_refusals", 0) + 1
        rec["last_refusal_utc"] = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
    state[provider] = rec
    _save(state)


def status() -> dict[str, dict[str, Any]]:
    """Current spend per provider, for the Data Observatory."""
    state = _load()
    out: dict[str, dict[str, Any]] = {}
    for provider, b in BUDGETS.items():
        rec = state.get(provider, {})
        day_count = rec.get("day_count", 0) if rec.get("day") == _today() else 0
        hour_count = rec.get("hour_count", 0) if rec.get("hour") == _hour() else 0
        out[provider] = {
            "used_today": day_count,
            "daily_cap": b.daily,
            "used_this_hour": hour_count,
            "hourly_cap": b.hourly,
            "remaining_today": max(0, b.daily - day_count),
            "provider_refusals": rec.get("provider_refusals", 0),
            "last_refusal_utc": rec.get("last_refusal_utc"),
            "min_interval_s": b.min_interval_s,
            "note": b.note,
        }
    return out


def reset(provider: str | None = None) -> None:
    """Clear counters. For tests, not for working around a real limit."""
    if provider is None:
        _save({})
        return
    state = _load()
    state.pop(provider, None)
    _save(state)
