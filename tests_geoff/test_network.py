"""Tests for the routable road network and road conditions."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.impact.network import (
    OVER_SNOW_SPEED_KPH, RoadCondition, RoadNetwork, apply_condition,
    mark_routable_core,
)


class _Feat:
    """A minimal stand-in for an OSM way."""

    def __init__(self, osm_id, cls, geom, bridge=False, name=""):
        self.osm_id, self.name = osm_id, name
        self.tags = {"highway": cls}
        self.geometry = geom
        self._bridge = bridge

    @property
    def road_class(self):
        return self.tags["highway"]

    @property
    def is_bridge(self):
        return self._bridge

    @property
    def is_tunnel(self):
        return False


class _Bundle:
    def __init__(self, roads):
        self._roads = roads

    @property
    def roads(self):
        return self._roads


def _chain(n=5, lon0=77.0, lat0=32.2, step=0.01, cls="primary", wid="w"):
    return _Feat(wid, cls,
                 [(lon0 + i * step, lat0) for i in range(n)])


class TestConditions:
    def test_clear_closes_nothing(self):
        c = RoadCondition.clear()
        assert c.closed == set()
        assert c.factor_for("primary") == 1.0

    def test_deeper_snow_closes_more_classes(self):
        prev = -1
        for cm in (5, 15, 25, 35, 45):
            n = len(RoadCondition.from_snow(cm).closed)
            assert n >= prev
            prev = n

    def test_local_roads_close_before_trunk(self):
        c = RoadCondition.from_snow(20.0)
        assert "residential" in c.closed
        assert "trunk" not in c.closed

    def test_closed_class_has_zero_factor(self):
        c = RoadCondition.from_snow(50.0)
        assert c.factor_for("residential") == 0.0

    def test_link_classes_inherit_their_parent(self):
        c = RoadCondition.from_snow(20.0)
        assert c.factor_for("primary_link") == c.factor_for("primary")

    def test_basis_is_always_recorded(self):
        assert RoadCondition.from_snow(12.0).basis
        assert RoadCondition.clear().basis


class TestBuild:
    def test_ways_sharing_coordinates_become_one_network(self):
        """Without coordinate snapping the graph is a pile of disconnected
        ways and every accessibility result is meaningless."""
        import networkx as nx

        a = _Feat("a", "primary", [(77.0, 32.2), (77.01, 32.2)])
        b = _Feat("b", "primary", [(77.01, 32.2), (77.02, 32.2)])
        net = __import__(
            "geoff.impact.network", fromlist=["build_road_network"]
        ).build_road_network(_Bundle([a, b]))
        assert net.n_nodes == 3
        assert nx.number_connected_components(net.graph) == 1

    def test_footways_are_excluded(self):
        from geoff.impact.network import build_road_network

        f = _Feat("f", "footway", [(77.0, 32.2), (77.01, 32.2)])
        net = build_road_network(_Bundle([f]))
        assert net.n_edges == 0
        assert any("not motorable" in w for w in net.warnings)

    def test_travel_time_scales_with_class(self):
        from geoff.impact.network import build_road_network

        fast = build_road_network(_Bundle([_chain(cls="trunk")]))
        slow = build_road_network(_Bundle([_chain(cls="track")]))
        apply_condition(fast, RoadCondition.clear())
        apply_condition(slow, RoadCondition.clear())
        tf = sum(d["travel_time_min"] for _, _, d in fast.graph.edges(data=True))
        ts = sum(d["travel_time_min"] for _, _, d in slow.graph.edges(data=True))
        assert ts > tf * 2

    def test_mountain_speeds_are_not_motorway_speeds(self):
        """A flat-country default would make every journey implausibly fast."""
        assert gcfg.MOUNTAIN_ROAD_SPEEDS_KPH["primary"] <= 45


class TestEffectiveTime:
    def test_closed_edges_get_a_walking_time_not_infinity(self):
        """The binary vehicle metric saturates in this valley; the effective
        time keeps a graded signal."""
        from geoff.impact.network import build_road_network

        net = build_road_network(_Bundle([_chain(cls="residential")]))
        apply_condition(net, RoadCondition.from_snow(40.0))
        for _, _, d in net.graph.edges(data=True):
            assert d["travel_time_min"] == float("inf")
            assert np.isfinite(d["effective_time_min"])
            assert d["effective_time_min"] > d["base_time_min"]

    def test_walking_pace_is_slow(self):
        assert OVER_SNOW_SPEED_KPH <= 4.0

    def test_open_edges_have_equal_times(self):
        from geoff.impact.network import build_road_network

        net = build_road_network(_Bundle([_chain(cls="trunk")]))
        apply_condition(net, RoadCondition.clear())
        for _, _, d in net.graph.edges(data=True):
            assert d["travel_time_min"] == d["effective_time_min"]


class TestRoutableCore:
    def test_core_excludes_components_without_a_facility(self):
        """The bug this prevents: Solang Valley snapped to a seven-node
        service loop 43 m away and was reported as having no road access."""
        from geoff.impact.network import build_road_network

        main = _Feat("m", "primary",
                     [(77.0, 32.2), (77.01, 32.2), (77.02, 32.2)])
        orphan = _Feat("o", "service", [(77.20, 32.40), (77.201, 32.40)])
        net = build_road_network(_Bundle([main, orphan]))
        facility = {"position": [77.0, 32.2, 2000.0], "kind": "hospital"}
        n = mark_routable_core(net, [facility])
        assert n == 3
        assert all(net.node_coords[i][0] < 77.1 for i in net.core_nodes)

    def test_snapping_respects_the_core(self):
        from geoff.impact.network import build_road_network

        main = _Feat("m", "primary", [(77.0, 32.2), (77.01, 32.2)])
        orphan = _Feat("o", "service", [(77.05, 32.2), (77.0501, 32.2)])
        net = build_road_network(_Bundle([main, orphan]))
        mark_routable_core(net, [{"position": [77.0, 32.2, 0], "kind": "hospital"}])
        # a point beside the orphan must still snap into the core
        node = net.nearest_node(77.0502, 32.2, restrict_to=net.core_nodes)
        assert net.node_coords[node][0] <= 77.011

    def test_falls_back_loudly_when_no_facility_snaps(self):
        from geoff.impact.network import build_road_network

        net = build_road_network(_Bundle([_chain()]))
        mark_routable_core(net, [])
        assert net.core_nodes
        assert any("unreliable" in w for w in net.warnings)


class TestGradients:
    def test_short_edges_get_no_gradient(self):
        """A 5 m segment cannot resolve a gradient from a 30 m DEM; filling
        one in produced 178% road grades."""
        from geoff.impact.network import build_road_network

        class _T:
            def sample_bilinear(self, lon, lat):
                return np.asarray(lon, dtype=float) * 0 + np.linspace(
                    2000, 2100, np.size(lon)
                )

        short = _Feat("s", "track",
                      [(77.0, 32.2), (77.00005, 32.2), (77.0001, 32.2)])
        net = build_road_network(_Bundle([short]), terrain=_T())
        grads = [d.get("gradient_pct") for _, _, d in net.graph.edges(data=True)]
        assert all(g is None for g in grads)
        assert any("DEM" in w for w in net.warnings)
