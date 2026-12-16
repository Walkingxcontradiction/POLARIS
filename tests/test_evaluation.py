"""Evaluation engine: leakage prevention, metrics, and the hypothesis controls.

The two control tests at the bottom of this file are the most important in the
suite. They verify that the evaluation engine reports an improvement when one
exists and does *not* report one when the effect is zero by construction. An
engine that fails the negative control would manufacture findings, and no
other result from POLARIS would be trustworthy.
"""
from __future__ import annotations

import numpy as np
import pytest

import config
from polaris.acquisition import SyntheticParams
from polaris.evaluation import (
    BufferedSpatialBlockCV, classification_metrics, compare_models,
    cross_validate_model, leakage_report, operating_threshold,
    paired_bootstrap_difference, regression_metrics,
)
from polaris.evaluation.metrics import spatial_iou
from polaris.evaluation.splitters import TemporalHoldout
from polaris.acquisition.synthetic import fractal_field
from polaris.pipeline import run_pipeline


# ---------------------------------------------------------------- splitters
def test_buffer_removes_adjacent_training_cells(feature_table, cv_arrays):
    ft, a = feature_table, cv_arrays
    cv = BufferedSpatialBlockCV(n_splits=4, buffer_cells=1)
    checked = 0
    for tr, te in cv.split(ft.X("A_weather_only"), a["y"], a["groups"],
                           rows=a["rows"], cols=a["cols"]):
        lk = leakage_report(tr, te, a["rows"], a["cols"], a["groups"])
        assert lk["n_identical_cells"] == 0
        assert lk["frac_test_with_train_neighbour_1cell"] == 0.0
        assert lk["verdict"].startswith("OK")
        checked += 1
    assert checked == 4
    assert cv.diagnostics["buffer_applied"] is True
    assert cv.diagnostics["total_buffered_out"] > 0


def test_unbuffered_split_is_detected_as_leaky(feature_table, cv_arrays):
    """Without a buffer, adjacent cells remain in training. The report must say so."""
    ft, a = feature_table, cv_arrays
    cv = BufferedSpatialBlockCV(n_splits=4, buffer_cells=0)
    any_leaky = False
    for tr, te in cv.split(ft.X("A_weather_only"), a["y"], a["groups"],
                           rows=a["rows"], cols=a["cols"]):
        lk = leakage_report(tr, te, a["rows"], a["cols"], a["groups"])
        assert lk["n_identical_cells"] == 0        # blocks are still disjoint
        if lk["frac_test_with_train_neighbour_1cell"] > 0:
            any_leaky = True
    assert any_leaky, "unbuffered block CV should leave adjacent cells in training"


def test_folds_never_share_a_block(feature_table, cv_arrays):
    ft, a = feature_table, cv_arrays
    cv = BufferedSpatialBlockCV(n_splits=5, buffer_cells=1)
    for tr, te in cv.split(ft.X("A_weather_only"), a["y"], a["groups"],
                           rows=a["rows"], cols=a["cols"]):
        assert np.intersect1d(a["groups"][tr], a["groups"][te]).size == 0


def test_every_cell_is_tested_exactly_once(feature_table, cv_arrays):
    ft, a = feature_table, cv_arrays
    cv = BufferedSpatialBlockCV(n_splits=5, buffer_cells=1)
    seen = np.zeros(a["y"].size, dtype=int)
    for _, te in cv.split(ft.X("A_weather_only"), a["y"], a["groups"],
                          rows=a["rows"], cols=a["cols"]):
        seen[te] += 1
    assert np.all(seen == 1)


def test_splitter_requires_groups():
    cv = BufferedSpatialBlockCV()
    with pytest.raises(ValueError, match="groups"):
        list(cv.split(np.zeros((10, 2)), np.zeros(10)))


def test_folds_are_balanced_on_positives(feature_table, cv_arrays):
    ft, a = feature_table, cv_arrays
    cv = BufferedSpatialBlockCV(n_splits=5, buffer_cells=1)
    list(cv.split(ft.X("A_weather_only"), a["y"], a["groups"],
                  rows=a["rows"], cols=a["cols"]))
    pos = [f["n_test_positive"] for f in cv.diagnostics["folds"]]
    assert min(pos) > 0
    assert max(pos) <= 3 * max(min(pos), 1)


def test_temporal_holdout_refuses_single_event():
    assert list(TemporalHoldout().split(["e1"] * 10)) == []


def test_temporal_holdout_splits_multiple_events():
    ids = ["e1"] * 5 + ["e2"] * 5 + ["e3"] * 5
    splits = list(TemporalHoldout(n_test_events=1).split(ids, ["e1", "e2", "e3"]))
    assert len(splits) == 1
    tr, te = splits[0]
    assert set(np.array(ids)[te]) == {"e3"}
    assert set(np.array(ids)[tr]) == {"e1", "e2"}


