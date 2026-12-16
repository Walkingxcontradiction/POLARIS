"""Network metrics: centrality, connectivity, accessibility and fragmentation.

These produce the NETWORK feature block, which is the distinguishing input of
Model C. Every metric is computed on the road graph or the dependency graph as
appropriate and then aggregated to analysis cells.

Computational note: exact betweenness is O(VE). For graphs above
``EXACT_BETWEENNESS_MAX_NODES`` nodes POLARIS switches to Brandes' pivot
sampling with a fixed seed, and records the sample size in provenance, because
an approximation that is not declared is indistinguishable from a bug.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.geospatial.grid import GeoGrid
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .network import InfrastructureNetwork

log = get_logger("infrastructure.metrics")

try:
    import networkx as nx

    HAS_NETWORKX = True
except Exception:  # pragma: no cover
    nx = None  # type: ignore[assignment]
    HAS_NETWORKX = False

EXACT_BETWEENNESS_MAX_NODES = 1200
BETWEENNESS_SAMPLE_K = 400
FRAGMENTATION_CANDIDATE_LIMIT = 500


@dataclass
class NetworkMetrics:
    """Node-level and cell-level network metrics with provenance."""

    node_metrics: dict[str, np.ndarray] = field(default_factory=dict)
    edge_metrics: dict[str, np.ndarray] = field(default_factory=dict)
    cell_metrics: dict[str, np.ndarray] = field(default_factory=dict)
    node_ids: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=int))
    graph_summary: dict[str, Any] = field(default_factory=dict)
    provenance: list[DatasetProvenance] = field(default_factory=list)
    approximations: list[str] = field(default_factory=list)

    def node_series(self, name: str) -> np.ndarray:
        return self.node_metrics.get(name, np.zeros(self.node_ids.size))


def _node_order(net: InfrastructureNetwork) -> np.ndarray:
    return np.array(sorted(net.road_graph.nodes()), dtype=int)


def _betweenness(graph: Any, weight: str = "travel_time_min") -> tuple[dict, str]:
    n = graph.number_of_nodes()
    if n == 0:
        return {}, "empty graph"
    if n <= EXACT_BETWEENNESS_MAX_NODES:
        return (
            nx.betweenness_centrality(graph, weight=weight, normalized=True),
            f"exact (n={n})",
        )
    k = min(BETWEENNESS_SAMPLE_K, n)
    bc = nx.betweenness_centrality(
        graph, k=k, weight=weight, normalized=True, seed=config.RANDOM_SEED
    )
    return bc, f"approximate, Brandes pivot sampling with k={k} of n={n}, seed={config.RANDOM_SEED}"


def accessibility_times(
    net: InfrastructureNetwork,
    target_nodes: Sequence[int] | None = None,
    weight: str = "travel_time_min",
    removed_nodes: Sequence[int] | None = None,
) -> np.ndarray:
    """Minutes from every node to its nearest target, by shortest path.

    Implemented as a single multi-source Dijkstra from the target set, which is
    equivalent to per-node nearest-target search on an undirected graph and far
    cheaper. Unreachable nodes get ``inf``; callers decide how to represent
    that rather than having a sentinel silently baked in.
    """
    g = net.road_graph
    order = _node_order(net)
    if target_nodes is None:
        target_nodes = net.facility_nodes(("hospital", "shelter"))
    targets = [int(t) for t in target_nodes if t in g]

    if removed_nodes:
        g = g.copy()
        g.remove_nodes_from([int(n) for n in removed_nodes if n in g])
        targets = [t for t in targets if t in g]

    out = np.full(order.size, np.inf)
    if not targets:
        return out

    dist = nx.multi_source_dijkstra_path_length(g, sources=set(targets), weight=weight)
    idx = {int(n): i for i, n in enumerate(order)}
    for node, d in dist.items():
        j = idx.get(int(node))
        if j is not None:
            out[j] = float(d)
    return out


def fragmentation_impact(
    net: InfrastructureNetwork,
    candidate_nodes: Sequence[int] | None = None,
    demand_weight: np.ndarray | None = None,
) -> dict[int, float]:
    r"""Per-node network fragmentation impact.

    For node :math:`i`, the impact is the demand-weighted share of the
    *remaining* network that is cut off from the largest connected component
    when :math:`i` is removed:

    .. math::

        F_i = 1 - \frac{W(\mathrm{LCC}(G - i))}{W(G - i)}

    where :math:`W(\cdot)` sums node demand weights (population when known,
    uniform otherwise).

    The denominator is :math:`W(G - i)`, the weight of the network after
    removal, and not :math:`W(\mathrm{LCC}(G))`. That distinction is the whole
    point of the metric. Normalising by the original network would make
    :math:`F_i` positive for every node, since removing any node necessarily
    shrinks the component by at least its own weight: a node on a perfectly
    redundant ring would score :math:`1/n` rather than zero, and the metric
    would be measuring node weight rather than fragmentation. With the
    remaining-network denominator, a node whose removal leaves the rest
    connected scores exactly zero, an articulation point scores the share of
    demand it isolates, and a node joining two equal halves scores 0.5.

    Cost is O(V(V+E)). Above ``FRAGMENTATION_CANDIDATE_LIMIT`` nodes POLARIS
    evaluates only articulation points plus the highest-degree nodes, and
    records that restriction, because no other node can have non-zero impact
    under this definition.
    """
    g = net.road_graph
    order = _node_order(net)
    if order.size == 0:
        return {}

    if demand_weight is None:
        pop = np.array(
            [float(g.nodes[int(n)].get("population", 0.0) or 0.0) for n in order]
        )
        demand_weight = pop if pop.sum() > 0 else np.ones(order.size)
    w = {int(n): float(demand_weight[i]) for i, n in enumerate(order)}

    def lcc_weight(graph: Any) -> float:
        if graph.number_of_nodes() == 0:
            return 0.0
        comps = nx.connected_components(graph)
        return max((sum(w.get(int(n), 0.0) for n in c) for c in comps), default=0.0)

    def total_weight(graph: Any) -> float:
        return sum(w.get(int(n), 0.0) for n in graph.nodes())

    if total_weight(g) <= 0:
        return {int(n): 0.0 for n in order}

    if candidate_nodes is None:
        if order.size <= FRAGMENTATION_CANDIDATE_LIMIT:
            candidates = [int(n) for n in order]
        else:
            arts = set(int(n) for n in nx.articulation_points(g))
            by_deg = sorted(g.degree, key=lambda t: t[1], reverse=True)
            top = {int(n) for n, _ in by_deg[: FRAGMENTATION_CANDIDATE_LIMIT // 2]}
            candidates = sorted(arts | top)
            log.info(
                "fragmentation restricted to %d candidates (%d articulation points "
                "plus top-degree nodes) out of %d",
                len(candidates), len(arts), order.size,
            )
    else:
        candidates = [int(n) for n in candidate_nodes if n in g]

    impact: dict[int, float] = {int(n): 0.0 for n in order}
    for n in candidates:
        h = g.copy()
        h.remove_node(n)
        remaining = total_weight(h)
        if remaining <= 0:
            impact[n] = 0.0
            continue
        impact[n] = max(0.0, 1.0 - lcc_weight(h) / remaining)
    return impact


def aggregate_node_metric_to_grid(
    grid: GeoGrid,
    net: InfrastructureNetwork,
    values: np.ndarray,
    how: str = "mean",
    fill: float = 0.0,
) -> np.ndarray:
    """Aggregate a per-node metric onto analysis cells."""
    order = _node_order(net)
    if order.size == 0:
        return np.full(grid.shape, fill)
    cells = np.array(
        [int(net.road_graph.nodes[int(n)].get("cell_id", -1)) for n in order]
    )
    vals = np.asarray(values, dtype=float)
    ok = (cells >= 0) & np.isfinite(vals)

    acc = np.zeros(grid.n_cells)
    cnt = np.zeros(grid.n_cells)
    if how == "max":
        acc[:] = -np.inf
    for c, v in zip(cells[ok], vals[ok]):
        if how == "max":
            acc[c] = max(acc[c], v)
        else:
            acc[c] += v
        cnt[c] += 1

    out = np.full(grid.n_cells, fill, dtype=float)
    has = cnt > 0
    if how == "mean":
        out[has] = acc[has] / cnt[has]
    elif how == "sum":
        out[has] = acc[has]
    elif how == "max":
        out[has] = acc[has]
    else:
        raise ValueError(f"unknown aggregation {how!r}")
    return out.reshape(grid.shape)


def compute_network_metrics(
    net: InfrastructureNetwork,
    hazard_index: np.ndarray | None = None,
    ledger: ProvenanceLedger | None = None,
) -> NetworkMetrics:
    """Compute the full NETWORK feature block."""
    if not HAS_NETWORKX:
        raise ImportError("networkx is required for network metrics")

    g = net.road_graph
    grid = net.grid
    order = _node_order(net)
    approximations: list[str] = []
    steps: list[str] = []

    # -- node centrality ---------------------------------------------------
    bc, bc_note = _betweenness(g, "travel_time_min")
    if "approximate" in bc_note:
        approximations.append(f"node betweenness: {bc_note}")
    steps.append(f"Node betweenness centrality computed, {bc_note}")
    node_bc = np.array([bc.get(int(n), 0.0) for n in order])

    degree = np.array([g.degree(int(n)) for n in order], dtype=float)
    try:
        closeness = nx.closeness_centrality(g, distance="travel_time_min")
    except Exception:
        closeness = {}
    node_close = np.array([closeness.get(int(n), 0.0) for n in order])

    # -- edge centrality ---------------------------------------------------
    n_nodes = g.number_of_nodes()
    if n_nodes <= EXACT_BETWEENNESS_MAX_NODES:
        ebc = nx.edge_betweenness_centrality(g, weight="travel_time_min", normalized=True)
        ebc_note = f"exact (n={n_nodes})"
    else:
        k = min(BETWEENNESS_SAMPLE_K, n_nodes)
        ebc = nx.edge_betweenness_centrality(
            g, k=k, weight="travel_time_min", normalized=True, seed=config.RANDOM_SEED
        )
        ebc_note = f"approximate with k={k}"
        approximations.append(f"edge betweenness: {ebc_note}")
    steps.append(f"Edge betweenness centrality computed, {ebc_note}")

    # per-node mean of incident edge betweenness, for cell aggregation
    node_ebc = np.zeros(order.size)
    idx = {int(n): i for i, n in enumerate(order)}
    counts = np.zeros(order.size)
    for (u, v), val in ebc.items():
        for n in (u, v):
            j = idx.get(int(n))
            if j is not None:
                node_ebc[j] += float(val)
                counts[j] += 1
    node_ebc = np.where(counts > 0, node_ebc / np.maximum(counts, 1), 0.0)

    # -- articulation and connectivity ------------------------------------
    arts = set(int(n) for n in nx.articulation_points(g))
    is_art = np.array([1.0 if int(n) in arts else 0.0 for n in order])
    steps.append(f"Identified {len(arts)} articulation points")

    # local k-edge connectivity: expensive globally, so use the degree-based
    # upper bound and the local min-cut only for articulation neighbourhoods
    k_edge = np.minimum(degree, 3.0)
    for n in arts:
        j = idx.get(int(n))
        if j is not None:
            k_edge[j] = 1.0
    approximations.append(
        "local k-edge connectivity approximated as min(degree, 3), set to 1 at "
        "articulation points. Exact local edge connectivity requires a min-cut "
        "per node pair and was not computed."
    )

    # -- accessibility and fragmentation ----------------------------------
    access = accessibility_times(net)
    reachable = np.isfinite(access)
    steps.append(
        f"Accessibility to nearest hospital or shelter by multi-source Dijkstra; "
        f"{int(reachable.sum())}/{order.size} nodes reachable"
    )

    frag = fragmentation_impact(net)
    node_frag = np.array([frag.get(int(n), 0.0) for n in order])
    steps.append(
        f"Fragmentation impact evaluated for {int((node_frag > 0).sum())} nodes "
        "with non-zero effect"
    )

    # degradation: remove the single highest-fragmentation node and remeasure
    worst = int(order[int(np.argmax(node_frag))]) if order.size else None
    if worst is not None and node_frag.max() > 0:
        access_degraded = accessibility_times(net, removed_nodes=[worst])
        steps.append(
            f"Accessibility degradation measured by removing the highest-impact "
            f"node ({worst})"
        )
    else:
        access_degraded = access.copy()
        steps.append(
            "No node has non-zero fragmentation impact, so accessibility "
            "degradation is identically zero"
        )

    finite_both = np.isfinite(access) & np.isfinite(access_degraded)
    degradation = np.zeros(order.size)
    degradation[finite_both] = (
        access_degraded[finite_both] - access[finite_both]
    )
    # a node made unreachable is a worse outcome than any finite delay; record
    # it as such rather than dropping it
    became_unreachable = np.isfinite(access) & ~np.isfinite(access_degraded)
    if became_unreachable.any():
        penalty = float(np.nanmax(access[np.isfinite(access)])) * 2.0
        degradation[became_unreachable] = penalty
        steps.append(
            f"{int(became_unreachable.sum())} node(s) became unreachable; assigned "
            f"a degradation penalty of {penalty:.1f} min (twice the worst finite "
            "access time) rather than being dropped"
        )

    # -- dependency graph --------------------------------------------------
    dg = net.dependency_graph
    dep_in = np.zeros(order.size)
    for dn, data in dg.nodes(data=True):
        nid = data.get("node_id")
        if nid is None:
            continue
        j = idx.get(int(nid))
        if j is not None:
            dep_in[j] += dg.in_degree(dn)
    steps.append(
        f"Dependency in-degree aggregated from the directed dependency graph "
        f"({dg.number_of_nodes()} nodes, {dg.number_of_edges()} edges)"
    )

    node_metrics = {
        "betweenness": node_bc,
        "edge_betweenness_mean": node_ebc,
        "degree": degree,
        "closeness": node_close,
        "is_articulation": is_art,
        "k_edge_connectivity": k_edge,
        "facility_access_time_min": access,
        "access_time_degradation_min": degradation,
        "fragmentation_impact": node_frag,
        "dependency_in_degree": dep_in,
    }

    # -- aggregate to cells ------------------------------------------------
    access_for_grid = np.where(np.isfinite(access), access, np.nan)
    finite_access = access_for_grid[np.isfinite(access_for_grid)]
    unreachable_fill = (
        float(np.nanmax(finite_access)) * 1.5 if finite_access.size else 0.0
    )
    access_filled = np.where(np.isfinite(access_for_grid), access_for_grid, unreachable_fill)

    cell_metrics = {
        "edge_betweenness_mean": aggregate_node_metric_to_grid(grid, net, node_ebc, "mean"),
        "node_betweenness_max": aggregate_node_metric_to_grid(grid, net, node_bc, "max"),
        "articulation_node_count": aggregate_node_metric_to_grid(grid, net, is_art, "sum"),
        "k_edge_connectivity_mean": aggregate_node_metric_to_grid(grid, net, k_edge, "mean"),
        "facility_access_time_min": aggregate_node_metric_to_grid(
            grid, net, access_filled, "mean", fill=unreachable_fill),
        "access_time_degradation_min": aggregate_node_metric_to_grid(
            grid, net, degradation, "mean"),
        "fragmentation_impact": aggregate_node_metric_to_grid(grid, net, node_frag, "max"),
        "dependency_in_degree_mean": aggregate_node_metric_to_grid(grid, net, dep_in, "mean"),
    }

    summary = {
        **net.describe(),
        "n_articulation_points": len(arts),
        "mean_betweenness": float(node_bc.mean()) if order.size else 0.0,
        "max_betweenness": float(node_bc.max()) if order.size else 0.0,
        "mean_access_time_min": float(np.nanmean(finite_access)) if finite_access.size else float("nan"),
        "p90_access_time_min": (
            float(np.nanpercentile(finite_access, 90)) if finite_access.size else float("nan")
        ),
        "n_unreachable_nodes": int((~reachable).sum()),
        "max_fragmentation_impact": float(node_frag.max()) if order.size else 0.0,
        "betweenness_method": bc_note,
        "unreachable_fill_min": unreachable_fill,
    }

    rec = DatasetProvenance(
        dataset_id="polaris__network_metrics",
        provider="POLARIS",
        title="Infrastructure network metrics (NETWORK feature block)",
        access_status="synthetic" if net.source == "synthetic" else "derived",
        spatial_resolution=f"{grid.resolution_m:.0f} m (cell aggregates from node metrics)",
        temporal_resolution="static",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="POLARIS derived product",
        variables=sorted(cell_metrics.keys()),
        n_records=int(grid.n_cells),
        extra={"graph_summary": summary},
    )
    for s in steps:
        rec.add_step(s)
    for a in approximations:
        rec.add_limitation(f"Approximation: {a}")
    rec.add_limitation(
        "Cell aggregates are defined only where graph nodes fall inside a cell. "
        f"Cells without nodes take a fill value (0 for counts, "
        f"{unreachable_fill:.1f} min for access time), which is an assumption, not "
        "a measurement, and is visible as structured missingness in the maps."
    )
    rec.add_limitation(
        "Centrality on a road graph measures topological position under a "
        "shortest-travel-time assumption. It is not observed traffic flow and "
        "does not account for capacity, congestion or demand."
    )
    rec.add_limitation(
        "Accessibility degradation is measured for a single worst-node removal. "
        "It is a sensitivity probe, not a forecast of what any real outage would do."
    )
    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info(
        "network metrics: %d nodes, %d articulation points, mean access %.1f min",
        order.size, len(arts), summary["mean_access_time_min"],
    )
    return NetworkMetrics(
        node_metrics=node_metrics,
        edge_metrics={"betweenness": np.array(list(ebc.values()))},
        cell_metrics=cell_metrics,
        node_ids=order,
        graph_summary=summary,
        provenance=[rec],
        approximations=approximations,
    )
