"""End-to-end data pipeline: acquisition through to a model-ready feature table.

This is the single orchestration point shared by the Streamlit application, the
experiment runner and the test suite, so all three see identical data.

The two-pass structure matters. In synthetic mode the labels must depend on the
*realised* infrastructure network, not on a placeholder, otherwise the NETWORK
feature block would be uninformative by construction and the central experiment
would be rigged towards a null result. So the pipeline:

1. acquires or generates the scenario,
2. builds the infrastructure graph and computes its metrics,
3. in synthetic mode only, regenerates the labels against the realised network
   driver (see :func:`polaris.acquisition.synthetic.relabel_with_network`),
4. assembles the feature table.

In observational mode step 3 is skipped entirely: labels come from NOAA Storm
Events and are never touched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

import config
from polaris.acquisition import (
    AcquiredScenario, SyntheticParams, acquire_scenario, relabel_with_network,
)
from polaris.environmental import EnvironmentalFeatures, extract_environmental_features
from polaris.features import FeatureTable, assemble_feature_table
from polaris.infrastructure import (
    ExposureFeatures, InfrastructureNetwork, NetworkMetrics,
    build_network, compute_network_metrics, extract_exposure_features,
)
from polaris.utilities.geometry import normalise_unit
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import ProvenanceLedger

log = get_logger("pipeline")


@dataclass
class PipelineResult:
    """Everything the application and the experiments need, in one object."""

    scenario: AcquiredScenario
    environmental: EnvironmentalFeatures
    network: InfrastructureNetwork
    network_metrics: NetworkMetrics
    exposure: ExposureFeatures
    feature_table: FeatureTable
    ledger: ProvenanceLedger
    relabelled: bool = False
    timings_s: dict[str, float] = field(default_factory=dict)

    @property
    def grid(self):
        return self.scenario.grid

    @property
    def is_synthetic(self) -> bool:
        return self.ledger.fully_synthetic

    def describe(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario.describe(),
            "environmental": {
                "available": len(self.environmental.available_features),
                "missing": self.environmental.missing,
            },
            "network": self.network.describe(),
            "network_metrics": self.network_metrics.graph_summary,
            "exposure": {
                "available": len(self.exposure.available_features),
                "missing": self.exposure.missing,
            },
            "feature_table": self.feature_table.describe(),
            "relabelled_against_network": self.relabelled,
            "integrity": self.ledger.integrity_banner(),
            "timings_s": self.timings_s,
        }


def network_driver_field(
    grid, metrics: NetworkMetrics
) -> np.ndarray:
    """Composite network driver used by the synthetic label process.

    Combines the two topological quantities with a defensible causal story for
    winter disruption: betweenness (a failure here affects many routes) and
    fragmentation impact (a failure here disconnects demand). Access-time
    degradation is included at lower weight as a consequence measure.
    """
    bc = normalise_unit(metrics.cell_metrics.get(
        "node_betweenness_max", np.zeros(grid.shape)))
    frag = normalise_unit(metrics.cell_metrics.get(
        "fragmentation_impact", np.zeros(grid.shape)))
    degr = normalise_unit(metrics.cell_metrics.get(
        "access_time_degradation_min", np.zeros(grid.shape)))
    return 0.45 * bc + 0.40 * frag + 0.15 * degr


def run_pipeline(
    region_key: str = config.DEFAULT_REGION,
    event_key: str = config.DEFAULT_EVENT,
    synthetic_params: SyntheticParams | None = None,
    grid_resolution_m: float | None = None,
    ledger: ProvenanceLedger | None = None,
    relabel_synthetic: bool = True,
) -> PipelineResult:
    """Run acquisition through feature assembly."""
    import time

    timings: dict[str, float] = {}
    # NOTE: an empty ProvenanceLedger is falsy because the class defines
    # __len__, so `ledger or ProvenanceLedger()` would silently discard a
    # caller-supplied empty ledger. Test against None explicitly.
    ledger = ProvenanceLedger() if ledger is None else ledger

    t = time.perf_counter()
    scenario = acquire_scenario(
        region_key=region_key, event_key=event_key,
        synthetic_params=synthetic_params, ledger=ledger,
        grid_resolution_m=grid_resolution_m,
    )
    timings["acquisition"] = round(time.perf_counter() - t, 3)

    t = time.perf_counter()
    env = extract_environmental_features(
        scenario.grid, scenario.env, scenario.daily, scenario.static, ledger
    )
    timings["environmental"] = round(time.perf_counter() - t, 3)

    t = time.perf_counter()
    net = build_network(scenario, ledger)
    timings["network_build"] = round(time.perf_counter() - t, 3)

    t = time.perf_counter()
    metrics = compute_network_metrics(net, env.hazard_index, ledger)
    timings["network_metrics"] = round(time.perf_counter() - t, 3)

    t = time.perf_counter()
    exposure = extract_exposure_features(scenario.grid, net, scenario.static, ledger)
    timings["exposure"] = round(time.perf_counter() - t, 3)

    relabelled = False
    if relabel_synthetic and scenario.mode == "synthetic" and scenario._synthetic is not None:
        driver = network_driver_field(scenario.grid, metrics)
        t = time.perf_counter()
        syn = relabel_with_network(scenario._synthetic, driver)
        scenario.labels = syn.labels
        scenario.label_intensity = syn.label_intensity
        scenario.truth = syn.truth
        timings["relabel"] = round(time.perf_counter() - t, 3)
        relabelled = True

    if scenario.labels is None:
        raise RuntimeError(
            "no labels are available: the supervised experiment cannot run. "
            "Check the Data Provenance page for which providers failed."
        )

    t = time.perf_counter()
    ft = assemble_feature_table(
        scenario.grid,
        weather=env.fields,
        exposure=exposure.fields,
        network=metrics.cell_metrics,
        labels=scenario.labels,
        label_intensity=scenario.label_intensity,
        ledger=ledger,
    )
    timings["feature_table"] = round(time.perf_counter() - t, 3)

    log.info("pipeline complete in %.2fs total", sum(timings.values()))
    return PipelineResult(
        scenario=scenario, environmental=env, network=net,
        network_metrics=metrics, exposure=exposure, feature_table=ft,
        ledger=ledger, relabelled=relabelled, timings_s=timings,
    )
