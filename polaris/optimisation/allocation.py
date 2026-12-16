r"""Emergency resource allocation.

Formulates and solves a capacitated facility-assignment problem on the road
network, and compares strategies that optimise different objectives. The point
is the comparison: a planner choosing between minimising mean response time
and protecting the worst-served community needs to see what each choice costs
the other, not a single number labelled "optimal".

Problem
-------
Demand cells :math:`j \in D` with demand :math:`q_j`, candidate facilities
:math:`i \in F` with capacity :math:`k_i`, and network travel time
:math:`t_{ij}` from facility to demand along the road graph.

The capacitated p-median formulation, solved exactly as a mixed-integer
programme with HiGHS through :func:`scipy.optimize.milp`:

.. math::

    \min \sum_{i \in F}\sum_{j \in D} q_j t_{ij} x_{ij}

subject to

.. math::

    \sum_{i} x_{ij} = 1 \;\forall j, \quad
    \sum_{j} q_j x_{ij} \le k_i y_i \;\forall i, \quad
    \sum_i y_i \le p, \quad
    x_{ij} \le y_i, \quad x_{ij}, y_i \in \{0,1\}

The minimax variant replaces the objective with :math:`\min \max_j t_{ij}
x_{ij}`, implemented by bisection on a travel-time cap, which protects the
worst-served cell at the cost of mean performance.

Every recommendation produced here is decision support for a hypothetical
scenario. It is not authoritative emergency guidance, the capacities are
assumptions, and the travel times come from free-flow speeds with no
congestion model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.geospatial.grid import GeoGrid
from polaris.infrastructure.network import InfrastructureNetwork
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .fairness import coverage_metrics, fairness_metrics

log = get_logger("optimisation.allocation")

try:
    import networkx as nx

    HAS_NETWORKX = True
except Exception:  # pragma: no cover
    nx = None  # type: ignore[assignment]
    HAS_NETWORKX = False

try:
    from scipy.optimize import linprog, milp, Bounds, LinearConstraint
    from scipy.sparse import csr_matrix, hstack, vstack, eye as sp_eye

    HAS_SCIPY_MILP = True
except Exception:  # pragma: no cover
    HAS_SCIPY_MILP = False

STRATEGIES: dict[str, str] = {
    "greedy_coverage": (
        "Greedily open the facility covering the most uncovered demand within "
        "the coverage radius. Fast, interpretable, no optimality guarantee."
    ),
    "capacitated_p_median": (
        "Exact capacitated p-median by mixed-integer programming. Minimises "
        "demand-weighted total travel time subject to capacity."
    ),
    "minimax_distance": (
        "Minimise the worst assigned travel time by bisection on a distance "
        "cap. Protects the worst-served community at a cost to the mean."
    ),
    "nearest_available": (
        "Assign each demand cell to its nearest facility with spare capacity, "
        "processing cells in descending demand order. The operational default "
        "that any optimisation must beat to be worth running."
    ),
    "proportional_demand": (
        "Open facilities in descending order of the demand in their radius, "
        "then assign nearest-available. A demand-weighted heuristic."
    ),
}

UNSERVED_PENALTY_FACTOR = 3.0   # travel-time penalty multiple for unserved demand


@dataclass
class AllocationProblem:
    """A fully specified allocation instance, with its assumptions recorded."""

    grid: GeoGrid
    demand_cells: np.ndarray            # (n_demand,) cell ids
    demand: np.ndarray                  # (n_demand,) demand quantity
    facility_ids: list[str] = field(default_factory=list)
    facility_nodes: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=int))
    capacity: np.ndarray = field(default_factory=lambda: np.zeros(0))
    travel_time: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))  # (n_fac, n_demand)
    coverage_radius_min: float = config.OPTIMISATION_DEFAULTS["coverage_radius_min"]
    n_facilities: int = config.OPTIMISATION_DEFAULTS["n_facilities"]
    assumptions: list[str] = field(default_factory=list)
    unreachable_penalty_min: float = 0.0

    @property
    def n_demand(self) -> int:
        return int(self.demand.size)

    @property
    def n_candidates(self) -> int:
        return int(len(self.facility_ids))

    @property
    def total_capacity(self) -> float:
        return float(self.capacity.sum())

    @property
    def total_demand(self) -> float:
        return float(self.demand.sum())

    @property
    def capacity_adequate(self) -> bool:
        return self.total_capacity >= self.total_demand

    def describe(self) -> dict[str, Any]:
        return {
            "n_demand_cells": self.n_demand,
            "n_candidate_facilities": self.n_candidates,
            "n_facilities_to_open": self.n_facilities,
            "total_demand": round(self.total_demand, 1),
            "total_capacity": round(self.total_capacity, 1),
            "capacity_demand_ratio": (
                round(self.total_capacity / self.total_demand, 3)
                if self.total_demand > 0 else float("nan")
            ),
            "capacity_adequate": self.capacity_adequate,
            "coverage_radius_min": self.coverage_radius_min,
            "mean_travel_time_min": (
                round(float(np.nanmean(self.travel_time[np.isfinite(self.travel_time)])), 2)
                if np.isfinite(self.travel_time).any() else float("nan")
            ),
            "unreachable_pairs_frac": round(
                float((~np.isfinite(self.travel_time)).mean()), 4
            ) if self.travel_time.size else 0.0,
        }


@dataclass
class AllocationSolution:
    """One strategy's solution with efficiency and equity measured."""

    strategy: str
    opened: list[str] = field(default_factory=list)
    assignment: dict[int, str] = field(default_factory=dict)   # demand idx -> facility id
    assigned_time_min: np.ndarray = field(default_factory=lambda: np.zeros(0))
    unserved_mask: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=bool))
    facility_load: dict[str, float] = field(default_factory=dict)
    objective: float = float("nan")
    coverage: dict[str, Any] = field(default_factory=dict)
    fairness: dict[str, Any] = field(default_factory=dict)
    solver_status: str = "unknown"
    solve_time_s: float = float("nan")
    optimality: str = "unknown"          # proven | heuristic | infeasible
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "description": STRATEGIES.get(self.strategy, "custom"),
            "n_opened": len(self.opened),
            "objective_demand_weighted_min": (
                round(self.objective, 1) if np.isfinite(self.objective) else float("nan")
            ),
            "optimality": self.optimality,
            "solver_status": self.solver_status,
            "solve_time_s": round(self.solve_time_s, 3) if np.isfinite(self.solve_time_s) else None,
            "mean_distance_min": self.coverage.get("mean_distance_min"),
            "p90_distance_min": self.coverage.get("p90_distance_min"),
            "max_distance_min": self.coverage.get("max_distance_min"),
            "covered_frac": self.coverage.get("covered_frac"),
            "served_frac": self.coverage.get("served_frac"),
            "gini_distance": self.fairness.get("gini_distance"),
            "p95_over_median": self.fairness.get("p95_over_median"),
            "worst_served_min": self.fairness.get("worst_served_distance_min"),
            "n_unserved_cells": int(self.unserved_mask.sum()) if self.unserved_mask.size else 0,
        }


