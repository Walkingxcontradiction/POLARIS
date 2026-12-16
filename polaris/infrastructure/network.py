"""Infrastructure network construction.

POLARIS represents infrastructure as two coupled graphs, because conflating
them produces nonsense:

``road_graph``
    Undirected, nodes are road junctions, edges carry length and free-flow
    travel time. Used for routing, accessibility and connectivity analysis.

``dependency_graph``
    Directed, encoding "A requires B to function". Substations supply
    facilities and powered road assets; facilities serve demand cells. Used by
    the cascade simulator, where direction matters.

Both are built from either OSM features or the synthetic generator, through the
same interface, so every downstream subsystem is agnostic to data origin while
the provenance ledger stays explicit about it.

Verification status is carried on every node. An OSM-sourced substation is
``operational_status='unverified'``; nothing in POLARIS may describe it as a
confirmed energised asset, and the Infrastructure Network page displays the
status breakdown rather than a bare count.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

import config
from polaris.acquisition.osm import OsmFeature, PRIMARY_CLASSES, ROAD_CLASS_WEIGHTS
from polaris.geospatial.grid import GeoGrid
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

log = get_logger("infrastructure.network")

try:
    import networkx as nx

    HAS_NETWORKX = True
except Exception:  # pragma: no cover
    nx = None  # type: ignore[assignment]
    HAS_NETWORKX = False

# Assumed free-flow speeds by road class, in km/h. These are assumptions, not
# measurements; they are recorded in provenance and perturbed in sensitivity
# analysis because accessibility results depend on them.
CLASS_SPEEDS_KPH = {
    "motorway": 110.0, "trunk": 95.0, "primary": 80.0, "secondary": 65.0,
    "tertiary": 50.0, "unclassified": 40.0, "residential": 30.0,
    "motorway_link": 60.0, "trunk_link": 55.0, "primary_link": 50.0,
    "secondary_link": 45.0, "tertiary_link": 40.0,
}
DEFAULT_SPEED_KPH = 45.0

# Assumed dependency radii. A facility is taken to draw power from substations
# within this distance. Real supply topology is not public for most networks;
# this proximity assumption is the single largest structural assumption in the
# cascade model and is stated as such everywhere it matters.
POWER_SUPPLY_RADIUS_KM = 25.0
FACILITY_SERVICE_RADIUS_KM = 35.0


@dataclass
class InfrastructureNetwork:
    """The coupled road and dependency graphs plus node attribute tables."""

    grid: GeoGrid
    road_graph: Any                       # networkx.Graph
    dependency_graph: Any                 # networkx.DiGraph
    node_table: dict[str, np.ndarray] = field(default_factory=dict)
    facilities: list[dict[str, Any]] = field(default_factory=list)
    substations: list[dict[str, Any]] = field(default_factory=list)
    source: str = "unknown"               # osm | synthetic
    provenance: list[DatasetProvenance] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    # -- basic properties --------------------------------------------------
    @property
    def n_nodes(self) -> int:
        return int(self.road_graph.number_of_nodes())

    @property
    def n_edges(self) -> int:
        return int(self.road_graph.number_of_edges())

    @property
    def total_length_km(self) -> float:
        return float(
            sum(d.get("length_m", 0.0) for _, _, d in self.road_graph.edges(data=True))
            / 1000.0
        )

    @property
    def is_connected(self) -> bool:
        if self.n_nodes == 0:
            return False
        return bool(nx.is_connected(self.road_graph))

    @property
    def n_components(self) -> int:
        if self.n_nodes == 0:
            return 0
        return int(nx.number_connected_components(self.road_graph))

    @property
    def giant_component_frac(self) -> float:
        if self.n_nodes == 0:
            return 0.0
        giant = max(nx.connected_components(self.road_graph), key=len)
        return len(giant) / self.n_nodes

    def facility_nodes(self, kinds: Sequence[str] | None = None) -> list[int]:
        kinds = tuple(kinds) if kinds else None
        return [
            f["node_id"] for f in self.facilities
            if (kinds is None or f["kind"] in kinds) and f["node_id"] in self.road_graph
        ]

    def substation_nodes(self) -> list[int]:
        return [s["node_id"] for s in self.substations if s["node_id"] in self.road_graph]

    def node_positions(self) -> dict[int, tuple[float, float]]:
        lon = self.node_table.get("lon")
        lat = self.node_table.get("lat")
        ids = self.node_table.get("node_id")
        if lon is None or lat is None or ids is None:
            return {}
        return {int(i): (float(a), float(b)) for i, a, b in zip(ids, lon, lat)}

    def verification_breakdown(self) -> dict[str, int]:
        """Counts by operational status, so nothing is presented as verified."""
        out: dict[str, int] = {}
        for coll in (self.facilities, self.substations):
            for item in coll:
                st = str(item.get("operational_status", "unknown"))
                out[st] = out.get(st, 0) + 1
        return out

    def describe(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "n_nodes": self.n_nodes,
            "n_edges": self.n_edges,
            "total_length_km": round(self.total_length_km, 1),
            "n_components": self.n_components,
            "giant_component_frac": round(self.giant_component_frac, 4),
            "n_facilities": len(self.facilities),
            "n_substations": len(self.substations),
            "n_dependency_edges": int(self.dependency_graph.number_of_edges()),
            "verification_breakdown": self.verification_breakdown(),
            "mean_degree": (
                round(2.0 * self.n_edges / self.n_nodes, 3) if self.n_nodes else 0.0
            ),
        }


def _require_networkx() -> None:
    if not HAS_NETWORKX:
        raise ImportError(
            "networkx is required for the infrastructure network layer. "
            "Install it with: pip install networkx"
        )


def _build_dependency_graph(
    road_graph: Any,
    node_table: dict[str, np.ndarray],
    facilities: list[dict[str, Any]],
    substations: list[dict[str, Any]],
    grid: GeoGrid,
) -> tuple[Any, list[str]]:
    """Directed 'requires' graph coupling power, facilities and roads."""
    dg = nx.DiGraph()
    assumptions: list[str] = []

    xs = node_table.get("x")
    ys = node_table.get("y")
    ids = node_table.get("node_id")
    if xs is None or ys is None or ids is None:
        return dg, ["node coordinate table incomplete; dependency graph empty"]

    pos = {int(i): (float(x), float(y)) for i, x, y in zip(ids, xs, ys)}

    for s in substations:
        dg.add_node(
            f"sub:{s['asset_id']}", layer="power", kind="substation",
            node_id=s["node_id"], capacity=s.get("capacity_mva"),
            operational_status=s.get("operational_status", "unverified"),
            lon=s.get("lon"), lat=s.get("lat"),
        )
    for f in facilities:
        dg.add_node(
            f"fac:{f['facility_id']}", layer="service", kind=f["kind"],
            node_id=f["node_id"], capacity=f.get("capacity"),
            operational_status=f.get("operational_status", "unverified"),
            lon=f.get("lon"), lat=f.get("lat"),
        )

    sub_r = POWER_SUPPLY_RADIUS_KM * 1000.0
    n_power_edges = 0
    for f in facilities:
        fn = f["node_id"]
        if fn not in pos:
            continue
        fx, fy = pos[fn]
        best: list[tuple[float, str]] = []
        for s in substations:
            sn = s["node_id"]
            if sn not in pos:
                continue
            sx, sy = pos[sn]
            d = float(np.hypot(fx - sx, fy - sy))
            if d <= sub_r:
                best.append((d, f"sub:{s['asset_id']}"))
        best.sort()
        # a facility is modelled as drawing from its two nearest in-radius
        # substations, giving limited redundancy rather than a single point
        for d, sid in best[:2]:
            dg.add_edge(
                sid, f"fac:{f['facility_id']}", relation="supplies_power",
                distance_m=d, weight=1.0,
            )
            n_power_edges += 1
    assumptions.append(
        f"Power supply topology is unknown, so each facility is modelled as "
        f"drawing from its two nearest substations within "
        f"{POWER_SUPPLY_RADIUS_KM:.0f} km (Euclidean). This proximity assumption "
        f"created {n_power_edges} dependency edges and is the largest structural "
        "assumption in the cascade model."
    )

    # road assets that depend on power (signals, tunnels, pumped underpasses)
    n_road_dep = 0
    for s in substations:
        sn = s["node_id"]
        if sn not in pos:
            continue
        sx, sy = pos[sn]
        for n, (x, y) in pos.items():
            d = float(np.hypot(x - sx, y - sy))
            if d <= sub_r * 0.5 and road_graph.degree(n) >= 4:
                dg.add_node(f"road:{n}", layer="transport", kind="junction", node_id=n)
                dg.add_edge(
                    f"sub:{s['asset_id']}", f"road:{n}", relation="powers_control",
                    distance_m=d, weight=0.5,
                )
                n_road_dep += 1
    assumptions.append(
        f"High-degree junctions (degree >= 4) within {POWER_SUPPLY_RADIUS_KM/2:.0f} km "
        f"of a substation are modelled as power-dependent control points "
        f"({n_road_dep} edges). Real signalisation and tunnel-pump inventories "
        "were not available."
    )

    # facility service areas over demand cells
    serv_r = FACILITY_SERVICE_RADIUS_KM * 1000.0
    for f in facilities:
        if f["kind"] not in ("hospital", "shelter"):
            continue
        fn = f["node_id"]
        if fn not in pos:
            continue
        fx, fy = pos[fn]
        for n, (x, y) in pos.items():
            if float(np.hypot(x - fx, y - fy)) <= serv_r:
                dg.add_node(f"demand:{n}", layer="demand", kind="demand_node", node_id=n)
                dg.add_edge(
                    f"fac:{f['facility_id']}", f"demand:{n}", relation="serves",
                    weight=0.3,
                )
    assumptions.append(
        f"Facility service areas are circular with radius "
        f"{FACILITY_SERVICE_RADIUS_KM:.0f} km, not catchments derived from "
        "administrative boundaries or observed patient flows."
    )
    return dg, assumptions


def build_network_from_synthetic(
    grid: GeoGrid,
    nodes: dict[str, np.ndarray],
    edges: list[tuple[int, int, dict[str, Any]]],
    facilities: list[dict[str, Any]],
    substations: list[dict[str, Any]],
    ledger: ProvenanceLedger | None = None,
) -> InfrastructureNetwork:
    """Build the coupled graphs from synthetic generator output."""
    _require_networkx()
    g = nx.Graph()
    for i, nid in enumerate(nodes["node_id"]):
        g.add_node(
            int(nid),
            lon=float(nodes["lon"][i]), lat=float(nodes["lat"][i]),
            x=float(nodes["x"][i]), y=float(nodes["y"][i]),
            population=float(nodes["population"][i]),
            elevation_m=float(nodes["elevation_m"][i]),
            cell_id=int(nodes["cell_id"][i]),
            operational_status="synthetic",
        )
    for u, v, d in edges:
        g.add_edge(int(u), int(v), **d)

    g = _ensure_connected(g)
    dg, assumptions = _build_dependency_graph(g, nodes, facilities, substations, grid)

    rec = DatasetProvenance(
        dataset_id="polaris__infrastructure_network",
        provider="POLARIS (from synthetic generator)",
        title="Coupled road and infrastructure-dependency graphs",
        access_status="synthetic",
        spatial_resolution="vector graph",
        temporal_resolution="static",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="POLARIS generated data",
        variables=["road_graph", "dependency_graph"],
        n_records=int(g.number_of_edges()),
    )
    rec.add_step(
        f"Built road graph with {g.number_of_nodes()} nodes and "
        f"{g.number_of_edges()} edges from the synthetic generator"
    )
    rec.add_step(
        f"Built dependency graph with {dg.number_of_nodes()} nodes and "
        f"{dg.number_of_edges()} directed 'requires' edges"
    )
    for a in assumptions:
        rec.add_limitation(a)
    if ledger is not None:
        ledger.register(rec, replace=True)

    net = InfrastructureNetwork(
        grid=grid, road_graph=g, dependency_graph=dg, node_table=nodes,
        facilities=facilities, substations=substations, source="synthetic",
        provenance=[rec], assumptions=assumptions,
    )
    log.info("synthetic network: %s", net.describe())
    return net


def build_network_from_osm(
    grid: GeoGrid,
    features: Sequence[OsmFeature],
    ledger: ProvenanceLedger | None = None,
    snap_tolerance_m: float = 60.0,
) -> InfrastructureNetwork:
    """Build the coupled graphs from OSM features.

    Road ways are decomposed into segments between vertices; vertices within
    ``snap_tolerance_m`` of each other are merged into one junction, which is
    how an OSM way soup becomes a routable graph. The snapping tolerance is a
    parameter with consequences for connectivity and is recorded.
    """
    _require_networkx()
    from polaris.geospatial.crs import transform_points

    anchor = grid.meta.get("anchor_lonlat")
    roads = [f for f in features if f.kind == "road" and f.geometry]
    others = [f for f in features if f.kind != "road"]

    # snap vertices to a tolerance grid to merge coincident junctions
    cell = max(snap_tolerance_m, 1.0)
    key_to_id: dict[tuple[int, int], int] = {}
    node_x: list[float] = []
    node_y: list[float] = []
    node_lon: list[float] = []
    node_lat: list[float] = []

    def _node_for(x: float, y: float, lon: float, lat: float) -> int:
        key = (int(round(x / cell)), int(round(y / cell)))
        if key not in key_to_id:
            key_to_id[key] = len(node_x)
            node_x.append(x)
            node_y.append(y)
            node_lon.append(lon)
            node_lat.append(lat)
        return key_to_id[key]

    g = nx.Graph()
    n_segments = 0
    for f in roads:
        coords = np.asarray(f.geometry, dtype=float)
        if coords.shape[0] < 2:
            continue
        xs, ys = transform_points(
            coords[:, 0], coords[:, 1], "EPSG:4326", grid.projected_crs, anchor
        )
        ids = [
            _node_for(float(xs[i]), float(ys[i]), float(coords[i, 0]), float(coords[i, 1]))
            for i in range(len(xs))
        ]
        rc = f.road_class
        speed = CLASS_SPEEDS_KPH.get(rc, DEFAULT_SPEED_KPH)
        for a, b in zip(ids[:-1], ids[1:]):
            if a == b:
                continue
            length_m = float(np.hypot(node_x[a] - node_x[b], node_y[a] - node_y[b]))
            if length_m <= 0:
                continue
            tt = length_m / 1000.0 / speed * 60.0
            if g.has_edge(a, b):
                # keep the higher-class (faster) representation of a duplicate link
                if g[a][b].get("speed_kph", 0.0) >= speed:
                    continue
            g.add_edge(
                a, b, length_m=length_m, road_class=rc, speed_kph=speed,
                travel_time_min=tt, bridge=f.is_bridge,
                importance=ROAD_CLASS_WEIGHTS.get(rc, 0.2), osm_id=f.osm_id,
            )
            n_segments += 1

    for i in range(len(node_x)):
        g.add_node(
            i, lon=node_lon[i], lat=node_lat[i], x=node_x[i], y=node_y[i],
            population=0.0, elevation_m=float("nan"),
            operational_status="unverified",
        )
    rows, cols = grid.lonlat_to_rowcol(np.array(node_lon), np.array(node_lat))
    cell_ids = grid.rowcol_to_cell_id(rows, cols)
    for i in range(len(node_x)):
        g.nodes[i]["cell_id"] = int(cell_ids[i])

    g = _ensure_connected(g)

    # attach non-road features to their nearest junction
    node_coords = np.column_stack([node_x, node_y]) if node_x else np.zeros((0, 2))
    facilities: list[dict[str, Any]] = []
    substations: list[dict[str, Any]] = []
    for f in others:
        if node_coords.size == 0:
            break
        fx, fy = transform_points(
            np.array([f.lon]), np.array([f.lat]), "EPSG:4326", grid.projected_crs, anchor
        )
        d = np.hypot(node_coords[:, 0] - fx[0], node_coords[:, 1] - fy[0])
        nid = int(np.argmin(d))
        row, col = grid.lonlat_to_rowcol(np.array([f.lon]), np.array([f.lat]))
        cid = int(grid.rowcol_to_cell_id(row, col)[0])
        if f.kind in ("substation", "power_plant"):
            substations.append({
                "asset_id": f.osm_id.replace("/", "_"), "node_id": nid,
                "lon": f.lon, "lat": f.lat, "cell_id": cid,
                "capacity_mva": _parse_osm_capacity(f.tags),
                "voltage_kv": _parse_osm_voltage(f.tags),
                "operational_status": f.operational_status,
                "snap_distance_m": float(d[nid]),
            })
        else:
            facilities.append({
                "facility_id": f.osm_id.replace("/", "_"), "kind": f.kind,
                "node_id": nid, "lon": f.lon, "lat": f.lat, "cell_id": cid,
                "capacity": _parse_osm_beds(f.tags),
                "operational_status": f.operational_status,
                "snap_distance_m": float(d[nid]),
            })

    node_table = {
        "node_id": np.arange(len(node_x)),
        "lon": np.array(node_lon), "lat": np.array(node_lat),
        "x": np.array(node_x), "y": np.array(node_y),
        "population": np.zeros(len(node_x)),
        "elevation_m": np.full(len(node_x), np.nan),
        "cell_id": cell_ids,
        "row": rows, "col": cols,
    }
    dg, assumptions = _build_dependency_graph(
        g, node_table, facilities, substations, grid
    )

    rec = DatasetProvenance(
        dataset_id="polaris__infrastructure_network",
        provider="OpenStreetMap contributors (derived)",
        title="Coupled road and infrastructure-dependency graphs from OSM",
        access_status="derived",
        spatial_resolution="vector graph",
        temporal_resolution="static snapshot",
        geographic_coverage=f"bbox {list(grid.bbox_lonlat)}",
        crs=grid.projected_crs,
        licence="Open Database License (ODbL) 1.0; attribution required",
        citation="OpenStreetMap contributors",
        variables=["road_graph", "dependency_graph"],
        n_records=int(g.number_of_edges()),
    )
    rec.add_step(
        f"Decomposed {len(roads)} OSM ways into {n_segments} segments and snapped "
        f"vertices on a {snap_tolerance_m:.0f} m tolerance grid, giving "
        f"{g.number_of_nodes()} junctions"
    )
    rec.add_step(
        f"Attached {len(facilities)} facilities and {len(substations)} power assets "
        "to their nearest junction"
    )
    rec.add_step(
        f"Assigned free-flow speeds by road class: {CLASS_SPEEDS_KPH}"
    )
    rec.add_limitation(
        f"Junction snapping at {snap_tolerance_m:.0f} m can merge genuinely "
        "distinct nearby junctions, raising connectivity, or fail to merge "
        "intended ones, lowering it. Connectivity metrics are sensitive to this "
        "parameter and the sensitivity analysis varies it."
    )
    rec.add_limitation(
        "Free-flow speeds by road class are assumptions. No observed traffic "
        "speeds or capacities were used, so travel times are idealised and "
        "congestion is not represented at all."
    )
    rec.add_limitation(
        "All OSM assets remain operational_status='unverified'. Counts of "
        "substations and hospitals are counts of mapped features, not of "
        "confirmed operating assets."
    )
    for a in assumptions:
        rec.add_limitation(a)
    if ledger is not None:
        ledger.register(rec, replace=True)

    net = InfrastructureNetwork(
        grid=grid, road_graph=g, dependency_graph=dg, node_table=node_table,
        facilities=facilities, substations=substations, source="osm",
        provenance=[rec], assumptions=assumptions,
    )
    log.info("OSM network: %s", net.describe())
    return net


def _ensure_connected(g: Any) -> Any:
    """Connect isolated components to the giant component by nearest neighbour.

    Leaving a disconnected graph would make shortest-path accessibility
    undefined for many nodes. The added links are marked ``synthetic_bridge``
    so that nothing mistakes them for mapped roads, and their count is logged.
    """
    if g.number_of_nodes() == 0:
        return g
    comps = list(nx.connected_components(g))
    if len(comps) <= 1:
        return g
    comps.sort(key=len, reverse=True)
    giant = comps[0]
    giant_nodes = np.array(sorted(giant))
    gx = np.array([g.nodes[n].get("x", 0.0) for n in giant_nodes], dtype=float)
    gy = np.array([g.nodes[n].get("y", 0.0) for n in giant_nodes], dtype=float)

    n_added = 0
    for comp in comps[1:]:
        best = None
        for n in comp:
            x = float(g.nodes[n].get("x", 0.0))
            y = float(g.nodes[n].get("y", 0.0))
            d = np.hypot(gx - x, gy - y)
            j = int(np.argmin(d))
            if best is None or d[j] < best[0]:
                best = (float(d[j]), n, int(giant_nodes[j]))
        if best is None:
            continue
        dist, u, v = best
        g.add_edge(
            u, v, length_m=dist, road_class="synthetic_bridge",
            speed_kph=DEFAULT_SPEED_KPH,
            travel_time_min=dist / 1000.0 / DEFAULT_SPEED_KPH * 60.0,
            bridge=False, importance=0.1, synthetic_bridge=True,
        )
        n_added += 1
    log.info(
        "connected %d isolated component(s) to the giant component with "
        "synthetic_bridge links", n_added,
    )
    return g


def _parse_osm_capacity(tags: dict[str, Any]) -> float | None:
    for key in ("capacity", "power:capacity", "rating"):
        v = tags.get(key)
        if v is None:
            continue
        try:
            return float(str(v).split()[0])
        except Exception:
            continue
    return None


def _parse_osm_voltage(tags: dict[str, Any]) -> int | None:
    v = tags.get("voltage")
    if v is None:
        return None
    try:
        return int(float(str(v).split(";")[0]) / 1000.0)
    except Exception:
        return None


def _parse_osm_beds(tags: dict[str, Any]) -> int | None:
    for key in ("beds", "capacity:beds", "capacity"):
        v = tags.get(key)
        if v is None:
            continue
        try:
            return int(float(str(v).split()[0]))
        except Exception:
            continue
    return None


def build_network(
    scenario, ledger: ProvenanceLedger | None = None
) -> InfrastructureNetwork:
    """Dispatch to the OSM or synthetic builder based on what was acquired."""
    if ledger is None:
        ledger = getattr(scenario, "ledger", None)
    if getattr(scenario, "osm_features", None):
        return build_network_from_osm(scenario.grid, scenario.osm_features, ledger)
    if getattr(scenario, "synthetic_nodes", None):
        return build_network_from_synthetic(
            scenario.grid, scenario.synthetic_nodes, scenario.synthetic_edges,
            scenario.facilities, scenario.substations, ledger,
        )
    raise ValueError(
        "scenario contains neither OSM features nor synthetic infrastructure; "
        "no network can be built"
    )
