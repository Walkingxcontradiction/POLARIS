"""Sensitivity analysis over the choices a researcher had to make.

Every number POLARIS reports rests on decisions that were not forced by the
data: the grid resolution, the CV buffer width, the estimator, the label
smoothing radius, the CIVI weights, the cascade thresholds. A result that
survives only one configuration of those choices is not a finding.

This module varies them one at a time and reports how much the headline
conclusion moves. The output a reader should look at is not the best number but
the *range*, and specifically whether the hypothesis verdict ever flips.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger

log = get_logger("evaluation.sensitivity")


@dataclass
class SensitivityResult:
    """Outcome of a one-at-a-time sensitivity sweep."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    base_value: float = float("nan")
    base_verdict: str = "unknown"
    metric: str = "auprc"
    warnings: list[str] = field(default_factory=list)

    @property
    def verdict_flips(self) -> list[dict[str, Any]]:
        return [
            r for r in self.rows
            if r.get("verdict") not in (None, self.base_verdict)
        ]

    def summary(self) -> dict[str, Any]:
        vals = [r["metric_value"] for r in self.rows
                if r.get("metric_value") is not None and np.isfinite(r["metric_value"])]
        flips = self.verdict_flips
        return {
            "metric": self.metric,
            "base_value": round(self.base_value, 5) if np.isfinite(self.base_value) else None,
            "base_verdict": self.base_verdict,
            "n_configurations": len(self.rows),
            "metric_min": round(min(vals), 5) if vals else None,
            "metric_max": round(max(vals), 5) if vals else None,
            "metric_range": round(max(vals) - min(vals), 5) if vals else None,
            "n_verdict_flips": len(flips),
            "verdicts_observed": sorted({
                r.get("verdict") for r in self.rows if r.get("verdict")
            } | {self.base_verdict}),
            "robust": len(flips) == 0,
            "interpretation": (
                "The hypothesis verdict is unchanged across every configuration "
                "tested, so the conclusion is robust to these analytical choices."
                if not flips else
                f"The verdict changes in {len(flips)} of {len(self.rows)} "
                "configurations. The headline conclusion is contingent on "
                "analytical choices and must be reported as such."
            ),
        }


#: the parameters that are swept, with their grids
DEFAULT_SWEEP: dict[str, Sequence[Any]] = {
    "grid_resolution_m": (4000.0, 5000.0, 7500.0),
    "cv_buffer_cells": (0, 1, 2),
    "cv_n_splits": (3, 5),
    "estimator_key": ("logreg", "random_forest", "hist_gbm"),
    "spatial_block_size_cells": (4, 6, 9),
    "label_radius_cells": (1, 2, 3),
    "calibrate": (True, False),
}


def run_sensitivity(
    run_fn: Callable[..., dict[str, Any]],
    sweep: dict[str, Sequence[Any]] | None = None,
    base_kwargs: dict[str, Any] | None = None,
    metric: str = "auprc",
    max_configurations: int = 40,
) -> SensitivityResult:
    """One-at-a-time sweep of analytical choices.

    ``run_fn`` must accept the swept keyword arguments and return a dict with
    at least ``{"metric_value": float, "verdict": str}``. The experiment runner
    supplies such a function that re-runs the pipeline and comparison for a
    given configuration.

    One-at-a-time, not a full factorial, because the factorial over seven
    parameters would be thousands of pipeline runs. The limitation is real:
    this cannot detect interactions between choices, and the result says so.
    """
    sweep = sweep or DEFAULT_SWEEP
    base_kwargs = dict(base_kwargs or {})
    result = SensitivityResult(metric=metric)

    try:
        base = run_fn(**base_kwargs)
    except Exception as exc:
        result.warnings.append(f"base configuration failed: {exc}")
        log.exception("sensitivity base run failed")
        return result
    result.base_value = float(base.get("metric_value", float("nan")))
    result.base_verdict = str(base.get("verdict", "unknown"))
    result.rows.append({
        "parameter": "(base)", "value": "base", "metric_value": result.base_value,
        "delta_vs_base": 0.0, "verdict": result.base_verdict,
        "verdict_changed": False,
        **{k: v for k, v in base.items() if k not in ("metric_value", "verdict")},
    })

    n_run = 0
    for param, values in sweep.items():
        for v in values:
            if base_kwargs.get(param) == v:
                continue
            if n_run >= max_configurations:
                result.warnings.append(
                    f"configuration cap of {max_configurations} reached; "
                    f"remaining parameters were not swept"
                )
                return result
            kwargs = {**base_kwargs, param: v}
            try:
                out = run_fn(**kwargs)
            except Exception as exc:
                result.rows.append({
                    "parameter": param, "value": v, "metric_value": None,
                    "delta_vs_base": None, "verdict": None, "error": str(exc),
                })
                result.warnings.append(f"{param}={v} failed: {exc}")
                n_run += 1
                continue
            mv = float(out.get("metric_value", float("nan")))
            vd = str(out.get("verdict", "unknown"))
            result.rows.append({
                "parameter": param,
                "value": v,
                "metric_value": mv,
                "delta_vs_base": (
                    round(mv - result.base_value, 5)
                    if np.isfinite(mv) and np.isfinite(result.base_value) else None
                ),
                "verdict": vd,
                "verdict_changed": vd != result.base_verdict,
                **{k: val for k, val in out.items() if k not in ("metric_value", "verdict")},
            })
            log.info(
                "sensitivity %s=%s: %s %.4f (base %.4f), verdict %s",
                param, v, metric, mv, result.base_value, vd,
            )
            n_run += 1

    return result


def one_at_a_time_caveat() -> str:
    return (
        "This is a one-at-a-time sweep, not a full factorial. It measures how "
        "much each analytical choice moves the result in isolation and cannot "
        "detect interactions between choices. A conclusion that survives every "
        "single-parameter perturbation could still fail under a particular "
        "combination."
    )