#: Share of resident population assumed to require emergency sheltering or
#: emergency medical care during a severe winter event. This is an explicit
#: planning assumption, not an estimate derived from data: published mass-care
#: planning factors for severe winter events span roughly 0.05 to 1 percent of
#: the affected population depending on event severity, housing stock and
#: duration, and the figure chosen here sits in the middle of that range. It is
#: the single parameter that makes population and facility capacity
#: dimensionally comparable, so it is surfaced in the UI and swept in the
#: sensitivity analysis rather than buried.
DEFAULT_EMERGENCY_DEMAND_RATE = 0.002


def build_problem(
    net: InfrastructureNetwork,
    demand_field: np.ndarray,
    facility_kinds: Sequence[str] = ("hospital", "shelter"),
    n_facilities: int | None = None,
    coverage_radius_min: float | None = None,
    min_demand: float = 1.0,
    max_demand_cells: int = 1200,
    capacity_override: float | None = None,
    demand_rate: float | None = None,
    ledger: ProvenanceLedger | None = None,
) -> AllocationProblem:
    """Construct an allocation instance from the network and a demand surface.

    Travel times are computed as single-source Dijkstra from each candidate
    facility over the road graph, then sampled at demand-cell centroids via the
    nearest graph node. Demand cells are capped at ``max_demand_cells`` by
    taking the highest-demand cells, because the MILP is O(|F| x |D|) in
    variables and an uncapped 5000-cell instance is not solvable interactively;
    the cap and the demand it excludes are recorded.
    """
    if not HAS_NETWORKX:
        raise ImportError("networkx is required for allocation")

    grid = net.grid
    n_fac = n_facilities or config.OPTIMISATION_DEFAULTS["n_facilities"]
    radius = coverage_radius_min or config.OPTIMISATION_DEFAULTS["coverage_radius_min"]
    assumptions: list[str] = []
    min_demand = float(min_demand) * (
        DEFAULT_EMERGENCY_DEMAND_RATE if demand_rate is None else float(demand_rate)
    )

    dem = np.asarray(demand_field, dtype=float).ravel()
    if dem.size != grid.n_cells:
        raise ValueError("demand_field must match the analysis grid")

    # Convert a resident-population surface into emergency demand. Without this
    # step population (millions) and facility capacity (thousands of beds or
    # mass-care places) are not dimensionally comparable and every strategy
    # trivially fails to serve anyone.
    rate = DEFAULT_EMERGENCY_DEMAND_RATE if demand_rate is None else float(demand_rate)
    if rate <= 0:
        raise ValueError("demand_rate must be positive")
    if rate != 1.0:
        dem = dem * rate
        assumptions.append(
            f"Emergency demand is taken as {rate:.3%} of resident population per "
            "cell. This planning factor, not any measured count of people needing "
            "assistance, is what makes demand and facility capacity comparable. "
            "Every allocation result scales with it, so it is swept in the "
            "sensitivity analysis."
        )

    keep = np.flatnonzero(np.isfinite(dem) & (dem >= min_demand))
    excluded_demand = float(dem[np.setdiff1d(np.arange(dem.size), keep)].sum())
    if keep.size > max_demand_cells:
        order = keep[np.argsort(-dem[keep])]
        dropped = order[max_demand_cells:]
        excluded_demand += float(dem[dropped].sum())
        keep = np.sort(order[:max_demand_cells])
        assumptions.append(
            f"Demand cells capped at {max_demand_cells} (highest demand first) to "
            f"keep the mixed-integer programme solvable. The excluded cells hold "
            f"{excluded_demand:.0f} demand units "
            f"({excluded_demand/max(dem.sum(),1):.1%} of the total), which is "
            "therefore outside every strategy's objective."
        )

    demand_cells = keep
    demand = dem[keep]

    # candidate facilities
    cands = [f for f in net.facilities if f["kind"] in tuple(facility_kinds)]
    if not cands:
        raise ValueError(
            f"no candidate facilities of kinds {facility_kinds} in the network"
        )
    facility_ids = [str(f["facility_id"]) for f in cands]
    facility_nodes = np.array([int(f["node_id"]) for f in cands], dtype=int)

    caps = []
    n_assumed = 0
    for f in cands:
        c = f.get("capacity")
        if capacity_override is not None:
            caps.append(float(capacity_override))
        elif c is None or float(c) <= 0:
            caps.append(float(np.nan))
            n_assumed += 1
        else:
            caps.append(float(c))
    caps = np.array(caps, dtype=float)
    if np.isnan(caps).any():
        # a facility with no recorded capacity gets an even share of residual
        # demand; this is an assumption and is recorded as one
        fallback = max(demand.sum() / max(n_fac, 1), 1.0)
        caps = np.where(np.isnan(caps), fallback, caps)
        assumptions.append(
            f"{n_assumed} candidate facilities have no recorded capacity. They "
            f"were assigned an assumed capacity of {fallback:.0f} demand units "
            "each (total demand divided by the number of facilities to open). "
            "Any capacity-binding result is therefore an artefact of this "
            "assumption, not an observation."
        )

    # cell centroid -> nearest graph node
    g = net.road_graph
    node_list = np.array(sorted(g.nodes()), dtype=int)
    nx_x = np.array([float(g.nodes[int(n)].get("x", np.nan)) for n in node_list])
    nx_y = np.array([float(g.nodes[int(n)].get("y", np.nan)) for n in node_list])

    cell_rows, cell_cols = grid.cell_id_to_rowcol(demand_cells)
    cx = grid.x_mesh[cell_rows, cell_cols]
    cy = grid.y_mesh[cell_rows, cell_cols]
    nearest_node = np.empty(demand_cells.size, dtype=int)
    for k in range(demand_cells.size):
        d2 = (nx_x - cx[k]) ** 2 + (nx_y - cy[k]) ** 2
        nearest_node[k] = int(node_list[int(np.nanargmin(d2))])
    assumptions.append(
        "Each demand cell is routed from its centroid's nearest graph node. In "
        "sparse areas that node can be several kilometres from the centroid, "
        "which understates true travel time."
    )

    tt = np.full((len(facility_ids), demand_cells.size), np.inf)
    for i, fn in enumerate(facility_nodes):
        if int(fn) not in g:
            continue
        dist = nx.single_source_dijkstra_path_length(g, int(fn), weight="travel_time_min")
        for k, nd in enumerate(nearest_node):
            v = dist.get(int(nd))
            if v is not None:
                tt[i, k] = float(v)

    finite = tt[np.isfinite(tt)]
    penalty = UNSERVED_PENALTY_FACTOR * float(finite.max()) if finite.size else 1e6
    assumptions.append(
        "Travel times use free-flow speeds by road class with no congestion, no "
        "winter speed reduction and no road closures. Under the very conditions "
        "this study is about, real response times would be longer."
    )
    assumptions.append(
        f"Facility-demand pairs with no path are charged a penalty of "
        f"{penalty:.0f} min ({UNSERVED_PENALTY_FACTOR}x the worst finite time) so "
        "that an unreachable assignment is scored as worse than any reachable one."
    )

    prob = AllocationProblem(
        grid=grid, demand_cells=demand_cells, demand=demand,
        facility_ids=facility_ids, facility_nodes=facility_nodes, capacity=caps,
        travel_time=tt, coverage_radius_min=radius, n_facilities=n_fac,
        assumptions=assumptions, unreachable_penalty_min=penalty,
    )

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id="polaris__allocation_problem",
            provider="POLARIS",
            title="Emergency resource allocation instance (hypothetical)",
            access_status="synthetic" if net.source == "synthetic" else "derived",
            spatial_resolution=f"{grid.resolution_m:.0f} m demand cells",
            temporal_resolution="static snapshot",
            geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
            crs=grid.projected_crs,
            licence="POLARIS derived product",
            variables=["demand", "capacity", "travel_time_min"],
            n_records=int(demand_cells.size),
            extra={"problem": prob.describe()},
        )
        rec.add_step(
            f"Built instance with {demand_cells.size} demand cells and "
            f"{len(facility_ids)} candidate facilities; "
            f"{n_fac} to be opened within a {radius:.0f} min coverage radius"
        )
        rec.add_step(
            "Computed facility-to-demand travel times by single-source Dijkstra "
            "per candidate over the road graph"
        )
        for a in assumptions:
            rec.add_limitation(a)
        rec.add_limitation(
            "DECISION SUPPORT FOR A HYPOTHETICAL SCENARIO. Not authoritative "
            "emergency guidance. Facility capacities, travel speeds and the "
            "demand surface are assumptions or generated values."
        )
        if not prob.capacity_adequate:
            rec.add_limitation(
                f"Total capacity ({prob.total_capacity:.0f}) is below total demand "
                f"({prob.total_demand:.0f}). Every strategy must leave demand "
                "unserved, and the comparison is about who goes unserved."
            )
        ledger.register(rec, replace=True)

    log.info("allocation problem: %s", prob.describe())
    return prob


