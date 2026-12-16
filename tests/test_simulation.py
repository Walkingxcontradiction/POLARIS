"""CIVI, cascade propagation and recovery scheduling."""
from __future__ import annotations

import numpy as np
import pytest

import config
from polaris.environmental.hazard import hazard_at_points
from polaris.simulation import (
    CIVI_DEFINITION, CascadeConfig, RecoveryConfig, compare_recovery_priorities,
    compute_civi, simulate_cascade, simulate_cascade_ensemble, simulate_recovery,
)
from polaris.simulation.civi import accessibility_degradation_per_node, civi_sensitivity


@pytest.fixture(scope="module")
def civi(pipeline):
    return compute_civi(
        pipeline.network, pipeline.network_metrics,
        pipeline.environmental.hazard_index, ledger=pipeline.ledger,
    )


@pytest.fixture(scope="module")
def hazard_nodes(pipeline):
    g = pipeline.network.road_graph
    nid = pipeline.network_metrics.node_ids
    lon = np.array([g.nodes[int(n)].get("lon", np.nan) for n in nid])
    lat = np.array([g.nodes[int(n)].get("lat", np.nan) for n in nid])
    return hazard_at_points(pipeline.grid, pipeline.environmental.hazard_index, lon, lat)


def test_civi_definition_disclaims_standard_status():
    assert "EXPERIMENTAL" in CIVI_DEFINITION["status"]
    assert "not a published" in CIVI_DEFINITION["not_a_standard"]
    assert len(CIVI_DEFINITION["assumptions"]) >= 4
    assert set(CIVI_DEFINITION["components"]) == {"N", "C", "F", "A"}


def test_civi_is_bounded_and_weights_sum_to_one(civi):
    assert np.all(civi.civi >= 0.0)
    assert np.all(civi.civi <= 1.0)
    assert sum(civi.weights.values()) == pytest.approx(1.0)


def test_all_four_civi_components_carry_signal(civi):
    """A component that is identically zero means the formula is not implemented."""
    for name, vals in civi.components.items():
        assert float(np.ptp(vals)) > 0.0, f"CIVI component {name} is constant"


def test_civi_components_are_normalised(civi):
    for name, vals in civi.components.items():
        assert vals.min() >= -1e-9, name
        assert vals.max() <= 1.0 + 1e-9, name


def test_civi_reports_weight_sensitivity(civi):
    s = civi.sensitivity
    assert 0.0 <= s["rank_stability"] <= 1.0
    assert s["n_perturbations"] > 0
    assert set(s["drop_one_elasticity"]) == set(civi.weights)
    assert s["most_influential_component"] in civi.weights


def test_civi_weights_are_renormalised():
    comps = {k: np.random.default_rng(0).random(50) for k in config.CIVI_WEIGHTS}
    s = civi_sensitivity(comps, {"hazard": 2.0, "criticality": 2.0,
                                 "fragmentation": 2.0, "accessibility": 2.0})
    assert np.isfinite(s["rank_stability"])


def test_civi_without_hazard_is_purely_topological(pipeline):
    c = compute_civi(pipeline.network, pipeline.network_metrics, None,
                     run_sensitivity=False)
    assert np.allclose(c.components["hazard"], 0.0)
    assert any("purely topological" in l for l in c.provenance[0].limitations)


def test_accessibility_degradation_is_non_negative(pipeline):
    vals, note = accessibility_degradation_per_node(
        pipeline.network, pipeline.network_metrics.node_ids
    )
    assert np.all(vals >= -1e-9)
    assert "per-node removal" in note


def test_cascade_amplifies_beyond_its_seeds(pipeline, hazard_nodes, civi):
    res = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids,
        civi.civi, CascadeConfig(),
    )
    assert len(res.seeds) > 0
    assert res.n_failed >= len(res.seeds)
    assert res.amplification >= 1.0
    assert res.converged


def test_cascade_is_monotone_in_threshold(pipeline, hazard_nodes, civi):
    """A lower fragility threshold must not produce fewer failures."""
    low = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(fragility_threshold=0.45), measure_accessibility=False,
    )
    high = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(fragility_threshold=0.85), measure_accessibility=False,
    )
    assert len(low.seeds) >= len(high.seeds)
    assert low.n_failed >= high.n_failed


