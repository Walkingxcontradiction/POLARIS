"""Snow model module: the fitted Storm Lab surrogate and its uncertainty."""
from __future__ import annotations

from typing import Any


class SnowService:
    """Fresh snow, valley snow / rain and journey-time outlook from the surrogate.

    This is the only place a snowfall / outlook prediction comes from. Both the
    citizen app and the lab read it through here, so they can never disagree.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def _require(self) -> None:
        if getattr(self.engine, "surrogate", None) is None:
            raise LookupError("No surrogate model artifact is loaded.")

    def predict(self, params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        self._require()
        return self.engine.surrogate_predict(params or None, model=model)

    def trace(self, params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        self._require()
        return self.engine.surrogate_trace(params or None, model=model)

    def stress(self, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        self._require()
        return self.engine.stress(params or None, **kwargs)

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
    return (
        "loading_snow_cm", "valley_snow_cm", "valley_rain_mm",
        "median_effective_min", "p90_effective_min", "n_over_2h", "n_losing_access",
    )