def _evaluate(
    prob: AllocationProblem, opened: list[int], assignment: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, float], float]:
    """Assigned times, unserved mask, per-facility load and objective."""
    n_d = prob.n_demand
    times = np.full(n_d, np.inf)
    unserved = np.zeros(n_d, dtype=bool)
    load: dict[str, float] = {prob.facility_ids[i]: 0.0 for i in opened}

    for k in range(n_d):
        i = int(assignment[k])
        if i < 0:
            unserved[k] = True
            continue
        t = prob.travel_time[i, k]
        times[k] = t
        if not np.isfinite(t):
            unserved[k] = True
        load[prob.facility_ids[i]] = load.get(prob.facility_ids[i], 0.0) + float(prob.demand[k])

    eff = np.where(np.isfinite(times), times, prob.unreachable_penalty_min)
    obj = float(np.sum(prob.demand * eff))
    return times, unserved, load, obj


def _assign_nearest_available(
    prob: AllocationProblem, opened: list[int]
) -> np.ndarray:
    """Greedy nearest-with-spare-capacity, highest demand first.

    A cell is assigned to the nearest open facility holding *any* spare
    capacity, not only one that can absorb the cell whole. Requiring whole-cell
    absorption makes an instance with tight capacity degenerate to nobody
    served, which hides the question the comparison exists to answer: under
    scarcity, who gets served and who does not. Residual demand that no open
    facility can take is left unassigned and reported as unserved.
    """
    n_d = prob.n_demand
    assignment = np.full(n_d, -1, dtype=int)
    remaining = {i: float(prob.capacity[i]) for i in opened}
    order = np.argsort(-prob.demand)
    for k in order:
        reachable = [
            i for i in opened if np.isfinite(prob.travel_time[i, k])
        ]
        if not reachable:
            continue
        cand = sorted(reachable, key=lambda i: prob.travel_time[i, k])
        # first preference: a facility that can take the whole cell
        whole = next((i for i in cand if remaining.get(i, 0.0) >= prob.demand[k]), None)
        if whole is not None:
            assignment[k] = whole
            remaining[whole] -= float(prob.demand[k])
            continue
        # otherwise the nearest facility with any spare capacity takes it, and
        # the overflow shows up in the facility-load figures
        partial = next((i for i in cand if remaining.get(i, 0.0) > 0.0), None)
        if partial is not None:
            assignment[k] = partial
            remaining[partial] = 0.0
    return assignment


