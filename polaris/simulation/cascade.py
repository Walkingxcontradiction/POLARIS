r"""Cascading infrastructure failure simulation.

A threshold-propagation model on the coupled road and dependency graphs. It is
deliberately simple and deliberately explicit about being simple: it is not a
power-flow solver, a traffic assignment model or a validated cascade
predictor. It answers one well-posed question: given a set of initially
disrupted components and a stated dependency structure, which further
components lose function, in what order, and what happens to service
accessibility?

Failure rules
-------------
A component fails at generation :math:`t+1` if any of the following holds.

**Direct hazard failure** (generation 0 only)

.. math:: h_i \cdot \phi_i > \theta

for hazard :math:`h_i`, fragility multiplier :math:`\phi_i` and fragility
threshold :math:`\theta`.

**Dependency starvation**

.. math:: \frac{|\{j \in \mathrm{pred}(i) : j \text{ failed}\}|}{|\mathrm{pred}(i)|} > \rho

for dependency-loss tolerance :math:`\rho`. A facility fed by two substations
with :math:`\rho = 0.5` therefore survives one substation loss and fails on
both, which is the intended behaviour of an N-1 redundant design.

**Capacity overload**

A surviving facility inherits the demand of failed facilities whose service
area it overlaps. If its inherited load exceeds ``capacity_overload_factor``
times its own capacity, it fails too. This is the one mechanism in the model
that produces genuine cascade amplification rather than simple propagation.

Iteration continues to a fixed point or ``max_generations``. The simulation is
monotone (a failed component never recovers within one run), so termination is
guaranteed; recovery is modelled separately in :mod:`polaris.simulation.recovery`.

What this model does not do
---------------------------
No electrical load flow, so no voltage collapse or protective tripping. No
traffic reassignment, so no congestion-induced failure. No restoration during
the event. No weather evolution during propagation: the hazard field is the
event-window aggregate, held fixed. Each of these would change the results and
each is listed in the provenance record of every run.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

import config
from polaris.infrastructure.metrics import accessibility_times
from polaris.infrastructure.network import InfrastructureNetwork
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

log = get_logger("simulation.cascade")

try:
    import networkx as nx

    HAS_NETWORKX = True
except Exception:  # pragma: no cover
    nx = None  # type: ignore[assignment]
    HAS_NETWORKX = False

CASCADE_LIMITATIONS = [
    "No electrical load-flow model: voltage collapse, protective tripping and "
    "islanding are not represented.",
    "No traffic reassignment: congestion-induced failure and rerouting delay "
    "are not represented.",
    "No restoration during the event; recovery is a separate simulation.",
    "The hazard field is the event-window aggregate held fixed throughout "
    "propagation, so the timing of failures within the event is not modelled.",
    "Dependency structure is inferred from proximity, not from published "
    "supply topology, so the propagation paths are hypotheses.",
    "Outputs are simulated scenario outcomes. They are not observations of any "
    "real event and must never be presented as such.",
]


@dataclass
class CascadeConfig:
    """Every parameter of the cascade model, recorded with each run."""

    fragility_threshold: float = config.CASCADE_DEFAULTS["fragility_threshold"]
    dependency_loss_tolerance: float = config.CASCADE_DEFAULTS["dependency_loss_tolerance"]
    capacity_overload_factor: float = config.CASCADE_DEFAULTS["capacity_overload_factor"]
    max_generations: int = config.CASCADE_DEFAULTS["max_generations"]
    enable_capacity_overload: bool = True
    enable_dependency_starvation: bool = True
    seed_strategy: str = "hazard"      # hazard | civi | random | manual
    n_manual_seeds: int = 0
    random_seed: int = config.RANDOM_SEED

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class CascadeResult:
    """Outcome of one cascade run."""

    failed_nodes: set[str] = field(default_factory=set)
    failure_generation: dict[str, int] = field(default_factory=dict)
    failure_reason: dict[str, str] = field(default_factory=dict)
    seeds: list[str] = field(default_factory=list)
    n_generations: int = 0
    converged: bool = True
    road_nodes_failed: set[int] = field(default_factory=set)
    connectivity: dict[str, Any] = field(default_factory=dict)
    accessibility: dict[str, Any] = field(default_factory=dict)
    service_loss: dict[str, Any] = field(default_factory=dict)
    config: CascadeConfig = field(default_factory=CascadeConfig)
    provenance: list[DatasetProvenance] = field(default_factory=list)

    @property
    def n_failed(self) -> int:
        return len(self.failed_nodes)

    @property
    def amplification(self) -> float:
        """Failed components per seed. Above 1 means propagation occurred."""
        return self.n_failed / max(len(self.seeds), 1)

    def generation_counts(self) -> dict[int, int]:
        out: dict[int, int] = {}
        for gen in self.failure_generation.values():
            out[gen] = out.get(gen, 0) + 1
        return dict(sorted(out.items()))

    def failures_by_layer(self, dep_graph: Any) -> dict[str, int]:
        out: dict[str, int] = {}
        for n in self.failed_nodes:
            layer = dep_graph.nodes.get(n, {}).get("layer", "unknown")
            out[layer] = out.get(layer, 0) + 1
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "n_seeds": len(self.seeds),
            "n_failed": self.n_failed,
            "amplification": round(self.amplification, 3),
            "n_generations": self.n_generations,
            "converged": self.converged,
            "generation_counts": self.generation_counts(),
            "reasons": _count(self.failure_reason.values()),
            **{f"connectivity_{k}": v for k, v in self.connectivity.items()},
            **{f"accessibility_{k}": v for k, v in self.accessibility.items()},
            **{f"service_{k}": v for k, v in self.service_loss.items()},
        }


def _count(values: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def _select_seeds(
    net: InfrastructureNetwork,
    cfg: CascadeConfig,
    hazard_at_nodes: np.ndarray | None,
    node_ids: np.ndarray,
    civi: np.ndarray | None,
    manual_seeds: Sequence[str] | None,
) -> tuple[list[str], dict[str, str]]:
    """Choose the initially disrupted components."""
    dg = net.dependency_graph
    reasons: dict[str, str] = {}

    if cfg.seed_strategy == "manual":
        seeds = [s for s in (manual_seeds or []) if s in dg]
        for s in seeds:
            reasons[s] = "manual selection"
        return seeds, reasons

    # map dependency-graph nodes to their road node, then to hazard
    node_index = {int(n): i for i, n in enumerate(node_ids)}
    scores: dict[str, float] = {}
    for dn, data in dg.nodes(data=True):
        nid = data.get("node_id")
        if nid is None:
            continue
        i = node_index.get(int(nid))
        if i is None:
            continue
        if cfg.seed_strategy == "hazard" and hazard_at_nodes is not None:
            scores[dn] = float(hazard_at_nodes[i])
        elif cfg.seed_strategy == "civi" and civi is not None:
            scores[dn] = float(civi[i])
        elif cfg.seed_strategy == "random":
            scores[dn] = float("nan")

    if cfg.seed_strategy == "random":
        rng = np.random.default_rng(cfg.random_seed)
        cands = sorted(scores.keys())
        k = max(1, cfg.n_manual_seeds or max(1, int(0.05 * len(cands))))
        seeds = list(rng.choice(cands, size=min(k, len(cands)), replace=False)) if cands else []
        for s in seeds:
            reasons[s] = "random seed selection"
        return seeds, reasons

    # threshold on hazard x fragility
    from .civi import CIVI_DEFINITION

    seeds = []
    for dn, sc in scores.items():
        data = dg.nodes[dn]
        kind = data.get("kind", "")
        phi = (
            CIVI_DEFINITION["fragility_multipliers"]["substation"] if kind == "substation"
            else CIVI_DEFINITION["fragility_multipliers"]["hospital_or_shelter"]
            if kind in ("hospital", "shelter")
            else 1.0
        )
        if sc * phi > cfg.fragility_threshold:
            seeds.append(dn)
            reasons[dn] = (
                f"direct {cfg.seed_strategy} exposure {sc:.3f} x fragility {phi:.2f} "
                f"= {sc*phi:.3f} exceeds threshold {cfg.fragility_threshold:.2f}"
            )
    return seeds, reasons


def simulate_cascade(
    net: InfrastructureNetwork,
    hazard_at_nodes: np.ndarray | None = None,
    node_ids: np.ndarray | None = None,
    civi: np.ndarray | None = None,
    cfg: CascadeConfig | None = None,
    manual_seeds: Sequence[str] | None = None,
    ledger: ProvenanceLedger | None = None,
    measure_accessibility: bool = True,
) -> CascadeResult:
    """Run one cascade to a fixed point and measure the consequences."""
    if not HAS_NETWORKX:
        raise ImportError("networkx is required for cascade simulation")
    cfg = cfg or CascadeConfig()
    dg = net.dependency_graph
    g = net.road_graph
    if node_ids is None:
        node_ids = np.array(sorted(g.nodes()), dtype=int)

    seeds, reasons = _select_seeds(
        net, cfg, hazard_at_nodes, node_ids, civi, manual_seeds
    )
    failed: set[str] = set(seeds)
    generation: dict[str, int] = {s: 0 for s in seeds}

    # capacity bookkeeping for the overload rule
    capacity = {
        n: float(d.get("capacity") or 0.0) for n, d in dg.nodes(data=True)
    }
    served_load = {
        n: float(len(list(dg.successors(n)))) for n in dg.nodes()
    }
    inherited: dict[str, float] = {n: 0.0 for n in dg.nodes()}

    converged = False
    gen = 0
    for gen in range(1, cfg.max_generations + 1):
        newly: dict[str, str] = {}

        if cfg.enable_dependency_starvation:
            for n in dg.nodes():
                if n in failed:
                    continue
                preds = list(dg.predecessors(n))
                if not preds:
                    continue
                lost = sum(1 for p in preds if p in failed)
                frac = lost / len(preds)
                if frac > cfg.dependency_loss_tolerance:
                    newly[n] = (
                        f"dependency starvation: {lost}/{len(preds)} suppliers failed "
                        f"({frac:.0%} > tolerance {cfg.dependency_loss_tolerance:.0%})"
                    )

        if cfg.enable_capacity_overload:
            # failed service nodes shed their demand onto surviving siblings
            for n in list(failed):
                data = dg.nodes.get(n, {})
                if data.get("layer") != "service":
                    continue
                demand_nodes = [
                    d for d in dg.successors(n) if dg.nodes.get(d, {}).get("layer") == "demand"
                ]
                for d in demand_nodes:
                    alts = [
                        p for p in dg.predecessors(d)
                        if p not in failed and dg.nodes.get(p, {}).get("layer") == "service"
                    ]
                    if not alts:
                        continue
                    share = 1.0 / len(alts)
                    for a in alts:
                        inherited[a] += share
            for n, extra in inherited.items():
                if n in failed or n in newly or extra <= 0:
                    continue
                own = served_load.get(n, 0.0)
                cap = capacity.get(n, 0.0)
                if cap <= 0:
                    # unknown capacity: use own baseline load as the reference,
                    # which is an assumption and is recorded as one
                    cap = max(own, 1.0)
                if (own + extra) > cfg.capacity_overload_factor * cap:
                    newly[n] = (
                        f"capacity overload: inherited {extra:.1f} on top of baseline "
                        f"{own:.1f} exceeds {cfg.capacity_overload_factor:.2f} x "
                        f"capacity {cap:.1f}"
                    )

        if not newly:
            converged = True
            gen -= 1
            break
        for n, why in newly.items():
            failed.add(n)
            generation[n] = gen
            reasons[n] = why

    if gen >= cfg.max_generations and not converged:
        log.warning(
            "cascade did not converge within %d generations", cfg.max_generations
        )

    # -- consequences ------------------------------------------------------
    failed_road = set()
    for n in failed:
        data = dg.nodes.get(n, {})
        nid = data.get("node_id")
        if nid is None:
            continue
        # a failed substation does not remove a road junction; only transport
        # and service failures are treated as removing a routable node
        if data.get("layer") in ("transport",):
            failed_road.add(int(nid))

    h = g.copy()
    h.remove_nodes_from([n for n in failed_road if n in h])
    n_nodes = g.number_of_nodes()
    if h.number_of_nodes() > 0:
        comps = list(nx.connected_components(h))
        giant = max(len(c) for c in comps)
        n_comp = len(comps)
    else:
        giant, n_comp = 0, 0

    connectivity = {
        "nodes_removed": len(failed_road),
        "n_components_before": int(nx.number_connected_components(g)),
        "n_components_after": int(n_comp),
        "giant_component_frac_before": round(
            max(len(c) for c in nx.connected_components(g)) / n_nodes, 4
        ) if n_nodes else 0.0,
        "giant_component_frac_after": round(giant / n_nodes, 4) if n_nodes else 0.0,
    }
    connectivity["fragmentation_increase"] = round(
        connectivity["giant_component_frac_before"]
        - connectivity["giant_component_frac_after"], 4
    )

    accessibility: dict[str, Any] = {}
    if measure_accessibility:
        failed_facility_nodes = {
            int(dg.nodes[n]["node_id"]) for n in failed
            if dg.nodes.get(n, {}).get("layer") == "service"
            and dg.nodes.get(n, {}).get("node_id") is not None
        }
        surviving = [
            f["node_id"] for f in net.facilities
            if f["kind"] in ("hospital", "shelter")
            and int(f["node_id"]) not in failed_facility_nodes
        ]
        before = accessibility_times(net)
        after = accessibility_times(
            net, target_nodes=surviving, removed_nodes=sorted(failed_road)
        )
        fin_b = before[np.isfinite(before)]
        fin_a = after[np.isfinite(after)]
        accessibility = {
            "mean_min_before": round(float(fin_b.mean()), 2) if fin_b.size else float("nan"),
            "mean_min_after": round(float(fin_a.mean()), 2) if fin_a.size else float("nan"),
            "p90_min_before": round(float(np.percentile(fin_b, 90)), 2) if fin_b.size else float("nan"),
            "p90_min_after": round(float(np.percentile(fin_a, 90)), 2) if fin_a.size else float("nan"),
            "n_unreachable_before": int((~np.isfinite(before)).sum()),
            "n_unreachable_after": int((~np.isfinite(after)).sum()),
            "n_facilities_lost": len(failed_facility_nodes),
            "n_facilities_surviving": len(surviving),
        }
        if fin_b.size and fin_a.size:
            accessibility["mean_delay_min"] = round(
                accessibility["mean_min_after"] - accessibility["mean_min_before"], 2
            )

    pop = np.array([float(g.nodes[int(n)].get("population", 0.0) or 0.0) for n in node_ids])
    total_pop = float(pop.sum())
    affected_pop = 0.0
    if total_pop > 0:
        idx = {int(n): i for i, n in enumerate(node_ids)}
        for n in failed:
            nid = dg.nodes.get(n, {}).get("node_id")
            if nid is None:
                continue
            i = idx.get(int(nid))
            if i is not None and dg.nodes[n].get("layer") in ("service", "demand", "transport"):
                affected_pop += pop[i]
    service_loss = {
        "population_at_failed_components": round(affected_pop, 0),
        "population_total": round(total_pop, 0),
        "population_frac": round(affected_pop / total_pop, 4) if total_pop else 0.0,
        "note": (
            "Population co-located with failed components, not a modelled count "
            "of people losing service. No customer-level supply data was used."
        ),
    }

    rec = DatasetProvenance(
        dataset_id=f"polaris__cascade_{cfg.seed_strategy}",
        provider="POLARIS",
        title="Simulated cascading infrastructure failure (hypothetical scenario)",
        access_status="synthetic",
        spatial_resolution="component level",
        temporal_resolution="propagation generations (not wall-clock time)",
        geographic_coverage=f"bbox {list(net.grid.bbox_lonlat)}",
        crs=net.grid.projected_crs,
        licence="POLARIS simulated output",
        variables=["failed_components", "failure_generation", "connectivity", "accessibility"],
        n_records=len(failed),
        extra={
            "config": cfg.to_dict(),
            "summary": {
                "n_seeds": len(seeds), "n_failed": len(failed),
                "amplification": round(len(failed) / max(len(seeds), 1), 3),
                "converged": converged, "n_generations": gen,
            },
            "connectivity": connectivity,
            "accessibility": accessibility,
        },
    )
    rec.add_step(
        f"Seeded {len(seeds)} components by '{cfg.seed_strategy}' strategy at "
        f"fragility threshold {cfg.fragility_threshold}"
    )
    rec.add_step(
        f"Propagated to {'a fixed point' if converged else 'the generation cap'} "
        f"in {gen} generation(s), reaching {len(failed)} failed components "
        f"(amplification {len(failed)/max(len(seeds),1):.2f}x)"
    )
    rec.add_step(
        "Rules enabled: dependency starvation="
        f"{cfg.enable_dependency_starvation}, capacity overload="
        f"{cfg.enable_capacity_overload}"
    )
    rec.add_limitation(
        "SIMULATED SCENARIO. These failures did not occur. They are the output of "
        "a threshold propagation model under stated assumptions, not a record of "
        "any real event and not a forecast."
    )
    for lim in CASCADE_LIMITATIONS:
        rec.add_limitation(lim)
    if not converged:
        rec.add_limitation(
            f"The cascade had not reached a fixed point after "
            f"{cfg.max_generations} generations, so the failure set is a lower "
            "bound under this model's own rules."
        )
    if any("capacity" in r for r in reasons.values()) and any(
        (dg.nodes.get(n, {}).get("capacity") in (None, 0)) for n in failed
    ):
        rec.add_limitation(
            "Some overload failures were evaluated against an assumed capacity "
            "equal to the component's baseline load, because no capacity "
            "attribute was available. Those propagation steps are weakly grounded."
        )
    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info(
        "cascade: %d seeds -> %d failed over %d generations (amplification %.2fx)",
        len(seeds), len(failed), gen, len(failed) / max(len(seeds), 1),
    )
    return CascadeResult(
        failed_nodes=failed, failure_generation=generation, failure_reason=reasons,
        seeds=seeds, n_generations=gen, converged=converged,
        road_nodes_failed=failed_road, connectivity=connectivity,
        accessibility=accessibility, service_loss=service_loss, config=cfg,
        provenance=[rec],
    )


def simulate_cascade_ensemble(
    net: InfrastructureNetwork,
    hazard_at_nodes: np.ndarray | None,
    node_ids: np.ndarray,
    civi: np.ndarray | None = None,
    base_cfg: CascadeConfig | None = None,
    threshold_grid: Sequence[float] = (0.45, 0.55, 0.62, 0.70, 0.80),
    tolerance_grid: Sequence[float] = (0.34, 0.50, 0.67),
    ledger: ProvenanceLedger | None = None,
) -> dict[str, Any]:
    """Sweep the two most consequential cascade parameters.

    A single cascade run with one threshold tells you very little, because the
    threshold is an assumption. This sweep is how POLARIS reports cascade
    results: as a response surface over the parameters, with the spread stated.
    """
    base = base_cfg or CascadeConfig()
    rows: list[dict[str, Any]] = []
    for th in threshold_grid:
        for tol in tolerance_grid:
            cfg = CascadeConfig(**{**base.to_dict(),
                                   "fragility_threshold": float(th),
                                   "dependency_loss_tolerance": float(tol)})
            res = simulate_cascade(
                net, hazard_at_nodes, node_ids, civi, cfg,
                measure_accessibility=False,
            )
            rows.append({
                "fragility_threshold": float(th),
                "dependency_loss_tolerance": float(tol),
                "n_seeds": len(res.seeds),
                "n_failed": res.n_failed,
                "amplification": round(res.amplification, 3),
                "n_generations": res.n_generations,
                "converged": res.converged,
                "fragmentation_increase": res.connectivity.get("fragmentation_increase", 0.0),
            })

    amps = [r["amplification"] for r in rows if r["n_seeds"] > 0]
    out = {
        "runs": rows,
        "n_runs": len(rows),
        "amplification_min": round(min(amps), 3) if amps else float("nan"),
        "amplification_max": round(max(amps), 3) if amps else float("nan"),
        "amplification_median": round(float(np.median(amps)), 3) if amps else float("nan"),
        "note": (
            "Cascade extent depends strongly on the fragility threshold and the "
            "dependency-loss tolerance, neither of which is empirically "
            "calibrated here. Report the range, not a single run."
        ),
    }

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id="polaris__cascade_sweep",
            provider="POLARIS",
            title="Cascade parameter sweep (hypothetical scenarios)",
            access_status="synthetic",
            temporal_resolution="per parameter combination",
            licence="POLARIS simulated output",
            variables=["fragility_threshold", "dependency_loss_tolerance", "amplification"],
            n_records=len(rows),
            extra=out,
        )
        rec.add_step(
            f"Swept {len(threshold_grid)} fragility thresholds x "
            f"{len(tolerance_grid)} dependency tolerances = {len(rows)} runs"
        )
        rec.add_limitation(
            "SIMULATED SCENARIOS across an uncalibrated parameter space. The "
            "spread between runs is a measure of model uncertainty, not of "
            "real-world variability."
        )
        for lim in CASCADE_LIMITATIONS:
            rec.add_limitation(lim)
        ledger.register(rec, replace=True)

    log.info(
        "cascade sweep: %d runs, amplification %.2f to %.2f",
        len(rows), out["amplification_min"], out["amplification_max"],
    )
    return out