def test_cascade_rules_can_be_disabled(pipeline, hazard_nodes, civi):
    off = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(enable_dependency_starvation=False,
                      enable_capacity_overload=False),
        measure_accessibility=False,
    )
    assert off.n_failed == len(off.seeds)       # no propagation possible
    assert off.amplification == pytest.approx(1.0)


def test_cascade_every_failure_has_a_reason(pipeline, hazard_nodes, civi):
    res = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), measure_accessibility=False,
    )
    for n in res.failed_nodes:
        assert n in res.failure_reason
        assert res.failure_reason[n]
        assert n in res.failure_generation


def test_cascade_output_is_labelled_simulated(pipeline, hazard_nodes, civi):
    res = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), ledger=pipeline.ledger,
    )
    rec = res.provenance[0]
    assert rec.is_synthetic
    assert any("SIMULATED SCENARIO" in l for l in rec.limitations)
    assert any("load-flow" in l for l in rec.limitations)


def test_cascade_fragmentation_cannot_decrease(pipeline, hazard_nodes, civi):
    res = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(),
    )
    c = res.connectivity
    assert c["giant_component_frac_after"] <= c["giant_component_frac_before"] + 1e-9
    assert c["fragmentation_increase"] >= -1e-9


def test_cascade_sweep_reports_a_range(pipeline, hazard_nodes, civi):
    sw = simulate_cascade_ensemble(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        threshold_grid=(0.5, 0.7), tolerance_grid=(0.34, 0.67),
    )
    assert sw["n_runs"] == 4
    assert sw["amplification_max"] >= sw["amplification_min"]
    assert "Report the range" in sw["note"]


def test_recovery_curve_is_monotone(pipeline, hazard_nodes, civi):
    cas = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), measure_accessibility=False,
    )
    rec = simulate_recovery(
        pipeline.network, cas, pipeline.network_metrics.node_ids, civi.civi,
        RecoveryConfig(priority="civi"),
    )
    assert np.all(np.diff(rec.served_fraction) >= -1e-9)
    assert 0.0 <= rec.ausrc <= 1.0
    assert rec.served_fraction[-1] <= 1.0 + 1e-9


def test_recovery_declares_horizon_truncation(pipeline, hazard_nodes, civi):
    """A horizon too short for the failure set must be reported, not hidden."""
    cas = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), measure_accessibility=False,
    )
    short = simulate_recovery(
        pipeline.network, cas, pipeline.network_metrics.node_ids, civi.civi,
        RecoveryConfig(n_crews=1, hours_per_component=12.0, horizon_hours=24.0),
    )
    assert not short.restoration_complete
    assert short.final_served_fraction < 1.0
    assert short.required_hours > short.config.horizon_hours
    assert any("exceeds" in w for w in short.warnings)

    ample = simulate_recovery(
        pipeline.network, cas, pipeline.network_metrics.node_ids, civi.civi,
        RecoveryConfig(n_crews=40, hours_per_component=2.0, horizon_hours=720.0),
    )
    assert ample.restoration_complete
    assert ample.final_served_fraction == pytest.approx(1.0, abs=1e-6)
    assert ample.warnings == []


def test_more_crews_restore_faster(pipeline, hazard_nodes, civi):
    cas = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), measure_accessibility=False,
    )
    few = simulate_recovery(pipeline.network, cas, pipeline.network_metrics.node_ids,
                            civi.civi, RecoveryConfig(n_crews=2))
    many = simulate_recovery(pipeline.network, cas, pipeline.network_metrics.node_ids,
                             civi.civi, RecoveryConfig(n_crews=12))
    assert many.ausrc >= few.ausrc


def test_recovery_comparison_includes_random_control(pipeline, hazard_nodes, civi):
    cas = simulate_cascade(
        pipeline.network, hazard_nodes, pipeline.network_metrics.node_ids, civi.civi,
        CascadeConfig(), measure_accessibility=False,
    )
    cmp = compare_recovery_priorities(
        pipeline.network, cas, pipeline.network_metrics.node_ids, civi.civi,
    )
    strategies = {r["priority"] for r in cmp["rows"]}
    assert "random" in strategies
    assert cmp["random_baseline_ausrc"] is not None
    for r in cmp["rows"]:
        assert "beats_random" in r


def test_recovery_handles_no_failures(pipeline):
    from polaris.simulation.cascade import CascadeResult

    empty = CascadeResult()
    rec = simulate_recovery(
        pipeline.network, empty, pipeline.network_metrics.node_ids, None,
    )
    assert rec.ausrc == 1.0
    assert rec.order == []
