"""Allocation problem construction, strategies, fairness and robustness."""
from __future__ import annotations

import numpy as np
import pytest

from polaris.optimisation import (
    STRATEGIES, allocation_under_uncertainty, build_problem, compare_strategies,
    coverage_metrics, fairness_metrics, solve_allocation,
)
from polaris.utilities.geometry import gini


@pytest.fixture(scope="module")
def problem(pipeline):
    return build_problem(
        pipeline.network, pipeline.scenario.static["population"].ravel(),
        n_facilities=6, max_demand_cells=120, ledger=pipeline.ledger,
    )


def test_demand_rate_makes_units_comparable(problem):
    """Without the planning factor, population dwarfs bed capacity."""
    d = problem.describe()
    assert d["total_demand"] > 0
    assert 0.02 < d["capacity_demand_ratio"] < 500
    assert any("resident population" in a for a in problem.assumptions)


def test_travel_times_are_finite_and_non_negative(problem):
    tt = problem.travel_time
    assert tt.shape == (problem.n_candidates, problem.n_demand)
    finite = tt[np.isfinite(tt)]
    assert finite.size > 0
    assert np.all(finite >= 0)


def test_assumptions_are_recorded(problem, pipeline):
    assert len(problem.assumptions) >= 4
    assert any("free-flow" in a for a in problem.assumptions)
    rec = pipeline.ledger.require("polaris__allocation_problem")
    assert any("DECISION SUPPORT" in l for l in rec.limitations)


def test_build_problem_rejects_bad_demand_shape(pipeline):
    with pytest.raises(ValueError):
        build_problem(pipeline.network, np.zeros(10))


def test_build_problem_rejects_nonpositive_rate(pipeline):
    with pytest.raises(ValueError, match="demand_rate"):
        build_problem(
            pipeline.network, pipeline.scenario.static["population"].ravel(),
            demand_rate=0.0,
        )


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_every_strategy_produces_a_valid_solution(problem, strategy):
    sol = solve_allocation(problem, strategy, time_limit_s=10.0)
    assert len(sol.opened) <= problem.n_facilities
    assert len(sol.opened) > 0
    assert set(sol.opened) <= set(problem.facility_ids)
    assert sol.assigned_time_min.size == problem.n_demand
    served = ~sol.unserved_mask
    assert np.all(sol.assigned_time_min[served] >= 0)
    assert sol.optimality in ("proven", "heuristic", "infeasible")


def test_heuristics_declare_themselves(problem):
    sol = solve_allocation(problem, "greedy_coverage")
    assert sol.optimality == "heuristic"
    assert any("no optimality guarantee" in n for n in sol.notes)


def test_milp_is_at_least_as_good_as_the_operational_default(problem):
    """An exactly solved p-median must not lose to a greedy baseline."""
    exact = solve_allocation(problem, "capacitated_p_median", time_limit_s=25.0)
    default = solve_allocation(problem, "nearest_available")
    if exact.optimality != "proven":
        pytest.skip("MILP did not prove optimality within the time limit")
    assert exact.objective <= default.objective * 1.0001


def test_comparison_reports_both_efficiency_and_equity(problem):
    cmp = compare_strategies(
        problem, strategies=("nearest_available", "capacitated_p_median",
                             "greedy_coverage"),
        time_limit_s=20.0,
    )
    assert len(cmp["rows"]) == 3
    for row in cmp["rows"]:
        assert "mean_distance_min" in row
        assert "gini_distance" in row
        assert "worst_served_min" in row
    assert cmp["tradeoff_statement"]
    assert cmp["best_mean_distance"] is not None


def test_comparison_never_calls_itself_authoritative(problem):
    cmp = compare_strategies(problem, strategies=("nearest_available",))
    assert "not authoritative" in cmp["note"]


def test_unserved_demand_is_reported_not_hidden(pipeline):
    """A deliberately starved instance must report unserved demand."""
    prob = build_problem(
        pipeline.network, pipeline.scenario.static["population"].ravel(),
        n_facilities=1, max_demand_cells=120, demand_rate=0.05,
        ledger=None,
    )
    sol = solve_allocation(prob, "nearest_available")
    assert sol.unserved_mask.sum() > 0
    assert sol.coverage["served_frac"] < 1.0
    assert any("unserved" in n for n in sol.notes)


def test_coverage_metrics_on_a_known_case():
    d = np.array([5.0, 10.0, 40.0])
    w = np.array([1.0, 1.0, 1.0])
    m = coverage_metrics(d, w, coverage_radius_min=30.0)
    # metrics are rounded for display, so compare at display precision
    assert m["covered_frac"] == pytest.approx(2 / 3, abs=1e-4)
    assert m["mean_distance_min"] == pytest.approx(55 / 3, abs=0.01)
    assert m["max_distance_min"] == pytest.approx(40.0)


def test_fairness_detects_inequality():
    equal = fairness_metrics(np.full(100, 10.0), np.ones(100))
    skewed = fairness_metrics(
        np.concatenate([np.full(95, 5.0), np.full(5, 200.0)]), np.ones(100)
    )
    assert equal["gini_distance"] < skewed["gini_distance"]
    assert skewed["p95_over_median"] > equal["p95_over_median"]
    assert skewed["worst_served_distance_min"] == pytest.approx(200.0)


def test_fairness_notes_unserved_population():
    unserved = np.zeros(10, dtype=bool); unserved[:3] = True
    m = fairness_metrics(np.full(10, 20.0), np.ones(10), unserved_mask=unserved)
    assert m["n_unserved_cells"] == 3
    assert "unserved" in m["note"]


def test_fairness_undefined_when_nobody_served():
    m = fairness_metrics(np.full(5, np.inf), np.ones(5), unserved_mask=np.ones(5, bool))
    assert np.isnan(m["gini_distance"])
    assert "no demand is served" in m["note"]


def test_robustness_reports_facility_set_stability(problem):
    out = allocation_under_uncertainty(
        problem, strategies=("nearest_available", "greedy_coverage"),
        n_scenarios=5, demand_cv=0.3, time_limit_s=5.0,
    )
    assert len(out["rows"]) == 2
    for row in out["rows"]:
        assert 0.0 <= row["facility_set_stability"] <= 1.0
        assert 0.0 <= row["mean_jaccard_to_modal_set"] <= 1.0
    assert "demand estimation error only" in out["note"].lower()
    assert "held fixed" in out["note"].lower()


def test_robustness_restores_the_original_demand(problem):
    before = problem.demand.copy()
    allocation_under_uncertainty(
        problem, strategies=("nearest_available",), n_scenarios=3, time_limit_s=5.0
    )
    assert np.allclose(problem.demand, before)


def test_unknown_strategy_raises(problem):
    with pytest.raises(KeyError):
        solve_allocation(problem, "magic_wand")
