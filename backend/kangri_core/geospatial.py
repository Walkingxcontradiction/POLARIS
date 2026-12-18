"""Geospatial engine module: terrain elevation, slope and the DEM grid."""
from __future__ import annotations

from typing import Any


class GeospatialService:
    """Terrain lookups and the downsampled Copernicus DEM grid.

    Terrain is static elevation, not snow. Snow depth always comes from the
    snow model; nothing here invents a snow value from elevation alone.
    """

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def terrain_grid(self) -> dict[str, Any]:
        return self.engine.terrain_grid_public() or {"available": False}

    def point(self, lat: float, lng: float) -> dict[str, Any]:
        terr = self.engine.point_terrain(lng, lat)
        tmeta = (getattr(self.engine, "meta", {}) or {}).get("terrain") or {}
        out: dict[str, Any] = {
            "lat": round(float(lat), 6),
            "lng": round(float(lng), 6),
            "elevation_m": terr.get("elevation_m"),
            "slope_deg": terr.get("slope_deg"),
            "elevation_source": tmeta.get("source"),
            "slope_method": tmeta.get("slope_method"),
        }
        # Elevation relative to the forecast snowline, when the forecast has one.
        f = self.engine.forecast_public() or {}
        sl = f.get("snowline_m")
        if elev_ok(out.get("elevation_m")) and elev_ok(sl):
            out["forecast_snowline_m"] = sl
            out["above_forecast_snowline_m"] = round(float(out["elevation_m"]) - float(sl), 0)
            out["snowline_basis"] = f.get("snowline_basis")
        return out

    def coverage(self) -> dict[str, Any]:
        area = getattr(self.engine, "area", {}) or {}
        return {
            "area": area.get("name"),
            "bbox": area.get("bbox"),
            "dem": ((getattr(self.engine, "meta", {}) or {}).get("terrain") or {}).get("source"),
        }


def elev_ok(v: Any) -> bool:
    try:
        return v is not None and float(v) == float(v)
    except (TypeError, ValueError):
        return False
