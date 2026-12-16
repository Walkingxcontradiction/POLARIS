r"""A routable road network for the upper Beas valley.

Why this is built here rather than reused from POLARIS
------------------------------------------------------
POLARIS builds an abstract infrastructure network whose nodes are facilities
and whose edges are dependencies. GEOFF needs something different: a
*routable* graph whose edges are road segments with a travel time that
responds to snow. The question GEOFF asks, how long it takes to reach a
hospital when a road is under 30 cm of snow, cannot be answered on a
dependency graph.

Building the graph
------------------
OSM ways share nodes at junctions. The graph is built by splitting every way
at coordinates shared with another way, so the result is a genuine network
rather than a bundle of disconnected lines. Edge length is geodesic and edge
**climb** comes from the DEM, because a 12% grade is the difference between a
road that stays open in snow and one that does not.

Travel time is distance over a class-dependent speed, scaled by a condition
factor. On this terrain the speeds are deliberately low: 40 km/h on a primary
mountain road rather than the 80 km/h a flat-country default would assume.

What this is not
----------------
There are no turn restrictions, no one-way handling, no junction delays and
no traffic. Travel times are therefore optimistic in absolute terms, and
GEOFF presents them as *comparative*: the ratio between a clear day and a
storm is far more trustworthy than either number alone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.impact.network")

#: Road classes that carry motor traffic. Footways and steps are excluded
#: from routing: an ambulance cannot use them, and including them would
#: invent connections that do not exist for the journeys GEOFF models.
ROUTABLE_CLASSES = frozenset({
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "unclassified", "residential", "service", "track",
    "motorway_link", "trunk_link", "primary_link", "secondary_link",
    "tertiary_link", "living_street", "road",
})

_LINK_PARENT = {
    "motorway_link": "motorway", "trunk_link": "trunk",
    "primary_link": "primary", "secondary_link": "secondary",
    "tertiary_link": "tertiary", "living_street": "residential",
    "road": "unclassified",
}


@dataclass
class RoadCondition:
    """How the network is performing, per road class.

    ``factors`` maps a road class to a speed multiplier and ``closed`` lists
    classes that are impassable. Both are derived from snow depth by
    :meth:`from_snow`, but can be set directly for a scenario.
    """

    name: str = "clear"
    factors: dict[str, float] = field(default_factory=dict)
    closed: set[str] = field(default_factory=set)
    snow_depth_cm: float | None = None
    basis: str = ""

    def factor_for(self, road_class: str) -> float:
        cls = _LINK_PARENT.get(road_class, road_class)
        if cls in self.closed:
            return 0.0
        return self.factors.get(cls, 1.0)

    @classmethod
    def clear(cls) -> "RoadCondition":
        return cls(name="clear", basis="No snow effect applied.")

    @classmethod
    def from_snow(
        cls, snow_depth_cm: float, is_snowing: bool = True
    ) -> "RoadCondition":
        """Derive road conditions from lying snow depth.

        Closure thresholds are per road class, because a trunk road is
        ploughed and a track is not. These are *planning assumptions*
        calibrated to general Himalayan winter practice, not a published
        standard and not the Border Roads Organisation's actual criteria,
        which GEOFF does not have. They are stated so they can be argued
        with and changed.
        """
        factors: dict[str, float] = {}
        closed: set[str] = set()
        for road_class, threshold in gcfg.ROAD_CLOSURE_SNOW_CM.items():
            if snow_depth_cm >= threshold:
                closed.add(road_class)
                continue
            ratio = snow_depth_cm / max(threshold, 1e-6)
            if snow_depth_cm < 1.0:
                f = gcfg.WINTER_SPEED_FACTORS["clear"] if not is_snowing else 0.9
            elif ratio < 0.3:
                f = gcfg.WINTER_SPEED_FACTORS["light_snow"]
            elif ratio < 0.7:
                f = gcfg.WINTER_SPEED_FACTORS["heavy_snow"]
            else:
                f = gcfg.WINTER_SPEED_FACTORS["ice"]
            factors[road_class] = f

        name = ("clear" if snow_depth_cm < 1 else
                "light snow" if snow_depth_cm < 10 else
                "heavy snow" if snow_depth_cm < 25 else "severe snow")
        return cls(
            name=name, factors=factors, closed=closed,
            snow_depth_cm=float(snow_depth_cm),
            basis=(
                f"{snow_depth_cm:.0f} cm lying snow. Closure thresholds are "
                "per road class and are GEOFF planning assumptions, not "
                "published criteria from any road authority."
            ),
        )


@dataclass
class RoadNetwork:
    """A routable graph of the valley's roads."""

    graph: Any = None
    node_coords: dict[int, tuple[float, float]] = field(default_factory=dict)
    node_elev: dict[int, float] = field(default_factory=dict)
    n_nodes: int = 0
    n_edges: int = 0
    components: int = 0
    largest_component_frac: float = 0.0
    total_length_km: float = 0.0
    warnings: list[str] = field(default_factory=list)

    #: Nodes belonging to components that contain at least one essential
    #: facility. Set by :func:`mark_routable_core`.
    core_nodes: set[int] = field(default_factory=set)

    #: Coordinate arrays for snapping, built once per candidate set.
    #: Rebuilding them inside every call made a scenario sweep scan the
    #: 20,000-node dictionary 132 times per run, which is the difference
    #: between a slider that answers and one that does not.
    _snap_index: dict[int, tuple[np.ndarray, np.ndarray, int, int]] = field(
        default_factory=dict, repr=False
    )

    #: Sparse adjacency matrices, one per edge weight, rebuilt whenever
    #: :func:`apply_condition` writes new travel times. Without this every
    #: routing call converted the whole graph from Python dicts, which was
    #: most of the cost of a single scenario evaluation.
    _matrix_cache: dict[str, Any] = field(default_factory=dict, repr=False)
    _condition_stamp: int = field(default=0, repr=False)
    #: Speed factor per road class for the condition last applied.
    _condition_factors: dict[str, float] = field(default_factory=dict, repr=False)
    #: Edge arrays in canonical CSR order, built once and reused across
    #: conditions: the graph's structure never changes, only its weights.
    _structure_cache: Any = field(default=None, repr=False)
    #: Flat edge references and arrays for fast condition application.
    _flat_cache: Any = field(default=None, repr=False)

    #: Snapped node per (candidate set, point), so the same 132 settlements
    #: are not re-snapped on every road condition.
    _nearest_cache: dict[Any, Any] = field(default_factory=dict, repr=False)

    def _index_for(
        self, restrict_to: set[int] | None
    ) -> tuple[np.ndarray, np.ndarray]:
        """Node ids and lon/lat arrays for a candidate set, cached."""
        key = id(restrict_to) if restrict_to is not None else 0
        cached = self._snap_index.get(key)
        n_coords = len(self.node_coords)
        if cached is not None:
            ids, pts, n_cached, n_restrict = cached
            if (
                n_cached == n_coords
                and n_restrict == (len(restrict_to) if restrict_to is not None else -1)
            ):
                return ids, pts
        ids = np.fromiter(
            (i for i in self.node_coords
             if restrict_to is None or i in restrict_to),
            dtype=int,
        )
        pts = np.array([self.node_coords[i] for i in ids], dtype=float).reshape(-1, 2)
        self._snap_index[key] = (
            ids, pts, n_coords,
            len(restrict_to) if restrict_to is not None else -1,
        )
        return ids, pts

    def nearest_node(
        self, lon: float, lat: float, restrict_to: set[int] | None = None
    ) -> int | None:
        """Snap a point to the nearest graph node.

        ``restrict_to`` limits the candidates, which matters more than it
        sounds. The OSM extract leaves 23 disconnected fragments, mostly
        short service loops whose junction with the through road lies just
        outside the study boundary. Solang Valley sat 43 m from a seven-node
        fragment and 400 m from the highway, so an unrestricted snap put it
        on the fragment and GEOFF reported one of the valley's best-known
        destinations as having no road access at all. Restricting the snap
        to the routable core fixes that, and is the difference between a
        plausible-looking wrong answer and a right one.
        """
        if not self.node_coords:
            return None
        ids, pts = self._index_for(restrict_to)
        if not ids.size:
            return None
        cache_key = (
            id(restrict_to) if restrict_to is not None else 0,
            len(ids), round(float(lon), 6), round(float(lat), 6),
        )
        cached = self._nearest_cache.get(cache_key)
        if cached is not None:
            return int(cached)
        # planar approximation: over 40 km of valley the distortion is far
        # below the snapping tolerance that matters here
        d = ((pts[:, 0] - lon) * np.cos(np.radians(lat))) ** 2 + (pts[:, 1] - lat) ** 2
        node = int(ids[int(np.argmin(d))])
        if len(self._nearest_cache) > 50_000:
            self._nearest_cache.clear()
        self._nearest_cache[cache_key] = node
        return node

    def snap_distance_m(self, node: int, lon: float, lat: float) -> float:
        nl, na = self.node_coords[node]
        return float(np.hypot(
            (nl - lon) * 111_320.0 * np.cos(np.radians(na)),
            (na - lat) * 110_540.0,
        ))

    def summary(self) -> dict[str, Any]:
        return {
            "nodes": self.n_nodes, "edges": self.n_edges,
            "components": self.components,
            "largest_component_frac": round(self.largest_component_frac, 3),
            "total_length_km": round(self.total_length_km, 1),
            "warnings": list(self.warnings),
        }


