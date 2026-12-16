"""Environmental hazard intelligence.

Turns acquired or generated environmental fields into the WEATHER feature block
declared in :mod:`config`, plus a composite hazard index used by the cascade
simulator to decide which components are exposed.

A note on the composite index. It is a weighted sum of normalised drivers, which
is a convenience for the simulation layer, not a validated hazard model. The
weights are declared, the normalisation is robust-percentile based and the
sensitivity of downstream results to these weights is measured in the
evaluation layer. The index is never used as a model feature, because doing so
would smuggle an unvalidated expert weighting into a supervised comparison.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

import config
from polaris.geospatial.grid import GeoGrid
from polaris.utilities.geometry import normalise_unit
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

log = get_logger("environmental.hazard")

# Composite hazard weights. Declared here so they appear in provenance and can
# be perturbed by the sensitivity analysis.
HAZARD_WEIGHTS: dict[str, float] = {
    "snow_cover_frac_max": 0.22,
    "freezing_precip_hours": 0.26,
    "t2m_min_c_inverted": 0.20,
    "wind_gust_max_ms": 0.16,
    "precip_total_mm": 0.10,
    "freeze_thaw_cycles": 0.06,
}

# How each WEATHER feature is derived when only daily stacks are available.
_DAILY_REDUCTIONS: dict[str, tuple[str, str]] = {
    "snow_cover_frac_mean": ("snow_cover_frac", "mean"),
    "snow_cover_frac_max": ("snow_cover_frac", "max"),
    "precip_total_mm": ("precip_mm", "sum"),
    "precip_max_hourly_mm": ("precip_mm", "max_over_24"),
    "freezing_precip_hours": ("freezing_precip_hours", "sum"),
    "t2m_min_c": ("t2m_c", "min"),
    "t2m_mean_c": ("t2m_c", "mean"),
    "wind_speed_max_ms": ("wind_ms", "max"),
}


@dataclass
class EnvironmentalFeatures:
    """The WEATHER feature block on an analysis grid, with its provenance."""

    grid: GeoGrid
    fields: dict[str, np.ndarray] = field(default_factory=dict)
    hazard_index: np.ndarray | None = None
    missing: list[str] = field(default_factory=list)
    provenance: list[DatasetProvenance] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def available_features(self) -> list[str]:
        return [f for f in config.WEATHER_FEATURES if f in self.fields]

    def as_flat(self) -> dict[str, np.ndarray]:
        return {k: self.grid.flatten(v) for k, v in self.fields.items()}

    def summary(self) -> list[dict[str, Any]]:
        rows = []
        for name in config.WEATHER_FEATURES:
            if name in self.fields:
                a = self.fields[name]
                finite = a[np.isfinite(a)]
                rows.append({
                    "feature": name,
                    "status": "available",
                    "min": float(finite.min()) if finite.size else float("nan"),
                    "mean": float(finite.mean()) if finite.size else float("nan"),
                    "max": float(finite.max()) if finite.size else float("nan"),
                    "valid_frac": float(np.isfinite(a).mean()),
                })
            else:
                rows.append({
                    "feature": name, "status": "missing",
                    "min": float("nan"), "mean": float("nan"),
                    "max": float("nan"), "valid_frac": 0.0,
                })
        return rows


def _reduce_daily(stack: np.ndarray, how: str) -> np.ndarray:
    with np.errstate(all="ignore"):
        if how == "mean":
            return np.nanmean(stack, axis=0)
        if how == "max":
            return np.nanmax(stack, axis=0)
        if how == "min":
            return np.nanmin(stack, axis=0)
        if how == "sum":
            return np.nansum(stack, axis=0)
        if how == "max_over_24":
            return np.nanmax(stack, axis=0) / 24.0
    raise ValueError(f"unknown reduction {how!r}")


def extract_environmental_features(
    grid: GeoGrid,
    env: dict[str, np.ndarray],
    daily: dict[str, np.ndarray] | None = None,
    static: dict[str, np.ndarray] | None = None,
    ledger: ProvenanceLedger | None = None,
) -> EnvironmentalFeatures:
    """Assemble the WEATHER block from pre-aggregated and/or daily inputs.

    Features that cannot be computed from what was acquired are left out and
    listed in ``missing``. They are not imputed with zeros or climatological
    guesses, because a zero in ``freezing_precip_hours`` is a claim that no
    freezing rain fell, which an absent dataset does not support.
    """
    daily = daily or {}
    static = static or {}
    fields: dict[str, np.ndarray] = {}
    steps: list[str] = []

    # 1. direct pass-through of anything already on the grid
    for name in config.WEATHER_FEATURES:
        if name in env and np.shape(env[name]) == grid.shape:
            fields[name] = np.asarray(env[name], dtype=float)

    if fields:
        steps.append(
            f"Took {len(fields)} weather features directly from gridded inputs: "
            + ", ".join(sorted(fields))
        )

    # 2. derive from daily stacks where possible
    derived: list[str] = []
    for name, (src, how) in _DAILY_REDUCTIONS.items():
        if name in fields or src not in daily:
            continue
        stack = np.asarray(daily[src], dtype=float)
        if stack.ndim != 3 or stack.shape[1:] != grid.shape:
            continue
        fields[name] = _reduce_daily(stack, how)
        derived.append(f"{name} = {how}({src})")
    if derived:
        steps.append("Derived from daily stacks: " + "; ".join(derived))

    # 3. compound indices that need a daily stack
    if "t2m_c" in daily:
        t = np.asarray(daily["t2m_c"], dtype=float)
        if t.ndim == 3 and t.shape[1:] == grid.shape:
            if "hours_below_zero" not in fields:
                fields["hours_below_zero"] = (t < 0.0).sum(axis=0).astype(float) * 24.0
                steps.append("hours_below_zero = 24 * count of days with mean T below 0 C")
            if "freeze_thaw_cycles" not in fields:
                sign = np.sign(t)
                fields["freeze_thaw_cycles"] = (
                    (np.abs(np.diff(sign, axis=0)) > 1).sum(axis=0).astype(float)
                )
                steps.append("freeze_thaw_cycles = count of sign changes in daily mean T")
            if "snow_cover_change" not in fields and "snow_cover_frac" in daily:
                s = np.asarray(daily["snow_cover_frac"], dtype=float)
                fields["snow_cover_change"] = np.nan_to_num(s[-1]) - np.nan_to_num(s[0])
                steps.append("snow_cover_change = last day minus first day of snow fraction")

    if "wind_gust_max_ms" not in fields and "wind_speed_max_ms" in fields:
        # 1.42 is a conventional gust factor over mixed terrain; flagged as an
        # assumption rather than a measurement
        fields["wind_gust_max_ms"] = fields["wind_speed_max_ms"] * 1.42
        steps.append(
            "wind_gust_max_ms estimated as 1.42 x sustained maximum (conventional "
            "gust factor for mixed terrain; an assumption, not an observation)"
        )

    if "cold_anomaly_vs_baseline_c" not in fields and "t2m_mean_c" in fields:
        regional_mean = float(np.nanmean(fields["t2m_mean_c"]))
        fields["cold_anomaly_vs_baseline_c"] = fields["t2m_mean_c"] - regional_mean
        steps.append(
            "cold_anomaly_vs_baseline_c computed against the within-window "
            "regional spatial mean, because no climatological baseline dataset "
            "was acquired. This measures spatial anomaly, not anomaly versus "
            "climate normals."
        )

    missing = [f for f in config.WEATHER_FEATURES if f not in fields]

    hazard, hz_diag = composite_hazard_index(fields)

    rec = DatasetProvenance(
        dataset_id="polaris__environmental_features",
        provider="POLARIS",
        title="Environmental hazard feature block (WEATHER)",
        access_status="derived",
        spatial_resolution=f"{grid.resolution_m:.0f} m (analysis grid)",
        temporal_resolution="event-window aggregate",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="POLARIS derived product",
        variables=sorted(fields.keys()),
        n_records=int(grid.n_cells),
    )
    for s in steps:
        rec.add_step(s)
    if missing:
        rec.add_limitation(
            "These weather features could not be computed from the acquired data "
            "and are absent rather than imputed: " + ", ".join(missing)
            + ". Models that declare them will be fit on the available subset, "
            "and the subset actually used is reported with every result."
        )
    rec.add_limitation(
        "All weather features are aggregates over the whole event window. They "
        "cannot distinguish a single severe hour from a prolonged moderate "
        "episode, and the vulnerability models therefore cannot either."
    )
    rec.extra = {"hazard_weights": dict(HAZARD_WEIGHTS), "hazard_diagnostics": hz_diag}

    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info(
        "environmental features: %d available, %d missing", len(fields), len(missing)
    )
    return EnvironmentalFeatures(
        grid=grid, fields=fields, hazard_index=hazard, missing=missing,
        provenance=[rec], diagnostics=hz_diag,
    )


def composite_hazard_index(
    fields: dict[str, np.ndarray], weights: dict[str, float] | None = None
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Weighted composite of normalised hazard drivers, in [0, 1].

    Weights are renormalised over whichever drivers are present, so a missing
    dataset reduces the index's basis rather than silently contributing zero.
    The set of contributors is returned for display.
    """
    weights = weights or HAZARD_WEIGHTS
    used: dict[str, float] = {}
    terms: list[np.ndarray] = []
    shape = None

    for key, w in weights.items():
        src = key.replace("_inverted", "")
        if src not in fields:
            continue
        arr = np.asarray(fields[src], dtype=float)
        shape = shape or arr.shape
        comp = normalise_unit(-arr if key.endswith("_inverted") else arr)
        terms.append(w * comp)
        used[key] = w

    if not terms or shape is None:
        return None, {"contributors": {}, "basis_weight": 0.0,
                      "note": "no hazard drivers available; index not computed"}

    total_w = sum(used.values())
    index = np.sum(terms, axis=0) / total_w
    diag = {
        "contributors": {k: round(v / total_w, 4) for k, v in used.items()},
        "basis_weight": round(total_w, 4),
        "n_contributors": len(used),
        "dropped": [k for k in weights if k not in used],
        "note": (
            "Weighted sum of robust-percentile-normalised drivers, renormalised "
            "over available drivers. An expert-weighted convenience index for the "
            "simulation layer, not a validated hazard model, and deliberately not "
            "used as a supervised model feature."
        ),
    }
    return np.clip(index, 0.0, 1.0), diag


def hazard_at_points(
    grid: GeoGrid, hazard: np.ndarray, lon: Sequence[float], lat: Sequence[float]
) -> np.ndarray:
    """Sample the hazard index at point locations (graph nodes, facilities)."""
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    if lon.size == 0:
        return np.zeros(0, dtype=float)
    row, col = grid.lonlat_to_rowcol(lon, lat)
    out = np.zeros(lon.size, dtype=float)
    ok = (row >= 0) & (col >= 0)
    out[ok] = np.asarray(hazard, dtype=float)[row[ok], col[ok]]
    return np.nan_to_num(out, nan=0.0)
