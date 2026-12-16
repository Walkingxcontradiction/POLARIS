"""Infrastructure exposure modelling (EXPOSURE feature block).

Builds per-cell counts, densities and lengths from the network and the static
surfaces. The distinction the build directive requires, between mapped and
verified operational infrastructure, is carried through here: every count
feature is accompanied by a verification breakdown in provenance, and feature
names say "count" rather than implying operational capacity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

import config
from polaris.acquisition.osm import PRIMARY_CLASSES
from polaris.geospatial.grid import GeoGrid
from polaris.geospatial.vector_ops import points_to_cell_counts
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger
from .network import InfrastructureNetwork

log = get_logger("infrastructure.exposure")


@dataclass
class ExposureFeatures:
    """The EXPOSURE feature block on an analysis grid."""

    grid: GeoGrid
    fields: dict[str, np.ndarray] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    provenance: list[DatasetProvenance] = field(default_factory=list)
    verification: dict[str, int] = field(default_factory=dict)

    @property
    def available_features(self) -> list[str]:
        return [f for f in config.EXPOSURE_FEATURES if f in self.fields]

    def summary(self) -> list[dict[str, Any]]:
        rows = []
        for name in config.EXPOSURE_FEATURES:
            if name in self.fields:
                a = np.asarray(self.fields[name], dtype=float)
                finite = a[np.isfinite(a)]
                rows.append({
                    "feature": name, "status": "available",
                    "min": float(finite.min()) if finite.size else float("nan"),
                    "mean": float(finite.mean()) if finite.size else float("nan"),
                    "max": float(finite.max()) if finite.size else float("nan"),
                    "nonzero_frac": float((finite != 0).mean()) if finite.size else 0.0,
                })
            else:
                rows.append({
                    "feature": name, "status": "missing",
                    "min": float("nan"), "mean": float("nan"),
                    "max": float("nan"), "nonzero_frac": 0.0,
                })
        return rows


def _edge_length_by_cell(
    grid: GeoGrid, net: InfrastructureNetwork, classes: tuple[str, ...] | None = None
) -> np.ndarray:
    """Road length in km per cell, crediting each edge to its midpoint cell.

    Crediting the whole edge to the midpoint cell is exact for edges shorter
    than a cell and is an approximation for longer ones. With a 5 km cell and
    typical junction spacing most edges are well inside one cell; the error is
    recorded as a limitation.
    """
    g = net.road_graph
    out = np.zeros(grid.n_cells, dtype=float)
    for u, v, d in g.edges(data=True):
        if classes is not None and d.get("road_class") not in classes:
            continue
        if d.get("synthetic_bridge"):
            continue  # never count a connectivity repair as mapped road
        nu, nv = g.nodes[u], g.nodes[v]
        try:
            mx = 0.5 * (float(nu["x"]) + float(nv["x"]))
            my = 0.5 * (float(nu["y"]) + float(nv["y"]))
        except (KeyError, TypeError, ValueError):
            continue
        row, col = grid.xy_to_rowcol(np.array([mx]), np.array([my]))
        if row[0] < 0 or col[0] < 0:
            continue
        out[row[0] * grid.n_cols + col[0]] += float(d.get("length_m", 0.0)) / 1000.0
    return out.reshape(grid.shape)


def extract_exposure_features(
    grid: GeoGrid,
    net: InfrastructureNetwork,
    static: dict[str, np.ndarray] | None = None,
    ledger: ProvenanceLedger | None = None,
) -> ExposureFeatures:
    """Assemble the EXPOSURE block from the network and static surfaces."""
    static = static or {}
    fields: dict[str, np.ndarray] = {}
    steps: list[str] = []

    # terrain and land-cover pass-through
    for name in (
        "elevation_mean_m", "slope_mean_deg", "northness", "eastness",
        "impervious_frac", "forest_frac", "population", "population_density",
        "nighttime_lights_mean",
    ):
        src = {
            "elevation_mean_m": "elevation_m",
            "slope_mean_deg": "slope_deg",
        }.get(name, name)
        if src in static and np.shape(static[src]) == grid.shape:
            fields[name] = np.asarray(static[src], dtype=float)

    if "population_density" not in fields and "population" in fields:
        fields["population_density"] = fields["population"] / grid.cell_area_km2
        steps.append("population_density = population / cell area")

    if fields:
        steps.append(
            f"Took {len(fields)} exposure features from static surfaces: "
            + ", ".join(sorted(fields))
        )

    # network-derived exposure
    fields["road_km"] = _edge_length_by_cell(grid, net)
    fields["road_km_primary"] = _edge_length_by_cell(grid, net, PRIMARY_CLASSES)
    steps.append(
        "road_km and road_km_primary summed per cell by crediting each edge to "
        "its midpoint cell, excluding synthetic connectivity repairs"
    )

    g = net.road_graph
    node_lon, node_lat, node_deg = [], [], []
    for n in g.nodes():
        nd = g.nodes[n]
        if "lon" in nd and "lat" in nd:
            node_lon.append(float(nd["lon"]))
            node_lat.append(float(nd["lat"]))
            node_deg.append(int(g.degree(n)))
    node_deg_arr = np.array(node_deg, dtype=int)
    mask = node_deg_arr >= 3
    inter_counts = points_to_cell_counts(
        grid, np.array(node_lon)[mask], np.array(node_lat)[mask]
    ) if len(node_lon) else np.zeros(grid.shape)
    fields["road_intersection_density"] = inter_counts / grid.cell_area_km2 * 100.0
    steps.append(
        "road_intersection_density = count of junctions with degree >= 3 per 100 km2"
    )

    n_bridges = 0
    bridge_lon, bridge_lat = [], []
    for u, v, d in g.edges(data=True):
        if not d.get("bridge"):
            continue
        nu, nv = g.nodes[u], g.nodes[v]
        if "lon" in nu and "lon" in nv:
            bridge_lon.append(0.5 * (float(nu["lon"]) + float(nv["lon"])))
            bridge_lat.append(0.5 * (float(nu["lat"]) + float(nv["lat"])))
            n_bridges += 1
    fields["bridge_count"] = points_to_cell_counts(grid, bridge_lon, bridge_lat)
    steps.append(f"bridge_count from {n_bridges} edges tagged as bridges")

    # facilities
    for feat, kinds in (
        ("facility_count", None),
        ("hospital_count", ("hospital",)),
        ("shelter_count", ("shelter",)),
    ):
        sel = [
            f for f in net.facilities
            if kinds is None or f["kind"] in kinds
        ]
        fields[feat] = points_to_cell_counts(
            grid, [f["lon"] for f in sel], [f["lat"] for f in sel]
        )
    fields["substation_count"] = points_to_cell_counts(
        grid, [s["lon"] for s in net.substations], [s["lat"] for s in net.substations]
    )
    steps.append(
        f"Facility and substation counts per cell from "
        f"{len(net.facilities)} facilities and {len(net.substations)} power assets"
    )

    missing = [f for f in config.EXPOSURE_FEATURES if f not in fields]
    verification = net.verification_breakdown()

    rec = DatasetProvenance(
        dataset_id="polaris__exposure_features",
        provider="POLARIS",
        title="Infrastructure exposure feature block (EXPOSURE)",
        access_status="synthetic" if net.source == "synthetic" else "derived",
        spatial_resolution=f"{grid.resolution_m:.0f} m (analysis grid)",
        temporal_resolution="static",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence=(
            "POLARIS generated data" if net.source == "synthetic"
            else "Derived from ODbL OpenStreetMap data; attribution required"
        ),
        variables=sorted(fields.keys()),
        n_records=int(grid.n_cells),
        extra={
            "verification_breakdown": verification,
            "network_source": net.source,
            "n_bridges": n_bridges,
        },
    )
    for s in steps:
        rec.add_step(s)
    rec.add_step(
        f"Asset verification status breakdown: {verification}. No asset is "
        "treated as verified operational infrastructure."
    )
    if missing:
        rec.add_limitation(
            "Absent rather than imputed exposure features: " + ", ".join(missing)
        )
    rec.add_limitation(
        "Counts are counts of mapped or generated features. They are not "
        "measures of operational capacity, staffing, or in-service status."
    )
    rec.add_limitation(
        "Road length is credited to each edge's midpoint cell. For edges longer "
        "than one cell this misallocates length across the boundary; with a "
        f"{grid.resolution_m/1000:.0f} km cell most edges are shorter than a cell, "
        "but the effect is non-zero in sparse rural areas."
    )
    if ledger is not None:
        ledger.register(rec, replace=True)

    log.info("exposure features: %d available, %d missing", len(fields), len(missing))
    return ExposureFeatures(
        grid=grid, fields=fields, missing=missing, provenance=[rec],
        verification=verification,
    )
