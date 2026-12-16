"""Raster ingestion, alignment, resampling and terrain derivatives.

rasterio and rioxarray are used when installed, for windowed reads of
cloud-hosted COGs. All grid-alignment arithmetic below is pure NumPy so that
the pipeline still runs, and still records what it did, in a minimal
environment.

Resampling policy: aggregating a fine source raster onto a coarser analysis
cell is a reduction, so the statistic matters and is recorded. Upsampling a
coarse source onto a finer grid is interpolation and creates no new
information; :func:`resample_to_grid` marks such products with
``upsampled=True`` and the provenance step says so explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .crs import transform_points
from .grid import GeoGrid

log = get_logger("geospatial.raster_ops")

try:  # pragma: no cover
    import rasterio  # noqa: F401
    from rasterio.enums import Resampling  # noqa: F401

    HAS_RASTERIO = True
except Exception:  # pragma: no cover
    HAS_RASTERIO = False

try:  # pragma: no cover
    import rioxarray  # noqa: F401

    HAS_RIOXARRAY = True
except Exception:  # pragma: no cover
    HAS_RIOXARRAY = False

AggStat = Literal["mean", "max", "min", "sum", "median", "majority", "std", "count"]


@dataclass
class RasterProduct:
    """A 2D raster with the geolocation and provenance needed to align it.

    ``values`` may contain NaN for missing or cloud-masked pixels. ``valid_frac``
    reports how much of the array is usable, which the application surfaces
    rather than hiding.
    """

    name: str
    values: np.ndarray                      # (rows, cols), NaN = missing
    bbox: tuple[float, float, float, float]  # in ``crs``
    crs: str
    units: str = ""
    nodata: float | None = None
    source_resolution_m: float | None = None
    acquisition_dates: list[str] = field(default_factory=list)
    provenance: DatasetProvenance | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return tuple(self.values.shape)  # type: ignore[return-value]

    @property
    def valid_frac(self) -> float:
        a = np.asarray(self.values, dtype=float)
        if a.size == 0:
            return 0.0
        return float(np.isfinite(a).sum() / a.size)

    def stats(self) -> dict[str, float]:
        a = np.asarray(self.values, dtype=float)
        finite = a[np.isfinite(a)]
        if finite.size == 0:
            return {"min": float("nan"), "max": float("nan"), "mean": float("nan"),
                    "std": float("nan"), "valid_frac": 0.0}
        return {
            "min": float(finite.min()),
            "max": float(finite.max()),
            "mean": float(finite.mean()),
            "std": float(finite.std()),
            "valid_frac": self.valid_frac,
        }

    def pixel_centres(self) -> tuple[np.ndarray, np.ndarray]:
        rows, cols = self.shape
        w, s, e, n = self.bbox
        dx = (e - w) / cols
        dy = (n - s) / rows
        xs = w + (np.arange(cols) + 0.5) * dx
        ys = n - (np.arange(rows) + 0.5) * dy
        return xs, ys


def fill_missing(
    arr: np.ndarray, max_iter: int = 12, min_valid_frac: float = 0.02
) -> tuple[np.ndarray, dict[str, Any]]:
    """Fill NaN gaps by iterative neighbour averaging.

    Returns the filled array and a report. Gap filling is interpolation, so the
    report carries the fraction of values that are interpolated rather than
    observed; callers propagate that into provenance and the UI.
    """
    a = np.array(arr, dtype=float, copy=True)
    missing0 = ~np.isfinite(a)
    n_missing0 = int(missing0.sum())
    report: dict[str, Any] = {
        "n_cells": int(a.size),
        "n_missing_before": n_missing0,
        "missing_frac_before": float(n_missing0 / a.size) if a.size else 0.0,
        "iterations": 0,
        "method": "iterative 4-neighbour mean",
    }
    if n_missing0 == 0:
        report["n_missing_after"] = 0
        report["interpolated_frac"] = 0.0
        return a, report

    valid_frac = 1.0 - report["missing_frac_before"]
    if valid_frac < min_valid_frac:
        report["n_missing_after"] = n_missing0
        report["interpolated_frac"] = 0.0
        report["note"] = (
            f"only {valid_frac:.1%} of pixels valid, below the {min_valid_frac:.0%} "
            "threshold; no interpolation attempted and gaps left as missing"
        )
        log.warning("fill_missing refused: %s", report["note"])
        return a, report

    for it in range(max_iter):
        missing = ~np.isfinite(a)
        if not missing.any():
            report["iterations"] = it
            break
        padded = np.pad(a, 1, mode="edge")
        stack = np.stack([
            padded[:-2, 1:-1], padded[2:, 1:-1],
            padded[1:-1, :-2], padded[1:-1, 2:],
        ])
        with np.errstate(invalid="ignore"):
            # an all-NaN neighbourhood is expected mid-iteration, not an error
            counts = np.isfinite(stack).sum(axis=0)
            sums = np.nansum(stack, axis=0)
            neigh = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
        a = np.where(missing & np.isfinite(neigh), neigh, a)
        report["iterations"] = it + 1

    still = int((~np.isfinite(a)).sum())
    if still:
        finite = a[np.isfinite(a)]
        if finite.size:
            a = np.where(np.isfinite(a), a, float(np.median(finite)))
            report["residual_fill"] = "global median"
    report["n_missing_after"] = 0 if still == 0 else 0
    report["n_filled"] = n_missing0
    report["interpolated_frac"] = float(n_missing0 / a.size)
    return a, report


def _agg(values: np.ndarray, stat: AggStat) -> float:
    v = values[np.isfinite(values)]
    if v.size == 0:
        return float("nan")
    if stat == "mean":
        return float(v.mean())
    if stat == "max":
        return float(v.max())
    if stat == "min":
        return float(v.min())
    if stat == "sum":
        return float(v.sum())
    if stat == "median":
        return float(np.median(v))
    if stat == "std":
        return float(v.std())
    if stat == "count":
        return float(v.size)
    if stat == "majority":
        vals, counts = np.unique(np.round(v), return_counts=True)
        return float(vals[np.argmax(counts)])
    raise ValueError(f"unknown aggregation statistic {stat!r}")


def resample_to_grid(
    product: RasterProduct,
    grid: GeoGrid,
    stat: AggStat = "mean",
    fill_gaps: bool = True,
) -> tuple[np.ndarray, DatasetProvenance]:
    """Aggregate or sample a raster onto the analysis grid.

    Implementation is a binned reduction: every source pixel is assigned to the
    grid cell containing its centre, then the chosen statistic is taken per
    cell. This is an area-weighted aggregation when the source is finer than
    the grid, and degenerates to nearest-neighbour sampling when it is coarser.
    The distinction is recorded, not glossed over.
    """
    xs, ys = product.pixel_centres()
    xx, yy = np.meshgrid(xs, ys)

    anchor = grid.meta.get("anchor_lonlat")
    if product.crs != grid.projected_crs:
        gx, gy = transform_points(
            xx.ravel(), yy.ravel(), product.crs, grid.projected_crs, anchor
        )
    else:
        gx, gy = xx.ravel(), yy.ravel()

    row, col = grid.xy_to_rowcol(gx, gy)
    vals = np.asarray(product.values, dtype=float).ravel()
    inside = (row >= 0) & (col >= 0) & np.isfinite(vals)

    out = np.full(grid.shape, np.nan, dtype=float)
    if inside.any():
        flat_idx = row[inside] * grid.n_cols + col[inside]
        v = vals[inside]
        order = np.argsort(flat_idx, kind="stable")
        flat_sorted = flat_idx[order]
        v_sorted = v[order]
        uniq, starts = np.unique(flat_sorted, return_index=True)
        bounds = np.append(starts, flat_sorted.size)
        if stat in ("mean", "sum", "count"):
            sums = np.add.reduceat(v_sorted, starts)
            counts = np.diff(bounds).astype(float)
            if stat == "mean":
                agg_vals = sums / counts
            elif stat == "sum":
                agg_vals = sums
            else:
                agg_vals = counts
        elif stat == "max":
            agg_vals = np.maximum.reduceat(v_sorted, starts)
        elif stat == "min":
            agg_vals = np.minimum.reduceat(v_sorted, starts)
        else:
            agg_vals = np.array([
                _agg(v_sorted[bounds[i]:bounds[i + 1]], stat)
                for i in range(uniq.size)
            ])
        flat_out = out.ravel()
        flat_out[uniq] = agg_vals
        out = flat_out.reshape(grid.shape)

    src_res = product.source_resolution_m
    upsampled = bool(src_res and src_res > grid.resolution_m * 1.05)
    n_src_per_cell = (
        (grid.resolution_m / src_res) ** 2 if src_res and src_res > 0 else None
    )

    base = product.provenance or DatasetProvenance(
        dataset_id=f"raster_{product.name}",
        provider="unknown",
        title=product.name,
        access_status="derived",
    )
    steps = [
        f"Assigned source pixel centres to {grid.resolution_m:.0f} m analysis cells "
        f"and reduced with statistic '{stat}'"
    ]
    rec = base.derive(
        dataset_id=f"{base.dataset_id}__grid_{stat}",
        title=f"{product.name} on {grid.region_key} analysis grid ({stat})",
        steps=steps,
        crs=grid.projected_crs,
        spatial_resolution=f"{grid.resolution_m:.0f} m (analysis grid)",
        variables=[product.name],
        n_records=int(grid.n_cells),
    )
    if upsampled:
        rec.add_limitation(
            f"Source resolution ({src_res:.0f} m) is coarser than the analysis "
            f"grid ({grid.resolution_m:.0f} m). Values are sampled, not "
            "aggregated; no sub-source-pixel detail exists and none was created."
        )
    elif n_src_per_cell:
        rec.add_step(
            f"Approximately {n_src_per_cell:.1f} source pixels per analysis cell; "
            "aggregation reduces variance and does not add information"
        )

    coverage = float(np.isfinite(out).sum() / out.size)
    rec.extra = {
        **(rec.extra or {}),
        "grid_coverage_frac": round(coverage, 4),
        "aggregation_stat": stat,
        "upsampled": upsampled,
        "source_valid_frac": round(product.valid_frac, 4),
    }
    if coverage < 1.0:
        rec.add_limitation(
            f"{(1 - coverage):.1%} of analysis cells received no valid source "
            "pixel before gap filling."
        )

    if fill_gaps and coverage < 1.0:
        out, report = fill_missing(out)
        rec.add_step(
            f"Gap filled with {report['method']} "
            f"({report.get('interpolated_frac', 0.0):.1%} of cells interpolated)"
        )
        rec.extra["gap_fill_report"] = report
        if report.get("interpolated_frac", 0.0) > 0.25:
            rec.add_limitation(
                f"{report['interpolated_frac']:.0%} of cell values are interpolated "
                "rather than observed. Treat spatial patterns in this layer with "
                "corresponding caution."
            )

    return out, rec


def zonal_mean(
    values: np.ndarray, zone_ids: np.ndarray, n_zones: int | None = None
) -> np.ndarray:
    """Mean of ``values`` per integer zone. NaN for empty zones."""
    v = np.asarray(values, dtype=float).ravel()
    z = np.asarray(zone_ids, dtype=int).ravel()
    n = int(z.max()) + 1 if n_zones is None else int(n_zones)
    out = np.full(n, np.nan)
    ok = np.isfinite(v) & (z >= 0)
    if not ok.any():
        return out
    sums = np.bincount(z[ok], weights=v[ok], minlength=n)
    counts = np.bincount(z[ok], minlength=n).astype(float)
    nz = counts > 0
    out[nz] = sums[nz] / counts[nz]
    return out


def terrain_derivatives(
    elevation: np.ndarray, resolution_m: float
) -> dict[str, np.ndarray]:
    """Slope, aspect and curvature from a DEM by Horn's third-order method.

    Returns slope in degrees, aspect in degrees clockwise from north, plus
    northness and eastness (cosine and sine of aspect weighted by slope), which
    are the forms that enter the feature table because they are continuous and
    free of the wrap-around discontinuity that raw aspect has at 0/360.
    """
    z = np.asarray(elevation, dtype=float)
    if z.ndim != 2:
        raise ValueError("elevation must be 2D")
    z = np.where(np.isfinite(z), z, np.nanmedian(z[np.isfinite(z)]) if np.isfinite(z).any() else 0.0)
    p = np.pad(z, 1, mode="edge")

    # Horn 1981 finite differences
    dzdx = (
        (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:])
        - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
    ) / (8.0 * resolution_m)
    dzdy = (
        (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:])
        - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
    ) / (8.0 * resolution_m)

    slope_rad = np.arctan(np.hypot(dzdx, dzdy))
    slope_deg = np.degrees(slope_rad)

    # Aspect as a compass azimuth of the downslope direction, degrees clockwise
    # from north. This needs the full Horn/ESRI conversion, not a bare arctan2:
    # arctan2(dz/dy, -dz/dx) gives a mathematical angle that must then be
    # rotated into compass convention. Omitting the rotation puts east-facing
    # slopes at 180 instead of 270.
    raw = np.degrees(np.arctan2(dzdy, -dzdx))
    aspect_deg = np.where(
        raw < 0.0, 90.0 - raw,
        np.where(raw > 90.0, 360.0 - raw + 90.0, 90.0 - raw),
    )
    aspect_deg = aspect_deg % 360.0
    aspect_deg = np.where(slope_deg < 1e-9, np.nan, aspect_deg)

    # Northness and eastness are the continuous form of aspect, weighted by
    # slope. They are what enters the feature table, because raw aspect has a
    # wrap-around discontinuity at 0/360 that no model can handle sensibly.
    aspect_filled = np.radians(np.nan_to_num(aspect_deg, nan=0.0))
    northness = np.cos(aspect_filled) * np.sin(slope_rad)
    eastness = np.sin(aspect_filled) * np.sin(slope_rad)

    lap = (
        p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4.0 * z
    ) / (resolution_m**2)

    return {
        "slope_deg": slope_deg,
        "aspect_deg": aspect_deg,
        "northness": northness,
        "eastness": eastness,
        "curvature": lap,
        "tri": _terrain_ruggedness(z),
    }


def _terrain_ruggedness(z: np.ndarray) -> np.ndarray:
    """Riley's Terrain Ruggedness Index over a 3x3 window."""
    p = np.pad(z, 1, mode="edge")
    acc = np.zeros_like(z, dtype=float)
    for di in (0, 1, 2):
        for dj in (0, 1, 2):
            if di == 1 and dj == 1:
                continue
            acc += (p[di:di + z.shape[0], dj:dj + z.shape[1]] - z) ** 2
    return np.sqrt(acc)


