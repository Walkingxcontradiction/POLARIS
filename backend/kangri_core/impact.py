"""Impact engine module: road-network accessibility and geographical outcomes."""
from __future__ import annotations

from typing import Any

from engine import SITUATION_PLACES


def _care_name(res: dict[str, Any]) -> str | None:
    """Name of the recommended care option, whichever shape the engine used."""
    rc = res.get("recommended_care")
    if isinstance(rc, dict):
        return rc.get("name") or (rc.get("hub") or {}).get("name")
    if isinstance(rc, str):
        return rc
    cc = res.get("care_choice")
    if isinstance(cc, dict):
        return cc.get("name") or (cc.get("hub") or {}).get("name")
    return None


class ImpactService:
    """Accessibility and service reach for points and reference places.

    The citizen app asks for one point at a chosen depth; the lab asks what a
    designed storm does to every reference place. Both land in the same
    ``engine.simulate`` road-graph run.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def simulate(
        self,
        lat: float,
        lng: float,
        snowfall_cm: float | None = None,
        has_chains: bool = False,
        storm_params: dict[str, Any] | None = None,
        is_snowing: bool | None = None,
    ) -> dict[str, Any]:
        return self.engine.simulate(
            lat=lat, lng=lng, snowfall_cm=snowfall_cm, has_chains=has_chains,
            storm_params=storm_params or None, is_snowing=is_snowing,
        )

    def situation(self) -> dict[str, Any]:
        return self.engine.situation_public()

    def hubs(self) -> list[dict[str, Any]]:
        return self.engine.hubs_public()

    def meta(self) -> dict[str, Any]:
        return self.engine.meta_public()

    def places(
        self,
        storm_params: dict[str, Any] | None = None,
        lat: float | None = None,
        lng: float | None = None,
        has_chains: bool = False,
    ) -> dict[str, Any]:
        """Geographical impact of a designed storm on each reference place.

        The storm's fresh snow is read from the snow model (selected candidate)
        and used as the lying-snow depth for every place, so the result is the
        road graph's answer to "the storm the lab just designed", not a
        per-place forecast.
        """
        surro = self.engine.surrogate_predict(storm_params or None)
        if surro is None:
            return {"available": False, "reason": "No surrogate model artifact is loaded."}
        pred = surro["prediction"]
        depth_cm = round(max(0.0, float(pred.get("loading_snow_cm", 0.0))), 1)
        snowing = depth_cm > 0.0
        points: list[dict[str, Any]] = [dict(p) for p in SITUATION_PLACES]
        if lat is not None and lng is not None:
            points.append({
                "id": "custom", "name": "Selected point",
                "note": f"{float(lat):.4f}, {float(lng):.4f}", "lat": float(lat), "lng": float(lng),
            })
        out_places: list[dict[str, Any]] = []
        for p in points:
            try:
                res = self.engine.simulate(
                    lat=float(p["lat"]), lng=float(p["lng"]), snowfall_cm=depth_cm,
                    has_chains=has_chains, is_snowing=snowing,
                )
            except ValueError as exc:
                out_places.append({**p, "error": str(exc)})
                continue
            ci = res.get("citizen_impact") or {}
            out_places.append({
                "id": p["id"], "name": p["name"], "note": p["note"],
                "lat": p["lat"], "lng": p["lng"],
                "snow_eta_min": res.get("snow_eta_min"),
                "delay_min": res.get("delay_min"),
                "delay_multiplier": res.get("delay_multiplier"),
                "eta_mode": res.get("eta_mode"),
                "vehicle_accessible": res.get("vehicle_accessible"),
                "risk_level": ci.get("risk_level"),
                "road_status": ci.get("road_status"),
                "elevation_m": ci.get("elevation_m"),
                "nearest_hub": (res.get("nearest_hub") or {}).get("name") if isinstance(res.get("nearest_hub"), dict) else res.get("nearest_hub"),
                "recommended_care": _care_name(res),
                "off_road_rescue": res.get("off_road_rescue"),
            })
        return {
            "available": True,
            "depth_cm": depth_cm,
            "is_snowing": snowing,
            "has_chains": bool(has_chains),
            "storm_params": surro.get("params"),
            "surrogate_prediction": pred,
            "places": out_places,
            "note": (
                "Each place is a point simulation on the road graph at the storm's predicted fresh snow "
                "as lying snow, chains off unless set. It is not a per-place forecast."
            ),
        }
