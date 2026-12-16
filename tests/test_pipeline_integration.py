"""End-to-end pipeline, feature assembly and reproducibility."""
from __future__ import annotations

import json

import numpy as np
import pytest

import config
from polaris.acquisition import SyntheticParams
from polaris.features import feature_block_report
from polaris.pipeline import run_pipeline
from polaris.utilities.reproducibility import (
    RunManifest, environment_fingerprint, hash_object, seed_everything,
)


def test_pipeline_produces_every_subsystem(pipeline):
    assert pipeline.scenario is not None
    assert pipeline.environmental.hazard_index is not None
    assert pipeline.network.n_nodes > 0
    assert pipeline.network_metrics.cell_metrics
    assert pipeline.exposure.fields
    assert pipeline.feature_table.n_rows == pipeline.grid.n_cells


def test_pipeline_is_fully_tracked_in_provenance(pipeline):
    ids = {r.dataset_id for r in pipeline.ledger}
    for expected in (
        "polaris_analysis_grid", "polaris__acquisition_decision",
        "polaris__environmental_features", "polaris__infrastructure_network",
        "polaris__network_metrics", "polaris__exposure_features",
        "polaris__feature_table",
    ):
        assert expected in ids, f"missing provenance record {expected}"


def test_synthetic_pipeline_is_labelled_synthetic(pipeline):
    assert pipeline.is_synthetic
    banner = pipeline.ledger.integrity_banner()
    assert banner["level"] == "warning"
    assert banner["headline"] == "Synthetic scenario mode"


def test_relabelling_happened_so_network_block_is_informative(pipeline):
    """Without the second pass the NETWORK block would be uninformative."""
    assert pipeline.relabelled
    rec = pipeline.ledger.require("synthetic__disruption_labels")
    assert any("regenerated against" in s for s in rec.processing_steps)


def test_feature_blocks_are_strictly_nested(feature_table):
    ft = feature_table
    a = set(ft.blocks["A_weather_only"])
    b = set(ft.blocks["B_weather_exposure"])
    c = set(ft.blocks["C_polaris_integrated"])
    assert a < b < c


def test_network_block_adds_only_network_features(feature_table):
    ft = feature_table
    added = set(ft.blocks["C_polaris_integrated"]) - set(ft.blocks["B_weather_exposure"])
    assert added
    assert added <= set(config.NETWORK_FEATURES)


def test_model_a_cannot_see_infrastructure(feature_table):
    """The experimental design depends on this isolation holding."""
    a = set(feature_table.blocks["A_weather_only"])
    assert a <= set(config.WEATHER_FEATURES)
    assert not (a & set(config.EXPOSURE_FEATURES))
    assert not (a & set(config.NETWORK_FEATURES))


def test_feature_table_has_no_non_finite_values(feature_table):
    frame = feature_table.frame
    for c in feature_table.feature_columns:
        assert np.isfinite(frame[c].to_numpy(dtype=float)).all(), c


def test_target_is_binary(feature_table):
    y = feature_table.y()
    assert set(np.unique(y)) <= {0.0, 1.0}
    assert 0.0 < feature_table.positive_rate < 1.0


def test_hazard_index_is_not_a_model_feature(feature_table):
    """An unvalidated expert-weighted index must not enter a supervised model."""
    assert "hazard_index" not in feature_table.frame.columns
    for block in config.MODEL_FEATURE_BLOCKS.values():
        assert "hazard_index" not in block


def test_spatial_blocks_cover_the_grid(feature_table):
    blocks = feature_table.groups()
    assert blocks.size == feature_table.n_rows
    assert np.unique(blocks).size > feature_table.n_rows / 100


def test_to_grid_roundtrip(feature_table):
    g = feature_table.to_grid(config.TARGET_COLUMN)
    assert g.shape == feature_table.grid.shape
    assert np.nansum(g) == pytest.approx(float(feature_table.n_positive))


def test_block_report_explains_absent_features(feature_table):
    df = feature_block_report(feature_table)
    assert len(df) > 0
    assert set(df.columns) == {"block", "feature", "available", "reason_absent"}
    for _, row in df[~df["available"]].iterrows():
        assert row["reason_absent"]


def test_X_raises_for_unavailable_block(feature_table):
    with pytest.raises(KeyError):
        feature_table.block_features("not_a_block")


def test_pipeline_is_reproducible():
    kw = dict(region_key="upper_midwest", event_key="midwest_2019",
              grid_resolution_m=12000.0,
              synthetic_params=SyntheticParams(seed=99, network_effect=0.7))
    a = run_pipeline(**kw)
    b = run_pipeline(**kw)
    assert np.allclose(a.feature_table.y(), b.feature_table.y())
    assert np.allclose(
        a.feature_table.X("C_polaris_integrated"),
        b.feature_table.X("C_polaris_integrated"),
    )


def test_different_seed_changes_outcome():
    base = dict(region_key="upper_midwest", event_key="midwest_2019",
                grid_resolution_m=12000.0)
    a = run_pipeline(**base, synthetic_params=SyntheticParams(seed=1))
    b = run_pipeline(**base, synthetic_params=SyntheticParams(seed=2))
    assert not np.allclose(a.feature_table.y(), b.feature_table.y())


def test_resolution_changes_cell_count():
    base = dict(region_key="upper_midwest", event_key="midwest_2019",
                synthetic_params=SyntheticParams(seed=5))
    coarse = run_pipeline(**base, grid_resolution_m=16000.0)
    fine = run_pipeline(**base, grid_resolution_m=8000.0)
    assert fine.feature_table.n_rows > coarse.feature_table.n_rows


def test_seed_everything_is_deterministic():
    seed_everything(123)
    a = np.random.random(5)
    seed_everything(123)
    assert np.allclose(a, np.random.random(5))


def test_hash_object_is_stable_and_order_independent():
    assert hash_object({"a": 1, "b": 2}) == hash_object({"b": 2, "a": 1})
    assert hash_object({"a": 1}) != hash_object({"a": 2})


def test_environment_fingerprint_lists_core_packages():
    env = environment_fingerprint()
    for pkg in ("numpy", "pandas", "scikit-learn" if False else "sklearn", "networkx"):
        assert pkg in env["packages"]
    assert env["python"]


def test_manifest_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path)
    m = RunManifest(run_id="t1", experiment_name="t", region_key="tx_triangle",
                    event_key="uri_2021")
    h = m.config_hash
    m.note("did a thing")
    m.finish()
    path = m.save()
    loaded = json.loads(path.read_text())
    assert loaded["config_hash"] == h
    assert loaded["status"] == "complete"
    assert loaded["duration_s"] is not None
    assert "did a thing" in loaded["notes"]


def test_identical_config_gives_identical_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path)
    kw = dict(experiment_name="e", region_key="tx_triangle", event_key="uri_2021",
              experiment_config={"a": 1, "estimator": "hist_gbm"})
    assert RunManifest(run_id="r1", **kw).config_hash == RunManifest(run_id="r2", **kw).config_hash


def test_different_config_gives_different_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path)
    base = dict(experiment_name="e", region_key="tx_triangle", event_key="uri_2021")
    h1 = RunManifest(run_id="r1", experiment_config={"a": 1}, **base).config_hash
    h2 = RunManifest(run_id="r2", experiment_config={"a": 2}, **base).config_hash
    assert h1 != h2