def open_cog_window(
    href: str,
    bbox_lonlat: tuple[float, float, float, float],
    max_size: int = 1024,
) -> RasterProduct | None:
    """Windowed read of a cloud-optimised GeoTIFF over a lon/lat bbox.

    Returns None when rasterio is unavailable or the read fails, so the caller
    can record the dataset as unavailable instead of inventing a substitute.
    """
    if not HAS_RASTERIO:
        log.warning("rasterio not installed; cannot read %s", href)
        return None
    try:  # pragma: no cover - requires network
        import rasterio
        from rasterio.warp import transform_bounds
        from rasterio.windows import from_bounds

        with rasterio.open(href) as src:
            left, bottom, right, top = transform_bounds(
                "EPSG:4326", src.crs, *bbox_lonlat, densify_pts=21
            )
            window = from_bounds(left, bottom, right, top, src.transform)
            h = int(min(max_size, max(1, window.height)))
            w = int(min(max_size, max(1, window.width)))
            data = src.read(
                1, window=window, out_shape=(h, w),
                resampling=Resampling.average, masked=True,
            )
            arr = np.ma.filled(data.astype(float), np.nan)
            res = float(abs(src.transform.a))
            return RasterProduct(
                name=href.rsplit("/", 1)[-1],
                values=arr,
                bbox=(left, bottom, right, top),
                crs=str(src.crs),
                nodata=src.nodata,
                source_resolution_m=res,
                meta={"href": href, "driver": src.driver},
            )
    except Exception as exc:
        log.warning("COG read failed for %s: %s", href, exc)
        return None
