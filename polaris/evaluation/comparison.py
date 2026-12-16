r"""Model comparison with uncertainty.

This module decides the project's central question, so its statistics matter
more than its convenience.

The comparison is **paired and block-bootstrapped**. Models A, B and C are
evaluated on exactly the same cross-validation folds and therefore on exactly
the same held-out cells, so their errors are correlated. Comparing them with
independent confidence intervals would be wrong twice over: it would overstate
the uncertainty of the difference, and it would ignore spatial dependence.

The procedure for a metric :math:`m` and models :math:`P, Q`:

1. Pool out-of-fold predictions so every cell has one prediction per model.
2. Resample **spatial blocks** with replacement, :math:`B` times.
3. On each resample compute :math:`\Delta_b = m(Q) - m(P)` on the same cells.
4. Report the observed :math:`\Delta`, the percentile interval of
   :math:`\Delta_b`, and :math:`\Pr(\Delta_b > 0)`.

Resampling blocks rather than rows is the key detail: rows within a block are
dependent, so row resampling would produce intervals that are too narrow and
would manufacture significance.

Interpretation rule applied throughout: an interval that contains zero means
the data do not distinguish the models. POLARIS says "inconclusive" in that
case, and does not report the point difference as if it were a finding.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger
from .metrics import classification_metrics, operating_threshold
from .splitters import BufferedSpatialBlockCV, leakage_report

log = get_logger("evaluation.comparison")

from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

METRIC_FUNCS: dict[str, Callable[[np.ndarray, np.ndarray], float]] = {
    "auprc": lambda y, p: float(average_precision_score(y, p)),
    "auroc": lambda y, p: float(roc_auc_score(y, p)),
    "brier": lambda y, p: float(brier_score_loss(y, p)),
}
#: metrics where a lower value is better
LOWER_IS_BETTER = {"brier", "ece", "mce", "mae", "rmse"}


@dataclass
class CrossValResult:
    """Out-of-fold predictions and per-fold metrics for one model."""

    name: str
    feature_block: str
    estimator: str
    oof_prediction: np.ndarray
    fold_of_row: np.ndarray
    fold_metrics: list[dict[str, Any]] = field(default_factory=list)
    pooled_metrics: dict[str, Any] = field(default_factory=dict)
    fit_reports: list[dict[str, Any]] = field(default_factory=list)
    cv_diagnostics: dict[str, Any] = field(default_factory=dict)
    leakage: list[dict[str, Any]] = field(default_factory=list)
    feature_names: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def covered_frac(self) -> float:
        return float(np.isfinite(self.oof_prediction).mean())

    def fold_summary(self, metric: str = "auprc") -> dict[str, float]:
        vals = [
            f[metric] for f in self.fold_metrics
            if metric in f and f[metric] is not None and np.isfinite(f[metric])
        ]
        if not vals:
            return {"mean": float("nan"), "sd": float("nan"), "n_folds": 0}
        return {
            "mean": float(np.mean(vals)),
            "sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0,
            "min": float(np.min(vals)),
            "max": float(np.max(vals)),
            "n_folds": len(vals),
        }


def cross_validate_model(
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    rows: np.ndarray,
    cols: np.ndarray,
    feature_names: Sequence[str],
    name: str,
    feature_block: str,
    estimator_key: str = "hist_gbm",
    cv: BufferedSpatialBlockCV | None = None,
    calibrate: bool = True,
    random_state: int | None = None,
    check_leakage: bool = True,
) -> CrossValResult:
    """Buffered-spatial-block cross-validation of one model specification.

    Out-of-fold predictions are collected so that every model is later compared
    on the same cells. Cells excluded by the buffer in every fold keep NaN and
    are dropped from the pooled comparison, which is reported as
    ``covered_frac``.
    """
    from polaris.modelling import VulnerabilityModel

    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float).ravel()
    cv = cv or BufferedSpatialBlockCV()

    oof = np.full(y.size, np.nan)
    fold_of = np.full(y.size, -1, dtype=int)
    fold_metrics: list[dict[str, Any]] = []
    fit_reports: list[dict[str, Any]] = []
    leaks: list[dict[str, Any]] = []
    warns: list[str] = []

    for f, (tr, te) in enumerate(cv.split(X, y, groups, rows=rows, cols=cols)):
        if check_leakage:
            lk = leakage_report(tr, te, rows, cols, groups)
            lk["fold"] = f
            leaks.append(lk)
            if lk.get("verdict", "").startswith(("INVALID", "LEAKY")):
                warns.append(f"fold {f}: {lk['verdict']}")

        if y[tr].sum() < 5:
            warns.append(
                f"fold {f} skipped: only {int(y[tr].sum())} positive training cells"
            )
            continue

        model = VulnerabilityModel(
            estimator_key=estimator_key, feature_block=feature_block,
            calibrate=calibrate, random_state=random_state,
        )
        model.fit(X[tr], y[tr], groups=groups[tr], feature_names=feature_names)
        p = model.predict_proba(X[te])
        oof[te] = p
        fold_of[te] = f
        if model.report:
            r = model.report.to_dict()
            r["fold"] = f
            fit_reports.append(r)
            warns.extend(f"fold {f}: {w}" for w in model.report.warnings)

        m = classification_metrics(y[te], p)
        m["fold"] = f
        m["n_train"] = int(tr.size)
        fold_metrics.append(m)

    covered = np.isfinite(oof)
    if covered.sum() == 0:
        raise RuntimeError(
            f"model {name!r}: no out-of-fold predictions were produced. Every "
            "fold had too few positive training cells."
        )
    pooled = classification_metrics(y[covered], oof[covered])
    pooled["n_covered"] = int(covered.sum())
    pooled["covered_frac"] = round(float(covered.mean()), 4)

    selected = (
        fit_reports[0]["selected_estimator"] if fit_reports else estimator_key
    )
    log.info(
        "CV %s (%s via %s): pooled AUPRC %.4f, AUROC %.4f over %d cells",
        name, feature_block, selected, pooled["auprc"], pooled["auroc"],
        pooled["n_covered"],
    )
    return CrossValResult(
        name=name, feature_block=feature_block, estimator=selected,
        oof_prediction=oof, fold_of_row=fold_of, fold_metrics=fold_metrics,
        pooled_metrics=pooled, fit_reports=fit_reports,
        cv_diagnostics=cv.diagnostics, leakage=leaks,
        feature_names=list(feature_names), warnings=sorted(set(warns)),
    )


def paired_bootstrap_difference(
    y: np.ndarray,
    pred_a: np.ndarray,
    pred_b: np.ndarray,
    groups: np.ndarray,
    metric: str = "auprc",
    n_bootstrap: int | None = None,
    alpha: float = 0.05,
    seed: int | None = None,
) -> dict[str, Any]:
    """Block-bootstrap confidence interval for metric(B) - metric(A).

    Returns the observed difference, its percentile interval, the probability
    that the difference is positive, and an explicit verdict that says
    "inconclusive" when the interval contains zero.
    """
    n_bootstrap = n_bootstrap or config.N_BOOTSTRAP
    rng = np.random.default_rng(config.RANDOM_SEED if seed is None else seed)
    fn = METRIC_FUNCS.get(metric)
    if fn is None:
        raise KeyError(f"no bootstrap metric function for {metric!r}")

    y = np.asarray(y, dtype=float).ravel()
    a = np.asarray(pred_a, dtype=float).ravel()
    b = np.asarray(pred_b, dtype=float).ravel()
    groups = np.asarray(groups, dtype=int).ravel()

    lengths = {"y": y.size, "pred_a": a.size, "pred_b": b.size, "groups": groups.size}
    if len(set(lengths.values())) != 1:
        raise ValueError(
            "paired comparison requires equal-length arrays, got "
            + ", ".join(f"{k}={v}" for k, v in lengths.items())
            + ". A mismatch here would silently compare different cells."
        )

    ok = np.isfinite(y) & np.isfinite(a) & np.isfinite(b)
    y, a, b, groups = y[ok], a[ok], b[ok], groups[ok]

    if y.sum() < 5 or y.size < 20:
        return {
            "metric": metric, "n": int(y.size), "n_positive": int(y.sum()),
            "observed_difference": float("nan"), "verdict": "insufficient data",
            "note": (
                f"only {int(y.sum())} positives over {int(y.size)} cells; a "
                "bootstrap comparison would be meaningless"
            ),
        }

    obs_a, obs_b = fn(y, a), fn(y, b)
    observed = obs_b - obs_a
    if metric in LOWER_IS_BETTER:
        observed = -observed   # orient so positive always means "B is better"

    blocks = np.unique(groups)
    block_rows = {int(bl): np.flatnonzero(groups == bl) for bl in blocks}

    diffs: list[float] = []
    n_degenerate = 0
    for _ in range(n_bootstrap):
        drawn = rng.choice(blocks, size=blocks.size, replace=True)
        idx = np.concatenate([block_rows[int(bl)] for bl in drawn])
        ys = y[idx]
        if ys.sum() < 2 or ys.sum() == ys.size:
            n_degenerate += 1
            continue
        try:
            d = fn(ys, b[idx]) - fn(ys, a[idx])
        except Exception:
            n_degenerate += 1
            continue
        diffs.append(-d if metric in LOWER_IS_BETTER else d)

    if len(diffs) < 50:
        return {
            "metric": metric, "n": int(y.size), "n_positive": int(y.sum()),
            "observed_difference": round(observed, 5),
            "verdict": "insufficient resamples",
            "n_valid_resamples": len(diffs), "n_degenerate_resamples": n_degenerate,
            "note": (
                "too few bootstrap resamples produced a valid metric, usually "
                "because positives are concentrated in a few spatial blocks"
            ),
        }

    arr = np.array(diffs)
    lo = float(np.percentile(arr, 100 * alpha / 2))
    hi = float(np.percentile(arr, 100 * (1 - alpha / 2)))
    p_positive = float((arr > 0).mean())

    if lo > 0:
        verdict = "B better"
    elif hi < 0:
        verdict = "A better"
    else:
        verdict = "inconclusive"

    return {
        "metric": metric,
        "metric_a": round(obs_a, 5),
        "metric_b": round(obs_b, 5),
        "observed_difference": round(observed, 5),
        "ci_low": round(lo, 5),
        "ci_high": round(hi, 5),
        "ci_level": 1 - alpha,
        "p_difference_positive": round(p_positive, 4),
        "verdict": verdict,
        "n": int(y.size),
        "n_positive": int(y.sum()),
        "n_blocks": int(blocks.size),
        "n_valid_resamples": len(diffs),
        "n_degenerate_resamples": n_degenerate,
        "lower_is_better": metric in LOWER_IS_BETTER,
        "method": (
            "Paired block bootstrap: spatial blocks resampled with replacement, "
            "both models scored on the identical resampled cells. Positive "
            "difference always means model B is better, including for metrics "
            "where a lower raw value is better."
        ),
        "interpretation": (
            "The interval contains zero, so these data do not distinguish the "
            "two models on this metric."
            if verdict == "inconclusive" else
            f"The {int((1-alpha)*100)}% interval excludes zero, so the difference "
            f"is distinguishable from zero on this evaluation set."
        ),
    }


@dataclass
class ModelComparison:
    """The result of comparing several model specifications."""

    results: dict[str, CrossValResult] = field(default_factory=dict)
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    hypothesis_verdict: dict[str, Any] = field(default_factory=dict)
    metrics_rows: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def best(self, metric: str = "auprc") -> str | None:
        vals = {
            k: r.pooled_metrics.get(metric)
            for k, r in self.results.items()
            if r.pooled_metrics.get(metric) is not None
            and np.isfinite(r.pooled_metrics[metric])
        }
        if not vals:
            return None
        if metric in LOWER_IS_BETTER:
            return min(vals, key=lambda k: vals[k])
        return max(vals, key=lambda k: vals[k])


def compare_models(
    X_by_block: dict[str, np.ndarray],
    y: np.ndarray,
    groups: np.ndarray,
    rows: np.ndarray,
    cols: np.ndarray,
    feature_names_by_block: dict[str, Sequence[str]],
    estimator_key: str = "hist_gbm",
    cv: BufferedSpatialBlockCV | None = None,
    metrics: Sequence[str] = ("auprc", "auroc", "brier"),
    primary_metric: str = "auprc",
    baseline_block: str = "A_weather_only",
    treatment_block: str = "C_polaris_integrated",
    n_bootstrap: int | None = None,
    calibrate: bool = True,
    random_state: int | None = None,
) -> ModelComparison:
    """Cross-validate each block and compare them pairwise with paired bootstrap."""
    cv = cv or BufferedSpatialBlockCV()
    results: dict[str, CrossValResult] = {}
    warns: list[str] = []

    for block, X in X_by_block.items():
        names = feature_names_by_block.get(block, [])
        if X.size == 0 or len(names) == 0:
            warns.append(
                f"block {block} has no available features and was skipped; the "
                "required datasets were not acquired"
            )
            continue
        # a fresh CV object per model so diagnostics are not overwritten, with
        # identical settings so the folds are identical across models
        cv_k = BufferedSpatialBlockCV(
            n_splits=cv.n_splits, buffer_cells=cv.buffer_cells,
            shuffle=cv.shuffle, random_state=cv.random_state,
            min_test_positive=cv.min_test_positive,
        )
        try:
            results[block] = cross_validate_model(
                X, y, groups, rows, cols, names, name=block, feature_block=block,
                estimator_key=(
                    "prevalence" if block == "prevalence_baseline" else estimator_key
                ),
                cv=cv_k, calibrate=calibrate, random_state=random_state,
            )
        except Exception as exc:
            warns.append(f"block {block} failed: {exc}")
            log.exception("cross-validation failed for %s", block)

    # pairwise comparisons on the intersection of covered cells
    comparisons: list[dict[str, Any]] = []
    keys = list(results)
    for i, ka in enumerate(keys):
        for kb in keys[i + 1:]:
            ra, rb = results[ka], results[kb]
            both = np.isfinite(ra.oof_prediction) & np.isfinite(rb.oof_prediction)
            for metric in metrics:
                comp = paired_bootstrap_difference(
                    y[both], ra.oof_prediction[both], rb.oof_prediction[both],
                    groups[both], metric=metric, n_bootstrap=n_bootstrap,
                    seed=random_state,
                )
                comp["model_a"] = ka
                comp["model_b"] = kb
                comparisons.append(comp)

    # the headline hypothesis test
    verdict: dict[str, Any] = {}
    if baseline_block in results and treatment_block in results:
        head = next(
            (c for c in comparisons
             if c["model_a"] == baseline_block and c["model_b"] == treatment_block
             and c["metric"] == primary_metric),
            None,
        )
        if head is None:
            head = next(
                (c for c in comparisons
                 if c["model_a"] == treatment_block and c["model_b"] == baseline_block
                 and c["metric"] == primary_metric),
                None,
            )
            if head is not None:
                head = dict(head)
                head["observed_difference"] = -head["observed_difference"]
                head["ci_low"], head["ci_high"] = -head["ci_high"], -head["ci_low"]
                head["verdict"] = {
                    "B better": "A better", "A better": "B better",
                }.get(head["verdict"], head["verdict"])
        if head is not None:
            supported = head["verdict"] == "B better"
            verdict = {
                "identification_caveat": (
                    "This comparison measures PREDICTIVE improvement, not causal "
                    "contribution. Network-derived features are correlated with "
                    "static exposure features, because network topology and "
                    "settlement pattern are not independent. A positive result "
                    "therefore shows that features derived from dependency "
                    "structure carry additional predictive signal; it does not "
                    "establish that dependency structure causes disruption. "
                    "Separating the two would require an intervention or an "
                    "instrument that this observational design does not have."
                ),
                "hypothesis": (
                    "Integrating multi-source environmental observations, "
                    "geographical infrastructure characteristics and "
                    "infrastructure dependency networks improves identification "
                    "of cascading winter emergency vulnerability relative to a "
                    "weather-only approach."
                ),
                "primary_metric": primary_metric,
                "baseline_model": baseline_block,
                "treatment_model": treatment_block,
                "baseline_value": head.get("metric_a"),
                "treatment_value": head.get("metric_b"),
                "difference": head.get("observed_difference"),
                "ci": [head.get("ci_low"), head.get("ci_high")],
                "ci_level": head.get("ci_level"),
                "verdict": (
                    "supported" if supported
                    else "not supported" if head["verdict"] == "A better"
                    else "inconclusive"
                ),
                "statement": _verdict_statement(head, baseline_block, treatment_block,
                                                primary_metric),
                "n_positive": head.get("n_positive"),
                "n_blocks": head.get("n_blocks"),
            }

    rows_out: list[dict[str, Any]] = []
    for k, r in results.items():
        fs = r.fold_summary(primary_metric)
        row = {
            "model": k,
            "estimator": r.estimator,
            "n_features": len(r.feature_names),
            "covered_frac": r.covered_frac,
            **{
                m: (round(r.pooled_metrics[m], 5)
                    if m in r.pooled_metrics and r.pooled_metrics[m] is not None
                    and np.isfinite(r.pooled_metrics[m]) else None)
                for m in metrics
            },
            f"{primary_metric}_fold_mean": round(fs["mean"], 5) if np.isfinite(fs["mean"]) else None,
            f"{primary_metric}_fold_sd": round(fs["sd"], 5) if np.isfinite(fs["sd"]) else None,
            "n_positive_pooled": r.pooled_metrics.get("n_positive"),
            "reliable": r.pooled_metrics.get("reliable"),
            "ece": round(r.pooled_metrics["ece"], 5) if np.isfinite(r.pooled_metrics.get("ece", float("nan"))) else None,
            "n_warnings": len(r.warnings),
        }
        rows_out.append(row)

    for r in results.values():
        warns.extend(r.warnings)

    return ModelComparison(
        results=results, comparisons=comparisons, hypothesis_verdict=verdict,
        metrics_rows=rows_out, warnings=sorted(set(warns)),
    )


def _verdict_statement(
    head: dict[str, Any], baseline: str, treatment: str, metric: str
) -> str:
    d = head.get("observed_difference")
    lo, hi = head.get("ci_low"), head.get("ci_high")
    lvl = int(100 * head.get("ci_level", 0.95))
    n_pos = head.get("n_positive")
    if head["verdict"] == "B better":
        return (
            f"The integrated model ({treatment}) improves {metric} by {d:+.4f} "
            f"over the weather-only baseline ({baseline}), {lvl}% paired "
            f"block-bootstrap interval [{lo:+.4f}, {hi:+.4f}], which excludes "
            f"zero. On this evaluation set, with {n_pos} positive cells, the "
            "hypothesis is supported. This is a single-region, single-event "
            "result and does not establish general predictive capability."
        )
    if head["verdict"] == "A better":
        return (
            f"The integrated model ({treatment}) performs *worse* than the "
            f"weather-only baseline ({baseline}) on {metric} by {d:+.4f}, "
            f"{lvl}% interval [{lo:+.4f}, {hi:+.4f}], which lies below zero. "
            "The hypothesis is not supported on this evaluation set. The most "
            "likely explanations are that the added feature blocks carry little "
            "signal for this target, or that their additional dimensionality "
            "costs more in variance than it gains in bias."
        )
    return (
        f"The difference in {metric} between the integrated model ({treatment}) "
        f"and the weather-only baseline ({baseline}) is {d:+.4f}, with a {lvl}% "
        f"paired block-bootstrap interval of [{lo:+.4f}, {hi:+.4f}] that "
        f"contains zero. With {n_pos} positive cells these data do not "
        "distinguish the two models, so the result is inconclusive rather than "
        "negative. A larger sample, more events or a higher positive rate would "
        "be needed to resolve it."
    )
