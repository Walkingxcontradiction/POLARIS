"""Network construction, metrics and exposure features."""
from __future__ import annotations

import networkx as nx
import numpy as np
import pytest

from polaris.infrastructure import (
    accessibility_times, aggregate_node_metric_to_grid, compute_network_metrics,
    fragmentation_impact,
)


def test_network_is_connected_after_repair(pipeline):
    net = pipeline.network
    assert net.n_nodes > 0
    assert net.n_components == 1
    assert net.giant_component_frac == 1.0


def test_mean_degree_is_road_like(pipeline):
    """Real road networks sit near degree 2.5 to 3, not 5."""
    d = pipeline.network.describe()
    assert 2.0 < d["mean_degree"] < 3.6


def test_articulation_points_exist(pipeline):
    """A network with no articulation points cannot exhibit fragmentation."""
    arts = list(nx.articulation_points(pipeline.network.road_graph))
    assert len(arts) > 0


def test_nothing_is_marked_verified(pipeline):
    breakdown = pipeline.network.verification_breakdown()
    assert breakdown
    assert "verified" not in [k.lower() for k in breakdown]


def test_dependency_graph_is_directed_with_layers(pipeline):
    dg = pipeline.network.dependency_graph
    assert dg.is_directed()
    layers = {d.get("layer") for _, d in dg.nodes(data=True)}
    assert "power" in layers
    assert "service" in layers


def test_dependency_assumptions_are_recorded(pipeline):
    assert pipeline.network.assumptions
    assert any("proximity" in a.lower() for a in pipeline.network.assumptions)
    rec = pipeline.ledger.require("polaris__infrastructure_network")
    assert len(rec.limitations) >= 3


def test_accessibility_is_finite_and_positive(pipeline):
    t = accessibility_times(pipeline.network)
    assert t.size == pipeline.network.n_nodes
    assert np.isfinite(t).mean() > 0.9
    assert np.all(t[np.isfinite(t)] >= 0)


def test_facility_nodes_have_zero_access_time(pipeline):
    net = pipeline.network
    t = accessibility_times(net)
    order = np.array(sorted(net.road_graph.nodes()))
    idx = {int(n): i for i, n in enumerate(order)}
    for fn in net.facility_nodes(("hospital", "shelter"))[:5]:
        assert t[idx[int(fn)]] == pytest.approx(0.0, abs=1e-9)


def test_removing_nodes_cannot_improve_accessibility(pipeline):
    net = pipeline.network
    before = accessibility_times(net)
    worst = int(np.argmax(np.nan_to_num(before, nan=0.0)))
    order = np.array(sorted(net.road_graph.nodes()))
    after = accessibility_times(net, removed_nodes=[int(order[worst])])
    both = np.isfinite(before) & np.isfinite(after)
    assert np.all(after[both] >= before[both] - 1e-9)


def test_fragmentation_impact_is_bounded(pipeline):
    frag = fragmentation_impact(pipeline.network)
    vals = np.array(list(frag.values()))
    assert np.all(vals >= 0.0)
    assert np.all(vals <= 1.0)
    assert vals.max() > 0        # a road-like network must have cut vertices


def test_fragmentation_zero_on_a_cycle():
    """Every node of a ring is redundant, so no removal fragments it."""
    from polaris.infrastructure.network import InfrastructureNetwork

    g = nx.cycle_graph(10)
    for n in g.nodes():
        g.nodes[n].update(x=float(n), y=0.0, population=1.0, cell_id=n)
    for u, v in g.edges():
        g[u][v].update(length_m=1000.0, travel_time_min=1.0)
    net = InfrastructureNetwork(
        grid=None, road_graph=g, dependency_graph=nx.DiGraph(),
        node_table={}, source="test",
    )
    frag = fragmentation_impact(net)
    assert max(frag.values()) == pytest.approx(0.0, abs=1e-9)


def test_fragmentation_high_on_a_bridge_node():
    """Two cliques joined by one node: removing it halves the network."""
    from polaris.infrastructure.network import InfrastructureNetwork

    g = nx.Graph()
    for a, b in [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (2, 6), (6, 3)]:
        g.add_edge(a, b, length_m=1000.0, travel_time_min=1.0)
    for n in g.nodes():
        g.nodes[n].update(x=float(n), y=0.0, population=1.0, cell_id=n)
    net = InfrastructureNetwork(
        grid=None, road_graph=g, dependency_graph=nx.DiGraph(),
        node_table={}, source="test",
    )
    frag = fragmentation_impact(net)
    assert frag[6] > 0.4         # the cut vertex
    assert frag[0] == pytest.approx(0.0, abs=1e-9)


def test_network_metrics_produce_all_declared_cell_features(pipeline):
    import config

    cells = pipeline.network_metrics.cell_metrics
    for f in config.NETWORK_FEATURES:
        if f in ("civi_mean", "civi_max"):
            continue      # supplied by the CIVI subsystem, not the metrics layer
        assert f in cells, f"missing network cell feature {f}"
        assert cells[f].shape == pipeline.grid.shape


def test_approximations_are_declared(pipeline):
    rec = pipeline.ledger.require("polaris__network_metrics")
    assert any("Approximation" in l for l in rec.limitations)
    assert pipeline.network_metrics.graph_summary["betweenness_method"]


def test_aggregate_to_grid_respects_shape(pipeline):
    vals = np.ones(pipeline.network_metrics.node_ids.size)
    out = aggregate_node_metric_to_grid(pipeline.grid, pipeline.network, vals, "sum")
    assert out.shape == pipeline.grid.shape
    assert out.sum() == pytest.approx(float(vals.size), rel=0.01)


def test_exposure_counts_are_non_negative(pipeline):
    for name, arr in pipeline.exposure.fields.items():
        if "count" in name or name.startswith("road_km") or name == "population":
            assert np.all(np.asarray(arr) >= -1e-9), name


def test_road_length_excludes_synthetic_bridges(pipeline):
    """Connectivity repairs must never be counted as mapped road."""
    net = pipeline.network
    repair_km = sum(
        d.get("length_m", 0.0) for _, _, d in net.road_graph.edges(data=True)
        if d.get("synthetic_bridge")
    ) / 1000.0
    counted = float(pipeline.exposure.fields["road_km"].sum())
    assert counted <= net.total_length_km - repair_km + 1e-6
