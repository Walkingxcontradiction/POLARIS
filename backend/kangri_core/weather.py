"""Weather pipeline module: the cached forecast snapshot and its freshness."""
from __future__ import annotations

import datetime as dt
from typing import Any


class WeatherService:
    """Exposes the cached Open-Meteo forecast exactly as bundled in artifacts/.

    Nothing here predicts weather: the module reports the external forecast
    product, its fingerprint, whether it is stale and where the snowline sits.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def forecast(self) -> dict[str, Any]:
        payload = self.engine.forecast_public() or {"available": False}
        return payload

    def snapshot_facts(self) -> dict[str, Any]:
        m = getattr(self.engine, "meta", {}) or {}
        f = m.get("forecast") or {}
        return {
            "provider": f.get("provider"),
            "label": f.get("label"),
            "fingerprint": f.get("fingerprint"),
            "is_stale": f.get("is_stale"),
            "period": f.get("period"),
            "requested_elevation_m": f.get("requested_elevation_m"),
        }

    def freshness(self) -> dict[str, Any]:
        f = self.forecast()
        cur = f.get("current") or {}
        return {
            "available": bool(f.get("available")),
            "is_stale": (self.snapshot_facts() or {}).get("is_stale"),
            "current_time": cur.get("time"),
            "snowfall_cm": cur.get("snowfall_cm"),
            "snow_depth_m": cur.get("snow_depth_m"),
            "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }

    def snowline(self) -> dict[str, Any] | None:
        f = self.forecast()
        if not isinstance(f, dict) or f.get("snowline_m") is None:
            return None
        return {"snowline_m": f.get("snowline_m"), "basis": f.get("snowline_basis")}
