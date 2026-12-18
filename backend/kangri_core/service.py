"""KangriCore: composes the modules over the one GulmargEngine.

Every public method returns a complete response payload with its ``contract``
provenance block. ``main.py`` is a thin HTTP layer over this class, so the
citizen app and the lab are guaranteed to receive the same numbers, stamped the
same way, from the same code path.
"""
from __future__ import annotations

import copy
import hashlib
import time
from pathlib import Path
from typing import Any

from . import CORE_NAME, CORE_VERSION
from .cache import TTLCache, canonical_key
from .contracts import Provenance, contract_catalog
from .policy import CITIZEN, RESEARCH, citizen_project
from .evaluation import EvaluationService, HIDDEN_TARGETS
from .geospatial import GeospatialService
from .impact import ImpactService
from .scenarios import COMPARE_TARGETS, ScenarioStore
from .snow import SnowService
from .weather import WeatherService


def _prune_hidden(obj: Any) -> Any:
    """Remove the constant output head from dict payloads (it is never shown)."""
    if isinstance(obj, dict):
        return {k: _prune_hidden(v) for k, v in obj.items() if k not in HIDDEN_TARGETS}
    if isinstance(obj, list):
        return [
            _prune_hidden(v) for v in obj
            if v not in HIDDEN_TARGETS and not (isinstance(v, dict) and v.get("key") in HIDDEN_TARGETS)
        ]
    return obj


