"""Recovery scheduling after a simulated cascade.

Given a failure set and a crew constraint, in what order should components be
restored? POLARIS compares priority rules rather than claiming an optimal one,
because the objective is contested: restoring the highest-CIVI component first
maximises network function, restoring the highest-population component first
maximises people served, and the two orderings differ.

The metric is the area under the service-restoration curve (AUSRC): the
integral of served fraction over the restoration horizon, normalised so that
instant full restoration scores 1 and no restoration scores 0. A higher AUSRC
means service came back sooner on average.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import numpy as np

import config
from polaris.infrastructure.network import InfrastructureNetwork
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .cascade import CascadeResult

log = get_logger("simulation.recovery")

PRIORITY_RULES = {
    "civi": "Highest CIVI first (maximise network function recovery)",
    "population": "Highest co-located population first (maximise people served)",
    "degree": "Highest graph degree first (a cheap topological proxy)",
    "random": "Random order (the control: any rule must beat this)",
    "fifo": "Order of failure (first failed, first restored)",
}


@dataclass
class RecoveryConfig:
    """Crew and duration assumptions for restoration."""

    n_crews: int = 4
    hours_per_component: float = 6.0
    horizon_hours: float = 168.0            # one week
    time_step_hours: float = 6.0
    priority: str = "civi"
    random_seed: int = config.RANDOM_SEED

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class RecoveryResult:
    """Restoration schedule and the service curve it produces."""

    priority: str
    order: list[str] = field(default_factory=list)
    restore_time_h: dict[str, float] = field(default_factory=dict)
    times_h: np.ndarray = field(default_factory=lambda: np.zeros(0))
    served_fraction: np.ndarray = field(default_factory=lambda: np.zeros(0))
    ausrc: float = float("nan")
    time_to_50_h: float = float("nan")
    time_to_90_h: float = float("nan")
    config: RecoveryConfig = field(default_factory=RecoveryConfig)
    provenance: list[DatasetProvenance] = field(default_factory=list)
    restoration_complete: bool = True
    final_served_fraction: float = 1.0
    required_hours: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "priority": self.priority,
            "priority_description": PRIORITY_RULES.get(self.priority, "custom"),
            "n_components": len(self.order),
            "ausrc": round(self.ausrc, 4),
            "time_to_50pct_h": round(self.time_to_50_h, 1),
            "time_to_90pct_h": round(self.time_to_90_h, 1),
            "n_crews": self.config.n_crews,
            "hours_per_component": self.config.hours_per_component,
            "restoration_complete": self.restoration_complete,
            "final_served_fraction": round(self.final_served_fraction, 4),
            "required_hours": round(self.required_hours, 1),
            "horizon_hours": self.config.horizon_hours,
        }


def _component_weight(
    dep_graph: Any, net: InfrastructureNetwork, node: str,
    node_ids: np.ndarray, civi: np.ndarray | None,
) -> float:
    """Service weight of a component: population it is co-located with."""
    data = dep_graph.nodes.get(node, {})
    nid = data.get("node_id")
    if nid is None:
        return 1.0
    try:
        pop = float(net.road_graph.nodes[int(nid)].get("population", 0.0) or 0.0)
    except KeyError:
        pop = 0.0
    return max(pop, 1.0)


def simulate_recovery(
    net: InfrastructureNetwork,
    cascade: CascadeResult,
    node_ids: np.ndarray,
    civi: np.ndarray | None = None,
    cfg: RecoveryConfig | None = None,
    ledger: ProvenanceLedger | None = None,
) -> RecoveryResult:
    """Schedule restoration under a priority rule and measure the service curve."""
    cfg = cfg or RecoveryConfig()
    dg = net.dependency_graph
    failed = sorted(cascade.failed_nodes)

    if not failed:
        return RecoveryResult(
            priority=cfg.priority, order=[], ausrc=1.0,
            time_to_50_h=0.0, time_to_90_h=0.0, config=cfg,
            times_h=np.array([0.0]), served_fraction=np.array([1.0]),
        )

    idx = {int(n): i for i, n in enumerate(node_ids)}

    def _civi_of(n: str) -> float:
        nid = dg.nodes.get(n, {}).get("node_id")
        if nid is None or civi is None:
            return 0.0
        i = idx.get(int(nid))
        return float(civi[i]) if i is not None else 0.0

    def _degree_of(n: str) -> float:
        nid = dg.nodes.get(n, {}).get("node_id")
        if nid is None:
            return 0.0
        try:
            return float(net.road_graph.degree(int(nid)))
        except Exception:
            return 0.0

    weights = {n: _component_weight(dg, net, n, node_ids, civi) for n in failed}

    if cfg.priority == "civi":
        order = sorted(failed, key=lambda n: -_civi_of(n))
    elif cfg.priority == "population":
        order = sorted(failed, key=lambda n: -weights[n])
    elif cfg.priority == "degree":
        order = sorted(failed, key=lambda n: -_degree_of(n))
    elif cfg.priority == "fifo":
        order = sorted(failed, key=lambda n: cascade.failure_generation.get(n, 0))
    elif cfg.priority == "random":
        rng = np.random.default_rng(cfg.random_seed)
        order = list(rng.permutation(failed))
    else:
        raise ValueError(f"unknown priority rule {cfg.priority!r}")

    # crew scheduling: each crew takes the next component off the queue
    crew_free_at = np.zeros(max(1, cfg.n_crews), dtype=float)
    restore_time: dict[str, float] = {}
    for n in order:
        c = int(np.argmin(crew_free_at))
        start = crew_free_at[c]
        finish = start + cfg.hours_per_component
        crew_free_at[c] = finish
        restore_time[n] = float(finish)

    total_w = sum(weights.values())
    times = np.arange(0.0, cfg.horizon_hours + cfg.time_step_hours, cfg.time_step_hours)
    served = np.zeros(times.size, dtype=float)
    for k, t in enumerate(times):
        restored_w = sum(w for n, w in weights.items() if restore_time[n] <= t)
        served[k] = restored_w / total_w if total_w > 0 else 1.0

    ausrc = float(np.trapezoid(served, times) / (times[-1] - times[0])) if times.size > 1 else 0.0

    def _time_to(frac: float) -> float:
        hit = np.flatnonzero(served >= frac)
        return float(times[hit[0]]) if hit.size else float("inf")

    # Whether the horizon was long enough to finish. If it was not, AUSRC is
    # computed over a truncated curve and is NOT comparable with a run whose
    # restoration completed, so the shortfall is recorded rather than hidden.
    last_finish = max(restore_time.values()) if restore_time else 0.0
    complete = last_finish <= cfg.horizon_hours + 1e-9
    warnings: list[str] = []
    if not complete:
        warnings.append(
            f"Restoration needs {last_finish:.0f} h with {cfg.n_crews} crews at "
            f"{cfg.hours_per_component} h per component, which exceeds the "
            f"{cfg.horizon_hours:.0f} h horizon. The service curve is truncated at "
            f"{served[-1]:.1%} restored, so AUSRC understates performance and is "
            "not comparable with a run that completed. Raise horizon_hours or "
            "n_crews for a comparable figure."
        )

    res = RecoveryResult(
        priority=cfg.priority, order=list(order), restore_time_h=restore_time,
        times_h=times, served_fraction=served, ausrc=ausrc,
        time_to_50_h=_time_to(0.5), time_to_90_h=_time_to(0.9), config=cfg,
        restoration_complete=complete,
        final_served_fraction=float(served[-1]) if served.size else 1.0,
        required_hours=float(last_finish), warnings=warnings,
    )

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id=f"polaris__recovery_{cfg.priority}",
            provider="POLARIS",
            title=f"Simulated restoration schedule, priority '{cfg.priority}' (hypothetical)",
            access_status="synthetic",
            temporal_resolution=f"{cfg.time_step_hours} h steps over {cfg.horizon_hours} h",
            licence="POLARIS simulated output",
            variables=["restore_time_h", "served_fraction", "ausrc"],
            n_records=len(order),
            extra={"config": cfg.to_dict(), "summary": res.summary()},
        )
        rec.add_step(
            f"Ordered {len(order)} failed components by '{cfg.priority}' "
            f"({PRIORITY_RULES.get(cfg.priority, 'custom')})"
        )
        rec.add_step(
            f"Scheduled across {cfg.n_crews} crews at {cfg.hours_per_component} h "
            f"per component; AUSRC {ausrc:.4f}"
        )
        for w in warnings:
            rec.add_limitation(w)
        rec.add_limitation(
            "SIMULATED SCENARIO. Restoration durations and crew counts are "
            "assumptions, not observed repair statistics. A uniform "
            f"{cfg.hours_per_component} h per component ignores that a substation "
            "and a road junction take very different times to restore."
        )
        rec.add_limitation(
            "Service weight is the population co-located with a component, not a "
            "modelled count of customers served."
        )
        rec.add_limitation(
            "Restoration is modelled as independent per component. Real "
            "restoration has precedence constraints, for example energising a "
            "feeder before the facilities on it."
        )
        ledger.register(rec, replace=True)

    log.info(
        "recovery '%s': AUSRC %.4f, 50%% at %.0f h, 90%% at %.0f h",
        cfg.priority, ausrc, res.time_to_50_h, res.time_to_90_h,
    )
    return res


def compare_recovery_priorities(
    net: InfrastructureNetwork,
    cascade: CascadeResult,
    node_ids: np.ndarray,
    civi: np.ndarray | None = None,
    base_cfg: RecoveryConfig | None = None,
    priorities: Sequence[str] = ("civi", "population", "degree", "fifo", "random"),
    ledger: ProvenanceLedger | None = None,
) -> dict[str, Any]:
    """Compare priority rules on the same failure set.

    The random rule is the control. A priority rule that does not beat random
    ordering is not adding value, and POLARIS says so explicitly rather than
    reporting the favoured rule's absolute number in isolation.
    """
    base = base_cfg or RecoveryConfig()
    results: dict[str, RecoveryResult] = {}
    for p in priorities:
        cfg = RecoveryConfig(**{**base.to_dict(), "priority": p})
        results[p] = simulate_recovery(net, cascade, node_ids, civi, cfg, ledger=None)

    rows = [r.summary() for r in results.values()]
    random_ausrc = results["random"].ausrc if "random" in results else float("nan")
    for row in rows:
        row["ausrc_vs_random"] = (
            round(row["ausrc"] - random_ausrc, 4) if np.isfinite(random_ausrc) else float("nan")
        )
        row["beats_random"] = bool(row["ausrc_vs_random"] > 0) if np.isfinite(random_ausrc) else None

    best = max(rows, key=lambda r: r["ausrc"]) if rows else None
    truncated = [r["priority"] for r in rows if not r.get("restoration_complete", True)]
    out = {
        "rows": rows,
        "best_priority": best["priority"] if best else None,
        "best_ausrc": best["ausrc"] if best else None,
        "random_baseline_ausrc": round(random_ausrc, 4) if np.isfinite(random_ausrc) else None,
        "any_rule_beats_random": any(r.get("beats_random") for r in rows),
        "curves": {
            p: {"times_h": r.times_h.tolist(), "served": r.served_fraction.tolist()}
            for p, r in results.items()
        },
        "truncated_priorities": truncated,
        "all_completed_within_horizon": not truncated,
        "note": (
            "Random ordering is the control. A rule that does not beat it is not "
            "adding value. Differences in AUSRC of a few thousandths are within "
            "the noise of the crew-scheduling assumptions and should not be read "
            "as a meaningful ranking."
            + (
                f" Restoration did not complete within the horizon for: "
                f"{', '.join(truncated)}. Those AUSRC values are computed over a "
                "truncated curve. The comparison between them remains valid "
                "because every rule faces the same horizon and the same failure "
                "set, but the absolute values understate performance."
                if truncated else ""
            )
        ),
    }

    if ledger is not None:
        rec = DatasetProvenance(
            dataset_id="polaris__recovery_comparison",
            provider="POLARIS",
            title="Comparison of restoration priority rules (hypothetical scenarios)",
            access_status="synthetic",
            licence="POLARIS simulated output",
            variables=["priority", "ausrc", "time_to_50pct_h", "time_to_90pct_h"],
            n_records=len(rows),
            extra={k: v for k, v in out.items() if k != "curves"},
        )
        rec.add_step(
            f"Compared {len(rows)} priority rules on the same failure set of "
            f"{len(cascade.failed_nodes)} components"
        )
        if best:
            rec.add_step(
                f"Best AUSRC was '{best['priority']}' at {best['ausrc']:.4f} "
                f"against a random-order baseline of {random_ausrc:.4f}"
            )
        rec.add_limitation(
            "SIMULATED SCENARIOS under uniform repair durations and no precedence "
            "constraints. The ranking of priority rules is conditional on those "
            "assumptions and is not operational guidance."
        )
        ledger.register(rec, replace=True)
    return out
