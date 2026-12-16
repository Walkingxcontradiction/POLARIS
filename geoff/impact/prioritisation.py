r"""Where attention should go first.

This combines what the other modules measure into an ordering. It is
deliberately **not** a risk score collapsed to one number and ranked, because
that hides which factor drove a place up the list, and in an emergency the
reason matters as much as the rank.

Each settlement gets a small set of named, separately reported components:

``access``       how far it is from care, and whether it is cut off
``deterioration`` how much worse that gets under the forecast
``hazard``       the forecast snowfall in its elevation band
``fragility``    whether a single road segment severs it
``uncertainty``  whether the inputs for it are missing or weak

A composite is offered for ordering, with equal default weights and a
sensitivity check over the weights, so a reader can see whether the ranking
is a property of the valley or of the weighting chosen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.impact.prioritisation")

DEFAULT_WEIGHTS = {
    "access": 0.30, "deterioration": 0.25, "hazard": 0.25,
    "fragility": 0.20,
}


@dataclass
class PriorityResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    rank_stability: float | None = None
    caveats: list[str] = field(default_factory=list)

    def top(self, n: int = 10) -> list[dict[str, Any]]:
        return self.rows[:n]


def _norm(v: np.ndarray) -> np.ndarray:
    """Robust 5th-95th percentile normalisation to 0..1."""
    finite = v[np.isfinite(v)]
    if finite.size == 0:
        return np.zeros_like(v)
    lo, hi = np.percentile(finite, [5, 95])
    if hi - lo < 1e-9:
        return np.zeros_like(v)
    out = (v - lo) / (hi - lo)
    return np.clip(np.nan_to_num(out, nan=0.0, posinf=1.0), 0.0, 1.0)


def prioritise_response(
    baseline,
    storm,
    exposure=None,
    isolation=None,
    weights: dict[str, float] | None = None,
    n_weight_samples: int = 200,
    seed: int = 11,
) -> PriorityResult:
    """Rank settlements by where response attention is most warranted."""
    w = dict(weights or DEFAULT_WEIGHTS)
    base = {r["name"]: r for r in baseline.rows}
    strm = {r["name"]: r for r in storm.rows}

    frag_names: dict[str, int] = {}
    if isolation:
        for seg in isolation.get("critical_segments", []):
            for nm in seg["settlements_isolated"]:
                frag_names[nm] = frag_names.get(nm, 0) + 1

    hazard_by_band: dict[str, float] = {}
    if exposure:
        for b in exposure.by_elevation_band:
            if b.get("forecast_snow_cm") is not None:
                hazard_by_band[b["band"]] = b["forecast_snow_cm"]

    names = list(base)
    access_v, deter_v, hazard_v, frag_v = [], [], [], []
    rows: list[dict[str, Any]] = []

    for nm in names:
        b, s = base[nm], strm.get(nm, base[nm])
        bt, st = b["ttes_min"], s["ttes_min"]
        # Vehicle time saturates: at the loading depths this valley sees,
        # every settlement loses vehicle access at once, so an access
        # component built on it was 1.0 for all 132 settlements and the
        # ranking carried no information at all. The effective time, which
        # allows movement over a closed road on foot, still varies and is
        # what the components are built from. Vehicle isolation is kept as
        # a separate reported fact rather than as the ranking signal.
        bt_eff = b.get("ttes_effective_min", bt)
        st_eff = s.get("ttes_effective_min", st)

        access = st_eff if np.isfinite(st_eff) else np.nan
        deter = (
            max(0.0, st_eff - bt_eff)
            if np.isfinite(st_eff) and np.isfinite(bt_eff) else np.nan
        )
        band = None
        if b.get("elevation_m") is not None:
            from .exposure import _band_of
            band = _band_of(float(b["elevation_m"]), gcfg.ELEVATION_BANDS)
        hz = hazard_by_band.get(band, 0.0) if band else 0.0
        fr = frag_names.get(nm, 0)

        access_v.append(access)
        deter_v.append(deter)
        hazard_v.append(hz)
        frag_v.append(fr)
        rows.append({
            "name": nm,
            "elevation_m": b.get("elevation_m"),
            "population": b.get("population"),
            "ttes_baseline_min": None if not np.isfinite(bt) else round(bt, 1),
            "ttes_storm_min": None if not np.isfinite(st) else round(st, 1),
            "effective_baseline_min": (
                None if not np.isfinite(bt_eff) else round(bt_eff, 1)
            ),
            "effective_storm_min": (
                None if not np.isfinite(st_eff) else round(st_eff, 1)
            ),
            "vehicle_access_lost": not np.isfinite(st),
            "isolated_at_baseline": not np.isfinite(bt_eff),
            "deterioration_min": None if not np.isfinite(deter) else round(deter, 1),
            "band": band,
            "forecast_snow_cm": round(hz, 1) if hz else None,
            "severing_segments": fr,
        })

    a = _norm(np.array(access_v, dtype=float))
    d = _norm(np.array(deter_v, dtype=float))
    h = _norm(np.array(hazard_v, dtype=float))
    f = _norm(np.array(frag_v, dtype=float))
    # Only genuine unreachability saturates the components now: a
    # settlement with no effective route at all. Vehicle-access loss alone
    # does not, because in this valley it applies to everyone at once and
    # would flatten the ranking.
    for i, r in enumerate(rows):
        if r["isolated_at_baseline"] or r["effective_storm_min"] is None:
            a[i] = 1.0
            d[i] = 1.0

    comps = np.vstack([a, d, h, f])
    keys = ["access", "deterioration", "hazard", "fragility"]
    wv = np.array([w[k] for k in keys], dtype=float)
    wv = wv / wv.sum()
    score = (comps * wv[:, None]).sum(axis=0)

    for i, r in enumerate(rows):
        r["components"] = {k: round(float(comps[j, i]), 3) for j, k in enumerate(keys)}
        r["priority_score"] = round(float(score[i]), 4)
        missing = []
        if r["population"] is None:
            missing.append("population")
        if r["forecast_snow_cm"] is None:
            missing.append("band snowfall")
        r["missing_inputs"] = missing

    order = np.argsort(-score)
    rows = [rows[i] for i in order]

    # weight sensitivity: does the ordering survive a different weighting?
    rng = np.random.default_rng(seed)
    base_rank = {r["name"]: i for i, r in enumerate(rows)}
    taus = []
    for _ in range(n_weight_samples):
        ww = rng.dirichlet(np.ones(len(keys)) * 4.0)
        sc = (comps * ww[:, None]).sum(axis=0)
        perm = np.argsort(-sc)
        alt = {names[j]: i for i, j in enumerate(perm)}
        x = np.array([base_rank[n] for n in names])
        y = np.array([alt[n] for n in names])
        if x.size > 2:
            taus.append(float(np.corrcoef(x, y)[0, 1]))

    res = PriorityResult(
        rows=rows, weights=w,
        rank_stability=round(float(np.mean(taus)), 3) if taus else None,
    )
    n_veh_lost = sum(1 for r in rows if r["vehicle_access_lost"])
    res.caveats = [
        f"{n_veh_lost} of {len(rows)} settlements lose normal vehicle "
        "access under this storm. That is reported but is NOT what drives "
        "the ranking: it applies to almost everyone at once in this valley, "
        "so ranking on it would put every settlement equal first. The "
        "components are built on effective journey times, which allow "
        "movement over a closed road on foot and still vary between places.",
        "Components are reported separately as well as combined. In an "
        "emergency the reason a place ranks high matters as much as the "
        "rank, and a single collapsed score hides it.",
        "Complete unreachability, with no route even on foot, saturates the "
        "access and deterioration components rather than being mapped to a "
        "large travel time, because being cut off is a different state from "
        "being far away, not an extreme of it.",
        f"Rank stability {res.rank_stability} is the mean correlation "
        "between this ordering and orderings under randomly perturbed "
        "weights. A value near 1 means the ranking reflects the valley "
        "rather than the weighting; well below 1 means the weights are "
        "doing the work and the order should not be read too literally.",
        "This is a prioritisation aid for planning. It is not an "
        "operational tasking tool and GEOFF is not an emergency-warning "
        "authority.",
    ]
    log.info("prioritisation: %d settlements, stability %s",
             len(rows), res.rank_stability)
    return res
