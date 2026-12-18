"""Model evaluation module: fitted-model facts, held-out scores and the race."""
from __future__ import annotations

from typing import Any

#: Never reported: this head is constant in the fitted model.
HIDDEN_TARGETS = ("n_over_4h",)


class EvaluationService:
    """Held-out scores, candidate race and per-head structure of the surrogate."""

    def __init__(self, engine: Any, artifact_facts: dict[str, Any] | None = None) -> None:
        self.engine = engine
        self.artifact_facts = artifact_facts or {}

    def _s(self) -> dict[str, Any] | None:
        return getattr(self.engine, "surrogate", None)

    def model_card(self) -> dict[str, Any]:
        s = self._s()
        if not s:
            return {"available": False, "reason": "No surrogate model artifact is loaded."}
        cands = []
        for name, c in s["candidates"].items():
            heads = {}
            for k, m in (c.get("metrics") or {}).items():
                if k in HIDDEN_TARGETS:
                    continue
                heads[k] = {"r2": m.get("r2"), "mae": m.get("mae"), "std": m.get("std")}
            cands.append({
                "name": name, "kind": c.get("kind"), "selected": name == s["family"],
                "mean_heldout_r2": c.get("mean_r2"), "score": c.get("score"),
                "architecture": c.get("architecture") or None,
                "heads": heads,
            })
        selected = next((c for c in cands if c["selected"]), None)
        other = next((c for c in cands if not c["selected"]), None)
        n_over_4h_r2 = None
        if selected:
            raw = (s["candidates"].get(s["family"]) or {}).get("metrics", {}).get("n_over_4h", {})
            n_over_4h_r2 = raw.get("r2")
        return {
            "available": True,
            "selected_family": s["family"],
            "n_training_runs": s["n_samples"],
            "features": s["features"],
            "targets_reported": [t for t in s["targets"] if t not in HIDDEN_TARGETS],
            "candidates": cands,
            "race": {
                "winner": selected["name"] if selected else None,
                "winner_mean_heldout_r2": selected["mean_heldout_r2"] if selected else None,
                "runner_up": other["name"] if other else None,
                "runner_up_mean_heldout_r2": other["mean_heldout_r2"] if other else None,
                "margin": (
                    round(float(selected["mean_heldout_r2"]) - float(other["mean_heldout_r2"]), 3)
                    if selected and other and selected.get("mean_heldout_r2") is not None and other.get("mean_heldout_r2") is not None
                    else None
                ),
                "rule": "highest mean held-out R² across target heads; the MLP is a real second candidate, never the outlook model",
            },
            "excluded_targets": [{"key": "constant_target", "reason": "one fitted output head is constant and is excluded from every table and comparison"}],
            "artifact": self.artifact_facts,
            "note": (
                "Held-out scores compare the two fitted candidates on the same runs. A constant head has no "
                "meaningful R² and is excluded from every comparison."
            ),
        }

    def structure(self, model: str | None = None) -> dict[str, Any]:
        return self.engine.surrogate_structure(model=model)

    def quality(self) -> dict[str, Any]:
        return self.engine.model_quality()