def _haversine_m(lon1, lat1, lon2, lat2) -> float:
    r = 6_371_000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp = p2 - p1
    dl = np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return float(2 * r * np.arcsin(np.sqrt(a)))


def build_road_network(
    bundle, terrain=None, snap_decimals: int = 5
) -> RoadNetwork:
    """Build a routable graph from the OSM road features.

    ``snap_decimals`` controls junction detection: coordinates are rounded to
    this many decimal degrees (five is about 1 m) before being matched, so
    two ways that meet at a junction share a node. Without the rounding,
    floating-point differences in otherwise identical coordinates leave the
    network as a pile of disconnected ways, and every accessibility result
    becomes meaningless.
    """
    import networkx as nx

    g = nx.Graph()
    coords: dict[int, tuple[float, float]] = {}
    key_to_id: dict[tuple[float, float], int] = {}
    next_id = 0
    total_m = 0.0
    skipped = 0

    def node_for(lon: float, lat: float) -> int:
        nonlocal next_id
        key = (round(lon, snap_decimals), round(lat, snap_decimals))
        if key not in key_to_id:
            key_to_id[key] = next_id
            coords[next_id] = (float(lon), float(lat))
            next_id += 1
        return key_to_id[key]

    for f in bundle.roads:
        cls = _LINK_PARENT.get(f.road_class, f.road_class)
        if f.road_class not in ROUTABLE_CLASSES:
            skipped += 1
            continue
        geom = f.geometry or []
        if len(geom) < 2:
            continue
        speed = gcfg.MOUNTAIN_ROAD_SPEEDS_KPH.get(cls, 20.0)
        for (lon1, lat1), (lon2, lat2) in zip(geom[:-1], geom[1:]):
            a, b = node_for(lon1, lat1), node_for(lon2, lat2)
            if a == b:
                continue
            length = _haversine_m(lon1, lat1, lon2, lat2)
            if length <= 0:
                continue
            total_m += length
            if g.has_edge(a, b):
                # keep the faster classification where two ways overlap
                if g[a][b]["speed_kph"] >= speed:
                    continue
            g.add_edge(
                a, b, length_m=length, road_class=cls, speed_kph=speed,
                osm_id=f.osm_id, name=f.name,
                is_bridge=f.is_bridge, is_tunnel=f.is_tunnel,
                base_time_min=length / 1000.0 / speed * 60.0,
            )

    elev: dict[int, float] = {}
    if terrain is not None and coords:
        ids = list(coords)
        lons = np.array([coords[i][0] for i in ids])
        lats = np.array([coords[i][1] for i in ids])
        zs = np.asarray(terrain.sample_bilinear(lons, lats), dtype=float)
        elev = {i: float(z) for i, z in zip(ids, zs)}
        # The DEM has 30 m posts, so an edge shorter than that cannot
        # resolve a gradient: bilinear interpolation across one steep cell
        # gave 444 edges above 60% and a maximum of 178%, which is a 60
        # degree road. Those are sampling artefacts, not terrain. Gradient
        # is recorded only where the baseline is long enough to mean
        # something, and left as None elsewhere rather than filled with a
        # number that looks real.
        min_baseline_m = 30.0
        unresolved = 0
        for a, b, d in g.edges(data=True):
            dz = abs(elev.get(a, 0.0) - elev.get(b, 0.0))
            d["climb_m"] = dz
            if d["length_m"] >= min_baseline_m:
                d["gradient_pct"] = 100.0 * dz / d["length_m"]
            else:
                d["gradient_pct"] = None
                unresolved += 1
        if unresolved:
            log.info(
                "%d of %d edges are shorter than the %.0f m DEM baseline; "
                "their gradients are left undefined",
                unresolved, g.number_of_edges(), min_baseline_m,
            )

    short_edges = sum(
        1 for _, _, d in g.edges(data=True) if d.get("gradient_pct") is None
    ) if terrain is not None else 0

    comps = list(nx.connected_components(g)) if g.number_of_nodes() else []
    largest = max((len(c) for c in comps), default=0)
    warnings: list[str] = []
    if len(comps) > 1:
        warnings.append(
            f"The road graph has {len(comps)} disconnected components; the "
            f"largest holds {100.0 * largest / max(g.number_of_nodes(), 1):.0f}% "
            "of nodes. Fragments are usually ways whose junction lies just "
            "outside the study boundary. Journeys that would cross between "
            "components are reported as unreachable, which overstates "
            "isolation for those few places."
        )
    if short_edges:
        warnings.append(
            f"{short_edges} edges are shorter than the DEM's 30 m post "
            "spacing, so their gradient cannot be resolved and is left "
            "undefined rather than estimated. Edge length and travel time "
            "are unaffected."
        )
    if skipped:
        warnings.append(
            f"{skipped} ways were excluded as not motorable (paths, "
            "footways, steps). Pedestrian access may exist where GEOFF "
            "reports a road journey as impossible."
        )

    net = RoadNetwork(
        graph=g, node_coords=coords, node_elev=elev,
        n_nodes=g.number_of_nodes(), n_edges=g.number_of_edges(),
        components=len(comps),
        largest_component_frac=largest / max(g.number_of_nodes(), 1),
        total_length_km=total_m / 1000.0, warnings=warnings,
    )
    log.info("road network: %s", net.summary())
    return net