class KangriCore:
    def __init__(self, engine: Any, artifacts_dir: Path | None = None) -> None:
        self.engine = engine
        self.started = time.monotonic()
        self.artifacts_dir = Path(artifacts_dir) if artifacts_dir else Path(__file__).resolve().parent.parent / "artifacts"
        self.artifact_facts = self._artifact_facts()

        # ---- services ---------------------------------------------------
        self.weather = WeatherService(engine)
        self.snow = SnowService(engine)
        self.geo = GeospatialService(engine)
        self.impact = ImpactService(engine)
        self.evaluation = EvaluationService(engine, self.artifact_facts)
        self.scenarios = ScenarioStore(engine, self.snow)
        self.cache = TTLCache(maxsize=96, ttl_s=300.0)

        # ---- provenance ---------------------------------------------------
        s = getattr(engine, "surrogate", None) or {}
        facts = {
            "selected_family": s.get("family"),
            "n_training_runs": s.get("n_samples"),
            "mean_heldout_r2": round(float(s.get("mean_r2", 0.0)), 3) if s else None,
            "candidates": [
                {
                    "name": n, "kind": c.get("kind"), "selected": n == s.get("family"),
                    "mean_heldout_r2": c.get("mean_r2"),
                }
                for n, c in (s.get("candidates") or {}).items()
            ],
            "artifact_sha256_12": self.artifact_facts.get("surrogate_sha256_12"),
        }
        area = getattr(engine, "area", {}) or {}
        graph = (getattr(engine, "meta", {}) or {}).get("graph") or {}
        coverage = {
            "area": area.get("name"),
            "admin": area.get("admin"),
            "bbox_lng_lat": area.get("bbox"),
            "reference_elevation_m": area.get("reference_elevation_m"),
            "mapped_settlements": graph.get("core_nodes"),
            "mapped_nodes": len(getattr(engine, "node_coords", []) or []) or graph.get("nodes"),
        }
        self.provenance = Provenance(
            model_version=self.artifact_facts.get("model_version", "unknown"),
            artifact_generated_at_utc=((getattr(engine, "meta", {}) or {}).get("generated_at_utc")),
            forecast=self.weather.snapshot_facts(),
            coverage=coverage,
            model_facts=facts,
        )

    # ---- artifact facts ---------------------------------------------------
    def _artifact_facts(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            sp = self.artifacts_dir / "surrogate.joblib"
            mp = self.artifacts_dir / "meta.json"
            if sp.exists():
                h = hashlib.sha256()
                with sp.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                out["surrogate_sha256_12"] = h.hexdigest()[:12]
            if mp.exists():
                h2 = hashlib.sha256()
                with mp.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h2.update(chunk)
                out["meta_sha256_12"] = h2.hexdigest()[:12]
            s = getattr(self.engine, "surrogate", None) or {}
            fam = str(s.get("family") or "none")
            slug = "gb" if "gradient" in fam.lower() else ("mlp" if "neural" in fam.lower() else "model")
            out["model_version"] = f"stormlab-{slug}-{int(s.get('n_samples') or 0)}runs-{out.get('surrogate_sha256_12', 'nohash')[:8]}"
            out["generated_at_utc"] = ((getattr(self.engine, "meta", {}) or {}).get("generated_at_utc"))
        except Exception as exc:  # hashing must never take the API down
            out.setdefault("model_version", "unknown")
            out["error"] = str(exc)
        return out

    # ---- cache helper ---------------------------------------------------------
    def _cached(self, kind: str, key_parts: Any, build: Any) -> dict[str, Any]:
        key = f"{kind}:{canonical_key(key_parts)}"
        hit, val = self.cache.get(key)
        if hit and isinstance(val, dict):
            out = copy.copy(val)
            c = dict(out.get("contract") or {})
            c["cached"] = True
            out["contract"] = c
            return out
        val = build()
        if isinstance(val, dict) and "contract" in val:
            self.cache.set(key, val)
        return val

    def _storm_key(self, params: dict[str, Any] | None, model: str | None) -> dict[str, Any]:
        if getattr(self.engine, "surrogate", None) is None:
            return {"params": params or {}, "model": model}
        return {"params": self.engine._surrogate_params(params), "model": model or self.engine.surrogate["family"]}

    # ---- registry / health ------------------------------------------------------
    def health(self) -> dict[str, Any]:
        s = getattr(self.engine, "surrogate", None)
        return self.provenance.attach({
            "status": "ok",
            "core": CORE_NAME,
            "core_version": CORE_VERSION,
            "schema": self.provenance.stamp("registry", source="registry")["schema"],
            "model_version": self.artifact_facts.get("model_version"),
            "engine_loaded": s is not None,
            "uptime_s": round(time.monotonic() - self.started, 1),
            "cache": self.cache.stats(),
        }, "registry", source="registry")

    def contracts(self) -> dict[str, Any]:
        out = contract_catalog()
        out["model_version"] = self.artifact_facts.get("model_version")
        out["contract"] = self.provenance.stamp("registry", source="registry")
        return out

    # ---- weather ---------------------------------------------------------------
    def forecast(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            f = self.weather.forecast()
            sl = f.get("snowline_m")
            return self.provenance.attach(f, "forecast", source="forecast", coverage={
                "forecast_snowline_m": sl, "snowline_basis": f.get("snowline_basis"),
                "next_24h_snowfall_cm": f.get("next_24h_snowfall_cm"),
                "next_48h_snowfall_cm": f.get("next_48h_snowfall_cm"),
                "stale": f.get("is_stale"),
            })
        return self._cached("forecast", [], build)

    # ---- meta / hubs / terrain -------------------------------------------------
    def meta(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.engine.meta_public())
            payload["core"] = {
                "name": CORE_NAME, "version": CORE_VERSION,
                "model_version": self.artifact_facts.get("model_version"),
            }
            return self.provenance.attach(payload, "meta", source="registry")
        return self._cached("meta", [], build)

    def hubs(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden({
                "hubs": self.impact.hubs(),
                "note": (
                    "Mapped OpenStreetMap health facilities and police posts. Every record is "
                    "unverified: a marker means OSM records a feature there, not that it is open, "
                    "staffed or equipped. No fire station and no Ski Patrol base are mapped in this area."
                ),
            })
            return self.provenance.attach(payload, "hubs", source="dataset")
        return self._cached("hubs", [], build)

    def terrain_grid(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            return self.provenance.attach(self.geo.terrain_grid(), "terrain", source="dataset")
        return self._cached("terrain_grid", [], build)

    def terrain(self, lat: float, lng: float) -> dict[str, Any]:
        pad = 0.02
        e = self.engine
        if not (e.w - pad <= lng <= e.e + pad and e.s - pad <= lat <= e.n + pad):
            raise ValueError(
                f"({float(lat):.4f}, {float(lng):.4f}) is outside the Gulmarg study area "
                f"[{e.s}, {e.w}] to [{e.n}, {e.e}] (lat, lng)."
            )
        payload = self.geo.point(lat, lng)
        return self.provenance.attach(payload, "terrain", source="dataset", coverage={"point": [round(lat, 6), round(lng, 6)]})

    # ---- audience projection ------------------------------------------------------
    def _for_audience(
        self,
        payload: dict[str, Any],
        audience: str,
        *,
        hypothetical: bool | None = None,
        basis: str | None = None,
    ) -> dict[str, Any]:
        """Shape a cached result for the caller's audience.

        The cache always holds the full research payload. A citizen caller gets
        a projection with research controls and diagnostics removed, stamped
        with its audience and whether the scenario is the forecast as issued or
        a hypothetical what-if. The science fields are identical for both.
        """
        out = citizen_project(payload) if audience != RESEARCH else dict(payload)
        c = dict(out.get("contract") or {})
        c["audience"] = CITIZEN if audience != RESEARCH else RESEARCH
        if hypothetical is not None:
            c["hypothetical"] = bool(hypothetical)
        if basis is not None:
            c["basis"] = basis
        out["contract"] = c
        return out

    # ---- situation -------------------------------------------------------------
    def situation(self, audience: str = RESEARCH) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.impact.situation())
            unc = self.snow.uncertainty(None) if getattr(self.engine, "surrogate", None) else None
            uncertainty = None
            if unc:
                uncertainty = {
                    "type": unc["type"], "label": unc["label"],
                    "spread": unc["spread"], "surrogate_heldout_r2": unc["surrogate_heldout_r2"],
                }
            return self.provenance.attach(payload, "situation", source="simulation", uncertainty=uncertainty)
        full = self._cached("situation", [], build)
        return self._for_audience(full, audience, hypothetical=False, basis="forecast_as_issued")

    # ---- snow model: outlook / trace / stress ---------------------------------
    def outlook(self, storm_params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        if getattr(self.engine, "surrogate", None) is None:
            return self.provenance.attach({"available": False, "reason": "No surrogate model artifact is loaded."}, "outlook", source="simulation")
        key = self._storm_key(storm_params, model)

        def build() -> dict[str, Any]:
            out = _prune_hidden(self.snow.predict(storm_params or None, model=model))
            unc = self.snow.uncertainty(storm_params or None)
            payload = {"available": True, **out}
            return self.provenance.attach(payload, "outlook", source="simulation", uncertainty={
                "type": unc.get("type"), "label": unc.get("label"),
                "spread": unc.get("spread"), "surrogate_heldout_r2": unc.get("surrogate_heldout_r2"),
            })
        return self._cached("outlook", key, build)

    def trace(self, storm_params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        if getattr(self.engine, "surrogate", None) is None:
            return self.provenance.attach({"available": False, "reason": "No surrogate model artifact is loaded."}, "surrogate", source="model_internals")
        key = self._storm_key(storm_params, model)

        def build() -> dict[str, Any]:
            out = _prune_hidden(self.snow.trace(storm_params or None, model=model))
            return self.provenance.attach({"available": True, **out}, "surrogate", source="model_internals")
        return self._cached("trace", key, build)

    def stress(
        self,
        storm_params: dict[str, Any] | None = None,
        *,
        band: dict[str, Any] | None = None,
        n: int = 2000,
        method: str = "lhs",
        seed: int = 7,
        model: str | None = None,
        thresholds: dict[str, list[float]] | None = None,
        states: list[dict[str, Any]] | None = None,
        fragility_lever: str | None = None,
        fragility_points: int = 11,
        fragility_n: int = 256,
        sobol_n: int | None = None,
        matrix: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if getattr(self.engine, "surrogate", None) is None:
            return self.provenance.attach({"available": False, "reason": "No surrogate model artifact is loaded."}, "stress", source="model_fit")
        key = {
            "storm": self._storm_key(storm_params, model), "band": band or {}, "n": n, "method": method, "seed": seed,
            "thresholds": thresholds, "states": states, "fragility_lever": fragility_lever,
            "fragility_points": fragility_points, "fragility_n": fragility_n,
            "sobol_n": sobol_n, "matrix": matrix,
        }

        def build() -> dict[str, Any]:
            out = self.snow.stress(
                storm_params or None, band=band, n=n, method=method, seed=seed, model=model,
                thresholds=thresholds, states=states, fragility_lever=fragility_lever,
                fragility_points=fragility_points, fragility_n=fragility_n, sobol_n=sobol_n, matrix=matrix,
            )
            uncertainty = {
                "type": "sampling_and_model",
                "label": "Frequentist sampling statistics over the fitted surrogate's design box; Wilson intervals on exceedances, bootstrap on the GEV fit.",
                "n": out.get("n"), "sampler": out.get("method"), "seed": out.get("seed"),
                "sobol_base_n": (out.get("sobol") or {}).get("N"),
                "gev_bootstrap": (out.get("gev") or {}).get("bootstrap"),
                "surrogate_heldout_r2": out.get("model", {}).get("mean_heldout_r2"),
            }
            return self.provenance.attach({"available": True, **out}, "stress", source="model_fit", uncertainty=uncertainty)
        return self._cached("stress", key, build)

    def model_card(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.evaluation.model_card())
            return self.provenance.attach(payload, "model", source="model_fit")
        return self._cached("model", [], build)

    def structure(self, model: str | None = None) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.evaluation.structure(model=model))
            if isinstance(payload, dict) and "available" in payload and payload["available"] is False:
                return self.provenance.attach(payload, "surrogate", source="model_fit")
            return self.provenance.attach(payload, "surrogate", source="model_fit")
        return self._cached("structure", {"model": model or "default"}, build)

    # ---- impact: point simulation and reference places -------------------------
    def simulate(
        self,
        lat: float,
        lng: float,
        snowfall_cm: float | None = None,
        has_chains: bool = False,
        storm_params: dict[str, Any] | None = None,
        is_snowing: bool | None = None,
        audience: str = RESEARCH,
    ) -> dict[str, Any]:
        key = {
            "lat": round(float(lat), 5), "lng": round(float(lng), 5),
            "snowfall_cm": None if snowfall_cm is None else round(float(snowfall_cm), 2),
            "has_chains": bool(has_chains), "is_snowing": is_snowing,
            "storm": self._storm_key(storm_params, None),
        }

        def build() -> dict[str, Any]:
            out = self.impact.simulate(
                lat=lat, lng=lng, snowfall_cm=snowfall_cm, has_chains=has_chains,
                storm_params=storm_params or None, is_snowing=is_snowing,
            )
            out = _prune_hidden(out)
            unc = None
            if snowfall_cm is None and getattr(self.engine, "surrogate", None):
                u = self.snow.uncertainty(storm_params or None)
                unc = {
                    "type": "surrogate_fresh_snow",
                    "label": "The default depth came from the surrogate's fresh-snow prediction; the spread between the boosted-tree and neural-network candidates is shown.",
                    "candidate_spread_loading_snow_cm": (u.get("spread") or {}).get("loading_snow_cm"),
                    "surrogate_heldout_r2": u.get("surrogate_heldout_r2"),
                }
            return self.provenance.attach(out, "simulate", source="simulation", coverage={
                "point": [round(float(lat), 5), round(float(lng), 5)],
                "depth_source": "surrogate fresh-snow prediction" if snowfall_cm is None else "user what-if depth in the request",
            }, uncertainty=unc)
        full = self._cached("simulate", key, build)
        # Forecast as issued vs hypothetical what-if, judged against the cached
        # forecast's lying snow. The road graph is a simulation either way; the
        # flag tells a citizen whether they are looking at the forecast's own
        # depth or at a "what if there were this much snow" scenario.
        forecast_cm = self._forecast_lying_cm()
        what_if = bool(has_chains)
        if snowfall_cm is None:
            basis = "surrogate_fresh_snow"
        elif forecast_cm is not None and abs(float(snowfall_cm) - forecast_cm) <= 0.6 and not has_chains:
            basis = "forecast_depth"
        else:
            basis = "user_what_if"
            what_if = True
        if basis == "surrogate_fresh_snow":
            what_if = False
        return self._for_audience(full, audience, hypothetical=what_if, basis=basis)

    def _forecast_lying_cm(self) -> float | None:
        """Lying snow at Gulmarg town in the cached forecast snapshot (cm)."""
        try:
            f = self.engine.forecast_public() or {}
            if not f.get("available"):
                return None
            v = (f.get("current") or {}).get("snow_depth_m")
            if v is None:
                return None
            return round(float(v) * 100.0, 1)
        except Exception:
            return None

    def impact_places(
        self,
        storm_params: dict[str, Any] | None = None,
        lat: float | None = None,
        lng: float | None = None,
        has_chains: bool = False,
    ) -> dict[str, Any]:
        key = {"storm": self._storm_key(storm_params, None), "lat": lat, "lng": lng, "chains": bool(has_chains)}

        def build() -> dict[str, Any]:
            out = _prune_hidden(self.impact.places(storm_params or None, lat=lat, lng=lng, has_chains=has_chains))
            if out.get("available") is False:
                return self.provenance.attach(out, "impact", source="simulation")
            unc = self.snow.uncertainty(storm_params or None)
            return self.provenance.attach(out, "impact", source="simulation", uncertainty={
                "type": unc.get("type"), "label": unc.get("label"), "spread": unc.get("spread"),
                "surrogate_heldout_r2": unc.get("surrogate_heldout_r2"),
            })
        return self._cached("impact_places", key, build)

    # ---- scenario management -----------------------------------------------------
    def scenario_create(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            rec = self.scenarios.create(
                storm_params=body.get("storm_params"), name=body.get("name"),
                band=body.get("band"), n=int(body.get("n") or 800),
                seed=int(body.get("seed") if body.get("seed") is not None else 7), model=body.get("model"),
            )
        except LookupError as exc:
            return self.provenance.attach({"available": False, "reason": str(exc)}, "scenario", source="simulation")
        payload = {"available": True, **rec}
        unc = {
            "type": "sampling_and_model",
            "label": "Scenario outputs are deterministic given the spec; the stress ensemble carries its own sampling intervals.",
            "surrogate_heldout_r2": rec["outlook"]["model"].get("mean_heldout_r2"),
        }
        return self.provenance.attach(payload, "scenario", source="simulation", uncertainty=unc)

    def scenario_get(self, scenario_id: str) -> dict[str, Any] | None:
        rec = self.scenarios.get(scenario_id)
        if rec is None:
            return None
        return self.provenance.attach({"available": True, **rec}, "scenario", source="simulation")

    def scenario_list(self) -> dict[str, Any]:
        rows = self.scenarios.list()
        return self.provenance.attach({
            "scenarios": rows,
            "note": "Scenarios are held in this running instance only; post the same spec again to reproduce one.",
        }, "scenario", source="simulation")

    def scenario_compare(self, a: dict[str, Any] | str, b: dict[str, Any] | str) -> dict[str, Any]:
        out = self.scenarios.compare(a, b)
        unc = self.snow.uncertainty(None) if getattr(self.engine, "surrogate", None) else None
        uncertainty = None
        if unc:
            uncertainty = {
                "type": unc.get("type"),
                "label": "Model-form spread is reported on each side's own outlook; see /v1/outlook for candidate disagreement.",
                "surrogate_heldout_r2": unc.get("surrogate_heldout_r2"),
            }
        return self.provenance.attach(out, "scenario", source="simulation", uncertainty=uncertainty)

    # ---- convenience for the legacy `/surrogate` response -------------------------
    def surrogate_public(self, model: str | None = None) -> dict[str, Any]:
        return self.structure(model=model)