def _solve_greedy_coverage(prob: AllocationProblem) -> tuple[list[int], np.ndarray, str]:
    covered = np.zeros(prob.n_demand, dtype=bool)
    opened: list[int] = []
    for _ in range(min(prob.n_facilities, prob.n_candidates)):
        best_i, best_gain = -1, -1.0
        for i in range(prob.n_candidates):
            if i in opened:
                continue
            within = (prob.travel_time[i] <= prob.coverage_radius_min) & ~covered
            gain = float(prob.demand[within].sum())
            if gain > best_gain:
                best_i, best_gain = i, gain
        if best_i < 0:
            break
        opened.append(best_i)
        covered |= prob.travel_time[best_i] <= prob.coverage_radius_min
    return opened, _assign_nearest_available(prob, opened), "heuristic"


def _solve_proportional_demand(prob: AllocationProblem) -> tuple[list[int], np.ndarray, str]:
    scores = np.array([
        float(prob.demand[prob.travel_time[i] <= prob.coverage_radius_min].sum())
        for i in range(prob.n_candidates)
    ])
    opened = list(np.argsort(-scores)[: min(prob.n_facilities, prob.n_candidates)].astype(int))
    return opened, _assign_nearest_available(prob, opened), "heuristic"


def _solve_nearest_available(prob: AllocationProblem) -> tuple[list[int], np.ndarray, str]:
    # operational default: the p highest-capacity facilities
    opened = list(np.argsort(-prob.capacity)[: min(prob.n_facilities, prob.n_candidates)].astype(int))
    return opened, _assign_nearest_available(prob, opened), "heuristic"


