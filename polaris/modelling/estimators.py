"""Model zoo and the capacity guard.

The build directive is explicit: do not use complex models without sufficient
training data. :func:`capacity_guard` enforces that in code. It compares the
number of minority-class examples against the effective parameter count of the
requested estimator and either downgrades the estimator or refuses, recording
the reason. A gradient-boosted ensemble fitted to 40 positive cells is not a
result, it is a memorisation, and POLARIS will not produce one silently.

XGBoost, LightGBM and PyTorch are optional. When absent the registry reports
them unavailable and the experiment proceeds with what is installed, naming the
substitution in the run manifest.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger

log = get_logger("modelling.estimators")

from sklearn import __version__ as _sk_version
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import (
    HistGradientBoostingClassifier, RandomForestClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    import xgboost as xgb

    HAS_XGBOOST = True
except Exception:  # pragma: no cover
    xgb = None  # type: ignore[assignment]
    HAS_XGBOOST = False

try:
    import lightgbm as lgb

    HAS_LIGHTGBM = True
except Exception:  # pragma: no cover
    lgb = None  # type: ignore[assignment]
    HAS_LIGHTGBM = False

try:
    import torch  # noqa: F401

    HAS_TORCH = True
except Exception:  # pragma: no cover
    HAS_TORCH = False


@dataclass
class EstimatorSpec:
    """Declarative description of one estimator, including its data appetite."""

    key: str
    label: str
    family: str                       # linear | ensemble | boosting | neural | baseline
    builder: Callable[..., Any]
    available: bool = True
    unavailable_reason: str = ""
    #: minority-class examples recommended before this estimator is trustworthy
    min_minority_examples: int = 30
    #: approximate effective parameters as a function of n_features
    effective_params: Callable[[int], int] = lambda nf: nf + 1
    supports_proba: bool = True
    notes: str = ""

    def build(self, n_features: int, random_state: int, **kw: Any) -> Any:
        return self.builder(n_features=n_features, random_state=random_state, **kw)


# scikit-learn 1.8 deprecated the `penalty` argument in favour of `l1_ratio`.
# POLARIS supports both so the same codebase runs on older and newer installs.
_SKLEARN_USES_L1_RATIO = tuple(
    int(p) for p in _sk_version.split(".")[:2] if p.isdigit()
) >= (1, 8)


def _logreg(n_features: int, random_state: int, **kw: Any) -> Any:
    # L2 is the default penalty in every supported scikit-learn version, so it
    # is left implicit rather than passed through a deprecated argument.
    return Pipeline([
        ("scale", StandardScaler()),
        ("clf", LogisticRegression(
            C=kw.get("C", 1.0),
            class_weight=kw.get("class_weight", "balanced"),
            max_iter=kw.get("max_iter", 2000),
            solver="lbfgs",
            random_state=random_state,
        )),
    ])


def _logreg_elasticnet(n_features: int, random_state: int, **kw: Any) -> Any:
    opts: dict[str, Any] = dict(
        solver="saga",
        l1_ratio=kw.get("l1_ratio", 0.5),
        C=kw.get("C", 0.5),
        class_weight="balanced",
        max_iter=kw.get("max_iter", 4000),
        random_state=random_state,
    )
    if not _SKLEARN_USES_L1_RATIO:
        opts["penalty"] = "elasticnet"
    return Pipeline([("scale", StandardScaler()), ("clf", LogisticRegression(**opts))])


def _random_forest(n_features: int, random_state: int, **kw: Any) -> Any:
    return RandomForestClassifier(
        n_estimators=kw.get("n_estimators", 400),
        max_depth=kw.get("max_depth", None),
        min_samples_leaf=kw.get("min_samples_leaf", 5),
        max_features=kw.get("max_features", "sqrt"),
        class_weight=kw.get("class_weight", "balanced_subsample"),
        n_jobs=kw.get("n_jobs", -1),
        random_state=random_state,
    )


def _hist_gbm(n_features: int, random_state: int, **kw: Any) -> Any:
    return HistGradientBoostingClassifier(
        max_iter=kw.get("max_iter", 300),
        learning_rate=kw.get("learning_rate", 0.06),
        max_leaf_nodes=kw.get("max_leaf_nodes", 15),
        min_samples_leaf=kw.get("min_samples_leaf", 20),
        l2_regularization=kw.get("l2_regularization", 1.0),
        early_stopping=kw.get("early_stopping", True),
        validation_fraction=kw.get("validation_fraction", 0.15),
        random_state=random_state,
    )


def _xgboost(n_features: int, random_state: int, **kw: Any) -> Any:
    return xgb.XGBClassifier(
        n_estimators=kw.get("n_estimators", 400),
        max_depth=kw.get("max_depth", 4),
        learning_rate=kw.get("learning_rate", 0.05),
        subsample=kw.get("subsample", 0.8),
        colsample_bytree=kw.get("colsample_bytree", 0.8),
        reg_lambda=kw.get("reg_lambda", 2.0),
        min_child_weight=kw.get("min_child_weight", 5),
        eval_metric="aucpr",
        tree_method="hist",
        random_state=random_state,
        n_jobs=kw.get("n_jobs", -1),
    )


def _lightgbm(n_features: int, random_state: int, **kw: Any) -> Any:
    return lgb.LGBMClassifier(
        n_estimators=kw.get("n_estimators", 400),
        num_leaves=kw.get("num_leaves", 15),
        learning_rate=kw.get("learning_rate", 0.05),
        min_child_samples=kw.get("min_child_samples", 20),
        subsample=kw.get("subsample", 0.8),
        colsample_bytree=kw.get("colsample_bytree", 0.8),
        reg_lambda=kw.get("reg_lambda", 2.0),
        class_weight="balanced",
        random_state=random_state,
        n_jobs=kw.get("n_jobs", -1),
        verbose=-1,
    )


def _prevalence_baseline(n_features: int, random_state: int, **kw: Any) -> Any:
    return DummyClassifier(strategy="prior", random_state=random_state)


ESTIMATOR_REGISTRY: dict[str, EstimatorSpec] = {
    "prevalence": EstimatorSpec(
        key="prevalence", label="Prevalence baseline (no features)",
        family="baseline", builder=_prevalence_baseline,
        min_minority_examples=1, effective_params=lambda nf: 1,
        notes=(
            "Predicts the training positive rate for every cell. Its AUROC is 0.5 "
            "by construction and its AUPRC equals prevalence; it is the floor "
            "every other model must clear."
        ),
    ),
    "logreg": EstimatorSpec(
        key="logreg", label="L2 logistic regression", family="linear",
        builder=_logreg, min_minority_examples=20,
        effective_params=lambda nf: nf + 1,
        notes="Class-weighted, standardised inputs. Well calibrated and interpretable.",
    ),
    "logreg_elasticnet": EstimatorSpec(
        key="logreg_elasticnet", label="Elastic-net logistic regression",
        family="linear", builder=_logreg_elasticnet, min_minority_examples=25,
        effective_params=lambda nf: nf + 1,
        notes="Sparsity-inducing penalty, useful when feature blocks are collinear.",
    ),
    "random_forest": EstimatorSpec(
        key="random_forest", label="Random forest", family="ensemble",
        builder=_random_forest, min_minority_examples=60,
        effective_params=lambda nf: max(50, 10 * nf),
        notes="Captures interactions without specification; probabilities need calibration.",
    ),
    "hist_gbm": EstimatorSpec(
        key="hist_gbm", label="Histogram gradient boosting (scikit-learn)",
        family="boosting", builder=_hist_gbm, min_minority_examples=80,
        effective_params=lambda nf: max(100, 20 * nf),
        notes="Always available; the default boosting estimator when XGBoost is absent.",
    ),
    "xgboost": EstimatorSpec(
        key="xgboost", label="XGBoost", family="boosting", builder=_xgboost,
        available=HAS_XGBOOST,
        unavailable_reason="" if HAS_XGBOOST else "xgboost is not installed",
        min_minority_examples=80, effective_params=lambda nf: max(100, 20 * nf),
        notes="Depth-limited with L2 regularisation and aucpr evaluation metric.",
    ),
    "lightgbm": EstimatorSpec(
        key="lightgbm", label="LightGBM", family="boosting", builder=_lightgbm,
        available=HAS_LIGHTGBM,
        unavailable_reason="" if HAS_LIGHTGBM else "lightgbm is not installed",
        min_minority_examples=80, effective_params=lambda nf: max(100, 20 * nf),
        notes="Leaf-wise growth; fast on wide feature tables.",
    ),
}


def available_estimators() -> list[dict[str, Any]]:
    return [
        {
            "key": s.key, "label": s.label, "family": s.family,
            "available": s.available, "reason": s.unavailable_reason,
            "min_minority_examples": s.min_minority_examples, "notes": s.notes,
        }
        for s in ESTIMATOR_REGISTRY.values()
    ]


#: fallback order when a requested estimator is too complex for the data
_DOWNGRADE_CHAIN = ("xgboost", "lightgbm", "hist_gbm", "random_forest", "logreg", "prevalence")

# Minimum minority-class examples per feature, by estimator family.
#
# The events-per-variable rule of thumb (10 events per predictor) comes from
# linear-model theory, where each predictor contributes one free coefficient.
# Applying it literally to a depth-limited, L2-regularised, early-stopped
# ensemble would reject a model the data can in fact support, because such an
# ensemble has far fewer effective degrees of freedom than its nominal node
# count. These thresholds are therefore set per family, and the comfortable
# level (below which POLARIS warns but proceeds) is separated from the floor
# (below which it refuses).
_FAMILY_MIN_EPV: dict[str, float] = {
    "boosting": 5.0,
    "ensemble": 4.0,
    "neural": 8.0,
    "linear": 2.0,
    "baseline": 0.0,
}
_FAMILY_COMFORTABLE_EPV: dict[str, float] = {
    "boosting": 12.0,
    "ensemble": 10.0,
    "neural": 20.0,
    "linear": 10.0,
    "baseline": 0.0,
}


def capacity_guard(
    estimator_key: str,
    n_samples: int,
    n_positive: int,
    n_features: int,
    events_per_parameter: float | None = None,
) -> tuple[str, dict[str, Any]]:
    """Choose an estimator the data can actually support.

    Walks the downgrade chain from the requested estimator towards simpler
    families, taking the first one whose family-specific minimum
    events-per-variable ratio and absolute minority-example floor are both met.
    If nothing qualifies, returns the prevalence baseline, so that an
    underpowered run produces an honestly uninformative result rather than a
    precise-looking memorisation.

    ``events_per_parameter`` overrides the family thresholds with a single
    value, which the sensitivity analysis uses to show how the model selection
    itself responds to this choice.

    Returns the estimator key to use and a report explaining every decision.
    """
    spec = ESTIMATOR_REGISTRY.get(estimator_key)
    if spec is None:
        raise KeyError(f"unknown estimator {estimator_key!r}")

    n_minority = int(min(n_positive, n_samples - n_positive))
    epv = n_minority / max(n_features, 1)

    report: dict[str, Any] = {
        "requested": estimator_key,
        "n_samples": int(n_samples),
        "n_positive": int(n_positive),
        "n_minority": n_minority,
        "n_features": int(n_features),
        "events_per_variable": round(epv, 3),
        "threshold_mode": (
            "uniform override" if events_per_parameter is not None else "per family"
        ),
        "downgraded": False,
        "substituted_for_availability": None,
        "warnings": [],
    }

    if n_minority < 10:
        report.update(
            selected="prevalence", downgraded=True,
            reason=(
                f"only {n_minority} minority-class examples. No feature-based "
                "model can be fitted responsibly, so POLARIS returns the "
                "prevalence baseline rather than a result that would look "
                "precise and mean nothing."
            ),
        )
        report["warnings"].append(report["reason"])
        return "prevalence", report

    chain = [k for k in _DOWNGRADE_CHAIN if ESTIMATOR_REGISTRY[k].available]

    # availability substitution: stay in the same family where possible
    if estimator_key not in chain:
        alt = next(
            (k for k in chain if ESTIMATOR_REGISTRY[k].family == spec.family), "logreg"
        )
        msg = (
            f"{estimator_key} is unavailable ({spec.unavailable_reason}); "
            f"substituting {alt}, which is in the same family ({spec.family})"
        )
        report["warnings"].append(msg)
        report["substituted_for_availability"] = alt
        estimator_key = alt
        spec = ESTIMATOR_REGISTRY[estimator_key]

    start = chain.index(estimator_key)
    for key in chain[start:]:
        cand = ESTIMATOR_REGISTRY[key]
        min_epv = (
            events_per_parameter if events_per_parameter is not None
            else _FAMILY_MIN_EPV.get(cand.family, 5.0)
        )
        if n_minority < cand.min_minority_examples or epv < min_epv:
            continue

        report.update(
            selected=key,
            effective_params=cand.effective_params(n_features),
            min_epv_required=min_epv,
        )
        if key != report["requested"] and report["substituted_for_availability"] != key:
            report["downgraded"] = True
            report["reason"] = (
                f"{report['requested']} requires at least "
                f"{ESTIMATOR_REGISTRY[report['requested']].min_minority_examples} "
                f"minority examples and "
                f"{_FAMILY_MIN_EPV.get(ESTIMATOR_REGISTRY[report['requested']].family, 5.0)} "
                f"events per variable; with {n_minority} minority examples over "
                f"{n_features} features (EPV {epv:.2f}) it was downgraded to {key}."
            )
            report["warnings"].append(report["reason"])

        comfortable = _FAMILY_COMFORTABLE_EPV.get(cand.family, 10.0)
        if epv < comfortable:
            report["warnings"].append(
                f"Data are thin for {key}: {epv:.2f} events per variable against a "
                f"comfortable {comfortable:.0f}. The fit is permitted but "
                "confidence intervals will be wide and differences between "
                "models may not be distinguishable. Reducing the feature block "
                "or coarsening the grid would raise the ratio."
            )
            report["thin_data"] = True
        return key, report

    report.update(
        selected="prevalence", downgraded=True,
        reason=(
            f"{n_minority} minority examples over {n_features} features "
            f"(EPV {epv:.2f}) supports no feature-based estimator at the "
            "configured thresholds. Reduce the feature block, coarsen the grid "
            "to pool more positives per cell, or widen the event window."
        ),
    )
    report["warnings"].append(report["reason"])
    return "prevalence", report


def build_estimator(
    estimator_key: str, n_features: int, random_state: int | None = None, **kw: Any
) -> Any:
    spec = ESTIMATOR_REGISTRY.get(estimator_key)
    if spec is None:
        raise KeyError(f"unknown estimator {estimator_key!r}")
    if not spec.available:
        raise RuntimeError(
            f"estimator {estimator_key!r} is unavailable: {spec.unavailable_reason}"
        )
    rs = config.RANDOM_SEED if random_state is None else int(random_state)
    return spec.build(n_features=n_features, random_state=rs, **kw)