# ------------------------------------------------------------------ metrics
def test_perfect_classifier_metrics():
    y = np.array([0, 0, 1, 1, 0, 1.0])
    m = classification_metrics(y, y)
    assert m["auroc"] == pytest.approx(1.0)
    assert m["auprc"] == pytest.approx(1.0)
    assert m["brier"] == pytest.approx(0.0)


def test_random_classifier_auroc_near_half():
    rng = np.random.default_rng(0)
    y = (rng.random(4000) < 0.15).astype(float)
    m = classification_metrics(y, rng.random(4000))
    assert 0.45 < m["auroc"] < 0.55
    assert m["auprc"] == pytest.approx(0.15, abs=0.04)


def test_auprc_baseline_is_prevalence():
    rng = np.random.default_rng(1)
    y = (rng.random(3000) < 0.1).astype(float)
    m = classification_metrics(y, np.full(3000, 0.1))
    assert m["auprc"] == pytest.approx(0.1, abs=0.03)
    assert m["auprc_over_prevalence"] == pytest.approx(1.0, abs=0.3)


def test_single_class_is_reported_not_crashed():
    m = classification_metrics(np.zeros(50), np.random.random(50))
    assert np.isnan(m["auroc"])
    assert m["reliable"] is False
    assert "single class" in m["note"]


def test_too_few_positives_flagged_unreliable():
    y = np.zeros(200); y[:3] = 1
    m = classification_metrics(y, np.random.default_rng(2).random(200))
    assert m["reliable"] is False
    assert "positive cases" in m["note"]


def test_brier_skill_score_sign():
    rng = np.random.default_rng(3)
    y = (rng.random(2000) < 0.2).astype(float)
    good = np.where(y == 1, 0.8, 0.1)
    assert classification_metrics(y, good)["brier_skill_score"] > 0
    bad = np.where(y == 1, 0.1, 0.8)
    assert classification_metrics(y, bad)["brier_skill_score"] < 0


def test_threshold_is_explicit_not_half():
    rng = np.random.default_rng(4)
    y = (rng.random(1000) < 0.1).astype(float)
    p = np.clip(0.1 + 0.3 * y + rng.normal(0, 0.1, 1000), 0, 1)
    info = operating_threshold(y, p, "f1")
    assert info["mode"] == "f1"
    assert "optimistic" in info["note"]
    assert operating_threshold(y, p, "prevalence")["threshold"] == pytest.approx(y.mean())


def test_threshold_recall_mode_achieves_target():
    rng = np.random.default_rng(5)
    y = (rng.random(1500) < 0.2).astype(float)
    p = np.clip(0.2 + 0.4 * y + rng.normal(0, 0.15, 1500), 0, 1)
    info = operating_threshold(y, p, "recall", target_recall=0.8)
    assert info["achieved_recall"] >= 0.75


def test_regression_metrics_skill():
    y = np.linspace(0, 10, 100)
    assert regression_metrics(y, y)["mae"] == pytest.approx(0.0)
    assert regression_metrics(y, y)["r2"] == pytest.approx(1.0)
    flat = regression_metrics(y, np.full(100, y.mean()))
    assert flat["mae_skill_vs_mean"] == pytest.approx(0.0, abs=1e-9)


def test_spatial_iou():
    t = np.zeros((10, 10)); t[2:6, 2:6] = 1
    assert spatial_iou(t, t)["iou"] == pytest.approx(1.0)
    p = np.zeros((10, 10)); p[7:9, 7:9] = 1
    assert spatial_iou(t, p)["iou"] == pytest.approx(0.0)


# --------------------------------------------------------- paired bootstrap
def test_bootstrap_detects_a_real_difference():
    rng = np.random.default_rng(6)
    nb, per = 50, 40
    n = nb * per
    groups = np.repeat(np.arange(nb), per)
    y = (rng.random(n) < 0.2).astype(float)
    strong = np.clip(0.2 + 0.6 * y + rng.normal(0, 0.15, n), 0, 1)
    weak = np.clip(0.2 + 0.1 * y + rng.normal(0, 0.3, n), 0, 1)
    out = paired_bootstrap_difference(y, weak, strong, groups, "auprc", n_bootstrap=250)
    assert out["verdict"] == "B better"
    assert out["ci_low"] > 0