def _solve_capacitated_p_median(
    prob: AllocationProblem, time_limit_s: float = 30.0,
) -> tuple[list[int], np.ndarray, str, str]:
    """Exact MILP via HiGHS. Falls back to a heuristic if scipy.milp is absent."""
    if not HAS_SCIPY_MILP:
        opened, assign, _ = _solve_nearest_available(prob)
        return opened, assign, "heuristic", "scipy.optimize.milp unavailable"

    n_f, n_d = prob.n_candidates, prob.n_demand
    # variable order: x (n_f * n_d, column-major by facility), then y (n_f)
    n_x = n_f * n_d
    n_var = n_x + n_f

    tt = np.where(np.isfinite(prob.travel_time), prob.travel_time,
                  prob.unreachable_penalty_min)
    c = np.concatenate([(prob.demand[None, :] * tt).ravel(), np.zeros(n_f)])

    rows, cols, vals = [], [], []
    lb_list, ub_list = [], []
    r = 0

    # each demand assigned exactly once
    for k in range(n_d):
        for i in range(n_f):
            rows.append(r); cols.append(i * n_d + k); vals.append(1.0)
        lb_list.append(1.0); ub_list.append(1.0)
        r += 1

    # capacity: sum_j q_j x_ij - k_i y_i <= 0
    for i in range(n_f):
        for k in range(n_d):
            rows.append(r); cols.append(i * n_d + k); vals.append(float(prob.demand[k]))
        rows.append(r); cols.append(n_x + i); vals.append(-float(prob.capacity[i]))
        lb_list.append(-np.inf); ub_list.append(0.0)
        r += 1

    # cardinality: sum_i y_i <= p
    for i in range(n_f):
        rows.append(r); cols.append(n_x + i); vals.append(1.0)
    lb_list.append(-np.inf); ub_list.append(float(prob.n_facilities))
    r += 1

    A = csr_matrix((vals, (rows, cols)), shape=(r, n_var))
    constraints = LinearConstraint(A, np.array(lb_list), np.array(ub_list))
    integrality = np.ones(n_var)
    bounds = Bounds(np.zeros(n_var), np.ones(n_var))

    import time as _time

    t0 = _time.perf_counter()
    res = milp(
        c=c, constraints=constraints, integrality=integrality, bounds=bounds,
        options={"time_limit": time_limit_s, "presolve": True},
    )
    elapsed = _time.perf_counter() - t0

    if res.x is None:
        opened, assign, _ = _solve_nearest_available(prob)
        return opened, assign, "infeasible", f"MILP failed: {res.message}"

    y = res.x[n_x:]
    opened = [i for i in range(n_f) if y[i] > 0.5]
    X = res.x[:n_x].reshape(n_f, n_d)
    assignment = np.full(n_d, -1, dtype=int)
    for k in range(n_d):
        col = X[:, k]
        if col.max() > 0.5:
            assignment[k] = int(np.argmax(col))

    optimality = "proven" if res.status == 0 else "heuristic"
    status = f"{res.message} (status {res.status}, {elapsed:.2f}s)"
    return opened, assignment, optimality, status


