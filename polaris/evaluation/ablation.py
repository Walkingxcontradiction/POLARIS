"""Ablation experiments.

Two complementary families, because they answer different questions.

**Block ablation** removes a whole declared feature block (weather, exposure,
network) and measures the change. This answers "does this data source earn its
place", which is the question the research hypothesis actually poses.

**Leave-one-feature-out** removes single features from the full model. This
answers "which individual measurement matters", and is reported with the
caveat that correlated features mask each other: dropping one of two highly
correlated features often costs nothing, which is evidence about redundancy,
not about irrelevance.

Both are evaluated with the same buffered spatial cross-validation and the same
paired bootstrap as the headline comparison, so an ablation effect and a model
difference are measured on the same footing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger
from .comparison import (
    LOWER_IS_BETTER, cross_validate_model, paired_bootstrap_difference,
)
from .splitters import BufferedSpatialBlockCV

log = get_logger("evaluation.ablation")


@dataclass
class AblationResult:
    """Outcome of one ablation sweep."""

    kind: str                                   # block | leave_one_out
    full_model_metric: float = float("nan")
    rows: list[dict[str, Any]] = field(default_factory=list)
    metric: str = "auprc"
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def significant_rows(self) -> list[dict[str, Any]]:
        return [r for r in self.rows if r.get("verdict") in ("B better", "A better")]

    def summary(self) -> dict[str, Any]:
        sig = self.significant_rows()
        return {
            "kind": self.kind,
            "metric": self.metric,
            "full_model_metric": (
                round(self.full_model_metric, 5)
                if np.isfinite(self.full_model_metric) else None
            ),
            "n_ablations": len(self.rows),
            "n_distinguishable": len(sig),
            "n_inconclusive": sum(1 for r in self.rows if r.get("verdict") == "inconclusive"),
            "largest_degradation": (
                min(self.rows, key=lambda r: r.get("delta", 0.0)).get("ablated")
                if self.rows else None
            ),
        }


def run_ablation(
    X_full: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    rows: np.ndarray,
    cols: np.ndarray,
    feature_names: Sequence[str],
    blocks: dict[str, Sequence[str]] | None = None,
    kind: str = "block",
    metric: str = "auprc",
    estimator_key: str = "hist_gbm",
    cv: BufferedSpatialBlockCV | None = None,
    n_bootstrap: int | None = None,
    max_features_loo: int = 25,
    random_state: int | None = None,
    calibrate: bool = True,
) -> AblationResult:
    """Run a block or leave-one-out ablation against the full model.

    ``blocks`` maps a label to the feature names it contains, and is required
    for ``kind='block'``. For ``kind='leave_one_out'`` the features are ranked
    by univariate association with the target and the top
    ``max_features_loo`` are ablated, because a full leave-one-out sweep over a
    wide table costs one cross-validation per feature.
    """
    feature_names = list(feature_names)
    X_full = np.asarray(X_full, dtype=float)
    y = np.asarray(y, dtype=float).ravel()
    cv = cv or BufferedSpatialBlockCV()
    name_to_col = {n: i for i, n in enumerate(feature_names)}

    def _cv(cols_idx: list[int], label: str):
        cv_k = BufferedSpatialBlockCV(
            n_splits=cv.n_splits, buffer_cells=cv.buffer_cells,
            shuffle=cv.shuffle, random_state=cv.random_state,
            min_test_positive=cv.min_test_positive,
        )
        return cross_validate_model(
            X_full[:, cols_idx], y, groups, rows, cols,
            [feature_names[i] for i in cols_idx], name=label,
            feature_block=label, estimator_key=estimator_key, cv=cv_k,
            calibrate=calibrate, random_state=random_state, check_leakage=False,
        )

    full = _cv(list(range(len(feature_names))), "full")
    full_metric = full.pooled_metrics.get(metric, float("nan"))
    result = AblationResult(kind=kind, full_model_metric=full_metric, metric=metric)
    result.warnings.extend(full.warnings)

    targets: list[tuple[str, list[int]]] = []
    if kind == "block":
        if not blocks:
            raise ValueError("kind='block' requires a blocks mapping")
        for label, names in blocks.items():
            drop = {name_to_col[n] for n in names if n in name_to_col}
            keep = [i for i in range(len(feature_names)) if i not in drop]
            if not keep:
                result.warnings.append(
                    f"ablating block {label} would remove every feature; skipped"
                )
                continue
            if not drop:
                result.warnings.append(
                    f"block {label} contributes no available features to the full "
                    "model, so ablating it is a no-op"
                )
                continue
            targets.append((label, keep))
        result.notes.append(
            "Each row removes a whole feature block from the full model and "
            "re-runs the identical cross-validation. A negative delta means the "
            "block was contributing."
        )
    elif kind == "leave_one_out":
        # rank by absolute point-biserial correlation with the target
        scores = []
        for i, n in enumerate(feature_names):
            x = X_full[:, i]
            ok = np.isfinite(x)
            if ok.sum() < 10 or np.std(x[ok]) < 1e-12:
                scores.append((0.0, i))
                continue
            scores.append((abs(float(np.corrcoef(x[ok], y[ok])[0, 1])), i))
        scores.sort(reverse=True)
        chosen = [i for _, i in scores[:max_features_loo]]
        for i in chosen:
            keep = [j for j in range(len(feature_names)) if j != i]
            targets.append((feature_names[i], keep))
        if len(feature_names) > max_features_loo:
            result.notes.append(
                f"Leave-one-out was restricted to the {max_features_loo} features "
                f"with the strongest univariate association, out of "
                f"{len(feature_names)}, because each row costs a full "
                "cross-validation run."
            )
        result.notes.append(
            "Correlated features mask each other: a near-zero delta can mean the "
            "feature is redundant with another rather than uninformative. Read "
            "these results together with the block ablation."
        )
    else:
        raise ValueError(f"unknown ablation kind {kind!r}")

    for label, keep in targets:
        try:
            red = _cv(keep, f"minus_{label}")
        except Exception as exc:
            result.warnings.append(f"ablation of {label} failed: {exc}")
            continue
        red_metric = red.pooled_metrics.get(metric, float("nan"))
        both = np.isfinite(full.oof_prediction) & np.isfinite(red.oof_prediction)
        comp = paired_bootstrap_difference(
            y[both], red.oof_prediction[both], full.oof_prediction[both],
            groups[both], metric=metric, n_bootstrap=n_bootstrap, seed=random_state,
        )
        delta = (
            red_metric - full_metric
            if metric not in LOWER_IS_BETTER else full_metric - red_metric
        )
        result.rows.append({
            "ablated": label,
            "n_features_remaining": len(keep),
            f"{metric}_full": round(full_metric, 5) if np.isfinite(full_metric) else None,
            f"{metric}_ablated": round(red_metric, 5) if np.isfinite(red_metric) else None,
            "delta": round(delta, 5) if np.isfinite(delta) else None,
            "delta_ci_low": comp.get("ci_low"),
            "delta_ci_high": comp.get("ci_high"),
            "verdict": comp.get("verdict"),
            "contribution": (
                "distinguishable" if comp.get("verdict") == "B better"
                else "harmful" if comp.get("verdict") == "A better"
                else "not distinguishable"
            ),
            "p_full_better": comp.get("p_difference_positive"),
        })
        log.info(
            "ablation %s: %s %.4f -> %.4f (delta %+.4f, %s)",
            kind, label, full_metric, red_metric, delta, comp.get("verdict"),
        )

    result.rows.sort(key=lambda r: (r["delta"] if r["delta"] is not None else 0.0))
    return result