def test_bootstrap_reports_inconclusive_for_identical_models():
    rng = np.random.default_rng(7)
    nb, per = 40, 37
    n = nb * per
    groups = np.repeat(np.arange(nb), per)
    y = (rng.random(n) < 0.2).astype(float)
    p = np.clip(0.2 + 0.3 * y + rng.normal(0, 0.2, n), 0, 1)
    out = paired_bootstrap_difference(y, p, p.copy(), groups, "auprc", n_bootstrap=250)
    assert out["verdict"] == "inconclusive"
    assert out["ci_low"] <= 0 <= out["ci_high"]
    assert "do not distinguish" in out["interpretation"]


def test_bootstrap_orients_lower_is_better_metrics():
    """For Brier, a positive difference must still mean model B is better."""
    rng = np.random.default_rng(8)
    nb, per = 40, 37
    n = nb * per
    groups = np.repeat(np.arange(nb), per)
    y = (rng.random(n) < 0.25).astype(float)
    good = np.where(y == 1, 0.8, 0.15)
    bad = np.where(y == 1, 0.35, 0.3)
    out = paired_bootstrap_difference(y, bad, good, groups, "brier", n_bootstrap=200)
    assert out["lower_is_better"] is True
    assert out["observed_difference"] > 0
    assert out["verdict"] == "B better"


def test_bootstrap_refuses_insufficient_data():
    y = np.zeros(15); y[:2] = 1
    out = paired_bootstrap_difference(
        y, np.random.random(15), np.random.random(15), np.arange(15), "auprc"
    )
    assert out["verdict"] == "insufficient data"


# ------------------------------------------------------- cross-validation
def test_cross_validation_produces_out_of_fold_predictions(feature_table, cv_arrays):
    ft, a = feature_table, cv_arrays
    res = cross_validate_model(
        ft.X("A_weather_only"), a["y"], a["groups"], a["rows"], a["cols"],
        ft.block_features("A_weather_only"), name="A", feature_block="A_weather_only",
        estimator_key="logreg", cv=BufferedSpatialBlockCV(n_splits=3),
    )
    assert res.covered_frac == pytest.approx(1.0)
    assert len(res.fold_metrics) == 3
    assert np.isfinite(res.pooled_metrics["auprc"])
    assert all(lk["verdict"].startswith("OK") for lk in res.leakage)


def test_cv_metrics_are_worse_than_in_sample(feature_table, cv_arrays):
    """Honest cross-validation must not beat the in-sample fit."""
    from polaris.modelling import VulnerabilityModel
    from sklearn.metrics import average_precision_score

    ft, a = feature_table, cv_arrays
    X = ft.X("C_polaris_integrated")
    names = ft.block_features("C_polaris_integrated")
    m = VulnerabilityModel(estimator_key="hist_gbm", calibrate=False)
    m.fit(X, a["y"], groups=a["groups"], feature_names=names)
    in_sample = average_precision_score(a["y"], m.predict_proba(X))
    res = cross_validate_model(
        X, a["y"], a["groups"], a["rows"], a["cols"], names, name="C",
        feature_block="C_polaris_integrated", estimator_key="hist_gbm",
        cv=BufferedSpatialBlockCV(n_splits=3), calibrate=False,
    )
    assert res.pooled_metrics["auprc"] < in_sample


# =========================================================================
#                           HYPOTHESIS CONTROLS
# =========================================================================
def _run_bc_comparison(network_effect: float, seed: int = 31) -> dict:
    """Pipeline plus B-vs-C comparison at a given true network effect."""
    pipe = run_pipeline(
        region_key="tx_triangle", event_key="uri_2021",
        synthetic_params=SyntheticParams(seed=seed, network_effect=network_effect),
        grid_resolution_m=8000.0,
    )
    ft = pipe.feature_table
    blocks = ["B_weather_exposure", "C_polaris_integrated"]
    cmp = compare_models(
        {b: ft.X(b) for b in blocks}, ft.y(), ft.groups(),
        ft.frame["row"].to_numpy(), ft.frame["col"].to_numpy(),
        {b: ft.block_features(b) for b in blocks},
        estimator_key="hist_gbm",
        cv=BufferedSpatialBlockCV(n_splits=5, buffer_cells=1, random_state=seed),
        metrics=("auprc",), primary_metric="auprc",
        baseline_block="B_weather_exposure",
        treatment_block="C_polaris_integrated",
        n_bootstrap=250, random_state=seed,
    )
    return next(c for c in cmp.comparisons if c["metric"] == "auprc")


