"""Allocation under demand uncertainty.

A single allocation solved against a point-estimate demand surface is fragile:
it is optimal for exactly one realisation of a quantity nobody knows. This
module re-solves each strategy across bootstrap demand realisations and reports
the distribution of outcomes plus how often each strategy's facility set
changes, which is the practical question for a planner deciding whether a
siting decision is robust or an artefact of the input estimate.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .allocation import AllocationProblem, solve_allocation

log = get_logger("optimisation.robustness")


def allocation_under_uncertainty(
    prob: AllocationProblem,
    strategies: Sequence[str] = ("capacitated_p_median", "greedy_coverage",
                                 "minimax_distance", "nearest_available"),
    n_scenarios: int = 20,
    demand_cv: float = 0.30,
    seed: int | None = None,
    ledger: ProvenanceLedger | None = None,
    time_limit_s: float = 10.0,
) -> dict[str, Any]:
    """Re-solve each strategy across perturbed demand realisations.

    Demand is perturbed multiplicatively by a log-normal factor with
    coefficient of variation ``demand_cv``, preserving the spatial pattern
    while varying magnitude. This represents estimation error in the demand
    surface, not genuine temporal variation, and the distinction matters: it
    tells you whether a siting decision is robust to not knowing demand
    precisely, not whether it is robust to demand changing.
    """
    rng = np.random.default_rng(config.RANDOM_SEED if seed is None else seed)
    base_demand = prob.demand.copy()
    sigma = np.sqrt(np.log(1.0 + demand_cv**2))

    results: dict[str, list[dict[str, Any]]] = {s: [] for s in strategies}
    opened_sets: dict[str, list[frozenset]] = {s: [] for s in strategies}

    for _ in range(n_scenarios):
        factor = rng.lognormal(mean=-0.5 * sigma**2, sigma=sigma, size=base_demand.size)
        prob.demand = base_demand * factor
        for s in strategies:
            try:
                sol = solve_allocation(prob, s, ledger=None, time_limit_s=time_limit_s)
            except Exception as exc:
                log.debug("strategy %s failed in a scenario: %s", s, exc)
                continue
            results[s].append(sol.summary())
            opened_sets[s].append(frozenset(sol.opened))
    prob.demand = base_demand

    rows: list[dict[str, Any]] = []
    for s, runs in results.items():
        if not runs:
            continue
        means = np.array([r["mean_distance_min"] for r in runs if r["mean_distance_min"] is not None], dtype=float)
        worsts = np.array([r["worst_served_min"] for r in runs if r["worst_served_min"] is not None], dtype=float)
        ginis = np.array([r["gini_distance"] for r in runs if r["gini_distance"] is not None], dtype=float)
        covers = np.array([r["covered_frac"] for r in runs if r["covered_frac"] is not None], dtype=float)

        sets = opened_sets[s]
        modal = max(set(sets), key=sets.count) if sets else frozenset()
        stability = sets.count(modal) / len(sets) if sets else float("nan")
        # mean Jaccard similarity to the modal set
        jac = [
            len(x & modal) / max(len(x | modal), 1) for x in sets
        ] if sets else [float("nan")]

        rows.append({
            "strategy": s,
            "n_scenarios_solved": len(runs),
            "mean_distance_min_mean": round(float(means.mean()), 2) if means.size else None,
            "mean_distance_min_sd": round(float(means.std()), 3) if means.size else None,
            "mean_distance_min_p05": round(float(np.percentile(means, 5)), 2) if means.size else None,
            "mean_distance_min_p95": round(float(np.percentile(means, 95)), 2) if means.size else None,
            "worst_served_min_mean": round(float(worsts.mean()), 2) if worsts.size else None,
            "worst_served_min_p95": round(float(np.percentile(worsts, 95)), 2) if worsts.size else None,
            "gini_distance_mean": round(float(ginis.mean()), 4) if ginis.size else None,
            "covered_frac_mean": round(float(covers.mean()), 4) if covers.size else None,
            "facility_set_stability": round(stability, 3),
            "mean_jaccard_to_modal_set": round(float(np.mean(jac)), 3),
            "modal_facility_set_size": len(modal),
        })

    most_stable = (
        max(rows, key=lambda r: r["facility_set_stability"]) if rows else None
    )
    most_consistent = (
        min(
            [r for r in rows if r["mean_distance_min_sd"] is not None],
            key=lambda r: r["mean_distance_min_sd"],
        ) if any(r["mean_distance_min_sd"] is not None for r in rows) else None
    )

    out = {
        "rows": rows,
        "n_scenarios": n_scenarios,
        "demand_cv": demand_cv,
        "most_stable_facility_set": most_stable["strategy"] if most_stable else None,
        "most_consistent_performance": most_consistent["strategy"] if most_consistent else None,
        "method": (
            f"{n_scenarios} log-normal multiplicative demand perturbations with "
            f"CV {demand_cv:.0%}, spatial pattern preserved. Facility-set "
            "stability is the share of scenarios reproducing the modal set."
        ),
        "interpretation": (
            "A strategy with low facility-set stability is choosing its sites on "
            "noise in the demand estimate. A strategy whose mean travel time "
            "varies little across scenarios is robust in performance even if its "
            "chosen sites move."
        ),
        "note": (
            "This quantifies sensitivity to demand estimation error only. It says "
            "nothing about uncertainty in travel times, capacities or the hazard "
            "field, each of which is also uncertain and is held fixed here."
        ),
    }

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id="polaris__allocation_robustness",
            provider="POLARIS",
            title="Allocation robustness to demand uncertainty (hypothetical scenarios)",
            access_status="synthetic",
            licence="POLARIS derived product",
            variables=["strategy", "mean_distance_min_sd", "facility_set_stability"],
            n_records=len(rows),
            extra=out,
        )
        rec.add_step(
            f"Re-solved {len(strategies)} strategies across {n_scenarios} demand "
            f"realisations at CV {demand_cv:.0%}"
        )
        rec.add_limitation(
            "Only demand is perturbed. Travel times, capacities and the hazard "
            "field are held at their point estimates, so the reported variability "
            "understates total decision uncertainty."
        )
        rec.add_limitation(
            "DECISION SUPPORT FOR HYPOTHETICAL SCENARIOS, not authoritative "
            "emergency guidance."
        )
        ledger.register(rec, replace=True)

    log.info("robustness: %d strategies across %d scenarios", len(rows), n_scenarios)
    return out