def _solve_minimax(prob: AllocationProblem) -> tuple[list[int], np.ndarray, str, str]:
    """Bisection on a travel-time cap, protecting the worst-served cell."""
    finite = prob.travel_time[np.isfinite(prob.travel_time)]
    if finite.size == 0:
        opened, assign, _ = _solve_nearest_available(prob)
        return opened, assign, "infeasible", "no finite travel times"

    caps = np.unique(np.percentile(finite, np.linspace(5, 100, 40)))
    lo, hi = 0, caps.size - 1
    best: tuple[list[int], np.ndarray] | None = None

    while lo <= hi:
        mid = (lo + hi) // 2
        cap = caps[mid]
        # greedy set cover under the cap
        uncovered = np.ones(prob.n_demand, dtype=bool)
        opened: list[int] = []
        for _ in range(min(prob.n_facilities, prob.n_candidates)):
            gains = [
                (float(prob.demand[(prob.travel_time[i] <= cap) & uncovered].sum()), i)
                for i in range(prob.n_candidates) if i not in opened
            ]
            if not gains:
                break
            gain, i = max(gains)
            if gain <= 0:
                break
            opened.append(i)
            uncovered &= ~(prob.travel_time[i] <= cap)
        if opened and not uncovered.any():
            assign = _assign_nearest_available(prob, opened)
            best = (opened, assign)
            hi = mid - 1
        else:
            lo = mid + 1

    if best is None:
        opened, assign, _ = _solve_greedy_coverage(prob)
        return opened, assign, "heuristic", "no cap achieved full coverage; fell back to greedy coverage"
    return best[0], best[1], "heuristic", "bisection on travel-time cap with greedy set cover"