@pytest.mark.slow
def test_noise_control_engine_does_not_manufacture_findings():
    """THE critical engine test.

    The network feature block is replaced by spatially correlated Gaussian
    noise of the same dimensionality and the same autocorrelation structure.
    Those columns carry no information about the label whatsoever, so a correct
    evaluation engine must NOT report that the wider model is better.

    Noise with matching spatial structure is used deliberately: white noise
    would be trivially uninformative, and an engine could pass that version
    while still being fooled by autocorrelated junk, which is exactly the
    failure mode that spatially dependent data invites.

    If this test fails, the engine manufactures findings from pure noise and no
    other POLARIS result is trustworthy.
    """
    pipe = run_pipeline(
        region_key="tx_triangle", event_key="uri_2021",
        synthetic_params=SyntheticParams(seed=31, network_effect=0.9),
        grid_resolution_m=8000.0,
    )
    ft = pipe.feature_table
    X_b = ft.X("B_weather_exposure")
    n_network = len(ft.block_features("C_polaris_integrated")) - X_b.shape[1]
    assert n_network > 0

    rng = np.random.default_rng(2718)
    noise = np.column_stack([
        fractal_field(pipe.grid.shape, 2.4, rng).ravel() for _ in range(n_network)
    ])
    X_c_noise = np.column_stack([X_b, noise])

    y = ft.y()
    groups = ft.groups()
    rows = ft.frame["row"].to_numpy()
    cols = ft.frame["col"].to_numpy()
    names_b = ft.block_features("B_weather_exposure")
    names_c = list(names_b) + [f"noise_{i}" for i in range(n_network)]

    cmp = compare_models(
        {"B_weather_exposure": X_b, "C_polaris_integrated": X_c_noise},
        y, groups, rows, cols,
        {"B_weather_exposure": names_b, "C_polaris_integrated": names_c},
        estimator_key="hist_gbm",
        cv=BufferedSpatialBlockCV(n_splits=5, buffer_cells=1, random_state=31),
        metrics=("auprc",), primary_metric="auprc",
        baseline_block="B_weather_exposure",
        treatment_block="C_polaris_integrated",
        n_bootstrap=300, random_state=31,
    )
    out = next(c for c in cmp.comparisons if c["metric"] == "auprc")
    assert out["verdict"] != "B better", (
        "evaluation engine reported an improvement from pure noise features: "
        f"diff={out['observed_difference']} CI=[{out['ci_low']}, {out['ci_high']}]"
    )


@pytest.mark.slow
def test_zero_causal_effect_can_still_improve_prediction():
    """Documents a real identification limit, asserted so it cannot be forgotten.

    Setting ``network_effect = 0`` removes the *direct* causal pathway from
    network structure to disruption, but it does not make the network features
    uninformative. The synthetic road graph is seeded from the population
    surface, so betweenness and fragmentation remain correlated with the
    exposure driver that does affect the label. The network block therefore
    acts as an extra set of noisy proxies for an existing pathway.

    The consequence is methodological and matters for how the headline result
    must be read: the A/B/C comparison measures *predictive* improvement, not
    causal contribution. A positive result does not establish that
    infrastructure dependency structure matters causally, only that features
    derived from it carry additional predictive signal. This is recorded in the
    hypothesis caveat (see ``compare_models``) and in the research report.
    """
    pipe = run_pipeline(
        region_key="tx_triangle", event_key="uri_2021",
        synthetic_params=SyntheticParams(seed=31, network_effect=0.0),
        grid_resolution_m=8000.0,
    )
    ft = pipe.feature_table
    net_cols = [
        c for c in ft.block_features("C_polaris_integrated")
        if c not in ft.block_features("B_weather_exposure")
    ]
    exposure_cols = [
        c for c in ft.block_features("B_weather_exposure")
        if c in config.EXPOSURE_FEATURES
    ]
    # the mechanism: network features correlate with exposure features even
    # when they have no direct effect on the label
    best = 0.0
    for nc in net_cols:
        for ec in exposure_cols:
            r = abs(float(np.corrcoef(
                ft.frame[nc].to_numpy(), ft.frame[ec].to_numpy()
            )[0, 1]))
            best = max(best, r if np.isfinite(r) else 0.0)
    assert best > 0.3, (
        "network and exposure features are uncorrelated, so the identification "
        "caveat this test documents would not apply"
    )


@pytest.mark.slow
def test_positive_control_hypothesis_true():
    """A real, strong effect must be recovered rather than missed."""
    out = _run_bc_comparison(network_effect=1.6)
    assert out["verdict"] == "B better", (
        "evaluation engine failed to detect a strong true effect: "
        f"diff={out['observed_difference']} CI=[{out['ci_low']}, {out['ci_high']}]"
    )
    assert out["observed_difference"] > 0


@pytest.mark.slow
def test_effect_size_increases_with_true_effect():
    """Monotonicity: a stronger true effect gives a larger measured one."""
    weak = _run_bc_comparison(network_effect=0.0)
    strong = _run_bc_comparison(network_effect=1.6)
    assert strong["observed_difference"] > weak["observed_difference"]
