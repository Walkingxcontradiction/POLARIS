"""Evaluation metrics, chosen for the actual prediction target.

The supervised target is a rare binary event (positive rate typically 5 to 20
percent), so the metric set is built around that:

* **AUPRC** is the headline discrimination metric, because AUROC is
  optimistically flattering under class imbalance: a model can achieve high
  AUROC while its top-ranked predictions are mostly false positives.
* **AUROC** is reported alongside, for comparability with published work.
* **Brier score** and **expected calibration error** cover probability quality,
  which is what matters if a prediction is to inform a resource decision.
* **Precision, recall and F1** are reported at an explicitly chosen operating
  threshold, never at a silent 0.5, because 0.5 is almost never the right
  threshold for a rare event.
* **Baseline-relative lift** states each metric against the prevalence
  baseline, so a reader can see whether a model beats predicting the base rate.

Every metric carries the number of positives it was computed from, because an
AUPRC from six positive cells is not a measurement.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger

log = get_logger("evaluation.metrics")

from sklearn.metrics import (
    average_precision_score, brier_score_loss, f1_score, mean_absolute_error,
    precision_recall_curve, precision_score, recall_score, roc_auc_score,
    mean_squared_error, r2_score,
)

MIN_POSITIVES_FOR_METRICS = 5


def operating_threshold(
    y_true: np.ndarray, y_prob: np.ndarray, mode: str | None = None,
    target_recall: float = 0.8,
) -> dict[str, Any]:
    """Choose a decision threshold explicitly and say how it was chosen.

    Modes:
    ``f1``       maximise F1 on the evaluation data
    ``youden``   maximise sensitivity + specificity - 1
    ``recall``   smallest threshold achieving ``target_recall``
    ``prevalence`` set the threshold at the base rate
    """
    mode = mode or config.OPERATING_THRESHOLD_MODE
    y_true = np.asarray(y_true, dtype=float).ravel()
    y_prob = np.asarray(y_prob, dtype=float).ravel()

    if y_true.sum() == 0 or y_true.sum() == y_true.size:
        return {"threshold": 0.5, "mode": mode,
                "note": "single-class evaluation set; threshold is arbitrary"}

    if mode == "prevalence":
        return {"threshold": float(y_true.mean()), "mode": mode,
                "note": "threshold set at the observed base rate"}

    prec, rec, thr = precision_recall_curve(y_true, y_prob)
    # precision_recall_curve returns len(thr) = len(prec) - 1
    prec, rec = prec[:-1], rec[:-1]
    if thr.size == 0:
        return {"threshold": 0.5, "mode": mode, "note": "degenerate PR curve"}

    if mode == "f1":
        with np.errstate(invalid="ignore", divide="ignore"):
            f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-12)
        i = int(np.nanargmax(f1))
        return {"threshold": float(thr[i]), "mode": mode, "f1_at_threshold": float(f1[i]),
                "note": "threshold maximising F1 on this evaluation set, which is "
                        "an in-sample choice and mildly optimistic"}
    if mode == "recall":
        ok = np.flatnonzero(rec >= target_recall)
        i = int(ok[-1]) if ok.size else int(np.argmax(rec))
        return {"threshold": float(thr[i]), "mode": mode,
                "target_recall": target_recall, "achieved_recall": float(rec[i]),
                "note": f"smallest threshold achieving recall >= {target_recall}"}
    if mode == "youden":
        from sklearn.metrics import roc_curve

        fpr, tpr, rthr = roc_curve(y_true, y_prob)
        j = int(np.argmax(tpr - fpr))
        return {"threshold": float(rthr[j]), "mode": mode,
                "youden_j": float(tpr[j] - fpr[j]),
                "note": "threshold maximising Youden's J"}
    raise ValueError(f"unknown threshold mode {mode!r}")


def classification_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float | None = None,
    threshold_mode: str | None = None,
    include_calibration: bool = True,
) -> dict[str, Any]:
    """Full metric set for a binary rare-event prediction."""
    from polaris.modelling.uncertainty import expected_calibration_error, sharpness

    y_true = np.asarray(y_true, dtype=float).ravel()
    y_prob = np.asarray(y_prob, dtype=float).ravel()
    ok = np.isfinite(y_true) & np.isfinite(y_prob)
    y_true, y_prob = y_true[ok], y_prob[ok]

    n = int(y_true.size)
    n_pos = int(y_true.sum())
    prevalence = float(y_true.mean()) if n else float("nan")

    out: dict[str, Any] = {
        "n": n,
        "n_positive": n_pos,
        "prevalence": round(prevalence, 5) if n else float("nan"),
    }

    if n == 0 or n_pos == 0 or n_pos == n:
        out.update({
            "auroc": float("nan"), "auprc": float("nan"), "brier": float("nan"),
            "precision": float("nan"), "recall": float("nan"), "f1": float("nan"),
            "ece": float("nan"), "threshold": float("nan"),
            "reliable": False,
            "note": (
                "evaluation set contains a single class, so discrimination "
                "metrics are undefined"
            ),
        })
        return out

    reliable = n_pos >= MIN_POSITIVES_FOR_METRICS
    out["reliable"] = reliable
    if not reliable:
        out["note"] = (
            f"only {n_pos} positive cases, below the {MIN_POSITIVES_FOR_METRICS} "
            "needed for a stable estimate. Treat these figures as indicative only."
        )

    try:
        out["auroc"] = float(roc_auc_score(y_true, y_prob))
    except Exception:
        out["auroc"] = float("nan")
    out["auprc"] = float(average_precision_score(y_true, y_prob))
    out["brier"] = float(brier_score_loss(y_true, y_prob))

    # baseline-relative figures
    out["auprc_over_prevalence"] = (
        round(out["auprc"] / prevalence, 3) if prevalence > 0 else float("nan")
    )
    baseline_brier = prevalence * (1 - prevalence)
    out["brier_skill_score"] = (
        round(1.0 - out["brier"] / baseline_brier, 4) if baseline_brier > 0 else float("nan")
    )
    out["auroc_over_chance"] = round(out["auroc"] - 0.5, 4) if np.isfinite(out["auroc"]) else float("nan")

    if threshold is None:
        tinfo = operating_threshold(y_true, y_prob, threshold_mode)
        threshold = float(tinfo["threshold"])
        out["threshold_selection"] = tinfo
    out["threshold"] = float(threshold)

    y_hat = (y_prob >= threshold).astype(int)
    out["precision"] = float(precision_score(y_true, y_hat, zero_division=0))
    out["recall"] = float(recall_score(y_true, y_hat, zero_division=0))
    out["f1"] = float(f1_score(y_true, y_hat, zero_division=0))
    tp = int(((y_hat == 1) & (y_true == 1)).sum())
    fp = int(((y_hat == 1) & (y_true == 0)).sum())
    fn = int(((y_hat == 0) & (y_true == 1)).sum())
    tn = int(((y_hat == 0) & (y_true == 0)).sum())
    out.update({"tp": tp, "fp": fp, "fn": fn, "tn": tn})
    out["specificity"] = float(tn / max(tn + fp, 1))
    out["balanced_accuracy"] = 0.5 * (out["recall"] + out["specificity"])

    if include_calibration:
        ece = expected_calibration_error(y_true, y_prob)
        out["ece"] = ece["ece"]
        out["mce"] = ece["mce"]
        out["calibration_bins_used"] = ece["n_bins_used"]
        out["sharpness"] = sharpness(y_prob)
        out["mean_prediction"] = float(y_prob.mean())

    return out


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    """Metrics for the continuous intensity target."""
    y_true = np.asarray(y_true, dtype=float).ravel()
    y_pred = np.asarray(y_pred, dtype=float).ravel()
    ok = np.isfinite(y_true) & np.isfinite(y_pred)
    y_true, y_pred = y_true[ok], y_pred[ok]
    if y_true.size < 3:
        return {"n": int(y_true.size), "mae": float("nan"), "rmse": float("nan"),
                "r2": float("nan"), "note": "too few samples"}
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    mean_baseline_mae = float(np.mean(np.abs(y_true - y_true.mean())))
    return {
        "n": int(y_true.size),
        "mae": mae,
        "rmse": rmse,
        "r2": float(r2_score(y_true, y_pred)),
        "mae_skill_vs_mean": (
            round(1.0 - mae / mean_baseline_mae, 4) if mean_baseline_mae > 0 else float("nan")
        ),
        "target_mean": float(y_true.mean()),
        "target_sd": float(y_true.std()),
    }


def spatial_iou(
    y_true_grid: np.ndarray, y_pred_grid: np.ndarray, threshold: float = 0.5
) -> dict[str, Any]:
    """Intersection-over-union of the predicted and observed footprints.

    Useful when the question is "did we identify the right area", which is a
    different question from per-cell discrimination.
    """
    t = np.asarray(y_true_grid, dtype=float) >= 0.5
    p = np.asarray(y_pred_grid, dtype=float) >= threshold
    inter = int((t & p).sum())
    union = int((t | p).sum())
    return {
        "iou": round(inter / union, 4) if union else float("nan"),
        "intersection_cells": inter,
        "union_cells": union,
        "true_cells": int(t.sum()),
        "predicted_cells": int(p.sum()),
        "threshold": threshold,
    }


def metrics_table(results: dict[str, dict[str, Any]],
                  keys: Sequence[str] | None = None) -> list[dict[str, Any]]:
    """Flatten a {model_name: metrics} mapping into display rows."""
    keys = keys or (
        "auprc", "auroc", "brier", "ece", "precision", "recall", "f1",
        "auprc_over_prevalence", "brier_skill_score", "n_positive", "reliable",
    )
    rows = []
    for name, m in results.items():
        row: dict[str, Any] = {"model": name}
        for k in keys:
            v = m.get(k)
            row[k] = round(v, 4) if isinstance(v, (int, float)) and v is not None and np.isfinite(v) else v
        rows.append(row)
    return rows
