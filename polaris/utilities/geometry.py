"""Lightweight geometry helpers with no hard GeoPandas dependency.

The heavy vector work lives in :mod:`polaris.geospatial`, which uses GeoPandas
when available. These helpers are pure NumPy so that the simulation,
optimisation and evaluation layers stay importable in a minimal environment.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

EARTH_RADIUS_KM = 6371.0088


def bbox_to_polygon_coords(
    bbox: Sequence[float], close: bool = True
) -> list[tuple[float, float]]:
    w, s, e, n = bbox
    ring = [(w, s), (e, s), (e, n), (w, n)]
    if close:
        ring.append((w, s))
    return ring


def haversine_km(
    lon1: float | np.ndarray,
    lat1: float | np.ndarray,
    lon2: float | np.ndarray,
    lat2: float | np.ndarray,
) -> float | np.ndarray:
    """Great-circle distance. Vectorised over any broadcastable inputs."""
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def bbox_area_km2(bbox: Sequence[float]) -> float:
    """Spherical area of a lon/lat bounding box."""
    w, s, e, n = bbox
    lat1, lat2 = math.radians(s), math.radians(n)
    dlon = math.radians(e - w)
    return abs(EARTH_RADIUS_KM**2 * dlon * (math.sin(lat2) - math.sin(lat1)))


def utm_epsg_for_lonlat(lon: float, lat: float) -> str:
    """EPSG code of the UTM zone containing a point. Used as a CRS fallback."""
    zone = int((lon + 180.0) // 6.0) + 1
    zone = min(max(zone, 1), 60)
    base = 32600 if lat >= 0 else 32700
    return f"EPSG:{base + zone}"


def meters_per_degree(lat: float) -> tuple[float, float]:
    """Local metres per degree of longitude and latitude at a given latitude."""
    lat_r = math.radians(lat)
    m_per_deg_lat = (
        111132.92 - 559.82 * math.cos(2 * lat_r)
        + 1.175 * math.cos(4 * lat_r) - 0.0023 * math.cos(6 * lat_r)
    )
    m_per_deg_lon = (
        111412.84 * math.cos(lat_r) - 93.5 * math.cos(3 * lat_r)
        + 0.118 * math.cos(5 * lat_r)
    )
    return m_per_deg_lon, m_per_deg_lat


def normalise_unit(a: np.ndarray, robust: bool = True) -> np.ndarray:
    """Scale to [0, 1]. Robust mode clips to the 2nd and 98th percentiles.

    A constant array maps to zeros rather than NaN, so that downstream
    weighted indices stay defined when a variable carries no information.
    """
    a = np.asarray(a, dtype=float)
    finite = a[np.isfinite(a)]
    if finite.size == 0:
        return np.zeros_like(a)
    if robust:
        lo, hi = np.percentile(finite, [2, 98])
    else:
        lo, hi = float(finite.min()), float(finite.max())
    if not np.isfinite(hi - lo) or abs(hi - lo) < 1e-12:
        return np.zeros_like(a)
    out = (a - lo) / (hi - lo)
    return np.clip(np.nan_to_num(out, nan=0.0), 0.0, 1.0)


def gini(x: np.ndarray) -> float:
    """Gini coefficient of a non-negative array. 0 is perfectly equal."""
    x = np.asarray(x, dtype=float).ravel()
    x = x[np.isfinite(x)]
    if x.size == 0:
        return float("nan")
    if np.any(x < 0):
        x = x - x.min()
    total = x.sum()
    if total <= 0:
        return 0.0
    xs = np.sort(x)
    n = xs.size
    idx = np.arange(1, n + 1)
    return float((2.0 * np.sum(idx * xs) / (n * total)) - (n + 1.0) / n)