def solve_allocation(
    prob: AllocationProblem,
    strategy: str = "capacitated_p_median",
    ledger: ProvenanceLedger | None = None,
    time_limit_s: float = 30.0,
) -> AllocationSolution:
    """Solve one strategy and measure both efficiency and equity."""
    import time as _time

    if strategy not in STRATEGIES:
        raise KeyError(f"unknown strategy {strategy!r}; options: {sorted(STRATEGIES)}")

    t0 = _time.perf_counter()
    notes: list[str] = []
    if strategy == "greedy_coverage":
        opened, assign, optimality = _solve_greedy_coverage(prob)
        status = "greedy set cover"
    elif strategy == "proportional_demand":
        opened, assign, optimality = _solve_proportional_demand(prob)
        status = "demand-ranked heuristic"
    elif strategy == "nearest_available":
        opened, assign, optimality = _solve_nearest_available(prob)
        status = "capacity-ranked facilities, nearest-available assignment"
    elif strategy == "capacitated_p_median":
        opened, assign, optimality, status = _solve_capacitated_p_median(prob, time_limit_s)
    elif strategy == "minimax_distance":
        opened, assign, optimality, status = _solve_minimax(prob)
    else:  # pragma: no cover
        raise KeyError(strategy)
    elapsed = _time.perf_counter() - t0

    times, unserved, load, obj = _evaluate(prob, opened, assign)

    alloc_per_demand = np.zeros(prob.n_demand)
    for k in range(prob.n_demand):
        i = int(assign[k])
        if i >= 0:
            n_served = max(load.get(prob.facility_ids[i], 1.0), 1e-9)
            alloc_per_demand[k] = float(prob.capacity[i]) * float(prob.demand[k]) / n_served

    cov = coverage_metrics(times, prob.demand, prob.coverage_radius_min, unserved)
    fair = fairness_metrics(times, prob.demand, alloc_per_demand, unserved)

    if optimality == "heuristic":
        notes.append(
            "This strategy is a heuristic with no optimality guarantee. Its "
            "objective value is an upper bound on the achievable minimum."
        )
    if unserved.any():
        notes.append(
            f"{int(unserved.sum())} demand cells "
            f"({float(prob.demand[unserved].sum()):.0f} units) are unserved, "
            "either from capacity exhaustion or from having no path to an open "
            "facility."
        )

    sol = AllocationSolution(
        strategy=strategy, opened=[prob.facility_ids[i] for i in opened],
        assignment={
            int(k): prob.facility_ids[int(assign[k])]
            for k in range(prob.n_demand) if assign[k] >= 0
        },
        assigned_time_min=times, unserved_mask=unserved, facility_load=load,
        objective=obj, coverage=cov, fairness=fair, solver_status=status,
        solve_time_s=elapsed, optimality=optimality, notes=notes,
    )

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id=f"polaris__allocation_{strategy}",
            provider="POLARIS",
            title=f"Allocation solution, strategy '{strategy}' (hypothetical scenario)",
            access_status="synthetic",
            licence="POLARIS derived product",
            variables=["opened_facilities", "assignment", "assigned_time_min"],
            n_records=prob.n_demand,
            extra={"summary": sol.summary(), "facility_load": load},
        )
        rec.add_step(f"Solved with '{strategy}': {STRATEGIES[strategy]}")
        rec.add_step(f"Solver status: {status}; optimality: {optimality}")
        rec.add_limitation(
            "DECISION SUPPORT FOR A HYPOTHETICAL SCENARIO, not authoritative "
            "emergency guidance. Do not use this to site real facilities."
        )
        for n in notes:
            rec.add_limitation(n)
        for a in prob.assumptions:
            rec.add_limitation(a)
        ledger.register(rec, replace=True)

    log.info(
        "allocation '%s': %d opened, mean %.1f min, p90 %.1f min, gini %.3f, %s",
        strategy, len(opened), cov.get("mean_distance_min", float("nan")),
        cov.get("p90_distance_min", float("nan")),
        fair.get("gini_distance", float("nan")), optimality,
    )
    return sol


