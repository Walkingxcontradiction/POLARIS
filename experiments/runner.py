#!/usr/bin/env python3
"""POLARIS experiment runner.

Executes a complete experiment from a configuration file or CLI arguments and
writes a run directory containing the manifest, the provenance ledger, every
result table and a reproducibility record. A run directory is the unit of
reproducibility: given the same configuration and seed, re-running produces the
same ``config_hash`` and the same numbers.

Usage
-----
    python -m experiments.runner --config experiments/configs/baseline_uri_2021.yaml
    python -m experiments.runner --region tx_triangle --event uri_2021 --quick
    python -m experiments.runner --config .../full_study.yaml --ablation --sensitivity

Exit codes: 0 success, 1 configuration or data error, 2 experiment failure.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from polaris.acquisition import SyntheticParams
from polaris.environmental.hazard import hazard_at_points
from polaris.evaluation import (
    BufferedSpatialBlockCV, compare_models, run_ablation, run_sensitivity,
)
from polaris.evaluation.sensitivity import one_at_a_time_caveat
from polaris.optimisation import (
    allocation_under_uncertainty, build_problem, compare_strategies,
)
from polaris.pipeline import run_pipeline
from polaris.simulation import (
    CascadeConfig, compare_recovery_priorities, compute_civi, simulate_cascade,
    simulate_cascade_ensemble,
)
from polaris.utilities.logging_setup import configure_logging, get_logger
from polaris.utilities.reproducibility import RunManifest, new_run_id, seed_everything

log = get_logger("experiments.runner")


DEFAULT_EXPERIMENT: dict[str, Any] = {
    "name": "polaris_default",
    "region_key": config.DEFAULT_REGION,
    "event_key": config.DEFAULT_EVENT,
    "grid_resolution_m": None,
    "seed": config.RANDOM_SEED,
    "estimator_key": "hist_gbm",
    "calibrate": True,
    "cv": {"n_splits": config.N_SPATIAL_FOLDS,
           "buffer_cells": config.SPATIAL_BUFFER_CELLS,
           "block_size_cells": config.SPATIAL_BLOCK_SIZE_CELLS},
    "n_bootstrap": config.N_BOOTSTRAP,
    "metrics": ["auprc", "auroc", "brier"],
    "primary_metric": "auprc",
    "model_blocks": ["A_weather_only", "B_weather_exposure",
                     "C_polaris_integrated", "Z_exposure_confound_probe"],
    "baseline_block": "A_weather_only",
    "treatment_block": "C_polaris_integrated",
    "synthetic": {"network_effect": 0.9, "base_rate": 0.17, "reporting_bias": 0.55},
    "stages": {
        "comparison": True, "civi": True, "cascade": True, "recovery": True,
        "optimisation": True, "robustness": True, "ablation": False,
        "sensitivity": False,
    },
    "optimisation": {"n_facilities": 8, "coverage_radius_min": 30.0,
                     "max_demand_cells": 300, "demand_rate": None,
                     "time_limit_s": 25.0},
    "robustness": {"n_scenarios": 15, "demand_cv": 0.30},
    "ablation": {"kind": "block", "max_features_loo": 15},
    "sensitivity": {"max_configurations": 12},
}


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: Path) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml

            user = yaml.safe_load(text) or {}
        except ImportError:
            raise SystemExit(
                "PyYAML is required to read YAML configs. Install it with "
                "'pip install pyyaml', or supply a .json config instead."
            )
    else:
        user = json.loads(text)
    return _deep_merge(DEFAULT_EXPERIMENT, user)


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if not np.isfinite(v) else v
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (set, frozenset)):
        return sorted(_jsonable(v) for v in obj)
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, float):
        return None if not np.isfinite(obj) else obj
    return obj


def _write(directory: Path, name: str, payload: Any) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(json.dumps(_jsonable(payload), indent=2), encoding="utf-8")
    log.info("wrote %s", path.relative_to(config.ROOT) if _under(path) else path)
    return path


def _under(path: Path) -> bool:
    try:
        path.resolve().relative_to(config.ROOT.resolve())
        return True
    except Exception:
        return False


def run_experiment(exp: dict[str, Any], run_id: str | None = None) -> dict[str, Any]:
    """Execute one experiment and write its run directory."""
    run_id = run_id or new_run_id(exp.get("name", "run"))
    manifest = RunManifest(
        run_id=run_id,
        experiment_name=exp.get("name", "polaris"),
        region_key=exp["region_key"],
        event_key=exp["event_key"],
        seed=int(exp.get("seed", config.RANDOM_SEED)),
        experiment_config=exp,
    )
    manifest.attach_logfile()
    out_dir = manifest.directory
    seed_everything(manifest.seed)
    manifest.note(f"run {run_id} started; config hash {manifest.config_hash}")

    stages = exp.get("stages", {})
    results: dict[str, Any] = {"run_id": run_id, "config_hash": manifest.config_hash}
    t_start = time.perf_counter()

    # ---------------------------------------------------------------- data
    syn = exp.get("synthetic", {}) or {}
    sp = SyntheticParams(
        seed=manifest.seed,
        **{k: v for k, v in syn.items() if k in SyntheticParams.__dataclass_fields__},
    )
    pipe = run_pipeline(
        region_key=exp["region_key"], event_key=exp["event_key"],
        synthetic_params=sp, grid_resolution_m=exp.get("grid_resolution_m"),
    )
    ft = pipe.feature_table
    manifest.note(
        f"pipeline complete in mode '{pipe.scenario.mode}': {ft.n_rows} cells, "
        f"{ft.n_positive} positive ({ft.positive_rate:.4f})"
    )
    results["pipeline"] = pipe.describe()
    results["data_integrity"] = pipe.ledger.integrity_banner()
    _write(out_dir, "pipeline.json", results["pipeline"])

    y = ft.y()
    groups = ft.groups()
    rows = ft.frame["row"].to_numpy()
    cols = ft.frame["col"].to_numpy()
    cv_cfg = exp.get("cv", {})
    cv = BufferedSpatialBlockCV(
        n_splits=int(cv_cfg.get("n_splits", config.N_SPATIAL_FOLDS)),
        buffer_cells=int(cv_cfg.get("buffer_cells", config.SPATIAL_BUFFER_CELLS)),
        random_state=manifest.seed,
    )

    # ---------------------------------------------------- model comparison
    comparison = None
    if stages.get("comparison", True):
        blocks = [b for b in exp["model_blocks"] if ft.blocks.get(b)]
        missing = [b for b in exp["model_blocks"] if b not in blocks]
        if missing:
            manifest.note(f"skipping blocks with no available features: {missing}")
        Xb = {b: ft.X(b) for b in blocks}
        nb = {b: ft.block_features(b) for b in blocks}
        comparison = compare_models(
            Xb, y, groups, rows, cols, nb,
            estimator_key=exp.get("estimator_key", "hist_gbm"),
            cv=cv, metrics=tuple(exp.get("metrics", ("auprc",))),
            primary_metric=exp.get("primary_metric", "auprc"),
            baseline_block=exp.get("baseline_block", "A_weather_only"),
            treatment_block=exp.get("treatment_block", "C_polaris_integrated"),
            n_bootstrap=int(exp.get("n_bootstrap", config.N_BOOTSTRAP)),
            calibrate=bool(exp.get("calibrate", True)),
            random_state=manifest.seed,
        )
        results["comparison"] = {
            "metrics_rows": comparison.metrics_rows,
            "comparisons": comparison.comparisons,
            "hypothesis_verdict": comparison.hypothesis_verdict,
            "warnings": comparison.warnings,
            "cv_diagnostics": {
                k: r.cv_diagnostics for k, r in comparison.results.items()
            },
            "leakage": {k: r.leakage for k, r in comparison.results.items()},
            "fit_reports": {k: r.fit_reports for k, r in comparison.results.items()},
        }
        _write(out_dir, "comparison.json", results["comparison"])
        v = comparison.hypothesis_verdict
        if v:
            manifest.note(f"hypothesis verdict: {v.get('verdict')}")

    # ------------------------------------------------------------- CIVI
    civi = None
    if stages.get("civi", True):
        civi = compute_civi(
            pipe.network, pipe.network_metrics, pipe.environmental.hazard_index,
            ledger=pipe.ledger,
        )
        results["civi"] = {
            "summary": civi.summary(),
            "definition": __import__(
                "polaris.simulation.civi", fromlist=["CIVI_DEFINITION"]
            ).CIVI_DEFINITION,
            "sensitivity": civi.sensitivity,
            "top_nodes": civi.top_nodes(25),
        }
        _write(out_dir, "civi.json", results["civi"])

    # ----------------------------------------------------------- cascade
    cascade = None
    if stages.get("cascade", True):
        g = pipe.network.road_graph
        nid = pipe.network_metrics.node_ids
        lon = np.array([g.nodes[int(n)].get("lon", np.nan) for n in nid])
        lat = np.array([g.nodes[int(n)].get("lat", np.nan) for n in nid])
        hz = hazard_at_points(pipe.grid, pipe.environmental.hazard_index, lon, lat)
        cascade = simulate_cascade(
            pipe.network, hz, nid, civi.civi if civi else None,
            CascadeConfig(random_seed=manifest.seed), ledger=pipe.ledger,
        )
        sweep = simulate_cascade_ensemble(
            pipe.network, hz, nid, civi.civi if civi else None,
            CascadeConfig(random_seed=manifest.seed), ledger=pipe.ledger,
        )
        results["cascade"] = {
            "summary": cascade.summary(),
            "config": cascade.config.to_dict(),
            "generation_counts": cascade.generation_counts(),
            "failures_by_layer": cascade.failures_by_layer(pipe.network.dependency_graph),
            "parameter_sweep": sweep,
        }
        _write(out_dir, "cascade.json", results["cascade"])

        if stages.get("recovery", True):
            rec = compare_recovery_priorities(
                pipe.network, cascade, nid, civi.civi if civi else None,
                ledger=pipe.ledger,
            )
            results["recovery"] = {k: v for k, v in rec.items() if k != "curves"}
            results["recovery"]["curves"] = rec["curves"]
            _write(out_dir, "recovery.json", results["recovery"])

    # ------------------------------------------------------- optimisation
    if stages.get("optimisation", True):
        ocfg = exp.get("optimisation", {})
        demand = pipe.scenario.static.get("population")
        if demand is None:
            manifest.note("no population surface available; optimisation skipped")
        else:
            prob = build_problem(
                pipe.network, demand.ravel(),
                n_facilities=int(ocfg.get("n_facilities", 8)),
                coverage_radius_min=float(ocfg.get("coverage_radius_min", 30.0)),
                max_demand_cells=int(ocfg.get("max_demand_cells", 300)),
                demand_rate=ocfg.get("demand_rate"),
                ledger=pipe.ledger,
            )
            cmp_alloc = compare_strategies(
                prob, ledger=pipe.ledger,
                time_limit_s=float(ocfg.get("time_limit_s", 25.0)),
            )
            results["optimisation"] = cmp_alloc
            _write(out_dir, "optimisation.json", results["optimisation"])

            if stages.get("robustness", True):
                rcfg = exp.get("robustness", {})
                rob = allocation_under_uncertainty(
                    prob, n_scenarios=int(rcfg.get("n_scenarios", 15)),
                    demand_cv=float(rcfg.get("demand_cv", 0.30)),
                    seed=manifest.seed, ledger=pipe.ledger,
                    time_limit_s=min(float(ocfg.get("time_limit_s", 25.0)), 10.0),
                )
                results["robustness"] = rob
                _write(out_dir, "robustness.json", results["robustness"])

    # ---------------------------------------------------------- ablation
    if stages.get("ablation", False):
        acfg = exp.get("ablation", {})
        full_block = exp.get("treatment_block", "C_polaris_integrated")
        names = ft.block_features(full_block)
        X_full = ft.X(full_block)
        block_map = {
            "weather": [f for f in config.WEATHER_FEATURES if f in names],
            "exposure": [f for f in config.EXPOSURE_FEATURES if f in names],
            "network": [f for f in config.NETWORK_FEATURES if f in names],
        }
        abl = run_ablation(
            X_full, y, groups, rows, cols, names, blocks=block_map,
            kind=acfg.get("kind", "block"),
            metric=exp.get("primary_metric", "auprc"),
            estimator_key=exp.get("estimator_key", "hist_gbm"),
            cv=cv, n_bootstrap=int(exp.get("n_bootstrap", config.N_BOOTSTRAP)),
            max_features_loo=int(acfg.get("max_features_loo", 15)),
            random_state=manifest.seed, calibrate=bool(exp.get("calibrate", True)),
        )
        results["ablation"] = {
            "summary": abl.summary(), "rows": abl.rows,
            "notes": abl.notes, "warnings": abl.warnings,
        }
        _write(out_dir, "ablation.json", results["ablation"])

    # ------------------------------------------------------- sensitivity
    if stages.get("sensitivity", False):
        scfg = exp.get("sensitivity", {})
        sens = run_sensitivity(
            lambda **kw: _sensitivity_run(exp, kw),
            sweep={
                "cv_buffer_cells": (0, 1, 2),
                "estimator_key": ("logreg", "random_forest", "hist_gbm"),
                "grid_resolution_m": (5000.0, 7500.0),
                "calibrate": (True, False),
            },
            base_kwargs={
                "cv_buffer_cells": cv.buffer_cells,
                "estimator_key": exp.get("estimator_key", "hist_gbm"),
                "grid_resolution_m": exp.get("grid_resolution_m") or 5000.0,
                "calibrate": bool(exp.get("calibrate", True)),
            },
            metric=exp.get("primary_metric", "auprc"),
            max_configurations=int(scfg.get("max_configurations", 12)),
        )
        results["sensitivity"] = {
            "summary": sens.summary(), "rows": sens.rows,
            "warnings": sens.warnings, "caveat": one_at_a_time_caveat(),
        }
        _write(out_dir, "sensitivity.json", results["sensitivity"])

    # ------------------------------------------------------------- finish
    ledger_path = pipe.ledger.to_json(out_dir / "provenance.json")
    manifest.register_artefact("provenance", ledger_path)
    for name in ("pipeline", "comparison", "civi", "cascade", "recovery",
                 "optimisation", "robustness", "ablation", "sensitivity"):
        p = out_dir / f"{name}.json"
        if p.exists():
            manifest.register_artefact(name, p)

    results["elapsed_s"] = round(time.perf_counter() - t_start, 2)
    _write(out_dir, "results.json", results)
    manifest.register_artefact("results", out_dir / "results.json")
    manifest.finish("complete")
    manifest.save()
    log.info(
        "run %s complete in %.1fs -> %s", run_id, results["elapsed_s"], out_dir
    )
    return results


def _sensitivity_run(base_exp: dict[str, Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """One sensitivity configuration: re-run pipeline and comparison only."""
    exp = dict(base_exp)
    syn = exp.get("synthetic", {}) or {}
    sp = SyntheticParams(
        seed=int(exp.get("seed", config.RANDOM_SEED)),
        **{k: v for k, v in syn.items() if k in SyntheticParams.__dataclass_fields__},
    )
    pipe = run_pipeline(
        region_key=exp["region_key"], event_key=exp["event_key"],
        synthetic_params=sp,
        grid_resolution_m=kwargs.get("grid_resolution_m"),
    )
    ft = pipe.feature_table
    y = ft.y(); groups = ft.groups()
    rows = ft.frame["row"].to_numpy(); cols = ft.frame["col"].to_numpy()
    base_b = exp.get("baseline_block", "A_weather_only")
    treat_b = exp.get("treatment_block", "C_polaris_integrated")
    blocks = [b for b in (base_b, treat_b) if ft.blocks.get(b)]
    if len(blocks) < 2:
        return {"metric_value": float("nan"), "verdict": "unavailable"}
    cv = BufferedSpatialBlockCV(
        n_splits=int(exp.get("cv", {}).get("n_splits", config.N_SPATIAL_FOLDS)),
        buffer_cells=int(kwargs.get("cv_buffer_cells", 1)),
        random_state=int(exp.get("seed", config.RANDOM_SEED)),
    )
    cmp = compare_models(
        {b: ft.X(b) for b in blocks}, y, groups, rows, cols,
        {b: ft.block_features(b) for b in blocks},
        estimator_key=kwargs.get("estimator_key", "hist_gbm"), cv=cv,
        metrics=(exp.get("primary_metric", "auprc"),),
        primary_metric=exp.get("primary_metric", "auprc"),
        baseline_block=base_b, treatment_block=treat_b,
        n_bootstrap=200, calibrate=bool(kwargs.get("calibrate", True)),
        random_state=int(exp.get("seed", config.RANDOM_SEED)),
    )
    v = cmp.hypothesis_verdict
    treat = cmp.results.get(treat_b)
    return {
        "metric_value": (
            treat.pooled_metrics.get(exp.get("primary_metric", "auprc"), float("nan"))
            if treat else float("nan")
        ),
        "verdict": v.get("verdict", "unknown") if v else "unknown",
        "difference": v.get("difference") if v else None,
        "n_positive": int(ft.n_positive),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="polaris-experiment",
        description="Run a POLARIS experiment and write a reproducible run directory.",
    )
    p.add_argument("--config", type=Path, help="YAML or JSON experiment config")
    p.add_argument("--region", default=None, help="region key")
    p.add_argument("--event", default=None, help="event key")
    p.add_argument("--name", default=None, help="experiment name")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--estimator", default=None)
    p.add_argument("--resolution", type=float, default=None, help="grid resolution in metres")
    p.add_argument("--bootstrap", type=int, default=None, help="bootstrap resamples")
    p.add_argument("--network-effect", type=float, default=None,
                   help="synthetic network effect; 0 makes the hypothesis false by construction")
    p.add_argument("--ablation", action="store_true", help="run the ablation stage")
    p.add_argument("--sensitivity", action="store_true", help="run the sensitivity stage")
    p.add_argument("--quick", action="store_true",
                   help="fast settings for a smoke test (fewer folds and resamples)")
    p.add_argument("--no-optimisation", action="store_true")
    p.add_argument("--log-level", default="INFO")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    configure_logging(args.log_level.upper())

    exp = (
        load_config(args.config) if args.config
        else dict(DEFAULT_EXPERIMENT)
    )
    if args.region:
        exp["region_key"] = args.region
    if args.event:
        exp["event_key"] = args.event
    if args.name:
        exp["name"] = args.name
    if args.seed is not None:
        exp["seed"] = args.seed
    if args.estimator:
        exp["estimator_key"] = args.estimator
    if args.resolution:
        exp["grid_resolution_m"] = args.resolution
    if args.bootstrap:
        exp["n_bootstrap"] = args.bootstrap
    if args.network_effect is not None:
        exp.setdefault("synthetic", {})["network_effect"] = args.network_effect
    if args.ablation:
        exp.setdefault("stages", {})["ablation"] = True
    if args.sensitivity:
        exp.setdefault("stages", {})["sensitivity"] = True
    if args.no_optimisation:
        exp.setdefault("stages", {})["optimisation"] = False
        exp["stages"]["robustness"] = False
    if args.quick:
        exp["n_bootstrap"] = 120
        exp.setdefault("cv", {})["n_splits"] = 3
        exp.setdefault("optimisation", {})["max_demand_cells"] = 150
        exp["optimisation"]["time_limit_s"] = 10.0
        exp.setdefault("robustness", {})["n_scenarios"] = 5
        exp["name"] = (exp.get("name") or "polaris") + "_quick"

    if exp["region_key"] not in config.REGIONS:
        log.error("unknown region %r; options: %s", exp["region_key"], sorted(config.REGIONS))
        return 1
    if exp["event_key"] not in config.EVENTS:
        log.error("unknown event %r; options: %s", exp["event_key"], sorted(config.EVENTS))
        return 1

    try:
        res = run_experiment(exp)
    except Exception:
        log.exception("experiment failed")
        return 2

    v = res.get("comparison", {}).get("hypothesis_verdict", {})
    print("\n" + "=" * 78)
    print(f"POLARIS run {res['run_id']}  (config hash {res['config_hash']})")
    print(f"data integrity: {res['data_integrity']['headline']}")
    if v:
        print(f"hypothesis verdict: {v.get('verdict', 'unknown').upper()}")
        print(f"  {v.get('primary_metric')}: {v.get('baseline_value')} -> "
              f"{v.get('treatment_value')}  diff {v.get('difference')}  CI {v.get('ci')}")
    print(f"elapsed: {res['elapsed_s']}s")
    print(f"run directory: {config.RUNS_DIR / res['run_id']}")
    print("=" * 78 + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
