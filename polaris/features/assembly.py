"""Feature-grid assembly.

Joins the WEATHER, EXPOSURE and NETWORK blocks plus labels into one flat table,
one row per analysis cell, with a spatial block id for cross-validation. This
table is the only thing the modelling and evaluation layers see, which keeps the
experimental design honest: a model can only use the columns its block
declares.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
import pandas as pd

import config
from polaris.geospatial.grid import GeoGrid
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

log = get_logger("features.assembly")

ID_COLUMNS = ("cell_id", "row", "col", "lon", "lat", "x_proj", "y_proj", "spatial_block")


@dataclass
class FeatureTable:
    """Flat per-cell feature table with block membership recorded."""

    grid: GeoGrid
    frame: pd.DataFrame
    blocks: dict[str, list[str]] = field(default_factory=dict)
    target: str = config.TARGET_COLUMN
    intensity_target: str = config.TARGET_INTENSITY_COLUMN
    provenance: list[DatasetProvenance] = field(default_factory=list)
    dropped: dict[str, str] = field(default_factory=dict)

    # -- access ------------------------------------------------------------
    @property
    def n_rows(self) -> int:
        return int(len(self.frame))

    @property
    def feature_columns(self) -> list[str]:
        return [c for c in self.frame.columns
                if c not in ID_COLUMNS and c not in (self.target, self.intensity_target)]

    def block_features(self, block_name: str) -> list[str]:
        """Columns actually present for a declared model block."""
        declared = config.MODEL_FEATURE_BLOCKS.get(block_name)
        if declared is None:
            raise KeyError(f"unknown feature block {block_name!r}")
        return [f for f in declared if f in self.frame.columns]

    def X(self, block_name: str) -> np.ndarray:
        cols = self.block_features(block_name)
        if not cols:
            raise ValueError(
                f"feature block {block_name!r} has no available columns; "
                "the required datasets were not acquired"
            )
        return self.frame[cols].to_numpy(dtype=float)

    def y(self) -> np.ndarray:
        return self.frame[self.target].to_numpy(dtype=float)

    def y_intensity(self) -> np.ndarray:
        if self.intensity_target not in self.frame.columns:
            return np.zeros(self.n_rows)
        return self.frame[self.intensity_target].to_numpy(dtype=float)

    def groups(self) -> np.ndarray:
        return self.frame["spatial_block"].to_numpy(dtype=int)

    @property
    def positive_rate(self) -> float:
        return float(self.frame[self.target].mean())

    @property
    def n_positive(self) -> int:
        return int(self.frame[self.target].sum())

    def to_grid(self, column: str) -> np.ndarray:
        """Reshape a column back to the 2D grid for mapping."""
        if column not in self.frame.columns:
            raise KeyError(column)
        out = np.full(self.grid.n_cells, np.nan)
        out[self.frame["cell_id"].to_numpy(dtype=int)] = self.frame[column].to_numpy(dtype=float)
        return out.reshape(self.grid.shape)

    def describe(self) -> dict[str, Any]:
        return {
            "n_rows": self.n_rows,
            "n_features": len(self.feature_columns),
            "positive_rate": self.positive_rate,
            "n_positive": self.n_positive,
            "n_spatial_blocks": int(self.frame["spatial_block"].nunique()),
            "blocks": {k: len(v) for k, v in self.blocks.items()},
            "dropped": dict(self.dropped),
        }


def _flatten_block(
    grid: GeoGrid, fields: dict[str, np.ndarray], names: Sequence[str]
) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for name in names:
        if name not in fields:
            continue
        arr = np.asarray(fields[name], dtype=float)
        if arr.shape != grid.shape:
            log.warning("skipping %s: shape %s != grid %s", name, arr.shape, grid.shape)
            continue
        out[name] = arr.ravel()
    return out


def assemble_feature_table(
    grid: GeoGrid,
    weather: dict[str, np.ndarray],
    exposure: dict[str, np.ndarray],
    network: dict[str, np.ndarray],
    labels: np.ndarray,
    label_intensity: np.ndarray | None = None,
    ledger: ProvenanceLedger | None = None,
    block_size_cells: int | None = None,
    drop_constant: bool = True,
) -> FeatureTable:
    """Build the per-cell feature table.

    Constant columns are dropped by default and the reason recorded, because a
    zero-variance feature contributes nothing but inflates the apparent width
    of a feature block, which would make an ablation look more substantial than
    it is.
    """
    block_size = block_size_cells or config.SPATIAL_BLOCK_SIZE_CELLS

    cols: dict[str, np.ndarray] = dict(grid.flat_frame_columns())
    cols["spatial_block"] = grid.spatial_blocks(block_size).ravel()

    cols.update(_flatten_block(grid, weather, config.WEATHER_FEATURES))
    cols.update(_flatten_block(grid, exposure, config.EXPOSURE_FEATURES))
    cols.update(_flatten_block(grid, network, config.NETWORK_FEATURES))

    lab = np.asarray(labels, dtype=float)
    if lab.shape != grid.shape:
        raise ValueError(f"labels shape {lab.shape} does not match grid {grid.shape}")
    cols[config.TARGET_COLUMN] = lab.ravel()
    if label_intensity is not None:
        inten = np.asarray(label_intensity, dtype=float)
        if inten.shape == grid.shape:
            cols[config.TARGET_INTENSITY_COLUMN] = inten.ravel()

    frame = pd.DataFrame(cols)

    # non-finite handling: a feature with scattered NaN is median-filled and the
    # fill fraction recorded; a feature that is mostly NaN is dropped outright
    dropped: dict[str, str] = {}
    fill_report: dict[str, float] = {}
    for c in list(frame.columns):
        if c in ID_COLUMNS or c in (config.TARGET_COLUMN, config.TARGET_INTENSITY_COLUMN):
            continue
        col = frame[c].to_numpy(dtype=float)
        bad = ~np.isfinite(col)
        frac = float(bad.mean())
        if frac > 0.5:
            frame = frame.drop(columns=[c])
            dropped[c] = f"{frac:.0%} non-finite values"
            continue
        if frac > 0:
            med = float(np.nanmedian(col[np.isfinite(col)]))
            frame[c] = np.where(bad, med, col)
            fill_report[c] = frac

    if drop_constant:
        for c in list(frame.columns):
            if c in ID_COLUMNS or c in (config.TARGET_COLUMN, config.TARGET_INTENSITY_COLUMN):
                continue
            v = frame[c].to_numpy(dtype=float)
            if float(np.nanstd(v)) < 1e-12:
                frame = frame.drop(columns=[c])
                dropped[c] = "zero variance across all cells"

    blocks = {
        name: [f for f in declared if f in frame.columns]
        for name, declared in config.MODEL_FEATURE_BLOCKS.items()
    }

    rec = DatasetProvenance(
        dataset_id="polaris__feature_table",
        provider="POLARIS",
        title="Per-cell feature table for vulnerability modelling",
        access_status="derived",
        spatial_resolution=f"{grid.resolution_m:.0f} m (one row per analysis cell)",
        temporal_resolution="one row per cell per event window",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="POLARIS derived product",
        variables=sorted(c for c in frame.columns if c not in ID_COLUMNS),
        n_records=int(len(frame)),
    )
    rec.add_step(
        f"Joined WEATHER ({len(blocks['A_weather_only'])}), EXPOSURE "
        f"({len(blocks['B_weather_exposure']) - len(blocks['A_weather_only'])}) and "
        f"NETWORK ({len(blocks['C_polaris_integrated']) - len(blocks['B_weather_exposure'])}) "
        f"columns onto {len(frame)} cells"
    )
    rec.add_step(
        f"Assigned contiguous spatial blocks of {block_size}x{block_size} cells "
        f"({frame['spatial_block'].nunique()} blocks) for blocked cross-validation"
    )
    if fill_report:
        rec.add_step(
            "Median-filled scattered non-finite values in: "
            + ", ".join(f"{k} ({v:.1%})" for k, v in sorted(fill_report.items()))
        )
        rec.add_limitation(
            "Median imputation makes an imputed cell indistinguishable from an "
            "observed one at the typical value. Affected columns and fractions "
            "are listed in the processing steps."
        )
    if dropped:
        rec.add_step("Dropped columns: " + ", ".join(f"{k} ({v})" for k, v in sorted(dropped.items())))
    pos_rate = float(frame[config.TARGET_COLUMN].mean())
    n_pos = int(frame[config.TARGET_COLUMN].sum())
    rec.add_step(f"Target positive rate {pos_rate:.4f} ({n_pos} of {len(frame)} cells)")
    if n_pos < 30:
        rec.add_limitation(
            f"Only {n_pos} positive cells. Any model comparison on this sample is "
            "statistically underpowered and confidence intervals will be wide; "
            "treat differences between models as inconclusive."
        )
    rec.add_limitation(
        "One row per cell per event means observations are not independent: "
        "neighbouring cells share weather and infrastructure. All evaluation "
        "therefore uses buffered spatial blocks, and ordinary random "
        "cross-validation would be optimistically biased."
    )
    rec.extra = {
        "blocks": {k: len(v) for k, v in blocks.items()},
        "fill_report": fill_report,
        "dropped": dropped,
        "positive_rate": pos_rate,
    }
    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info(
        "feature table: %d rows, %d features, positive rate %.4f, %d spatial blocks",
        len(frame), len(frame.columns) - len(ID_COLUMNS) - 1,
        pos_rate, frame["spatial_block"].nunique(),
    )
    return FeatureTable(
        grid=grid, frame=frame, blocks=blocks, provenance=[rec], dropped=dropped
    )


def feature_block_report(ft: FeatureTable) -> pd.DataFrame:
    """Which declared features made it into each model block, and which did not."""
    rows = []
    for block, declared in config.MODEL_FEATURE_BLOCKS.items():
        present = set(ft.blocks.get(block, []))
        for f in declared:
            rows.append({
                "block": block,
                "feature": f,
                "available": f in present,
                "reason_absent": ft.dropped.get(f, "" if f in present else "not acquired"),
            })
    return pd.DataFrame(rows)
