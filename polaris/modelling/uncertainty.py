"""Uncertainty estimation and calibration diagnostics.

Two separate things are often conflated and are kept apart here:

*Calibration* asks whether a predicted probability of 0.3 corresponds to a 30
percent observed frequency. Measured by reliability curves and expected
calibration error.

*Predictive uncertainty* asks how much the prediction for a given cell would
move if the model had been trained on a different sample. Estimated by a
bootstrap ensemble over spatial blocks, not over individual rows, because
resampling rows would break the spatial dependence and understate uncertainty.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger

log = get_logger("modelling.uncertainty")


@dataclass
class BootstrapEnsemble:
    """Block-bootstrap ensemble of fitted models for predictive uncertainty."""

    models: list[Any] = field(default_factory=list)
    oob_indices: list[np.ndarray] = field(default_factory=list)
    n_resamples: int = 0
    block_bootstrap: bool = True
    failures: int = 0

    def predict_matrix(self, X: np.ndarray) -> np.ndarray:
        """(n_models, n_samples) matrix of predicted probabilities."""
        if not self.models:
            return np.zeros((0, len(X)))
        rows = []
        for m in self.models:
            rows.append(_predict_proba(m, X))
        return np.vstack(rows)

    def summary(self) -> dict[str, Any]:
        return {
            "n_models": len(self.models),
            "n_resamples_requested": self.n_resamples,
            "block_bootstrap": self.block_bootstrap,
            "failed_fits": self.failures,
            "method": (
                "Bootstrap over contiguous spatial blocks, resampling blocks with "
                "replacement. Resampling individual cells would break spatial "
                "dependence and understate uncertainty."
            ),
        }


def _predict_proba(model: Any, X: np.ndarray) -> np.ndarray:
    if hasattr(model, "predict_proba"):
        p = model.predict_proba(X)
        return np.asarray(p[:, 1] if p.ndim == 2 and p.shape[1] > 1 else p.ravel(), dtype=float)
    if hasattr(model, "decision_function"):
        d = np.asarray(model.decision_function(X), dtype=float)
        return 1.0 / (1.0 + np.exp(-d))
    return np.asarray(model.predict(X), dtype=float)


def fit_bootstrap_ensemble(
    fit_fn: Callable[[np.ndarray, np.ndarray], Any],
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    n_resamples: int = 40,
    seed: int | None = None,
    min_positive: int = 5,
) -> BootstrapEnsemble:
    """Fit an ensemble on block-bootstrap resamples.

    A resample that happens to contain fewer than ``min_positive`` positives is
    skipped and counted as a failure rather than fitted, because a model with
    no minority class produces a degenerate constant prediction that would
    artificially narrow the ensemble spread.
    """
    rng = np.random.default_rng(config.RANDOM_SEED if seed is None else seed)
    blocks = np.unique(groups)
    ens = BootstrapEnsemble(n_resamples=n_resamples, block_bootstrap=True)

    for _ in range(n_resamples):
        drawn = rng.choice(blocks, size=blocks.size, replace=True)
        idx = np.concatenate([np.flatnonzero(groups == b) for b in drawn])
        if int(y[idx].sum()) < min_positive:
            ens.failures += 1
            continue
        try:
            model = fit_fn(X[idx], y[idx])
        except Exception as exc:
            log.debug("bootstrap fit failed: %s", exc)
            ens.failures += 1
            continue
        ens.models.append(model)
        ens.oob_indices.append(np.setdiff1d(np.arange(len(y)), np.unique(idx)))

    log.info(
        "bootstrap ensemble: %d/%d fits succeeded", len(ens.models), n_resamples
    )
    return ens


def prediction_intervals(
    ensemble: BootstrapEnsemble, X: np.ndarray, alpha: float = 0.1
) -> dict[str, np.ndarray]:
    """Percentile prediction intervals from the ensemble spread."""
    M = ensemble.predict_matrix(X)
    if M.size == 0:
        n = len(X)
        nan = np.full(n, np.nan)
        return {"mean": nan, "lower": nan.copy(), "upper": nan.copy(),
                "std": nan.copy(), "width": nan.copy()}
    lo = np.percentile(M, 100.0 * alpha / 2.0, axis=0)
    hi = np.percentile(M, 100.0 * (1.0 - alpha / 2.0), axis=0)
    return {
        "mean": M.mean(axis=0),
        "median": np.median(M, axis=0),
        "lower": lo,
        "upper": hi,
        "std": M.std(axis=0),
        "width": hi - lo,
    }


def calibration_curve_data(
    y_true: np.ndarray, y_prob: np.ndarray, n_bins: int | None = None,
    strategy: str = "quantile",
) -> dict[str, np.ndarray]:
    """Reliability-curve data with per-bin counts and Wilson intervals.

    Quantile binning is the default because equal-width bins are nearly empty
    at the top of the range for a rare-event problem, which makes the curve
    look erratic for reasons that have nothing to do with the model.
    """
    n_bins = n_bins or config.CALIBRATION_BINS
    y_true = np.asarray(y_true, dtype=float).ravel()
    y_prob = np.asarray(y_prob, dtype=float).ravel()
    ok = np.isfinite(y_true) & np.isfinite(y_prob)
    y_true, y_prob = y_true[ok], y_prob[ok]

    if y_true.size == 0:
        empty = np.zeros(0)
        return {"bin_centre": empty, "predicted": empty, "observed": empty,
                "count": empty, "ci_low": empty, "ci_high": empty}

    if strategy == "quantile":
        edges = np.unique(np.percentile(y_prob, np.linspace(0, 100, n_bins + 1)))
        if edges.size < 2:
            edges = np.array([y_prob.min(), y_prob.max() + 1e-9])
    else:
        edges = np.linspace(0.0, 1.0, n_bins + 1)

    idx = np.clip(np.digitize(y_prob, edges[1:-1], right=False), 0, edges.size - 2)

    centres, predicted, observed, counts, ci_lo, ci_hi = [], [], [], [], [], []
    for b in range(edges.size - 1):
        m = idx == b
        n = int(m.sum())
        if n == 0:
            continue
        p_hat = float(y_true[m].mean())
        centres.append(0.5 * (edges[b] + edges[b + 1]))
        predicted.append(float(y_prob[m].mean()))
        observed.append(p_hat)
        counts.append(n)
        lo, hi = _wilson_interval(p_hat, n)
        ci_lo.append(lo)
        ci_hi.append(hi)

    return {
        "bin_centre": np.array(centres),
        "predicted": np.array(predicted),
        "observed": np.array(observed),
        "count": np.array(counts, dtype=float),
        "ci_low": np.array(ci_lo),
        "ci_high": np.array(ci_hi),
        "strategy": strategy,
    }


def _wilson_interval(p: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval, which behaves at p near 0 where normal CIs do not."""
    if n == 0:
        return (float("nan"), float("nan"))
    denom = 1.0 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def expected_calibration_error(
    y_true: np.ndarray, y_prob: np.ndarray, n_bins: int | None = None,
    strategy: str = "quantile",
) -> dict[str, float]:
    """ECE and MCE, weighted by bin population.

    Reported alongside the Brier score because a model can have a good Brier
    score through sharpness while being poorly calibrated, and for emergency
    decision support calibration is the property that matters.
    """
    data = calibration_curve_data(y_true, y_prob, n_bins, strategy)
    if data["count"].size == 0:
        return {"ece": float("nan"), "mce": float("nan"), "n_bins_used": 0}
    gaps = np.abs(data["observed"] - data["predicted"])
    w = data["count"] / data["count"].sum()
    return {
        "ece": float(np.sum(w * gaps)),
        "mce": float(np.max(gaps)),
        "n_bins_used": int(data["count"].size),
        "strategy": strategy,
    }


def sharpness(y_prob: np.ndarray) -> float:
    """Variance of predictions. A constant predictor is perfectly calibrated
    at the base rate but useless, and sharpness is what distinguishes them."""
    p = np.asarray(y_prob, dtype=float)
    p = p[np.isfinite(p)]
    return float(p.var()) if p.size else float("nan")
