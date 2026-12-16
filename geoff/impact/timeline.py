r"""When snowfall closes each class of road, hour by hour.

The rest of the accessibility chain answers "how long to care at this snow
load". This module answers the question a reader asks next: *when* does the
load reach the point where the road shuts, and for how long.

Definition
----------
At each hour the load on a road is the trailing 24-hour snowfall total,
:math:`L_t = \sum_{k=t-23}^{t} s_k`. A road class is assumed closed from the
first hour in which :math:`L_t` reaches its threshold in
``ROAD_CLOSURE_SNOW_CM`` — the same threshold
:meth:`RoadCondition.from_snow` applies to the 24-hour load. The first hours
of the window sum what has fallen since the start of the forecast rather
than being undefined.

Honesty
-------
The thresholds are GEOFF planning assumptions, not a road authority's
criteria. They are applied uniformly across a class: a ploughed stretch of
primary road and an unploughed one close at the same hour here. The load is
the forecast at one elevation band, so the timeline describes roads at that
band's altitude, not a pass 800 m higher. This is a planning sketch, not a
closure order.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.impact.timeline")

#: Plain-language names for the classes that carry road traffic.
CLASS_LABELS: dict[str, str] = {
    "motorway": "motorway", "trunk": "trunk route", "primary": "primary",
    "secondary": "secondary", "tertiary": "tertiary",
    "unclassified": "unclassified", "residential": "residential",
    "track": "track", "service": "service",
}

#: Classes that carry most journeys in the valley, shown first in the table.
KEY_CLASSES: tuple[str, ...] = (
    "trunk", "primary", "secondary", "tertiary", "residential", "unclassified",
    "service", "track",
)


def rolling_load_cm(snow_depth_cm: Sequence[float], window_h: int = 24) -> np.ndarray:
    """Trailing total snowfall over the last ``window_h`` hours.

    One value per input hour, the same length as the input. The first
    ``window_h - 1`` hours sum what has fallen since the start rather than
    returning NaN: "how much snow is on the road right now" is well defined
    from the first hour of the window.
    """
    x = np.nan_to_num(np.asarray(snow_depth_cm, dtype=float), nan=0.0).ravel()
    if x.size == 0:
        return x.copy()
    w = max(int(window_h), 1)
    c = np.concatenate(([0.0], np.cumsum(x)))
    end = np.arange(1, x.size + 1)
    start = np.maximum(end - w, 0)
    return c[end] - c[start]


def closure_timeline(
    snow_depth_cm: Sequence[float],
    times: Sequence[str] | None = None,
    thresholds: Mapping[str, float] | None = None,
    window_h: int = 24,
) -> dict[str, Any]:
    """First hour closed, and hours closed, for each road class.

    Returns a dict with the hourly load array (for plotting), one row per
    class sorted by threshold (highest first — the roads that survive
    longest), and a summary of which class closes first.
    """
    thr = dict(thresholds if thresholds is not None else gcfg.ROAD_CLOSURE_SNOW_CM)
    load = rolling_load_cm(snow_depth_cm, window_h)
    times_list = list(times) if times else []

    rows: list[dict[str, Any]] = []
    for cls, limit in sorted(thr.items(), key=lambda kv: (-float(kv[1]), kv[0])):
        limit = float(limit)
        label = CLASS_LABELS.get(cls, cls.replace("_", " "))
        if load.size:
            over = load >= limit
            closes = bool(over.any())
            first_hour = int(np.flatnonzero(over)[0]) + 1 if closes else None
            hours_closed = int(over.sum())
        else:
            closes, first_hour, hours_closed = False, None, 0
        rows.append({
            "road_class": cls,
            "label": label,
            "threshold_cm": limit,
            "closes": closes,
            "first_hour": first_hour,
            # hour number from the start of the window, 1-based; None if never
            "first_time": (
                times_list[first_hour - 1]
                if first_hour is not None and first_hour - 1 < len(times_list)
                else None
            ),
            "hours_closed": hours_closed,
            "fraction_closed": (
                round(hours_closed / load.size, 3) if load.size else 0.0
            ),
        })

    closing = [r for r in rows if r["closes"]]
    first = min(closing, key=lambda r: r["first_hour"]) if closing else None
    trunk = next((r for r in rows if r["road_class"] == "trunk"), None)
    return {
        "window_h": int(window_h),
        "load_cm": load,
        "times": times_list,
        "rows": rows,
        "n_classes": len(rows),
        "n_classes_closed": len(closing),
        "first_closure": first,
        "trunk": trunk,
        "peak_load_cm": float(load.max()) if load.size else 0.0,
    }


def timeline_rows_for_display(timeline: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten a timeline to the rows shown in a table, key roads first."""
    order = {c: i for i, c in enumerate(KEY_CLASSES)}
    rows = sorted(
        timeline.get("rows", []),
        key=lambda r: (order.get(r["road_class"], len(order)), r["road_class"]),
    )
    return [{
        "road class": r["label"],
        "closes at (cm / 24 h)": r["threshold_cm"],
        "first crossed": (
            f"hour {r['first_hour']} of the forecast"
            if r["first_hour"] is not None else "not in this window"
        ),
        "hours closed": r["hours_closed"],
    } for r in rows]
