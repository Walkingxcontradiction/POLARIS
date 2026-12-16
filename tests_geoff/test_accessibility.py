"""Tests for Time to Essential Services and access degradation."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.impact.accessibility import (
    _multi_source_times, _networkx_times, isolation_report,
    time_to_essential_services,
)
from geoff.impact.network import RoadCondition, build_road_network, mark_routable_core
from tests_geoff.test_network import _Bundle, _Feat


def _line_network(n=6, step=0.01):
    """A straight road, so distances and times are hand-checkable."""
    way = _Feat("w", "primary",
                [(77.0 + i * step, 32.2) for i in range(n)])
    return build_road_network(_Bundle([way]))


def _pt(lon, lat, kind, name, pop=None):
    d = {"position": [lon, lat, 2000.0], "kind": kind, "name": name,
         "osm_id": name, "elevation_m": 2000.0, "population": pop}
    return d


class TestTTES:
    def test_nearer_settlements_have_shorter_times(self):
        net = _line_network()
        mark_routable_core(net, [_pt(77.0, 32.2, "hospital", "H")])
        r = time_to_essential_services(
            net, [_pt(77.01, 32.2, "settlement", "near"),
                  _pt(77.04, 32.2, "settlement", "far")],
            [_pt(77.0, 32.2, "hospital", "H")],
        )
        by = {x["name"]: x["ttes_min"] for x in r.rows}
        assert by["near"] < by["far"]

    def test_zero_time_at_the_facility_itself(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.0, 32.2, "settlement", "same")], [h]
        )
        assert r.rows[0]["ttes_min"] == pytest.approx(0.0, abs=1e-9)

    def test_nearest_of_several_facilities_wins(self):
        net = _line_network()
        facs = [_pt(77.0, 32.2, "hospital", "A"),
                _pt(77.05, 32.2, "hospital", "B")]
        mark_routable_core(net, facs)
        r = time_to_essential_services(
            net, [_pt(77.04, 32.2, "settlement", "s")], facs
        )
        lone = time_to_essential_services(
            net, [_pt(77.04, 32.2, "settlement", "s")], [facs[0]]
        )
        assert r.rows[0]["ttes_min"] < lone.rows[0]["ttes_min"]

    def test_snow_makes_journeys_longer(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        s = [_pt(77.04, 32.2, "settlement", "s")]
        clear = time_to_essential_services(net, s, [h], RoadCondition.clear())
        snow = time_to_essential_services(
            net, s, [h], RoadCondition.from_snow(12.0)
        )
        assert snow.rows[0]["ttes_min"] > clear.rows[0]["ttes_min"]

    def test_no_facilities_reports_a_gap_not_a_zero(self):
        net = _line_network()
        r = time_to_essential_services(
            net, [_pt(77.01, 32.2, "settlement", "s")], []
        )
        assert r.rows == []
        assert any("data gap" in c for c in r.caveats)

    def test_caveats_are_always_present(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.01, 32.2, "settlement", "s")], [h]
        )
        assert any("free-flow" in c.lower() for c in r.caveats)


class TestThreeStates:
    """Unreachable is three different things and they must not be merged."""

    def _net_with_orphan(self):
        main = _Feat("m", "primary",
                     [(77.0, 32.2), (77.01, 32.2), (77.02, 32.2)])
        orphan = _Feat("o", "unclassified",
                       [(77.30, 32.40), (77.301, 32.40)])
        return build_road_network(_Bundle([main, orphan]))

    def test_road_nearby_but_disconnected_is_not_isolation(self):
        net = self._net_with_orphan()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.3005, 32.40, "settlement", "beside_orphan")], [h]
        )
        assert r.rows[0]["status"].startswith("road nearby")
        assert "beside_orphan" in r.edge_effect
        assert "beside_orphan" not in r.off_network

    def test_nowhere_near_a_road_is_off_network(self):
        net = self._net_with_orphan()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.38, 32.10, "settlement", "remote")], [h]
        )
        assert r.rows[0]["status"] == "no motorable road nearby"
        assert "remote" in r.off_network

    def test_snow_closure_is_its_own_state(self):
        """Running the structural test under snow relabelled every
        snow-closed settlement as a boundary artefact and silently disabled
        the saturation guard."""
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.04, 32.2, "settlement", "s")], [h],
            RoadCondition.from_snow(60.0),
        )
        assert r.rows[0]["status"] == "vehicle access lost in these conditions"
        assert "s" in r.snow_closed
        assert not r.edge_effect and not r.off_network


class TestSaturation:
    def test_guard_fires_when_nearly_everything_closes(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.0 + 0.01 * i, 32.2, "settlement", f"s{i}")
                 for i in range(1, 5)]
        r = time_to_essential_services(
            net, setts, [h], RoadCondition.from_snow(60.0)
        )
        assert r.saturated
        assert "cliff" in r.saturation_note or "thresholds" in r.saturation_note

    def test_guard_quiet_on_clear_roads(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        r = time_to_essential_services(
            net, [_pt(77.02, 32.2, "settlement", "s")], [h]
        )
        assert not r.saturated

    def test_effective_time_still_varies_when_vehicle_time_saturates(self):
        net = _line_network(n=8)
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.02, 32.2, "settlement", "near"),
                 _pt(77.06, 32.2, "settlement", "far")]
        r = time_to_essential_services(
            net, setts, [h], RoadCondition.from_snow(60.0)
        )
        eff = {x["name"]: x["ttes_effective_min"] for x in r.rows}
        assert all(not np.isfinite(x["ttes_min"]) for x in r.rows)
        assert eff["far"] > eff["near"], (
            "the effective metric must discriminate where the vehicle "
            "metric has saturated"
        )


class TestFastRouting:
    """The sparse-matrix short path must agree with NetworkX exactly, and
    must not serve stale weights after a new condition is applied."""

    def _net(self):
        net = _line_network(n=10)
        facs = [_pt(77.0, 32.2, "hospital", "A"),
                _pt(77.06, 32.2, "hospital", "B")]
        mark_routable_core(net, facs)
        nodes = [net.nearest_node(f["position"][0], f["position"][1]) for f in facs]
        return net, nodes

    def test_matches_networkx_for_clear_and_snow(self):
        from geoff.impact.network import apply_condition

        net, fac_nodes = self._net()
        for cond in (RoadCondition.clear(), RoadCondition.from_snow(12.0),
                     RoadCondition.from_snow(35.0)):
            apply_condition(net, cond)
            for weight in ("travel_time_min", "effective_time_min"):
                ref = _networkx_times(net, fac_nodes, weight)
                got = _multi_source_times(net, fac_nodes, weight)
                # NetworkX keeps unreachable nodes with an infinite distance;
                # the sparse version omits them. Callers use dist.get(node,
                # inf), so compare on that basis rather than on the key sets.
                assert set(got) <= set(ref), (cond.name, weight)
                assert all(np.isfinite(v) for v in got.values())
                for k, v in ref.items():
                    assert got.get(k, np.inf) == pytest.approx(v, abs=1e-9), (
                        cond.name, weight, k,
                    )

    def test_fully_closed_network_has_no_vehicle_routes(self):
        from geoff.impact.network import apply_condition

        net, fac_nodes = self._net()
        apply_condition(net, RoadCondition.from_snow(80.0))
        got = _multi_source_times(net, fac_nodes, "travel_time_min")
        # only the facilities themselves are reachable, at zero time
        assert set(got) == set(fac_nodes)
        assert all(v == 0.0 for v in got.values())
        # Walking over closed segments still connects the network
        eff = _multi_source_times(net, fac_nodes, "effective_time_min")
        assert len(eff) > len(fac_nodes)
        assert all(np.isfinite(v) for v in eff.values())

    def test_new_condition_invalidates_the_cached_matrix(self):
        net, fac_nodes = self._net()
        far = [net.nearest_node(77.09, 32.2)]
        clear = _multi_source_times(net, fac_nodes, "travel_time_min")
        # calling with a new condition must not return the old distances
        from geoff.impact.network import apply_condition
        apply_condition(net, RoadCondition.from_snow(12.0))
        snow = _multi_source_times(net, fac_nodes, "travel_time_min")
        for node in far:
            assert snow.get(node, 0.0) > clear[node]


class TestBands:
    def test_bands_sum_to_the_settlement_count(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.0 + 0.01 * i, 32.2, "settlement", f"s{i}")
                 for i in range(1, 5)]
        r = time_to_essential_services(net, setts, [h])
        assert sum(r.banded().values()) == len(setts)


class TestIsolationReport:
    """The sweep must agree with remove-the-segment-and-rerun, without
    rerunning. Only bridges can isolate anybody, so only bridges are tested."""

    def test_bridge_on_the_through_route_cuts_off_the_far_side(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.01 + 0.01 * i, 32.2, "settlement", f"s{i}", pop=10)
                 for i in range(5)]
        rep = isolation_report(net, setts, [h], RoadCondition.clear())
        assert rep["n_critical"] == 5  # every cut isolates a suffix
        worst = rep["critical_segments"][0]
        assert worst["n_settlements"] == 5
        assert worst["known_population_affected"] == 50

    def test_removing_the_final_segment_isolates_only_the_last_settlement(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.01 + 0.01 * i, 32.2, "settlement", f"s{i}")
                 for i in range(5)]
        rep = isolation_report(net, setts, [h], RoadCondition.clear())
        smallest = min(rep["critical_segments"], key=lambda r: r["n_settlements"])
        assert smallest["settlements_isolated"] == ["s4"]

    def test_a_loop_has_no_critical_segment(self):
        """Nothing is a bridge, so no single loss can cut anyone off."""
        loop = _Feat("L", "primary", [
            (77.0, 32.2), (77.01, 32.2), (77.01, 32.21),
            (77.0, 32.21), (77.0, 32.2),
        ])
        net = build_road_network(_Bundle([loop]))
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        rep = isolation_report(
            net, [_pt(77.01, 32.21, "settlement", "s")], [h], RoadCondition.clear()
        )
        assert rep["segments_tested"] == 0
        assert rep["n_critical"] == 0

    def test_a_bridge_with_a_facility_on_both_sides_isolates_nobody(self):
        net = _line_network()
        hs = [_pt(77.0, 32.2, "hospital", "west"),
              _pt(77.05, 32.2, "hospital", "east")]
        mark_routable_core(net, hs)
        setts = [_pt(77.01 + 0.01 * i, 32.2, "settlement", f"s{i}")
                 for i in range(4)]
        rep = isolation_report(net, setts, hs, RoadCondition.clear())
        assert rep["n_critical"] == 0

    def test_already_isolated_settlements_are_not_counted_as_new(self):
        net = _line_network()
        h = _pt(77.0, 32.2, "hospital", "H")
        mark_routable_core(net, [h])
        setts = [_pt(77.02, 32.2, "settlement", "served"),
                 _pt(77.60, 32.60, "settlement", "remote")]
        rep = isolation_report(net, setts, [h], RoadCondition.clear())
        assert rep["already_isolated"] == ["remote"]
        assert all("remote" not in c["settlements_isolated"]
                   for c in rep["critical_segments"])

