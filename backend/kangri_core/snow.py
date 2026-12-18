"""Snow model module: the full road-network valley outlook and its surrogate.

The valley-wide outlook is produced by the **full road-network model**
(``network_model.valley_run``): the bundled forecast snapshot is modified by
the five Storm Lab levers, downscaled, phase-partitioned and used to close or
slow road classes, then a multi-source Dijkstra runs from every mapped health
facility over the drivable graph to every mapped settlement.

The fitted surrogate (boosted trees) is kept beside it as a fast emulator:
it was trained on 131 full road-network runs, is compared with the network run
on every request, and is used for the stress bench and the live model trace.
If the road-network run is unavailable (e.g. reference data is missing) the
surrogate prediction is returned as an explicitly labelled fallback.
"""
from __future__ import annotations

from typing import Any

from .network_model import valley_run

#: Targets carried through comparisons (the constant head is excluded).
REPORTED_TARGETS = (
    "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
    "median_effective_min", "p90_effective_min", "n_over_2h", "n_losing_access",
)

FALLBACK_LABEL = (
    "Full road-network run unavailable for this request; this is the fitted surrogate's "
    "estimate, not a road-network run."
)


class SnowService:
    """Fresh snow, valley snow / rain and journey-time outlook.

    This is the only place a snowfall / outlook prediction comes from. Both the
    citizen app and the lab read it through here, so they can never disagree.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def _require(self) -> None:
        if getattr(self.engine, "surrogate", None) is None:
            raise LookupError("No surrogate model artifact is loaded.")

    # ---- surrogate (emulator / stress / trace) --------------------------------
    def predict(self, params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        self._require()
        return self.engine.surrogate_predict(params or None, model=model)

    def trace(self, params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        self._require()
        return self.engine.surrogate_trace(params or None, model=model)

    def stress(self, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        self._require()
        return self.engine.stress(params or None, **kwargs)

    # ---- valley-wide outlook: full road-network run, surrogate for comparison --:
    def outlook(
        self,
        params: dict[str, Any] | None = None,
        model: str | None = None,
        *,
        has_chains: bool = False,
    ) -> dict[str, Any]:
        """Primary valley-wide outlook from the full road-network model.

        The surrogate prediction for the same levers is returned alongside as
        ``surrogate`` with per-target deltas in ``comparison``; it is still the
        prediction reported by ``/v1/outlook/trace`` and the stress bench.
        """
        surro = self.predict(params, model=model) if getattr(self.engine, "surrogate", None) else None
        net = valley_run(self.engine, params or None, has_chains=has_chains)
        params_used = (surro or {}).get("params") or self.engine._surrogate_params(params)

        net_ok = bool(net.get("available"))
        surro_block = None
        if surro is not None:
            surro_block = {
                "method": "surrogate",
                "method_label": (
                    "Fitted surrogate (gradient-boosted trees emulating the road-network model) - "
                    "comparison only, not the primary outlook"
                ),
                "prediction": surro["prediction"],
                "model": surro["model"],
            }

        if net_ok:
            prediction = dict(net["prediction"])
            method = "road_network"
            method_label = net["method_label"]
            fallback = {"used": False, "reason": None, "label": None}
        else:
            if surro is None:
                return {
                    "available": False,
                    "reason": net.get("reason") or "Neither the road-network model nor the surrogate is available.",
                }
            prediction = dict(surro["prediction"])
            method = "surrogate_fallback"
            method_label = "Surrogate estimate (full road-network run unavailable)"
            fallback = {"used": True, "reason": net.get("reason"), "label": FALLBACK_LABEL}

        comparison = None
        if net_ok and surro_block is not None:
            sp = surro_block["prediction"]
            delta: dict[str, Any] = {}
            for k in REPORTED_TARGETS:
                if k in prediction and k in sp:
                    try:
                        delta[k] = round(float(prediction[k]) - float(sp[k]), 2)
                    except (TypeError, ValueError):
                        continue
            comparison = {
                "basis": "road_network minus surrogate at the same lever settings",
                "surrogate_minus_network": {k: round(-v, 2) for k, v in delta.items()},
                "network_minus_surrogate": delta,
                "note": (
                    "The surrogate was fitted to the full road-network model; these deltas are emulator "
                    "error at this setting, not forecast uncertainty."
                ),
            }

        model_block: dict[str, Any] = {
            "primary_method": method,
            "primary_model": net.get("model") if net_ok else "stormlab-surrogate-fallback",
            "road_network_run": net_ok,
        }
        if surro_block is not None:
            sm = surro_block["model"]
            model_block.update({
                "family": sm.get("family"),
                "kind": sm.get("kind"),
                "selected": sm.get("selected"),
                "n_samples": sm.get("n_samples"),
                "mean_heldout_r2": sm.get("mean_heldout_r2"),
                "default_family": sm.get("default_family"),
                "emulator_basis": sm.get("basis"),
            })

        payload: dict[str, Any] = {
            "available": True,
            "prediction": prediction,
            "method": method,
            "method_label": method_label,
            "model": model_block,
            "params": params_used,
            "has_chains": bool(has_chains),
            "fallback": fallback,
            "surrogate": surro_block,
            "comparison": comparison,
            "candidates": surro.get("candidates") if surro else [],
            "note": (
                "Valley-wide outlook from the full road-network model (multi-source Dijkstra from every mapped "
                "health facility over the drivable graph to the mapped settlements) at the bundled forecast "
                "snapshot modified by the lever settings. The surrogate is shown beside it as an emulator "
                "comparison. Not a weather forecast and not observed road conditions."
                if net_ok else FALLBACK_LABEL
            ),
        }
        if net_ok:
            payload.update({
                "snow_basis": net.get("snow_basis"),
                "regime": net.get("regime"),
                "road_classes": net.get("road_classes") or [],
                "settlement_places": net.get("places") or [],
                "network_execution": net.get("execution"),
                "network_assumptions": net.get("assumptions") or [],
            })
        return payload

    # ---- uncertainty -------------------------------------------------------------
    def candidate_predictions(self, params: dict[str, Any] | None = None) -> dict[str, dict[str, float]]:
        """Every fitted candidate's prediction at one setting (for uncertainty)."""
        s = getattr(self.engine, "surrogate", None)
        if not s:
            return {}
        vals = self.engine._surrogate_params(params)  # same clamping every route uses
        out: dict[str, dict[str, float]] = {}
        for cname, cand in s["candidates"].items():
            out[cname] = {k: round(float(v), 2) for k, v in self.engine._surrogate_predict_raw(vals, cand).items()}
        return out

    def uncertainty(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Model uncertainty at a setting: spread between the fitted candidates
        plus each candidate's held-out mean R².

        This is model-form uncertainty, not a weather confidence interval.
        """
        s = getattr(self.engine, "surrogate", None)
        if not s:
            return {}
        cands = self.candidate_predictions(params)
        spread: dict[str, float] = {}
        if len(cands) >= 2:
            names = list(cands)
            keys = [k for k in spread_keys() if k in cands[names[0]]]
            for k in keys:
                vals = [cands[n][k] for n in names if k in cands[n]]
                spread[k] = round(max(vals) - min(vals), 2)
        # Every target except the constant head (never surfaced).
        return {
            "type": "candidate_disagreement",
            "label": "Spread between the boosted-tree and neural-network candidates (model-form uncertainty, not a weather confidence interval)",
            "spread": spread,
            "candidates": {
                name: {"heldout_mean_r2": c.get("mean_r2"), "prediction": cands.get(name)}
                for name, c in s["candidates"].items()
            },
            "surrogate_heldout_r2": round(float(s.get("mean_r2", 0.0)), 3),
        }


def spread_keys() -> tuple[str, ...]:
    return REPORTED_TARGETS