#: Speed of movement over a road closed to vehicles: on foot, or by a
#: tracked or chained vehicle, through lying snow. Used for the "effective"
#: travel time described below.
OVER_SNOW_SPEED_KPH = 3.0


def apply_condition(net: RoadNetwork, condition: RoadCondition) -> None:
    """Set each edge's travel times for the given road condition.

    Two times are written, because they answer different questions and
    conflating them produces a cliff that is an artefact of the model
    rather than a property of the valley.

    ``travel_time_min`` is **vehicle** time. A closed class gets infinite
    time rather than being deleted, so the graph's structure is unchanged
    between scenarios and results stay comparable edge for edge.

    ``effective_time_min`` allows movement over a closed segment at walking
    pace through snow. This matters because the class-uniform closure model
    shuts residential streets at 15 cm, and since nearly every settlement
    reaches the network through a local road, vehicle access to all 132 of
    them vanishes at once somewhere around 25 to 30 cm. That cliff says more
    about the thresholds than about Manali: in reality the last few hundred
    metres into a village are walked, dug out or driven in a tractor long
    before the village is genuinely unreachable. The effective time keeps a
    graded signal where the vehicle time saturates.
    """
    rec = _flat_edges(net)
    if not rec["edges"]:
        net._condition_stamp += 1
        net._condition_factors = {}
        net._matrix_cache.clear()
        return
    # One factor per distinct road class, then a NumPy gather for every edge.
    # Writing the four attributes back is then the only Python loop left;
    # walking g.edges(data=True) and calling factor_for per edge instead was
    # three times slower and sat under every scenario and lab fit.
    names = rec["names"]
    lut = np.array([condition.factor_for(c) for c in names], dtype=float)
    f = lut[rec["code"]]
    with np.errstate(divide="ignore", invalid="ignore"):
        vehicle = rec["base"] / np.where(f > 0, f, 1.0)
        on_foot = rec["length"] / 1000.0 / OVER_SNOW_SPEED_KPH * 60.0
        travel = np.where(f <= 0, np.inf, vehicle)
        effective = np.where(f <= 0, on_foot, travel)
    for d, a, b, c in zip(
        rec["edges"], f.tolist(), travel.tolist(), effective.tolist()
    ):
        d["condition_factor"] = a
        d["travel_time_min"] = b
        d["effective_time_min"] = c
    # New weights make any cached adjacency matrix stale.
    net._condition_stamp += 1
    net._condition_factors = {c: float(v) for c, v in zip(names, lut)}
    net._matrix_cache.clear()


