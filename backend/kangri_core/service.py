"""KangriCore: composes the modules over the one GulmargEngine.

Every public method returns a complete response payload with its ``contract``
provenance block. ``main.py`` is a thin HTTP layer over this class, so the
citizen app and the lab are guaranteed to receive the same numbers, stamped the
same way, from the same code path.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import time
import uuid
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
        # The mapped settlements the valley outlook routes over (52 in the
        # bundled Gulmarg OSM bundle), not the road-graph node count.
        ref_path = self.artifacts_dir / "settlements.json"
        ref = None
        try:
            if ref_path.exists():
                ref = json.loads(ref_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            ref = None
        self._reference = ref
        coverage = {
            "area": area.get("name"),
            "admin": area.get("admin"),
            "bbox_lng_lat": area.get("bbox"),
            "reference_elevation_m": area.get("reference_elevation_m"),
            "mapped_settlements": len(ref.get("settlements") or []) if ref else None,
            "mapped_health_facilities": len(ref.get("health_facilities") or []) if ref else None,
            "mapped_nodes": len(getattr(engine, "node_coords", []) or []) or graph.get("nodes"),
            "mapped_road_edges": graph.get("drivable_edges"),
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

    # ---- cache + execution metadata ---------------------------------------------
    def _cached(self, kind: str, key_parts: Any, build: Any, *, mode: str | None = None) -> dict[str, Any]:
        """Serve a deterministic result with explicit execution metadata.

        On a miss the build runs now: ``execution.computed = True`` and the
        elapsed time is recorded. On a hit the cached payload is returned with
        ``execution.computed = False, cached = True`` and a new served time, so a
        client can always tell actual recomputation from a cache hit.
        """
        key = f"{kind}:{canonical_key(key_parts)}"
        hit, val = self.cache.get(key)
        if hit and isinstance(val, dict):
            out = copy.deepcopy(val)
            c = dict(out.get("contract") or {})
            c["cached"] = True
            ex = dict(c.get("execution") or {})
            ex.update({
                "cached": True,
                "computed": False,
                "status": "cached",
                "served_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            })
            if mode:
                ex["mode"] = mode
            c["execution"] = ex
            out["contract"] = c
            return out
        t0 = time.perf_counter()
        val = build()
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        if isinstance(val, dict) and "contract" in val:
            c = dict(val["contract"])
            ex = dict(c.get("execution") or {})
            ex.setdefault("execution_id", uuid.uuid4().hex)
            ex.update({
                "computed": True,
                "cached": False,
                "status": "ok",
                "inputs_key": hashlib.sha256(key.encode("utf-8")).hexdigest()[:12],
                "elapsed_ms": elapsed,
            })
            if mode:
                ex["mode"] = mode
            c["execution"] = ex
            val = {**val, "contract": c}
            self.cache.set(key, val)
        return val

    @staticmethod
    def _stamp_execution(payload: dict[str, Any], **updates: Any) -> dict[str, Any]:
        """Patch the contract's execution block after a non-cached result."""
        if not isinstance(payload, dict) or not isinstance(payload.get("contract"), dict):
            return payload
        c = dict(payload["contract"])
        ex = dict(c.get("execution") or {})
        ex.update(updates)
        c["execution"] = ex
        out = dict(payload)
        out["contract"] = c
        return out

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
    @staticmethod
    def _forecast_contract(f: dict[str, Any]) -> dict[str, Any]:
        """The contract's forecast block for the forecast actually served.

        The default block describes the bundled snapshot; when the live fetch
        succeeded (or the snapshot has gone stale) that would mislabel the
        numbers, so forecast-backed results carry the served forecast's facts."""
        status = ((f.get("data_status") or {}).get("forecast") or {}).get("status")
        return {"forecast": {
            "source": f.get("source"),
            "status": status,
            "provider": f.get("provider"),
            "label": f.get("label"),
            "fingerprint": f.get("fingerprint"),
            "is_stale": f.get("is_stale"),
            "period": f.get("period"),
            "retrieved_at_utc": f.get("retrieved_at_utc"),
        }}

    def forecast(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            f = self.weather.forecast()
            sl = f.get("snowline_m")
            source = f.get("source") or "snapshot"
            obs = f.get("observation") or {}
            return self.provenance.attach(f, "forecast", source="forecast", mode=f"forecast_{source}",
                                          extra=self._forecast_contract(f), coverage={
                "forecast_source": source,
                "live_fetched_at_utc": f.get("live_fetched_at_utc"),
                "live_error": f.get("live_error"),
                "observation_station": obs.get("station"),
                "observation_observed_at_utc": obs.get("observed_at_utc"),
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
            e = self.engine
            ver = e._osm_verification_summary() if hasattr(e, "_osm_verification_summary") else None
            responders = e.responders_public() if hasattr(e, "responders_public") else []
            hc = (ver or {}).get("hubs_checked") or {}
            checked = (ver or {}).get("checked_at_utc")
            note = (
                "Mapped OpenStreetMap health facilities and police posts. Every record is an OSM "
                "community record: a marker means OSM records a feature there, not that it is open, "
                "staffed or equipped."
            )
            if checked:
                note += (
                    f" Checked against live OSM on {checked}: {hc.get('present_in_osm')} of "
                    f"{hc.get('count')} records were found; {len(hc.get('missing_from_osm') or [])} were not."
                )
            note += (
                " Mapped responder records (Ski Patrol, fire stations) are listed separately in "
                "'responders'; they are not part of the routing model or the hospital ranking."
            )
            payload = _prune_hidden({
                "hubs": self.impact.hubs(),
                "responders": responders,
                "osm_verification": ver,
                "note": note,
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
            if payload.get("available") is not False:
                # Valley-wide outlook from the full road-network run for the
                # unmodified forecast (surrogate kept as a labelled comparison).
                try:
                    outlook = _prune_hidden(self.snow.outlook(None))
                except Exception as exc:  # noqa: BLE001 - point sims still stand if the outlook fails
                    outlook = {"available": False, "reason": f"Valley outlook failed: {type(exc).__name__}"}
                payload["outlook"] = outlook
                live = payload.get("source") == "live"
                payload["note"] = (
                    "The forecast as issued, with every Snow Lab lever at its default. Lying snow is "
                    + ("the live Open-Meteo forecast's modelled snow depth at Gulmarg town "
                       "(forecast model output, not measured); " if live else
                       "the cached forecast snapshot's modelled snow depth at Gulmarg town "
                       "(forecast model output, not measured); ")
                    + "routes and ETAs come from the road graph at that depth. The valley-wide "
                    "figures come from the full road-network model on the bundled forecast "
                    "baseline (the snapshot the surrogate was fitted to), with the surrogate "
                    "shown beside it as an emulator comparison."
                )
            unc = self.snow.uncertainty(None) if getattr(self.engine, "surrogate", None) else None
            uncertainty = None
            if unc:
                uncertainty = {
                    "type": unc["type"], "label": unc["label"],
                    "spread": unc["spread"], "surrogate_heldout_r2": unc["surrogate_heldout_r2"],
                }
            mode = "road_network_valley"
            if payload.get("outlook", {}).get("method") == "surrogate_fallback":
                mode = "surrogate_fallback_valley"
            return self.provenance.attach(
                payload, "situation", source="simulation", uncertainty=uncertainty,
                mode=mode, coverage={"outlook_method": (payload.get("outlook") or {}).get("method")},
                extra=self._forecast_contract({**(payload.get("forecast") or {}),
                                               "data_status": payload.get("data_status")}),
            )
        # Live-weather situations must not be pinned by the five-minute result
        # cache: key the cache on which forecast source the payload was built from.
        full = self._cached("situation", [], build)
        fc = full.get("forecast") or {}
        if fc.get("live_fetched_at_utc"):
            full["contract"] = {**(full.get("contract") or {}), "forecast_source": "live",
                                "live_fetched_at_utc": fc.get("live_fetched_at_utc")}
        return self._for_audience(full, audience, hypothetical=False, basis="forecast_as_issued")

    # ---- snow model: outlook / trace / stress ---------------------------------
    def outlook(
        self,
        storm_params: dict[str, Any] | None = None,
        model: str | None = None,
        has_chains: bool = False,
    ) -> dict[str, Any]:
        key = {**self._storm_key(storm_params, model), "chains": bool(has_chains)}

        def build() -> dict[str, Any]:
            out = _prune_hidden(self.snow.outlook(storm_params or None, model=model, has_chains=has_chains))
            if out.get("available") is False:
                return self.provenance.attach(
                    out, "outlook", source="simulation", mode="unavailable",
                    coverage={"outlook_method": "unavailable"},
                )
            unc = self.snow.uncertainty(storm_params or None) if getattr(self.engine, "surrogate", None) else {}
            comparison = out.get("comparison") or {}
            uncertainty = {
                "type": unc.get("type") or "road_network_and_model_form",
                "label": (
                    "Primary prediction is the full road-network run; the surrogate comparison and the "
                    "boosted-tree vs neural-network spread are model-form diagnostics, not a weather "
                    "confidence interval."
                ),
                "spread": unc.get("spread"),
                "surrogate_heldout_r2": unc.get("surrogate_heldout_r2"),
                "network_minus_surrogate": comparison.get("network_minus_surrogate"),
                "candidate_mean_heldout_r2": {
                    c.get("name"): c.get("mean_heldout_r2") for c in (out.get("candidates") or [])
                },
            }
            mode = "road_network_valley" if out.get("method") == "road_network" else "surrogate_fallback_valley"
            return self.provenance.attach(
                out, "outlook", source="simulation", uncertainty=uncertainty, mode=mode,
                coverage={
                    "outlook_method": out.get("method"),
                    "fallback_used": bool((out.get("fallback") or {}).get("used")),
                    "n_settlements": (out.get("prediction") or {}).get("n_settlements"),
                },
            )
        return self._cached("outlook", key, build)

    def trace(self, storm_params: dict[str, Any] | None = None, model: str | None = None) -> dict[str, Any]:
        if getattr(self.engine, "surrogate", None) is None:
            return self.provenance.attach({"available": False, "reason": "No surrogate model artifact is loaded."}, "surrogate", source="model_internals")
        key = self._storm_key(storm_params, model)

        def build() -> dict[str, Any]:
            out = _prune_hidden(self.snow.trace(storm_params or None, model=model))
            return self.provenance.attach({"available": True, **out}, "surrogate", source="model_internals", mode="surrogate_trace")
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
            return self.provenance.attach(
                {"available": True, **out}, "stress", source="model_fit", uncertainty=uncertainty,
                mode="surrogate_stress_recomputed",
            )
        return self._cached("stress", key, build)

    def model_card(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.evaluation.model_card())
            return self.provenance.attach(payload, "model", source="model_fit", mode="model_card")
        return self._cached("model", [], build)

    def structure(self, model: str | None = None) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            payload = _prune_hidden(self.evaluation.structure(model=model))
            return self.provenance.attach(payload, "surrogate", source="model_fit", mode="surrogate_structure")
        return self._cached("structure", {"model": model or "default"}, build)

    # ---- validation report ---------------------------------------------------
    def validation(self) -> dict[str, Any]:
        """Cross-validation / baseline / uncertainty report (baked artifact).

        The report is built by ``backend/build_validation.py`` (5-fold CV over the
        131 design runs, seed 7) and read here, so the endpoint is instant and
        deterministic. It is not recomputed per request; the contract's execution
        block says so.
        """
        def build() -> dict[str, Any]:
            p = self.artifacts_dir / "validation_report.json"
            if not p.exists():
                return self.provenance.attach({
                    "available": False,
                    "reason": (
                        "validation_report.json is not bundled with this backend; "
                        "run backend/build_validation.py against the cached design table."
                    ),
                }, "validation", source="model_fit", mode="validation_report_missing")
            report = _prune_hidden(json.loads(p.read_text(encoding="utf-8")))
            report.setdefault("available", True)
            head = report.get("headline") or {}
            return self.provenance.attach(
                report, "validation", source="model_fit", mode="validation_report_baked",
                uncertainty={
                    "type": "cross_validation",
                    "label": (report.get("method") or {}).get("note"),
                    "best_model": head.get("best_model"),
                    "mean_mae_best": head.get("mean_mae_boosted"),
                    "independent_observations": bool(head.get("independent_observations")),
                },
                coverage={
                    "observational_validation": False,
                    "n_rows": (report.get("dataset") or {}).get("n_rows"),
                    "n_folds": (report.get("method") or {}).get("n_folds"),
                },
            )
        return self._cached("validation", [], build, mode="validation_report_baked")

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
        destination: str | None = "care",
    ) -> dict[str, Any]:
        dest_req = "care" if destination in (None, "", "care") else str(destination)
        key = {
            "lat": round(float(lat), 5), "lng": round(float(lng), 5),
            "snowfall_cm": None if snowfall_cm is None else round(float(snowfall_cm), 2),
            "has_chains": bool(has_chains), "is_snowing": is_snowing,
            "storm": self._storm_key(storm_params, None),
            "destination": dest_req,
        }

        def build() -> dict[str, Any]:
            # Valley context always comes from the full road-network outlook for
            # the levers (or the unmodified forecast); the surrogate is carried
            # beside it as a labelled comparison.
            outlook = _prune_hidden(self.snow.outlook(storm_params or None, has_chains=has_chains))
            net_ok = outlook.get("method") == "road_network"
            if snowfall_cm is None:
                if outlook.get("available") is False:
                    raise LookupError(outlook.get("reason") or "No fresh-snow outlook is available.")
                depth = float(outlook["prediction"]["loading_snow_cm"])
                depth_source = (
                    "full road-network outlook fresh snow" if net_ok
                    else "surrogate fallback fresh snow"
                )
            else:
                depth = float(snowfall_cm)
                depth_source = "user what-if depth in the request"
            out = self.impact.simulate(
                lat=lat, lng=lng, snowfall_cm=depth, has_chains=has_chains,
                storm_params=storm_params or None, is_snowing=is_snowing,
                destination=dest_req,
            )
            out = _prune_hidden(out)
            out["valley_context"] = outlook
            out["depth_source"] = depth_source
            unc = None
            if snowfall_cm is None and getattr(self.engine, "surrogate", None):
                u = self.snow.uncertainty(storm_params or None)
                unc = {
                    "type": "road_network_fresh_snow" if net_ok else "surrogate_fresh_snow",
                    "label": (
                        "Fresh snow is the full road-network valley outlook's heaviest-24 h load; "
                        "the surrogate comparison and boosted-tree vs neural-network spread are "
                        "model-form diagnostics, not a weather confidence interval."
                        if net_ok else
                        "Full road-network run unavailable: fresh snow is the surrogate's estimate; "
                        "the candidate spread is model-form uncertainty, not a weather confidence interval."
                    ),
                    "candidate_spread_loading_snow_cm": (u.get("spread") or {}).get("loading_snow_cm"),
                    "surrogate_heldout_r2": u.get("surrogate_heldout_r2"),
                }
            mode = (
                ("road_network_point" if net_ok else "surrogate_fallback_point")
                if snowfall_cm is None else "road_network_point_what_if_depth"
            )
            return self.provenance.attach(out, "simulate", source="simulation", coverage={
                "point": [round(float(lat), 5), round(float(lng), 5)],
                "depth_source": depth_source,
                "outlook_method": outlook.get("method"),
                "destination": dest_req,
            }, uncertainty=unc, mode=mode)
        try:
            full = self._cached("simulate", key, build)
        except LookupError as exc:
            return self.provenance.attach(
                {"available": False, "reason": str(exc)}, "simulate", source="simulation", mode="unavailable",
            )
        # Forecast as issued vs hypothetical what-if, judged against the cached
        # forecast's lying snow. The road graph is a simulation either way; the
        # flag tells a citizen whether they are looking at the forecast's own
        # depth or at a "what if there were this much snow" scenario.
        forecast_cm = self._forecast_lying_cm()
        what_if = bool(has_chains)
        if snowfall_cm is None:
            basis = "road_network_fresh_snow" if full.get("depth_source", "").startswith("full road-network") else "surrogate_fresh_snow"
        elif forecast_cm is not None and abs(float(snowfall_cm) - forecast_cm) <= 0.6 and not has_chains:
            basis = "forecast_depth"
        else:
            basis = "user_what_if"
            what_if = True
        if basis in ("road_network_fresh_snow", "surrogate_fresh_snow"):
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
                return self.provenance.attach(out, "impact", source="simulation", mode="unavailable")
            unc = self.snow.uncertainty(storm_params or None) if getattr(self.engine, "surrogate", None) else {}
            net_ok = out.get("method") == "road_network"
            return self.provenance.attach(
                out, "impact", source="simulation",
                mode="road_network_impact_places" if net_ok else "surrogate_fallback_impact_places",
                coverage={"depth_source": out.get("depth_source"), "fallback_used": bool((out.get("fallback") or {}).get("used"))},
                uncertainty={
                    "type": unc.get("type"),
                    "label": (
                        "Place routes use the road graph at the designed storm's full-network fresh snow; "
                        "the surrogate comparison is model-form diagnostics, not a weather confidence interval."
                        if net_ok else
                        "Full road-network run unavailable: depth uses the labelled surrogate fallback."
                    ),
                    "spread": unc.get("spread"),
                    "surrogate_heldout_r2": unc.get("surrogate_heldout_r2"),
                },
            )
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
            return self.provenance.attach({"available": False, "reason": str(exc)}, "scenario", source="simulation", mode="scenario_record_failed")
        payload = {"available": True, **rec, "persistence": rec.get("persistence")}
        unc = {
            "type": "sampling_and_model",
            "label": "Scenario outputs are deterministic given the spec; the stress ensemble carries its own sampling intervals.",
            "surrogate_heldout_r2": rec["outlook"]["model"].get("mean_heldout_r2"),
        }
        out = self.provenance.attach(payload, "scenario", source="simulation", uncertainty=unc, mode="scenario_record")
        return self._stamp_execution(out, inputs_key=rec["id"], computed=True, cached=False, status="ok")

    def scenario_get(self, scenario_id: str) -> dict[str, Any] | None:
        rec = self.scenarios.get(scenario_id)
        if rec is None:
            return None
        persistence = rec.get("persistence") or self.scenarios.persistence()
        recomputed = persistence.get("retrieval") == "recomputed_from_id"
        out = self.provenance.attach(
            {"available": True, **rec, "persistence": persistence}, "scenario", source="simulation",
            mode="scenario_read",
        )
        return self._stamp_execution(
            out, inputs_key=scenario_id, computed=bool(recomputed), cached=False,
            status=str(persistence.get("retrieval") or "read"),
            retrieval=persistence.get("retrieval"),
        )

    def scenario_list(self) -> dict[str, Any]:
        rows = self.scenarios.list()
        persistence = self.scenarios.persistence()
        note = (
            "Scenarios are stored in the configured durable key/value store and survive cold starts."
            if persistence["durable"] else
            "Scenarios listed here are held by this running instance. Records created in another instance "
            "(or before a cold start) are not listed, but GET /v1/scenarios/{id} can rebuild one from the "
            "canonical spec encoded in its id (labelled recomputed_from_id)."
        )
        out = self.provenance.attach({
            "scenarios": rows, "persistence": persistence, "note": note,
        }, "scenario", source="simulation", mode="scenario_list")
        return self._stamp_execution(out, computed=True, cached=False, status="ok")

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
        out = self.provenance.attach(out, "scenario", source="simulation", uncertainty=uncertainty, mode="scenario_compare")
        return self._stamp_execution(out, computed=True, cached=False, status="ok")

    # ---- convenience for the legacy `/surrogate` response -------------------------
    def surrogate_public(self, model: str | None = None) -> dict[str, Any]:
        return self.structure(model=model)
