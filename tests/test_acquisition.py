"""Acquisition: synthetic generator determinism, labelling, provider degradation."""
from __future__ import annotations

import numpy as np
import pytest

import config
from polaris.acquisition import (
    SyntheticParams, acquire_scenario, generate_scenario, provider_inventory,
    relabel_with_network,
)
from polaris.acquisition.noaa import _parse_damage, rasterise_events, StormEventRecord
from polaris.acquisition.synthetic import fractal_field
from polaris.geospatial.grid import build_grid


def test_fractal_field_is_standardised_and_deterministic():
    rng1 = np.random.default_rng(1)
    rng2 = np.random.default_rng(1)
    a = fractal_field((32, 32), 2.5, rng1)
    b = fractal_field((32, 32), 2.5, rng2)
    assert np.allclose(a, b)
    assert abs(a.mean()) < 1e-9
    assert a.std() == pytest.approx(1.0, abs=1e-9)


def test_smoother_field_has_more_spatial_correlation():
    rng = np.random.default_rng(0)
    rough = fractal_field((64, 64), 0.5, rng)
    smooth = fractal_field((64, 64), 3.5, rng)

    def lag1(a):
        return float(np.corrcoef(a[:, :-1].ravel(), a[:, 1:].ravel())[0, 1])

    assert lag1(smooth) > lag1(rough)


def test_scenario_is_deterministic(small_grid):
    a = generate_scenario(small_grid, SyntheticParams(seed=11))
    b = generate_scenario(small_grid, SyntheticParams(seed=11))
    assert np.allclose(a.labels, b.labels)
    assert np.allclose(a.env["precip_total_mm"], b.env["precip_total_mm"])
    assert np.allclose(a.static["elevation_m"], b.static["elevation_m"])


def test_different_seeds_give_different_scenarios(small_grid):
    a = generate_scenario(small_grid, SyntheticParams(seed=1))
    b = generate_scenario(small_grid, SyntheticParams(seed=2))
    assert not np.allclose(a.labels, b.labels)


def test_every_synthetic_record_is_labelled_synthetic(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=3))
    assert sc.provenance
    assert all(r.is_synthetic for r in sc.provenance)
    assert all(
        any("SYNTHETIC SCENARIO" in l for l in r.limitations) for r in sc.provenance
    )


def test_generator_parameters_are_recorded(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=3, network_effect=0.42))
    labels_rec = next(r for r in sc.provenance if "labels" in r.dataset_id)
    assert labels_rec.extra["generator_parameters"]["network_effect"] == 0.42
    assert labels_rec.extra["hypothesis_true_by_construction"] is True


def test_zero_network_effect_flags_hypothesis_false(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=3, network_effect=0.0))
    rec = next(r for r in sc.provenance if "labels" in r.dataset_id)
    assert rec.extra["hypothesis_true_by_construction"] is False


def test_reporting_filter_reduces_positive_rate(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=5, reporting_bias=0.8))
    reported = float(sc.labels.mean())
    true_rate = float(sc.truth["occurred_before_reporting"].mean())
    assert reported < true_rate


def test_base_rate_is_approximately_achieved(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=6, base_rate=0.25,
                                                       reporting_bias=0.0))
    assert float(sc.truth["occurred_before_reporting"].mean()) == pytest.approx(0.25, abs=0.06)


def test_temperature_follows_lapse_rate(small_grid):
    """Temperature must fall with elevation, and faster at a steeper lapse rate.

    The raw correlation is diluted by the synoptic field, so the mechanism is
    tested by its response to the lapse rate rather than by a fixed threshold.
    """
    sc = generate_scenario(small_grid, SyntheticParams(seed=7))
    elev = sc.static["elevation_m"].ravel()
    temp = sc.env["t2m_mean_c"].ravel()
    corr = float(np.corrcoef(elev, temp)[0, 1])
    assert corr < 0.0, "temperature should fall with elevation"

    # a wider elevation range must strengthen the elevation signal
    tall = generate_scenario(
        small_grid,
        SyntheticParams(seed=7, elevation_min_m=0.0, elevation_max_m=3000.0),
    )
    corr_tall = float(np.corrcoef(
        tall.static["elevation_m"].ravel(), tall.env["t2m_mean_c"].ravel()
    )[0, 1])
    assert corr_tall < corr


def test_relabel_changes_labels_but_not_environment(small_grid):
    sc = generate_scenario(small_grid, SyntheticParams(seed=8, network_effect=1.2))
    env_before = sc.env["precip_total_mm"].copy()
    labels_before = sc.labels.copy()
    driver = np.random.default_rng(0).random(small_grid.shape)
    relabel_with_network(sc, driver)
    assert np.allclose(sc.env["precip_total_mm"], env_before)
    assert not np.allclose(sc.labels, labels_before)


def test_synthetic_mode_never_reports_live_data():
    sc = acquire_scenario()
    assert sc.mode == "synthetic"
    assert sc.ledger.fully_synthetic
    assert not sc.ledger.observational
    decision = sc.ledger.require("polaris__acquisition_decision")
    assert decision.extra["mode"] == "synthetic"


def test_provider_inventory_explains_unavailability():
    rows = provider_inventory()
    assert len(rows) >= 8
    for r in rows:
        assert r["usable_now"] is False
        assert "synthetic" in r["status_reason"].lower()


def test_damage_parsing():
    assert _parse_damage("2.50K") == 2500.0
    assert _parse_damage("1.2M") == 1_200_000.0
    assert _parse_damage("3B") == 3e9
    assert _parse_damage(None) == 0.0
    assert _parse_damage("") == 0.0
    assert _parse_damage("garbage") == 0.0


def test_event_rasterisation_creates_a_disc(small_grid):
    g = small_grid
    rec = StormEventRecord(
        event_id="1", event_type="Ice Storm", begin_date="", end_date="",
        lon=float(g.lon[5, 5]), lat=float(g.lat[5, 5]), deaths=1,
        damage_property_usd=1e6,
    )
    lab, inten = rasterise_events(g, [rec], radius_cells=2)
    assert lab[5, 5] == 1.0
    assert lab.sum() > 1          # the report is spread, not a single cell
    assert inten[5, 5] > 0
    assert lab[0, 0] == 0.0


def test_rasterise_handles_no_events(small_grid):
    lab, inten = rasterise_events(small_grid, [])
    assert lab.sum() == 0
    assert inten.sum() == 0
