r"""The Cascading Infrastructure Vulnerability Index (CIVI).

CIVI is an **experimental research metric defined by this project**. It is not
a published standard, it has not been validated against observed cascade
outcomes, and no part of POLARIS presents it as an established measure. What
follows is its complete mathematical definition, its assumptions and the
sensitivity analysis that accompanies every reported value.

Definition
----------
For an infrastructure node :math:`i` in the coupled road and dependency graph
:math:`G = (V, E)` under an environmental hazard field :math:`h`:

.. math::

    \mathrm{CIVI}_i = w_h \tilde{N}_i + w_c \tilde{C}_i
                    + w_f \tilde{F}_i + w_a \tilde{A}_i

with :math:`w_h + w_c + w_f + w_a = 1`, and each component normalised to
:math:`[0, 1]` across nodes by a robust percentile scaling (2nd to 98th), so
that one extreme node cannot compress the rest of the distribution.

**Hazard exposure** :math:`N_i`
    The environmental hazard index sampled at node :math:`i`'s location,
    optionally modulated by the node's fragility class:

    .. math:: N_i = h(x_i) \cdot \phi_i

    where :math:`\phi_i \in [0, 2]` is a fragility multiplier (bridges and
    high-voltage assets above 1, ordinary junctions at 1).

**Network criticality** :math:`C_i`
    A convex combination of shortest-path betweenness and degree centrality:

    .. math:: C_i = \lambda b_i + (1 - \lambda) \frac{d_i}{\max_j d_j}

    with :math:`\lambda = 0.75` by default. Betweenness captures position on
    many routes; the degree term prevents a low-betweenness hub from scoring
    near zero.

**Fragmentation impact** :math:`F_i`
    The demand-weighted share of the remaining network cut off from the
    largest connected component when node :math:`i` is removed:

    .. math:: F_i = 1 - \frac{W(\mathrm{LCC}(G \setminus i))}{W(G \setminus i)}

    where :math:`W(\cdot)` sums node demand weights. The denominator is the
    network *after* removal, so a node whose removal leaves the rest connected
    scores exactly zero rather than :math:`1/n`. An articulation point serving
    substantial demand scores high; a node on a redundant loop scores zero.

**Accessibility degradation** :math:`A_i`
    The mean increase in travel time from demand nodes to their nearest
    critical facility when node :math:`i` is removed:

    .. math::

        A_i = \frac{1}{|D|}\sum_{j \in D}
              \bigl[\tau_j(G \setminus i) - \tau_j(G)\bigr]

    with nodes made unreachable assigned a penalty of twice the worst finite
    travel time, so that disconnection is scored as worse than any delay
    rather than being dropped from the mean.

Cell-level CIVI is the demand-weighted mean of node CIVI within each analysis
cell, with cells containing no node left undefined rather than set to zero.

Assumptions, stated plainly
---------------------------
1. **Static topology.** No load redistribution physics, no power flow, no
   traffic reassignment. A road or substation either functions or does not.
2. **Proximity-based dependency.** Real supply topology is not public for most
   networks, so facility-to-substation dependency is inferred from distance.
   This is the largest structural assumption in the whole model.
3. **Single-layer removal.** Components are removed one at a time for
   :math:`F` and :math:`A`. Correlated multi-component failure, which is what
   a real winter storm produces, is handled by the cascade simulator, not by
   CIVI.
4. **Equal default weights.** The four components are equally weighted by
   default because there is no empirical basis for any other choice. The
   sensitivity analysis in :func:`civi_sensitivity` reports how much the
   ranking moves under reweighting, and that result travels with the index.
5. **No validation against outcomes.** CIVI has not been compared with
   observed cascade severity, because no suitable labelled cascade dataset was
   acquired. Its utility is unproven.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.geospatial.grid import GeoGrid
from polaris.infrastructure.metrics import (
    NetworkMetrics, accessibility_times, fragmentation_impact,
)
from polaris.infrastructure.network import InfrastructureNetwork
from polaris.utilities.geometry import normalise_unit
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

try:
    import networkx as nx
except Exception:  # pragma: no cover
    nx = None  # type: ignore[assignment]

log = get_logger("simulation.civi")

CIVI_DEFINITION = {
    "name": "Cascading Infrastructure Vulnerability Index",
    "acronym": "CIVI",
    "status": "EXPERIMENTAL research metric defined by this project",
    "not_a_standard": (
        "CIVI is not a published or established scientific standard. It was "
        "defined for this study, has not been validated against observed "
        "cascade outcomes, and must not be cited as an accepted measure."
    ),
    "formula": "CIVI_i = w_h * N_i + w_c * C_i + w_f * F_i + w_a * A_i",
    "components": {
        "N": "hazard exposure at the node, times a fragility multiplier",
        "C": "network criticality: 0.75 * betweenness + 0.25 * normalised degree",
        "F": "fragmentation impact: demand-weighted loss of largest component on removal",
        "A": "accessibility degradation: mean increase in travel time to nearest facility on removal",
    },
    "normalisation": "each component scaled to [0,1] by 2nd-98th percentile clipping across nodes",
    "default_weights": dict(config.CIVI_WEIGHTS),
    "assumptions": [
        "Static topology: no load redistribution, power flow or traffic reassignment.",
        "Facility-to-substation dependency inferred from proximity, not from published supply topology.",
        "Single-node removal for F and A; correlated multi-component failure is the cascade simulator's job.",
        "Equal default weights, because no empirical basis exists for any other choice.",
        "No validation against observed cascade severity; utility is unproven.",
    ],
    "fragility_multipliers": {
        "bridge_edge_adjacent": 1.45,
        "substation": 1.30,
        "hospital_or_shelter": 1.15,
        "ordinary_junction": 1.00,
    },
}

BETWEENNESS_LAMBDA = 0.75


@dataclass
class CiviResult:
    """Node-level and cell-level CIVI with its components and sensitivity."""

    node_ids: np.ndarray
    civi: np.ndarray
    components: dict[str, np.ndarray] = field(default_factory=dict)
    components_raw: dict[str, np.ndarray] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    cell_civi: np.ndarray | None = None
    fragility: np.ndarray | None = None
    sensitivity: dict[str, Any] = field(default_factory=dict)
    provenance: list[DatasetProvenance] = field(default_factory=list)

    def top_nodes(self, n: int = 20) -> list[dict[str, Any]]:
        order = np.argsort(-self.civi)[:n]
        return [
            {
                "node_id": int(self.node_ids[i]),
                "civi": float(self.civi[i]),
                **{f"component_{k}": float(v[i]) for k, v in self.components.items()},
                "fragility": float(self.fragility[i]) if self.fragility is not None else 1.0,
            }
            for i in order
        ]

    def summary(self) -> dict[str, Any]:
        return {
            "n_nodes": int(self.node_ids.size),
            "mean": float(np.mean(self.civi)) if self.civi.size else float("nan"),
            "median": float(np.median(self.civi)) if self.civi.size else float("nan"),
            "p90": float(np.percentile(self.civi, 90)) if self.civi.size else float("nan"),
            "max": float(np.max(self.civi)) if self.civi.size else float("nan"),
            "gini": _gini(self.civi),
            "weights": dict(self.weights),
            "component_means": {
                k: float(np.mean(v)) for k, v in self.components.items()
            },
            "rank_stability": self.sensitivity.get("rank_stability"),
        }


def _gini(x: np.ndarray) -> float:
    from polaris.utilities.geometry import gini

    return gini(x)


def _fragility_multipliers(net: InfrastructureNetwork, node_ids: np.ndarray) -> np.ndarray:
    """Per-node fragility, from asset class and bridge adjacency."""
    g = net.road_graph
    mult = np.ones(node_ids.size, dtype=float)
    idx = {int(n): i for i, n in enumerate(node_ids)}

    for u, v, d in g.edges(data=True):
        if d.get("bridge"):
            for n in (u, v):
                j = idx.get(int(n))
                if j is not None:
                    mult[j] = max(mult[j], CIVI_DEFINITION["fragility_multipliers"]["bridge_edge_adjacent"])
    for s in net.substations:
        j = idx.get(int(s["node_id"]))
        if j is not None:
            mult[j] = max(mult[j], CIVI_DEFINITION["fragility_multipliers"]["substation"])
    for f in net.facilities:
        if f["kind"] in ("hospital", "shelter"):
            j = idx.get(int(f["node_id"]))
            if j is not None:
                mult[j] = max(mult[j], CIVI_DEFINITION["fragility_multipliers"]["hospital_or_shelter"])
    return np.clip(mult, 0.0, 2.0)


def compute_civi(
    net: InfrastructureNetwork,
    metrics: NetworkMetrics,
    hazard_index: np.ndarray | None = None,
    weights: dict[str, float] | None = None,
    run_sensitivity: bool = True,
    ledger: ProvenanceLedger | None = None,
) -> CiviResult:
    """Compute CIVI for every node and aggregate to analysis cells."""
    weights = dict(weights or config.CIVI_WEIGHTS)
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("CIVI weights must sum to a positive value")
    weights = {k: v / total for k, v in weights.items()}

    node_ids = metrics.node_ids
    grid = net.grid
    g = net.road_graph

    # -- component N: hazard exposure x fragility -------------------------
    fragility = _fragility_multipliers(net, node_ids)
    if hazard_index is not None:
        from polaris.environmental.hazard import hazard_at_points

        lon = np.array([g.nodes[int(n)].get("lon", np.nan) for n in node_ids])
        lat = np.array([g.nodes[int(n)].get("lat", np.nan) for n in node_ids])
        hz = hazard_at_points(grid, hazard_index, lon, lat)
    else:
        hz = np.zeros(node_ids.size)
        log.warning(
            "no hazard index supplied; CIVI component N is identically zero and "
            "the index reduces to a purely topological measure"
        )
    N_raw = hz * fragility

    # -- component C: criticality -----------------------------------------
    bc = metrics.node_series("betweenness")
    deg = metrics.node_series("degree")
    deg_norm = deg / max(float(deg.max()), 1.0) if deg.size else deg
    C_raw = BETWEENNESS_LAMBDA * bc + (1.0 - BETWEENNESS_LAMBDA) * deg_norm

    # -- component F: fragmentation ---------------------------------------
    F_raw = metrics.node_series("fragmentation_impact")
    if F_raw.size == 0 or not np.any(F_raw > 0):
        frag = fragmentation_impact(net)
        F_raw = np.array([frag.get(int(n), 0.0) for n in node_ids])

    # -- component A: accessibility degradation ---------------------------
    # CIVI's definition requires the degradation caused by removing node i
    # individually. The NETWORK feature block carries a different quantity
    # (degradation at each node when the single most critical node is removed),
    # which is a regional shock probe and not what this formula asks for, so A
    # is computed here with its own per-node removal loop.
    A_raw, access_note = accessibility_degradation_per_node(net, node_ids)

    components_raw = {"hazard": N_raw, "criticality": C_raw,
                      "fragmentation": F_raw, "accessibility": A_raw}
    components = {k: normalise_unit(v) for k, v in components_raw.items()}

    civi = sum(weights[k] * components[k] for k in weights)
    civi = np.clip(np.asarray(civi, dtype=float), 0.0, 1.0)

    # -- cell aggregation --------------------------------------------------
    cells = np.array([int(g.nodes[int(n)].get("cell_id", -1)) for n in node_ids])
    demand = np.array([float(g.nodes[int(n)].get("population", 0.0) or 0.0) for n in node_ids])
    if demand.sum() <= 0:
        demand = np.ones(node_ids.size)
    cell_civi = np.full(grid.n_cells, np.nan)
    num = np.zeros(grid.n_cells)
    den = np.zeros(grid.n_cells)
    ok = cells >= 0
    np.add.at(num, cells[ok], civi[ok] * demand[ok])
    np.add.at(den, cells[ok], demand[ok])
    has = den > 0
    cell_civi[has] = num[has] / den[has]
    cell_civi = cell_civi.reshape(grid.shape)

    sens: dict[str, Any] = {}
    if run_sensitivity:
        sens = civi_sensitivity(components, weights)

    rec = DatasetProvenance(
        dataset_id="polaris__civi",
        provider="POLARIS",
        title="Cascading Infrastructure Vulnerability Index (experimental metric)",
        access_status="synthetic" if net.source == "synthetic" else "derived",
        spatial_resolution=f"node level, aggregated to {grid.resolution_m:.0f} m cells",
        temporal_resolution="per event window",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="POLARIS derived product",
        variables=["civi"] + [f"civi_component_{k}" for k in components],
        n_records=int(node_ids.size),
        extra={
            "definition": CIVI_DEFINITION,
            "weights_applied": weights,
            "sensitivity": sens,
            "betweenness_lambda": BETWEENNESS_LAMBDA,
        },
    )
    rec.add_step(f"Computed CIVI over {node_ids.size} nodes with weights {weights}")
    rec.add_step(
        "Components normalised to [0,1] by 2nd-98th percentile robust scaling "
        "across nodes"
    )
    rec.add_step(
        "Aggregated node CIVI to analysis cells as a demand-weighted mean; cells "
        "containing no node are left undefined rather than set to zero"
    )
    rec.add_step(f"Accessibility component: {access_note}")
    if hazard_index is None:
        rec.add_limitation(
            "No hazard field was supplied, so the hazard component is zero and "
            "CIVI is purely topological. It carries no information about the "
            "event in this configuration."
        )
    rec.add_limitation(
        "CIVI is an experimental metric defined by this project. It is not a "
        "published standard and has not been validated against observed cascade "
        "outcomes. Treat it as a hypothesis-generating ranking, not a risk score."
    )
    for a in CIVI_DEFINITION["assumptions"]:
        rec.add_limitation(f"Assumption: {a}")
    if sens.get("rank_stability") is not None:
        rec.add_step(
            f"Weight sensitivity: mean Spearman rank correlation "
            f"{sens['rank_stability']:.3f} across {sens['n_perturbations']} "
            "random reweightings"
        )
        if sens["rank_stability"] < 0.8:
            rec.add_limitation(
                f"CIVI rankings are sensitive to the weight choice (mean rank "
                f"correlation {sens['rank_stability']:.2f} under reweighting). "
                "Conclusions that depend on the exact ordering of nodes are not "
                "robust."
            )
    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info(
        "CIVI: mean %.3f, p90 %.3f, max %.3f, rank stability %s",
        float(civi.mean()) if civi.size else float("nan"),
        float(np.percentile(civi, 90)) if civi.size else float("nan"),
        float(civi.max()) if civi.size else float("nan"),
        sens.get("rank_stability"),
    )
    return CiviResult(
        node_ids=node_ids, civi=civi, components=components,
        components_raw=components_raw, weights=weights, cell_civi=cell_civi,
        fragility=fragility, sensitivity=sens, provenance=[rec],
    )


def civi_sensitivity(
    components: dict[str, np.ndarray],
    base_weights: dict[str, float],
    n_perturbations: int = 200,
    seed: int | None = None,
) -> dict[str, Any]:
    """How much does the CIVI ranking move when the weights move?

    Draws weight vectors from a Dirichlet distribution centred on the base
    weights and reports the Spearman rank correlation between each perturbed
    ranking and the base ranking, plus per-component one-at-a-time elasticity.

    This is reported with every CIVI result because an index built on
    judgement weights is only as meaningful as its stability under reasonable
    alternative judgements.
    """
    from scipy.stats import spearmanr

    rng = np.random.default_rng(config.RANDOM_SEED if seed is None else seed)
    keys = list(base_weights.keys())
    if not keys:
        return {}
    base = np.array([base_weights[k] for k in keys], dtype=float)
    M = np.column_stack([components[k] for k in keys])
    if M.shape[0] < 3:
        return {"note": "too few nodes for a meaningful sensitivity analysis"}

    base_score = M @ base

    # Dirichlet concentration 12 gives moderate spread around the base weights
    alpha = np.maximum(base * 12.0, 0.25)
    rhos = []
    top_overlap = []
    k_top = max(5, int(0.1 * M.shape[0]))
    base_top = set(np.argsort(-base_score)[:k_top].tolist())
    for _ in range(n_perturbations):
        w = rng.dirichlet(alpha)
        score = M @ w
        rho = spearmanr(base_score, score).statistic
        if np.isfinite(rho):
            rhos.append(float(rho))
        top = set(np.argsort(-score)[:k_top].tolist())
        top_overlap.append(len(top & base_top) / k_top)

    # one-at-a-time elasticity: set each weight to zero, renormalise, remeasure
    elasticity: dict[str, float] = {}
    for i, k in enumerate(keys):
        w = base.copy()
        w[i] = 0.0
        if w.sum() <= 0:
            elasticity[k] = float("nan")
            continue
        w = w / w.sum()
        rho = spearmanr(base_score, M @ w).statistic
        elasticity[k] = float(1.0 - rho) if np.isfinite(rho) else float("nan")

    return {
        "n_perturbations": n_perturbations,
        "rank_stability": float(np.mean(rhos)) if rhos else float("nan"),
        "rank_stability_p05": float(np.percentile(rhos, 5)) if rhos else float("nan"),
        "top_decile_overlap_mean": float(np.mean(top_overlap)) if top_overlap else float("nan"),
        "drop_one_elasticity": elasticity,
        "most_influential_component": (
            max(elasticity, key=lambda k: (elasticity[k] if np.isfinite(elasticity[k]) else -1))
            if elasticity else None
        ),
        "method": (
            "Dirichlet-perturbed weights (concentration 12 x base) compared with "
            "the base ranking by Spearman correlation; drop-one elasticity is "
            "1 minus the rank correlation when a component's weight is removed."
        ),
    }


def accessibility_degradation_per_node(
    net: InfrastructureNetwork,
    node_ids: np.ndarray,
    candidate_limit: int = 600,
    demand_weight: np.ndarray | None = None,
) -> tuple[np.ndarray, str]:
    r"""Per-node accessibility degradation, as CIVI's component :math:`A` defines it.

    For each candidate node :math:`i`, removes :math:`i` and measures the
    demand-weighted mean increase in travel time from every remaining node to
    its nearest hospital or shelter. Nodes made unreachable are charged a
    penalty of twice the worst finite baseline travel time, so disconnection
    scores worse than any delay instead of silently dropping out of the mean.

    Cost is one multi-source Dijkstra per candidate. Above ``candidate_limit``
    nodes the evaluation is restricted to articulation points plus the
    highest-degree nodes, since every other node's removal leaves shortest
    paths almost unchanged; the restriction is returned in the note so it
    reaches provenance.
    """
    g = net.road_graph
    if g.number_of_nodes() == 0:
        return np.zeros(node_ids.size), "empty graph; component A is zero"

    facility_nodes = net.facility_nodes(("hospital", "shelter"))
    if not facility_nodes:
        return (
            np.zeros(node_ids.size),
            "no hospitals or shelters in the network, so travel-time degradation "
            "is undefined and component A is zero",
        )

    baseline = accessibility_times(net, target_nodes=facility_nodes)
    finite_base = baseline[np.isfinite(baseline)]
    if finite_base.size == 0:
        return (
            np.zeros(node_ids.size),
            "no node can reach a facility even before any removal; component A is zero",
        )
    penalty = 2.0 * float(finite_base.max())

    if demand_weight is None:
        pop = np.array(
            [float(g.nodes[int(n)].get("population", 0.0) or 0.0) for n in node_ids]
        )
        demand_weight = pop if pop.sum() > 0 else np.ones(node_ids.size)
    w = np.asarray(demand_weight, dtype=float)

    def _weighted_mean(times: np.ndarray, exclude: int | None) -> float:
        t = np.where(np.isfinite(times), times, penalty)
        ww = w.copy()
        if exclude is not None:
            ww[exclude] = 0.0
        tot = ww.sum()
        return float(np.sum(ww * t) / tot) if tot > 0 else float("nan")

    base_mean_all = _weighted_mean(baseline, None)

    if node_ids.size <= candidate_limit:
        candidates = list(range(node_ids.size))
        note = (
            f"per-node removal evaluated for all {node_ids.size} nodes; "
            f"unreachable nodes charged a {penalty:.1f} min penalty"
        )
    else:
        arts = set(int(n) for n in nx.articulation_points(g))
        by_deg = sorted(g.degree, key=lambda t: t[1], reverse=True)
        top = {int(n) for n, _ in by_deg[: candidate_limit // 2]}
        keep = arts | top
        candidates = [i for i, n in enumerate(node_ids) if int(n) in keep]
        note = (
            f"per-node removal restricted to {len(candidates)} candidates "
            f"({len(arts)} articulation points plus top-degree nodes) out of "
            f"{node_ids.size}; other nodes take 0 because their removal leaves "
            "shortest paths essentially unchanged"
        )

    out = np.zeros(node_ids.size, dtype=float)
    for i in candidates:
        n = int(node_ids[i])
        remaining_targets = [t for t in facility_nodes if int(t) != n]
        if not remaining_targets:
            out[i] = penalty
            continue
        after = accessibility_times(
            net, target_nodes=remaining_targets, removed_nodes=[n]
        )
        out[i] = max(0.0, _weighted_mean(after, i) - base_mean_all)

    log.info(
        "CIVI component A: %d candidates, mean degradation %.2f min, max %.2f min",
        len(candidates), float(out.mean()), float(out.max()),
    )
    return out, note