def compare_strategies(
    prob: AllocationProblem,
    strategies: Sequence[str] = tuple(STRATEGIES),
    ledger: ProvenanceLedger | None = None,
    time_limit_s: float = 30.0,
) -> dict[str, Any]:
    """Solve several strategies and surface the efficiency-equity trade-off."""
    sols: dict[str, AllocationSolution] = {}
    for s in strategies:
        try:
            sols[s] = solve_allocation(prob, s, ledger=None, time_limit_s=time_limit_s)
        except Exception as exc:
            log.warning("strategy %s failed: %s", s, exc)

    rows = [s.summary() for s in sols.values()]
    if not rows:
        return {"rows": [], "note": "no strategy solved successfully"}

    baseline = sols.get("nearest_available")
    for row in rows:
        if baseline is not None and np.isfinite(baseline.objective):
            row["objective_vs_operational_default_pct"] = round(
                100.0 * (row["objective_demand_weighted_min"] - baseline.objective)
                / baseline.objective, 2,
            )

    def _best(key: str, lower_is_better: bool = True) -> dict[str, Any] | None:
        vals = [r for r in rows if r.get(key) is not None and np.isfinite(r[key])]
        if not vals:
            return None
        return min(vals, key=lambda r: r[key]) if lower_is_better else max(vals, key=lambda r: r[key])

    best_mean = _best("mean_distance_min")
    best_worst = _best("worst_served_min")
    best_equity = _best("gini_distance")
    best_cover = _best("covered_frac", lower_is_better=False)

    tradeoff = None
    if best_mean and best_worst and best_mean["strategy"] != best_worst["strategy"]:
        tradeoff = (
            f"No single strategy wins on both. '{best_mean['strategy']}' gives the "
            f"lowest mean travel time ({best_mean['mean_distance_min']} min) while "
            f"'{best_worst['strategy']}' protects the worst-served cell best "
            f"({best_worst['worst_served_min']} min versus "
            f"{best_mean['worst_served_min']} min). Choosing between them is a "
            "policy judgement about whether to optimise the average or the tail, "
            "not a technical question this platform can settle."
        )
    elif best_mean:
        tradeoff = (
            f"'{best_mean['strategy']}' leads on both mean travel time and the "
            "worst-served outcome in this instance, so the usual efficiency-equity "
            "tension does not bind here. That is a property of this instance, not "
            "a general result."
        )

    out = {
        "rows": rows,
        "best_mean_distance": best_mean["strategy"] if best_mean else None,
        "best_worst_served": best_worst["strategy"] if best_worst else None,
        "best_equity_gini": best_equity["strategy"] if best_equity else None,
        "best_coverage": best_cover["strategy"] if best_cover else None,
        "tradeoff_statement": tradeoff,
        "problem": prob.describe(),
        "assumptions": list(prob.assumptions),
        "note": (
            "Every row is decision support for a hypothetical scenario under the "
            "stated assumptions, not authoritative emergency guidance."
        ),
    }

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id="polaris__allocation_comparison",
            provider="POLARIS",
            title="Comparison of emergency allocation strategies (hypothetical)",
            access_status="synthetic",
            licence="POLARIS derived product",
            variables=["strategy", "mean_distance_min", "gini_distance", "covered_frac"],
            n_records=len(rows),
            extra={k: v for k, v in out.items() if k != "rows"} | {"rows": rows},
        )
        rec.add_step(f"Compared {len(rows)} strategies on the same instance")
        if tradeoff:
            rec.add_step(tradeoff)
        rec.add_limitation(
            "DECISION SUPPORT FOR A HYPOTHETICAL SCENARIO, not authoritative "
            "emergency guidance."
        )
        for a in prob.assumptions:
            rec.add_limitation(a)
        ledger.register(rec, replace=True)
    return out
