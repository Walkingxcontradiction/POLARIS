"""Cached bridge between Streamlit and the scientific backend.

All expensive computation is cached with ``st.cache_data`` or
``st.cache_resource``, keyed on the configuration that produced it, so moving
between pages never recomputes the pipeline. Nothing scientific happens in this
module: it calls the backend and hands back results.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

import numpy as np
import streamlit as st

import config
from polaris.acquisition import SyntheticParams, provider_inventory
from polaris.environmental.hazard import hazard_at_points
from polaris.evaluation import BufferedSpatialBlockCV, compare_models
from polaris.optimisation import build_problem, compare_strategies
from polaris.pipeline import PipelineResult, run_pipeline
from polaris.simulation import (
    CascadeConfig, RecoveryConfig, compare_recovery_priorities, compute_civi,
    simulate_cascade, simulate_cascade_ensemble,
)
from .theme import notice


@dataclass(frozen=True)
class SessionConfig:
    """The knobs the sidebar exposes. Hashable, so it can key a cache."""

    region_key: str = config.DEFAULT_REGION
    event_key: str = config.DEFAULT_EVENT
    resolution_m: float = 5000.0
    seed: int = config.RANDOM_SEED
    estimator_key: str = "hist_gbm"
    network_effect: float = 0.9
    base_rate: float = 0.17
    reporting_bias: float = 0.55
    cv_splits: int = 5
    cv_buffer: int = 1
    n_bootstrap: int = 250
    calibrate: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------- pipeline
@st.cache_resource(show_spinner=False, max_entries=3)
def _pipeline(cfg_tuple: tuple) -> PipelineResult:
    cfg = SessionConfig(*cfg_tuple)
    return run_pipeline(
        region_key=cfg.region_key,
        event_key=cfg.event_key,
        grid_resolution_m=cfg.resolution_m,
        synthetic_params=SyntheticParams(
            seed=cfg.seed, network_effect=cfg.network_effect,
            base_rate=cfg.base_rate, reporting_bias=cfg.reporting_bias,
        ),
    )


def get_pipeline(cfg: SessionConfig | None = None) -> PipelineResult:
    cfg = cfg or current_config()
    with st.spinner("Acquiring data and building the feature grid..."):
        return _pipeline(tuple(cfg.as_dict().values()))


def require_pipeline() -> tuple[PipelineResult, SessionConfig]:
    """Standard page preamble: load the pipeline and show the integrity banner."""
    cfg = current_config()
    pipe = get_pipeline(cfg)
    integrity_banner(pipe)
    return pipe, cfg


# -------------------------------------------------------------------- CIVI
@st.cache_resource(show_spinner=False, max_entries=3)
def _civi(cfg_tuple: tuple, weights_tuple: tuple):
    pipe = _pipeline(cfg_tuple)
    weights = dict(zip(("hazard", "criticality", "fragmentation", "accessibility"),
                       weights_tuple))
    return compute_civi(
        pipe.network, pipe.network_metrics, pipe.environmental.hazard_index,
        weights=weights, ledger=pipe.ledger,
    )


def get_civi(cfg: SessionConfig | None = None, weights: dict[str, float] | None = None):
    cfg = cfg or current_config()
    w = weights or config.CIVI_WEIGHTS
    wt = tuple(float(w.get(k, 0.25)) for k in
               ("hazard", "criticality", "fragmentation", "accessibility"))
    with st.spinner("Computing CIVI and its weight sensitivity..."):
        return _civi(tuple(cfg.as_dict().values()), wt)


@st.cache_data(show_spinner=False, max_entries=3)
def _hazard_at_nodes(cfg_tuple: tuple) -> np.ndarray:
    pipe = _pipeline(cfg_tuple)
    g = pipe.network.road_graph
    nid = pipe.network_metrics.node_ids
    lon = np.array([g.nodes[int(n)].get("lon", np.nan) for n in nid])
    lat = np.array([g.nodes[int(n)].get("lat", np.nan) for n in nid])
    return hazard_at_points(pipe.grid, pipe.environmental.hazard_index, lon, lat)


def get_hazard_at_nodes(cfg: SessionConfig | None = None) -> np.ndarray:
    cfg = cfg or current_config()
    return _hazard_at_nodes(tuple(cfg.as_dict().values()))


# ----------------------------------------------------------------- cascade
@st.cache_resource(show_spinner=False, max_entries=6)
def _cascade(cfg_tuple: tuple, cas_tuple: tuple, seeds_tuple: tuple | None):
    pipe = _pipeline(cfg_tuple)
    civi = _civi(cfg_tuple, (0.25, 0.25, 0.25, 0.25))
    cas_cfg = CascadeConfig(
        fragility_threshold=cas_tuple[0],
        dependency_loss_tolerance=cas_tuple[1],
        capacity_overload_factor=cas_tuple[2],
        enable_dependency_starvation=bool(cas_tuple[3]),
        enable_capacity_overload=bool(cas_tuple[4]),
        seed_strategy=cas_tuple[5],
        random_seed=int(cas_tuple[6]),
    )
    return simulate_cascade(
        pipe.network, _hazard_at_nodes(cfg_tuple), pipe.network_metrics.node_ids,
        civi.civi, cas_cfg,
        manual_seeds=list(seeds_tuple) if seeds_tuple else None,
        ledger=pipe.ledger,
    )


def get_cascade(
    cfg: SessionConfig | None = None,
    cascade_cfg: CascadeConfig | None = None,
    manual_seeds: list[str] | None = None,
):
    cfg = cfg or current_config()
    c = cascade_cfg or CascadeConfig()
    t = (
        c.fragility_threshold, c.dependency_loss_tolerance,
        c.capacity_overload_factor, c.enable_dependency_starvation,
        c.enable_capacity_overload, c.seed_strategy, c.random_seed,
    )
    with st.spinner("Propagating the cascade..."):
        return _cascade(tuple(cfg.as_dict().values()), t,
                        tuple(manual_seeds) if manual_seeds else None)


@st.cache_data(show_spinner=False, max_entries=3)
def _cascade_sweep(cfg_tuple: tuple) -> dict[str, Any]:
    pipe = _pipeline(cfg_tuple)
    civi = _civi(cfg_tuple, (0.25, 0.25, 0.25, 0.25))
    return simulate_cascade_ensemble(
        pipe.network, _hazard_at_nodes(cfg_tuple), pipe.network_metrics.node_ids,
        civi.civi, ledger=pipe.ledger,
    )


def get_cascade_sweep(cfg: SessionConfig | None = None) -> dict[str, Any]:
    cfg = cfg or current_config()
    with st.spinner("Sweeping cascade parameters..."):
        return _cascade_sweep(tuple(cfg.as_dict().values()))


# ---------------------------------------------------------------- recovery
@st.cache_data(show_spinner=False, max_entries=6)
def _recovery(cfg_tuple: tuple, cas_tuple: tuple, rec_tuple: tuple) -> dict[str, Any]:
    pipe = _pipeline(cfg_tuple)
    civi = _civi(cfg_tuple, (0.25, 0.25, 0.25, 0.25))
    cas = _cascade(cfg_tuple, cas_tuple, None)
    base = RecoveryConfig(
        n_crews=int(rec_tuple[0]), hours_per_component=float(rec_tuple[1]),
        horizon_hours=float(rec_tuple[2]),
    )
    return compare_recovery_priorities(
        pipe.network, cas, pipe.network_metrics.node_ids, civi.civi,
        base_cfg=base, ledger=pipe.ledger,
    )


def get_recovery(
    cfg: SessionConfig | None = None,
    cascade_cfg: CascadeConfig | None = None,
    recovery_cfg: RecoveryConfig | None = None,
) -> dict[str, Any]:
    cfg = cfg or current_config()
    c = cascade_cfg or CascadeConfig()
    r = recovery_cfg or RecoveryConfig()
    ct = (
        c.fragility_threshold, c.dependency_loss_tolerance,
        c.capacity_overload_factor, c.enable_dependency_starvation,
        c.enable_capacity_overload, c.seed_strategy, c.random_seed,
    )
    with st.spinner("Scheduling restoration..."):
        return _recovery(tuple(cfg.as_dict().values()), ct,
                         (r.n_crews, r.hours_per_component, r.horizon_hours))


# -------------------------------------------------------------- allocation
@st.cache_data(show_spinner=False, max_entries=6)
def _allocation(cfg_tuple: tuple, opt_tuple: tuple) -> dict[str, Any]:
    pipe = _pipeline(cfg_tuple)
    demand = pipe.scenario.static.get("population")
    if demand is None:
        return {"rows": [], "note": "no population surface available"}
    prob = build_problem(
        pipe.network, demand.ravel(),
        n_facilities=int(opt_tuple[0]),
        coverage_radius_min=float(opt_tuple[1]),
        max_demand_cells=int(opt_tuple[2]),
        demand_rate=float(opt_tuple[3]) if opt_tuple[3] else None,
        ledger=pipe.ledger,
    )
    out = compare_strategies(prob, ledger=pipe.ledger, time_limit_s=float(opt_tuple[4]))
    out["_problem_describe"] = prob.describe()
    return out


def get_allocation(
    cfg: SessionConfig | None = None,
    n_facilities: int = 8,
    coverage_radius_min: float = 30.0,
    max_demand_cells: int = 250,
    demand_rate: float | None = None,
    time_limit_s: float = 20.0,
) -> dict[str, Any]:
    cfg = cfg or current_config()
    with st.spinner("Solving allocation strategies (mixed-integer programme)..."):
        return _allocation(
            tuple(cfg.as_dict().values()),
            (n_facilities, coverage_radius_min, max_demand_cells,
             demand_rate or 0.0, time_limit_s),
        )


# -------------------------------------------------------------- comparison
@st.cache_data(show_spinner=False, max_entries=4)
def _comparison(cfg_tuple: tuple, blocks_tuple: tuple) -> dict[str, Any]:
    cfg = SessionConfig(*cfg_tuple)
    pipe = _pipeline(cfg_tuple)
    ft = pipe.feature_table
    blocks = [b for b in blocks_tuple if ft.blocks.get(b)]
    if len(blocks) < 2:
        return {"error": "fewer than two feature blocks have available features"}
    cmp = compare_models(
        {b: ft.X(b) for b in blocks}, ft.y(), ft.groups(),
        ft.frame["row"].to_numpy(), ft.frame["col"].to_numpy(),
        {b: ft.block_features(b) for b in blocks},
        estimator_key=cfg.estimator_key,
        cv=BufferedSpatialBlockCV(
            n_splits=cfg.cv_splits, buffer_cells=cfg.cv_buffer,
            random_state=cfg.seed,
        ),
        metrics=("auprc", "auroc", "brier"), primary_metric="auprc",
        n_bootstrap=cfg.n_bootstrap, calibrate=cfg.calibrate,
        random_state=cfg.seed,
    )
    return {
        "metrics_rows": cmp.metrics_rows,
        "comparisons": cmp.comparisons,
        "hypothesis_verdict": cmp.hypothesis_verdict,
        "warnings": cmp.warnings,
        "cv_diagnostics": {k: r.cv_diagnostics for k, r in cmp.results.items()},
        "leakage": {k: r.leakage for k, r in cmp.results.items()},
        "fit_reports": {k: r.fit_reports for k, r in cmp.results.items()},
        "oof": {k: r.oof_prediction.tolist() for k, r in cmp.results.items()},
        "fold_metrics": {k: r.fold_metrics for k, r in cmp.results.items()},
        "estimators": {k: r.estimator for k, r in cmp.results.items()},
        "feature_names": {k: r.feature_names for k, r in cmp.results.items()},
    }


def get_comparison(
    cfg: SessionConfig | None = None, blocks: tuple[str, ...] | None = None
) -> dict[str, Any]:
    cfg = cfg or current_config()
    b = blocks or (
        "A_weather_only", "B_weather_exposure", "C_polaris_integrated",
        "Z_exposure_confound_probe",
    )
    with st.spinner(
        "Cross-validating models with buffered spatial blocks and running the "
        "paired bootstrap. This is the slowest step in the application."
    ):
        return _comparison(tuple(cfg.as_dict().values()), b)


# ------------------------------------------------------------------- state
def current_config() -> SessionConfig:
    return st.session_state.get("polaris_cfg", SessionConfig())


def clear_all_caches() -> None:
    st.cache_data.clear()
    st.cache_resource.clear()


def integrity_banner(pipe: PipelineResult) -> None:
    """The data-trust banner that must appear on every page."""
    b = pipe.ledger.integrity_banner()
    notice(b["level"], b["headline"], b["detail"])


def sidebar_controls() -> SessionConfig:
    """Render the sidebar and store the resulting configuration."""
    cfg = current_config()
    with st.sidebar:
        st.markdown("### POLARIS")
        st.caption(
            "Planetary Observation and Learning for Infrastructure Resilience "
            "and Incident Simulation"
        )
        st.divider()

        st.markdown("**Study region and event**")
        region_keys = list(config.REGIONS)
        region = st.selectbox(
            "Region", region_keys,
            index=region_keys.index(cfg.region_key) if cfg.region_key in region_keys else 0,
            format_func=lambda k: config.REGIONS[k].name,
        )
        matching = [k for k, e in config.EVENTS.items() if e.region_key == region]
        event_keys = matching or list(config.EVENTS)
        event = st.selectbox(
            "Historical event", event_keys,
            index=event_keys.index(cfg.event_key) if cfg.event_key in event_keys else 0,
            format_func=lambda k: config.EVENTS[k].name,
        )
        resolution = st.select_slider(
            "Grid resolution (m)",
            options=[3000.0, 4000.0, 5000.0, 7500.0, 10000.0],
            value=cfg.resolution_m,
            help=(
                "Coarser cells pool more positives per cell, which helps a thin "
                "sample, at the cost of spatial detail."
            ),
        )

        st.divider()
        st.markdown("**Model and evaluation**")
        est_options = ["logreg", "logreg_elasticnet", "random_forest", "hist_gbm",
                       "xgboost", "lightgbm"]
        estimator = st.selectbox(
            "Estimator", est_options,
            index=est_options.index(cfg.estimator_key) if cfg.estimator_key in est_options else 3,
            help=(
                "The capacity guard may downgrade this if the data cannot support "
                "it. Any downgrade is reported on the Research Laboratory page."
            ),
        )
        cv_splits = st.slider("Spatial CV folds", 3, 8, cfg.cv_splits)
        cv_buffer = st.slider(
            "CV exclusion buffer (cells)", 0, 3, cfg.cv_buffer,
            help=(
                "Cells within this distance of a test block are removed from "
                "training. Zero reproduces the optimistic bias of ordinary "
                "block cross-validation."
            ),
        )
        n_bootstrap = st.select_slider(
            "Bootstrap resamples", options=[100, 250, 400, 600], value=cfg.n_bootstrap,
        )
        calibrate = st.toggle(
            "Calibrate probabilities", value=cfg.calibrate,
            help="Isotonic calibration fitted on spatially disjoint held-out blocks.",
        )

        st.divider()
        st.markdown("**Synthetic scenario**")
        st.caption(
            "Active only when live providers are unavailable. These set the "
            "true data-generating process."
        )
        network_effect = st.slider(
            "True network effect", 0.0, 2.0, cfg.network_effect, 0.1,
            help=(
                "Zero removes the direct causal pathway from network structure "
                "to disruption. Use it to check that the evaluation engine does "
                "not report a spurious improvement."
            ),
        )
        base_rate = st.slider("Target positive rate", 0.03, 0.40, cfg.base_rate, 0.01)
        reporting_bias = st.slider(
            "Reporting bias strength", 0.0, 0.95, cfg.reporting_bias, 0.05,
            help=(
                "Reproduces the population-dependent under-reporting of the NOAA "
                "Storm Events archive."
            ),
        )
        seed = st.number_input("Random seed", value=cfg.seed, step=1)

        st.divider()
        if st.button("Clear all caches", width="stretch"):
            clear_all_caches()
            st.rerun()
        st.caption(f"Data mode: `{config.DATA_MODE}`")

    new_cfg = SessionConfig(
        region_key=region, event_key=event, resolution_m=float(resolution),
        seed=int(seed), estimator_key=estimator, network_effect=float(network_effect),
        base_rate=float(base_rate), reporting_bias=float(reporting_bias),
        cv_splits=int(cv_splits), cv_buffer=int(cv_buffer),
        n_bootstrap=int(n_bootstrap), calibrate=bool(calibrate),
    )
    st.session_state["polaris_cfg"] = new_cfg
    return new_cfg


@st.cache_data(show_spinner=False)
def get_provider_inventory() -> list[dict[str, Any]]:
    return provider_inventory()