def _flat_edges(net: RoadNetwork) -> dict[str, Any]:
    """The graph's edges as parallel arrays and dict references, cached.

    Built once per graph structure and reused by :func:`apply_condition`.
    Road classes are stored as integer codes into ``names`` so applying a
    condition is one lookup per class rather than one per edge.
    """
    g = net.graph
    # Cheap key: node count is O(1) in NetworkX; number_of_edges() is not
    # (it walks the adjacency), and calling it here cost more than the work
    # the cache avoids. The graph's structure is fixed once built.
    key = (id(g), len(g))
    cache = net._flat_cache
    if cache is not None and cache.get("key") == key:
        return cache

    edges: list[Any] = []
    classes: list[str] = []
    base: list[float] = []
    length: list[float] = []
    for _, _, d in g.edges(data=True):
        edges.append(d)
        classes.append(str(d.get("road_class", "")))
        base.append(float(d.get("base_time_min", 0.0)))
        length.append(float(d.get("length_m", 0.0)))
    names = sorted(set(classes))
    index = {c: i for i, c in enumerate(names)}
    rec = {
        "key": key, "edges": edges, "names": names,
        "code": np.array([index[c] for c in classes], dtype=np.int64),
        "base": np.asarray(base, dtype=float),
        "length": np.asarray(length, dtype=float),
    }
    net._flat_cache = rec
    return rec


def mark_routable_core(net: RoadNetwork, facility_points: Iterable[dict]) -> int:
    """Flag the graph components that contain at least one facility.

    Everything a journey-to-care question can reach lives in these
    components. Snapping settlements anywhere else guarantees a false
    report of isolation, so this is computed once and reused.

    Returns the number of nodes in the core.
    """
    import networkx as nx

    comps = list(nx.connected_components(net.graph))
    fac_nodes = set()
    for f in facility_points:
        n = net.nearest_node(f["position"][0], f["position"][1])
        if n is not None:
            fac_nodes.add(n)
    core: set[int] = set()
    for c in comps:
        if c & fac_nodes:
            core |= c
    if not core and comps:
        # No facility snapped into any component, which should not happen;
        # fall back to the largest so the rest of the analysis still runs,
        # and say so rather than failing silently.
        core = max(comps, key=len)
        net.warnings.append(
            "No facility snapped into any road component; the largest "
            "component was used as the routable core. Treat all "
            "accessibility results from this run as unreliable."
        )
    net.core_nodes = core
    log.info(
        "routable core: %d of %d nodes (%.1f%%) across components holding "
        "a facility", len(core), net.n_nodes, 100.0 * len(core) / max(net.n_nodes, 1),
    )
    return len(core)
