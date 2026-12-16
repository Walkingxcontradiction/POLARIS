"""Coverage and fairness metrics for emergency resource allocation.

Efficiency and equity are different objectives and an allocation that is good
on one can be poor on the other. POLARIS reports both for every strategy,
because presenting only the mean response distance would hide exactly the
distributional outcome an emergency planner needs to see.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from polaris.utilities.geometry import gini


def coverage_metrics(
    assigned_distance_min: np.ndarray,
    demand: np.ndarray,
    coverage_radius_min: float,
    unserved_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Efficiency view: how far, and how much demand is inside the radius."""
    d = np.asarray(assigned_distance_min, dtype=float)
    w = np.asarray(demand, dtype=float)
    unserved = (
        np.zeros(d.size, dtype=bool) if unserved_mask is None
        else np.asarray(unserved_mask, dtype=bool)
    )

    served = ~unserved & np.isfinite(d)
    w_total = float(w.sum())
    w_served = float(w[served].sum())

    if w_served <= 0:
        return {
            "demand_total": w_total, "demand_served": 0.0, "served_frac": 0.0,
            "mean_distance_min": float("nan"), "p90_distance_min": float("nan"),
            "max_distance_min": float("nan"), "covered_frac": 0.0,
            "n_unserved_cells": int(unserved.sum()),
            "demand_unserved": w_total,
        }

    dw = d[served]
    ww = w[served]
    order = np.argsort(dw)
    cum = np.cumsum(ww[order]) / ww.sum()
    p90 = float(dw[order][np.searchsorted(cum, 0.9)]) if cum.size else float("nan")

    within = dw <= coverage_radius_min
    return {
        "demand_total": w_total,
        "demand_served": w_served,
        "served_frac": round(w_served / w_total, 4) if w_total else 0.0,
        "mean_distance_min": round(float(np.average(dw, weights=ww)), 2),
        "median_distance_min": round(float(np.median(dw)), 2),
        "p90_distance_min": round(p90, 2),
        "max_distance_min": round(float(dw.max()), 2),
        "covered_frac": round(float(ww[within].sum() / w_total), 4) if w_total else 0.0,
        "coverage_radius_min": coverage_radius_min,
        "n_unserved_cells": int(unserved.sum()),
        "demand_unserved": round(float(w[unserved].sum()), 1),
    }


def fairness_metrics(
    assigned_distance_min: np.ndarray,
    demand: np.ndarray,
    allocation_per_demand: np.ndarray | None = None,
    unserved_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Equity view: dispersion, worst-off outcome and concentration.

    Four complementary measures, because no single number captures equity:

    ``gini_distance``
        Inequality in travel time across demand. 0 means everyone is equally
        far; higher means some are much further than others.
    ``p95_over_median``
        How much worse the badly served tail is than the typical case. A
        planner's "nobody should be more than twice the median away" test.
    ``worst_served_distance_min``
        The maximin criterion: the single worst outcome, which a utilitarian
        mean hides entirely.
    ``gini_per_capita_resource``
        Inequality in resource received per unit of demand, when a capacitated
        allocation is supplied.
    """
    d = np.asarray(assigned_distance_min, dtype=float)
    w = np.asarray(demand, dtype=float)
    unserved = (
        np.zeros(d.size, dtype=bool) if unserved_mask is None
        else np.asarray(unserved_mask, dtype=bool)
    )
    served = ~unserved & np.isfinite(d)

    out: dict[str, Any] = {
        "n_served_cells": int(served.sum()),
        "n_unserved_cells": int(unserved.sum()),
    }
    if not served.any():
        out.update({
            "gini_distance": float("nan"), "p95_over_median": float("nan"),
            "worst_served_distance_min": float("nan"),
            "gini_per_capita_resource": float("nan"),
            "note": "no demand is served; fairness is undefined",
        })
        return out

    dw, ww = d[served], w[served]
    # expand by demand so the Gini is over people, not over cells
    reps = np.maximum(np.round(ww / max(ww.sum(), 1e-9) * 10_000).astype(int), 0)
    expanded = np.repeat(dw, reps) if reps.sum() > 0 else dw

    med = float(np.median(expanded))
    p95 = float(np.percentile(expanded, 95))
    out.update({
        "gini_distance": round(gini(expanded), 4),
        "median_distance_min": round(med, 2),
        "p95_distance_min": round(p95, 2),
        "p95_over_median": round(p95 / med, 3) if med > 0 else float("nan"),
        "worst_served_distance_min": round(float(dw.max()), 2),
        "demand_weighted_mean_min": round(float(np.average(dw, weights=ww)), 2),
    })

    if allocation_per_demand is not None:
        a = np.asarray(allocation_per_demand, dtype=float)[served]
        per_capita = np.divide(a, np.maximum(ww, 1e-9))
        out["gini_per_capita_resource"] = round(gini(per_capita), 4)
        out["min_per_capita_resource"] = round(float(per_capita.min()), 6)
    else:
        out["gini_per_capita_resource"] = float("nan")

    if unserved.any():
        out["note"] = (
            f"{int(unserved.sum())} demand cells are unserved entirely "
            f"({float(w[unserved].sum()):.0f} demand units). Fairness metrics "
            "below describe only the served population, so they understate "
            "total inequity."
        )
    return out
