"""Capacity guard, calibration, uncertainty and importance."""
from __future__ import annotations

import numpy as np
import pytest

from polaris.modelling import (
    VulnerabilityModel, available_estimators, capacity_guard,
)
from polaris.modelling.uncertainty import (
    calibration_curve_data, expected_calibration_error, sharpness,
)


def test_capacity_guard_refuses_with_too_few_positives():
    key, rep = capacity_guard("xgboost", n_samples=1000, n_positive=4, n_features=30)
    assert key == "prevalence"
    assert rep["downgraded"]
    assert "minority-class examples" in rep["reason"]


def test_capacity_guard_allows_boosting_with_ample_data():
    key, rep = capacity_guard("hist_gbm", n_samples=5000, n_positive=700, n_features=38)
    assert key == "hist_gbm"
    assert not rep["downgraded"]
    assert rep["events_per_variable"] > 12


def test_capacity_guard_downgrades_boosting_when_thin():
    key, rep = capacity_guard("hist_gbm", n_samples=5000, n_positive=120, n_features=38)
    assert key == "logreg"
    assert rep["downgraded"]
    assert any("downgraded" in w for w in rep["warnings"])


def test_capacity_guard_warns_on_thin_but_permitted_data():
    key, rep = capacity_guard("hist_gbm", n_samples=5000, n_positive=300, n_features=38)
    assert key == "hist_gbm"
    assert rep.get("thin_data") is True


def test_capacity_guard_substitutes_unavailable_estimator():
    specs = {e["key"]: e for e in available_estimators()}
    if specs["xgboost"]["available"]:
        pytest.skip("xgboost is installed, so no substitution occurs")
    key, rep = capacity_guard("xgboost", n_samples=5000, n_positive=700, n_features=20)
    assert key != "xgboost"
    assert rep["substituted_for_availability"] is not None


def test_capacity_guard_rejects_unknown_estimator():
    with pytest.raises(KeyError):
        capacity_guard("nonsense", 100, 50, 5)


def test_prevalence_baseline_predicts_the_base_rate():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, 4))
    y = (rng.random(400) < 0.2).astype(float)
    g = np.repeat(np.arange(20), 20)
    m = VulnerabilityModel(estimator_key="prevalence", calibrate=False)
    m.fit(X, y, groups=g, feature_names=[f"f{i}" for i in range(4)])
    p = m.predict_proba(X)
    assert np.allclose(p, p[0])
    assert p[0] == pytest.approx(y.mean(), abs=0.02)


def test_prevalence_baseline_importance_is_zero():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(300, 3))
    y = (rng.random(300) < 0.3).astype(float)
    g = np.repeat(np.arange(15), 20)
    m = VulnerabilityModel(estimator_key="prevalence", calibrate=False)
    m.fit(X, y, groups=g, feature_names=["a", "b", "c"])
    imp = m.permutation_importance(X, y)
    assert all(v == 0.0 for v in imp["importance_mean"])


def test_calibration_uses_spatially_disjoint_blocks(feature_table):
    ft = feature_table
    X = ft.X("B_weather_exposure")
    m = VulnerabilityModel(estimator_key="logreg", calibrate=True)
    m.fit(X, ft.y(), groups=ft.groups(),
          feature_names=ft.block_features("B_weather_exposure"))
    cal = m.report.calibration
    assert cal["method"] == "isotonic"
    assert cal["split"] == "spatially disjoint whole blocks"
    assert cal["n_calibration_blocks"] >= 1


def test_calibration_skipped_without_groups_and_warns():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(300, 3))
    y = (rng.random(300) < 0.3).astype(float)
    m = VulnerabilityModel(estimator_key="logreg", calibrate=True)
    m.fit(X, y, groups=None, feature_names=["a", "b", "c"])
    assert m.calibrator is None
    assert any("Calibration skipped" in w for w in m.report.warnings)


def test_model_learns_a_real_signal():
    rng = np.random.default_rng(2)
    X = rng.normal(size=(800, 5))
    logit = 2.0 * X[:, 0] - 1.5 * X[:, 1]
    y = (rng.random(800) < 1 / (1 + np.exp(-logit))).astype(float)
    g = np.repeat(np.arange(40), 20)
    m = VulnerabilityModel(estimator_key="logreg", calibrate=False)
    m.fit(X, y, groups=g, feature_names=[f"f{i}" for i in range(5)])
    from sklearn.metrics import roc_auc_score

    assert roc_auc_score(y, m.predict_proba(X)) > 0.75
    ni = m.native_importance()
    assert ni["features"][0] in ("f0", "f1")


def test_bootstrap_ensemble_gives_intervals(feature_table):
    ft = feature_table
    X = ft.X("A_weather_only")
    m = VulnerabilityModel(estimator_key="logreg", calibrate=False)
    m.fit(X, ft.y(), groups=ft.groups(), feature_names=ft.block_features("A_weather_only"))
    ens = m.fit_uncertainty(X, ft.y(), ft.groups(), n_resamples=6)
    assert len(ens.models) >= 3
    assert ens.summary()["block_bootstrap"] is True
    u = m.predict_with_uncertainty(X)
    assert np.all(u["lower"] <= u["upper"] + 1e-9)
    assert np.all(u["width"] >= 0)


def test_uncertainty_unavailable_without_ensemble(feature_table):
    ft = feature_table
    X = ft.X("A_weather_only")
    m = VulnerabilityModel(estimator_key="logreg", calibrate=False)
    m.fit(X, ft.y(), groups=ft.groups(), feature_names=ft.block_features("A_weather_only"))
    u = m.predict_with_uncertainty(X)
    assert np.all(np.isnan(u["lower"]))
    assert "no bootstrap ensemble" in u["note"]


def test_perfect_calibration_has_near_zero_ece():
    rng = np.random.default_rng(3)
    p = rng.random(5000)
    y = (rng.random(5000) < p).astype(float)
    ece = expected_calibration_error(y, p)
    assert ece["ece"] < 0.05


def test_miscalibrated_predictions_have_high_ece():
    rng = np.random.default_rng(4)
    p = rng.random(3000)
    y = (rng.random(3000) < p).astype(float)
    bad = np.clip(p * 0.2, 0, 1)      # systematically under-confident
    assert expected_calibration_error(y, bad)["ece"] > expected_calibration_error(y, p)["ece"]


def test_calibration_curve_has_wilson_intervals():
    rng = np.random.default_rng(5)
    p = rng.random(1000)
    y = (rng.random(1000) < p).astype(float)
    d = calibration_curve_data(y, p, n_bins=8)
    assert d["bin_centre"].size > 0
    assert np.all(d["ci_low"] <= d["observed"] + 1e-9)
    assert np.all(d["observed"] <= d["ci_high"] + 1e-9)


def test_constant_predictor_has_zero_sharpness():
    assert sharpness(np.full(100, 0.3)) == pytest.approx(0.0)


def test_unfitted_model_raises():
    m = VulnerabilityModel()
    with pytest.raises(RuntimeError):
        m.predict_proba(np.zeros((3, 3)))
