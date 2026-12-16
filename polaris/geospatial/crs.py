"""Coordinate reference system handling.

pyproj is used when installed. The fallback is a local tangent-plane
approximation anchored at the region centroid, which is adequate for grids a
few hundred kilometres across and is explicitly recorded as a limitation in
the provenance ledger whenever it is used.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from polaris.utilities.geometry import meters_per_degree
from polaris.utilities.logging_setup import get_logger

log = get_logger("geospatial.crs")

try:  # pragma: no cover - environment dependent
    from pyproj import CRS, Transformer

    HAS_PYPROJ = True
except Exception:  # pragma: no cover
    CRS = None  # type: ignore[assignment]
    Transformer = None  # type: ignore[assignment]
    HAS_PYPROJ = False
    log.warning(
        "pyproj unavailable: falling back to a local tangent-plane approximation. "
        "Distances are approximate and this limitation is recorded in provenance."
    )

_TRANSFORMER_CACHE: dict[tuple[str, str], object] = {}


def describe_crs(crs: str) -> dict[str, str]:
    if not HAS_PYPROJ:
        return {"code": crs, "name": "unresolved (pyproj not installed)", "units": "unknown"}
    try:
        c = CRS.from_user_input(crs)
        unit = "unknown"
        if c.axis_info:
            unit = c.axis_info[0].unit_name
        return {
            "code": crs,
            "name": c.name,
            "units": unit,
            "type": "projected" if c.is_projected else "geographic",
        }
    except Exception as exc:
        return {"code": crs, "name": f"invalid ({exc})", "units": "unknown"}


def _get_transformer(src: str, dst: str):
    key = (src, dst)
    if key not in _TRANSFORMER_CACHE:
        _TRANSFORMER_CACHE[key] = Transformer.from_crs(src, dst, always_xy=True)
    return _TRANSFORMER_CACHE[key]


def transform_points(
    x: np.ndarray,
    y: np.ndarray,
    src_crs: str,
    dst_crs: str,
    anchor_lonlat: tuple[float, float] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Transform coordinate arrays between CRSs.

    ``anchor_lonlat`` is only consulted by the no-pyproj fallback, where it
    sets the tangent point of the local planar approximation.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if src_crs == dst_crs:
        return x, y

    if HAS_PYPROJ:
        tr = _get_transformer(src_crs, dst_crs)
        xo, yo = tr.transform(x, y)
        return np.asarray(xo, dtype=float), np.asarray(yo, dtype=float)

    if anchor_lonlat is None:
        raise ValueError("fallback CRS transform requires anchor_lonlat")
    lon0, lat0 = anchor_lonlat
    mx, my = meters_per_degree(lat0)
    geo_src = src_crs.upper().endswith("4326")
    geo_dst = dst_crs.upper().endswith("4326")
    if geo_src and not geo_dst:
        return (x - lon0) * mx, (y - lat0) * my
    if geo_dst and not geo_src:
        return x / mx + lon0, y / my + lat0
    return x, y


def reproject_bbox(
    bbox: Sequence[float],
    src_crs: str,
    dst_crs: str,
    anchor_lonlat: tuple[float, float] | None = None,
) -> tuple[float, float, float, float]:
    """Reproject a bbox by densifying its boundary, not just its corners."""
    w, s, e, n = bbox
    xs = np.concatenate([
        np.linspace(w, e, 25), np.linspace(w, e, 25),
        np.full(25, w), np.full(25, e),
    ])
    ys = np.concatenate([
        np.full(25, s), np.full(25, n),
        np.linspace(s, n, 25), np.linspace(s, n, 25),
    ])
    xo, yo = transform_points(xs, ys, src_crs, dst_crs, anchor_lonlat)
    return float(np.min(xo)), float(np.min(yo)), float(np.max(xo)), float(np.max(yo))
