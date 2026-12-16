"""Analysis grid construction.

POLARIS reduces all heterogeneous inputs onto a single regular analysis grid
defined in the region's projected CRS. Every environmental raster, every
infrastructure count and every label is attached to a cell of this grid. The
grid is therefore the unit of analysis for the vulnerability models and the
unit of aggregation for the network metrics.

Design decisions worth stating because they constrain interpretation:

* The grid is regular in a projected CRS, not in degrees, so cell areas are
  near-constant across the region. Cell area is reported explicitly.
* Grid resolution is configurable but is coarser than most source rasters.
  Aggregating a 500 m snow product to a 5 km cell reduces variance; it does
  not create information. :func:`polaris.geospatial.raster_ops.resample_to_grid`
  records the aggregation statistic used and the effective source resolution.
* Cell indices are row-major and stable for a given (bbox, resolution), which
  is what makes the blocked spatial cross-validation reproducible.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .crs import HAS_PYPROJ, reproject_bbox, transform_points, describe_crs

log = get_logger("geospatial.grid")


@dataclass
class GeoGrid:
    """A regular analysis grid with both projected and geographic coordinates."""

    region_key: str
    bbox_lonlat: tuple[float, float, float, float]
    projected_crs: str
    resolution_m: float
    n_rows: int
    n_cols: int
    x_centres: np.ndarray          # (n_cols,) projected easting of cell centres
    y_centres: np.ndarray          # (n_rows,) projected northing, north to south
    lon: np.ndarray                # (n_rows, n_cols)
    lat: np.ndarray                # (n_rows, n_cols)
    x_mesh: np.ndarray             # (n_rows, n_cols)
    y_mesh: np.ndarray             # (n_rows, n_cols)
    approximate_crs: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    # -- shape helpers -----------------------------------------------------
    @property
    def shape(self) -> tuple[int, int]:
        return (self.n_rows, self.n_cols)

    @property
    def n_cells(self) -> int:
        return self.n_rows * self.n_cols

    @property
    def cell_area_km2(self) -> float:
        return (self.resolution_m / 1000.0) ** 2

    @property
    def cell_ids(self) -> np.ndarray:
        """Row-major stable identifiers, shape (n_rows, n_cols)."""
        return np.arange(self.n_cells, dtype=int).reshape(self.shape)

    @property
    def row_col(self) -> tuple[np.ndarray, np.ndarray]:
        rows, cols = np.meshgrid(
            np.arange(self.n_rows), np.arange(self.n_cols), indexing="ij"
        )
        return rows, cols

    @property
    def transform_affine(self) -> tuple[float, float, float, float, float, float]:
        """GDAL-style affine transform of the projected grid."""
        x0 = float(self.x_centres[0] - self.resolution_m / 2.0)
        y0 = float(self.y_centres[0] + self.resolution_m / 2.0)
        return (self.resolution_m, 0.0, x0, 0.0, -self.resolution_m, y0)

    # -- flattening --------------------------------------------------------
    def flat_frame_columns(self) -> dict[str, np.ndarray]:
        rows, cols = self.row_col
        return {
            "cell_id": self.cell_ids.ravel(),
            "row": rows.ravel(),
            "col": cols.ravel(),
            "lon": self.lon.ravel(),
            "lat": self.lat.ravel(),
            "x_proj": self.x_mesh.ravel(),
            "y_proj": self.y_mesh.ravel(),
        }

    def flatten(self, field_2d: np.ndarray) -> np.ndarray:
        arr = np.asarray(field_2d)
        if arr.shape != self.shape:
            raise ValueError(f"expected {self.shape}, got {arr.shape}")
        return arr.ravel()

    def unflatten(self, flat: np.ndarray) -> np.ndarray:
        arr = np.asarray(flat).ravel()
        if arr.size != self.n_cells:
            raise ValueError(f"expected {self.n_cells} values, got {arr.size}")
        return arr.reshape(self.shape)

    # -- lookups -----------------------------------------------------------
    def lonlat_to_rowcol(
        self, lon: np.ndarray, lat: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        """Nearest cell indices for geographic coordinates. -1 when outside."""
        lon = np.atleast_1d(np.asarray(lon, dtype=float))
        lat = np.atleast_1d(np.asarray(lat, dtype=float))
        anchor = self.meta.get("anchor_lonlat")
        x, y = transform_points(lon, lat, "EPSG:4326", self.projected_crs, anchor)
        return self.xy_to_rowcol(x, y)

    def xy_to_rowcol(
        self, x: np.ndarray, y: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        x = np.atleast_1d(np.asarray(x, dtype=float))
        y = np.atleast_1d(np.asarray(y, dtype=float))
        x0 = self.x_centres[0] - self.resolution_m / 2.0
        y0 = self.y_centres[0] + self.resolution_m / 2.0
        # A CRS transform can legitimately return NaN for a point outside the
        # projection's domain, so screen non-finite values before the integer
        # cast rather than casting NaN and relying on the resulting garbage.
        bad = ~np.isfinite(x) | ~np.isfinite(y)
        xs = np.where(bad, x0, x)
        ys = np.where(bad, y0, y)
        col = np.floor((xs - x0) / self.resolution_m).astype(int)
        row = np.floor((y0 - ys) / self.resolution_m).astype(int)
        outside = (
            (col < 0) | (col >= self.n_cols) | (row < 0) | (row >= self.n_rows) | bad
        )
        row = np.where(outside, -1, row)
        col = np.where(outside, -1, col)
        return row, col

    def rowcol_to_cell_id(self, row: np.ndarray, col: np.ndarray) -> np.ndarray:
        row = np.asarray(row, dtype=int)
        col = np.asarray(col, dtype=int)
        valid = (row >= 0) & (col >= 0)
        return np.where(valid, row * self.n_cols + col, -1)

    def cell_id_to_rowcol(self, cell_id: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        cid = np.asarray(cell_id, dtype=int)
        return cid // self.n_cols, cid % self.n_cols

    def cell_centroids_lonlat(self) -> np.ndarray:
        """(n_cells, 2) array of cell centre lon/lat."""
        return np.column_stack([self.lon.ravel(), self.lat.ravel()])

    def cell_bounds_lonlat(self, cell_id: int) -> tuple[float, float, float, float]:
        r, c = self.cell_id_to_rowcol(np.array([cell_id]))
        r, c = int(r[0]), int(c[0])
        half = self.resolution_m / 2.0
        xs = np.array([self.x_centres[c] - half, self.x_centres[c] + half])
        ys = np.array([self.y_centres[r] - half, self.y_centres[r] + half])
        anchor = self.meta.get("anchor_lonlat")
        lons, lats = transform_points(
            np.repeat(xs, 2), np.tile(ys, 2), self.projected_crs, "EPSG:4326", anchor
        )
        return float(lons.min()), float(lats.min()), float(lons.max()), float(lats.max())

    # -- spatial blocks ----------------------------------------------------
    def spatial_blocks(self, block_size_cells: int) -> np.ndarray:
        """Contiguous square block id per cell, for blocked cross-validation.

        Blocking by contiguous area rather than at random is what prevents
        spatially autocorrelated leakage between training and test folds.
        """
        bs = max(1, int(block_size_cells))
        rows, cols = self.row_col
        br = rows // bs
        bc = cols // bs
        n_bc = int(np.ceil(self.n_cols / bs))
        return (br * n_bc + bc).astype(int)

    # -- provenance --------------------------------------------------------
    def provenance(self) -> DatasetProvenance:
        rec = DatasetProvenance(
            dataset_id="polaris_analysis_grid",
            provider="POLARIS",
            title=f"Analysis grid for {self.region_key}",
            access_status="derived",
            spatial_resolution=f"{self.resolution_m:.0f} m",
            temporal_resolution="static",
            geographic_coverage=(
                f"bbox {self.bbox_lonlat} (EPSG:4326); {self.n_rows}x{self.n_cols} cells"
            ),
            crs=self.projected_crs,
            licence="POLARIS derived product",
            variables=["cell_id", "row", "col", "lon", "lat", "x_proj", "y_proj"],
            n_records=self.n_cells,
        )
        rec.add_step(
            f"Constructed regular grid at {self.resolution_m:.0f} m in "
            f"{self.projected_crs}; cell area {self.cell_area_km2:.2f} km2"
        )
        if self.approximate_crs:
            rec.add_limitation(
                "pyproj was not installed, so projected coordinates come from a "
                "local tangent-plane approximation anchored at the region "
                "centroid. Distance error grows with distance from the anchor."
            )
        rec.add_limitation(
            "Grid resolution is coarser than most source rasters. Cell values are "
            "aggregates; sub-cell heterogeneity is not represented."
        )
        return rec

    def describe(self) -> dict[str, Any]:
        return {
            "region_key": self.region_key,
            "bbox_lonlat": list(self.bbox_lonlat),
            "projected_crs": self.projected_crs,
            "crs_details": describe_crs(self.projected_crs),
            "resolution_m": self.resolution_m,
            "n_rows": self.n_rows,
            "n_cols": self.n_cols,
            "n_cells": self.n_cells,
            "cell_area_km2": round(self.cell_area_km2, 3),
            "approximate_crs": self.approximate_crs,
        }


def build_grid(
    region_key: str,
    bbox_lonlat: Sequence[float],
    projected_crs: str,
    resolution_m: float,
    max_cells: int = 40_000,
) -> GeoGrid:
    """Construct the analysis grid for a region.

    ``max_cells`` guards against an accidental configuration that would make
    the graph and optimisation stages intractable; the resolution is coarsened
    and the adjustment is logged rather than failing silently.
    """
    w, s, e, n = (float(v) for v in bbox_lonlat)
    if e <= w or n <= s:
        raise ValueError(f"degenerate bbox {bbox_lonlat}")
    anchor = ((w + e) / 2.0, (s + n) / 2.0)

    bx0, by0, bx1, by1 = reproject_bbox(
        (w, s, e, n), "EPSG:4326", projected_crs, anchor
    )

    width_m = bx1 - bx0
    height_m = by1 - by0
    res = float(resolution_m)
    est_cells = (width_m / res) * (height_m / res)
    if est_cells > max_cells:
        scale = np.sqrt(est_cells / max_cells)
        res = res * scale
        log.warning(
            "requested resolution would give %.0f cells (limit %d); coarsening to %.0f m",
            est_cells, max_cells, res,
        )

    n_cols = max(2, int(np.floor(width_m / res)))
    n_rows = max(2, int(np.floor(height_m / res)))

    x_centres = bx0 + (np.arange(n_cols) + 0.5) * res
    # north to south so that row 0 is the top of a displayed image
    y_centres = by1 - (np.arange(n_rows) + 0.5) * res

    x_mesh, y_mesh = np.meshgrid(x_centres, y_centres)
    lon, lat = transform_points(
        x_mesh.ravel(), y_mesh.ravel(), projected_crs, "EPSG:4326", anchor
    )
    lon = lon.reshape(x_mesh.shape)
    lat = lat.reshape(y_mesh.shape)

    grid = GeoGrid(
        region_key=region_key,
        bbox_lonlat=(w, s, e, n),
        projected_crs=projected_crs,
        resolution_m=res,
        n_rows=n_rows,
        n_cols=n_cols,
        x_centres=x_centres,
        y_centres=y_centres,
        lon=lon,
        lat=lat,
        x_mesh=x_mesh,
        y_mesh=y_mesh,
        approximate_crs=not HAS_PYPROJ,
        meta={
            "anchor_lonlat": anchor,
            "projected_bbox": (bx0, by0, bx1, by1),
            "requested_resolution_m": float(resolution_m),
        },
    )
    log.info(
        "grid %s: %dx%d cells at %.0f m (%.1f km2 per cell) in %s",
        region_key, n_rows, n_cols, res, grid.cell_area_km2, projected_crs,
    )
    return grid
