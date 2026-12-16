r"""Time to Essential Services, and what a storm does to it.

The directive singles this out as a particularly important metric, and it is
the right one to single out. "Is it snowing in Manali" is answerable from a
weather app. "How long will it take someone in Koksar to reach a hospital
once the pass closes" is not, and it is the question that decides whether
anybody needs to act.

Definition
----------
For a settlement :math:`s` and the set :math:`H` of facilities of a given
kind, Time to Essential Services is

.. math:: TTES(s) = \min_{h \in H} T(s, h)

where :math:`T` is the shortest travel time through the road network under
the stated road condition. A settlement from which no facility is reachable
has :math:`TTES = \infty`, reported as isolation rather than as a large
number, because the two mean different things to anybody acting on it.

Computation
-----------
Rather than run a shortest path from every settlement, GEOFF runs one
multi-source Dijkstra outward from all facilities at once. The result is
identical, because travel time is symmetric here, and the cost is one
traversal instead of one per settlement.

Honesty about the number
------------------------
These are free-flow times on an unrestricted graph: no junction delay, no
turn restrictions, no traffic, and ploughing is represented only through a
class-wide speed factor. The absolute minutes are therefore optimistic. What
the model does represent well is the **change** between conditions, and the
*topology* of isolation, which settlements lose access first and which
single segments are responsible. GEOFF leads with those.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from .network import (
    OVER_SNOW_SPEED_KPH, RoadCondition, RoadNetwork, apply_condition,
    mark_routable_core,
)

log = get_logger("geoff.impact.accessibility")

#: Which facility kinds count as "essential services" for TTES.
ESSENTIAL_KINDS = ("hospital", "clinic")


@dataclass
class TTESResult:
    """Time to Essential Services for every settlement, under one condition."""

    condition: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    facility_kinds: tuple[str, ...] = ESSENTIAL_KINDS
    n_facilities: int = 0
    unreachable: list[str] = field(default_factory=list)
    #: Unreachable because the connecting road leaves the study extent.
    #: A limitation of the bounding box, not a finding about the valley.
    edge_effect: list[str] = field(default_factory=list)
    #: Unreachable with no motorable road nearby at all. In Himachal many
    #: hamlets are genuinely reached on foot, so this can be real.
    off_network: list[str] = field(default_factory=list)
    #: Unreachable because the roads are shut by snow. The actual finding.
    snow_closed: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    saturated: bool = False
    saturation_note: str = ""

    @property
    def reachable(self) -> list[dict[str, Any]]:
        return [r for r in self.rows if np.isfinite(r["ttes_min"])]

    def stats(self) -> dict[str, Any]:
        v = np.array([r["ttes_min"] for r in self.reachable], dtype=float)
        if not v.size:
            return {"n_reachable": 0, "n_isolated": len(self.unreachable)}
        return {
            "n_settlements": len(self.rows),
            "n_reachable": int(v.size),
            "n_isolated": len(self.unreachable),
            "n_edge_effect": len(self.edge_effect),
            "n_off_network": len(self.off_network),
            "n_snow_closed": len(self.snow_closed),
            "median_min": round(float(np.median(v)), 1),
            "mean_min": round(float(v.mean()), 1),
            "p90_min": round(float(np.percentile(v, 90)), 1),
            "worst_min": round(float(v.max()), 1),
            "over_critical": int((v > gcfg.TTES_CRITICAL_MIN).sum()),
            "critical_threshold_min": gcfg.TTES_CRITICAL_MIN,
        }

    def banded(self) -> dict[str, int]:
        """Settlements per travel-time band, isolation counted separately."""
        bands = gcfg.TTES_BANDS_MIN
        out: dict[str, int] = {}
        v = np.array([r["ttes_min"] for r in self.reachable], dtype=float)
        prev = 0
        for b in bands:
            out[f"{prev}-{b} min"] = int(((v > prev) & (v <= b)).sum())
            prev = b
        out[f"over {prev} min"] = int((v > prev).sum())
        out["vehicle access lost to snow"] = len(self.snow_closed)
        out["no motorable road nearby"] = len(self.off_network)
        out["road leaves study extent"] = len(self.edge_effect)
        return out


def _networkx_times(net: RoadNetwork, sources: Sequence[int], weight: str) -> dict[int, float]:
    """Reference implementation: NetworkX with a virtual super-source."""
    import networkx as nx

    g = net.graph
    super_id = -1
    g.add_node(super_id)
    for s in sources:
        g.add_edge(super_id, s, **{weight: 0.0})
    try:
        dist = nx.single_source_dijkstra_path_length(g, super_id, weight=weight)
    finally:
        g.remove_node(super_id)
    dist.pop(super_id, None)
    return dist


def _edge_structure(net: RoadNetwork) -> dict[str, Any]:
    """Edges in canonical CSR order, built once per graph structure.

    The graph's nodes and edges do not change between road conditions; only
    the travel-time weights do. Converting the NetworkX dicts to arrays once
    and reusing the ordering means a new condition costs a few NumPy
    operations instead of a fresh Python loop over twenty thousand edges.
    """
    from scipy.sparse import csr_matrix

    g = net.graph
    # Cheap key: node count is O(1); g.number_of_edges() walks the whole
    # adjacency and was itself most of the cost of looking this up.
    n_nodes = len(g)
    key = (id(g), n_nodes)
    st = net._structure_cache
    if st is not None and st.get("key") == key:
        return st

    nodes = np.fromiter((int(n) for n in g.nodes()), dtype=np.int64,
                        count=n_nodes)
    pos = {int(n): i for i, n in enumerate(nodes)}
    a_list, b_list, base, length, classes = [], [], [], [], []
    for a, b, d in g.edges(data=True):
        a_list.append(int(a))
        b_list.append(int(b))
        base.append(float(d.get("base_time_min", np.nan)))
        length.append(float(d.get("length_m", np.nan)))
        classes.append(str(d.get("road_class", "")))
    rows = np.array([pos[a] for a in a_list], dtype=np.int64)
    cols = np.array([pos[b] for b in b_list], dtype=np.int64)
    n = len(nodes)
    # The template's .data is the permutation that puts edges in CSR order.
    template = csr_matrix(
        (np.arange(len(rows), dtype=np.int64), (rows, cols)), shape=(n, n)
    )
    order = template.data.astype(np.int64, copy=True)
    # Road classes as small integer codes so a condition's per-edge factors
    # can be looked up with one NumPy gather instead of a Python loop.
    cls_names = sorted(set(classes))
    cls_index = {c: i for i, c in enumerate(cls_names)}
    cls_code = np.array([cls_index[c] for c in classes], dtype=np.int64)[order]
    st = {
        "key": key, "nodes": nodes, "pos": pos, "n": n,
        "base": np.asarray(base, dtype=float)[order],
        "length": np.asarray(length, dtype=float)[order],
        "cls_names": cls_names, "cls_code": cls_code,
        "indices": template.indices, "indptr": template.indptr,
        "m": len(rows),
    }
    net._structure_cache = st
    return st


def _sparse_matrices(net: RoadNetwork, weight: str):
    """CSR adjacency for one edge weight, cached per road condition.

    Closed edges carry an infinite weight; SciPy's Dijkstra treats those as
    absent, which is exactly what "closed" means for a shortest path.

    Returns ``(matrix, node_ids, node_to_row)`` or raises ``KeyError`` when
    the graph has no such weight yet, in which case the caller falls back to
    NetworkX.
    """
    from scipy.sparse import csr_matrix

    stamp = net._condition_stamp
    hit = net._matrix_cache.get(weight)
    if hit is not None and hit[0] == stamp:
        return hit[1], hit[2], hit[3]

    st = _edge_structure(net)
    factors = net._condition_factors
    if not factors or net._condition_stamp == 0:
        raise KeyError(weight)
    if not np.isfinite(st["base"]).all():
        raise KeyError(weight)
    # Factors per edge: one lookup per distinct road class (about a dozen),
    # then a gather.
    lut = np.array([factors.get(c, 1.0) for c in st["cls_names"]], dtype=float)
    f = lut[st["cls_code"]]
    with np.errstate(divide="ignore", invalid="ignore"):
        if weight == "effective_time_min":
            on_foot = (
                st["length"] / 1000.0 / OVER_SNOW_SPEED_KPH * 60.0
            )  # walking pace through snow, same as apply_condition
            data = np.where(f <= 0, on_foot, st["base"] / f)
        else:
            data = np.where(f <= 0, np.inf, st["base"] / f)
    mat = csr_matrix((data, st["indices"], st["indptr"]), shape=(st["n"], st["n"]))
    net._matrix_cache[weight] = (stamp, mat, st["nodes"], st["pos"])
    return mat, st["nodes"], st["pos"]


def _multi_source_times(
    net: RoadNetwork, sources: Sequence[int], weight: str = "travel_time_min"
) -> dict[int, float]:
    """Shortest travel time from the nearest of several sources, in one pass.

    Uses SciPy's C implementation of Dijkstra on a cached sparse matrix.
    The result is the same shortest-path distance as the NetworkX version
    (kept as :func:`_networkx_times` and used as the fallback when SciPy is
    absent or the graph has no numeric weights yet); it is roughly twenty
    times faster, which is what makes fitting the Storm Lab model and
    sweeping scenarios practical on a laptop.
    """
    if not sources:
        return {}
    g = net.graph
    if not g.number_of_nodes():
        return {}
    try:
        from scipy.sparse.csgraph import dijkstra as cs_dijkstra

        mat, nodes, pos = _sparse_matrices(net, weight)
        src = sorted({pos[int(s)] for s in sources if int(s) in pos})
        if not src:
            return {}
        dist = cs_dijkstra(
            mat, directed=bool(g.is_directed()), indices=src, min_only=True,
        )
        idx = np.flatnonzero(np.isfinite(dist))
        return {int(nodes[i]): float(dist[i]) for i in idx}
    except (ImportError, KeyError):
        return _networkx_times(net, sources, weight)


def time_to_essential_services(
    net: RoadNetwork,
    settlements: Sequence[dict[str, Any]],
    facilities: Sequence[dict[str, Any]],
    condition: RoadCondition | None = None,
    facility_kinds: Iterable[str] = ESSENTIAL_KINDS,
) -> TTESResult:
    """Compute TTES for every settlement under one road condition."""
    condition = condition or RoadCondition.clear()
    apply_condition(net, condition)

    kinds = tuple(facility_kinds)
    fac = [f for f in facilities if f.get("kind") in kinds]
    if not net.core_nodes:
        mark_routable_core(net, fac)
    fac_nodes, fac_by_node = [], {}
    for f in fac:
        n = net.nearest_node(f["position"][0], f["position"][1])
        if n is None:
            continue
        fac_nodes.append(n)
        fac_by_node.setdefault(n, f)

    result = TTESResult(
        condition=condition.name, facility_kinds=kinds, n_facilities=len(fac)
    )
    if not fac_nodes:
        result.caveats.append(
            f"No facilities of kind {kinds} are present, so TTES cannot be "
            "computed. This is a data gap, not a finding of zero access."
        )
        return result

    dist = _multi_source_times(net, fac_nodes)
    dist_eff = _multi_source_times(net, fac_nodes, weight="effective_time_min")

    #: Beyond this, a settlement is not snapped across country to the core.
    max_snap_m = 2000.0
    #: A road of any class within this distance means the settlement is
    #: served by a road; whether that road reaches a hospital is a separate
    #: question, and conflating the two is what this threshold prevents.
    local_road_m = 1500.0

    #: Whether this condition shuts any road class. The structural
    #: classification below is only meaningful when nothing is closed.
    has_closures = bool(condition.closed)

    for s in settlements:
        # snap into the routable core, not to whichever stray fragment
        # happens to be nearest; see RoadNetwork.nearest_node
        node = net.nearest_node(
            s["position"][0], s["position"][1], restrict_to=net.core_nodes
        )
        snap_m = (
            net.snap_distance_m(node, s["position"][0], s["position"][1])
            if node is not None else float("inf")
        )
        if node is None or snap_m > max_snap_m:
            t = float("inf")
        else:
            t = dist.get(node, float("inf"))
        t_eff = (
            dist_eff.get(node, float("inf"))
            if node is not None and snap_m <= max_snap_m else float("inf")
        )

        # Three states, not two. A settlement with no route to care may be
        # genuinely off the road network, or it may sit beside a road whose
        # connection to the rest of the network lies outside the study
        # extract. Reporting the second as isolation would be a finding
        # about GEOFF's bounding box dressed up as a finding about Manali.
        # Every one of the 13 settlements this first produced had an OSM
        # road within 100 to 1200 m.
        status = "reachable"
        # restrict_to=None means every road node, which is the question
        # "is there a road near this settlement": a freshly built set() here
        # used to invalidate the snap index on every call.
        nearest_any = net.nearest_node(s["position"][0], s["position"][1])
        nearest_any_m = (
            net.snap_distance_m(nearest_any, s["position"][0], s["position"][1])
            if nearest_any is not None else float("inf")
        )
        if not np.isfinite(t):
            if has_closures:
                # Under snow, unreachable means the roads are shut, which is
                # the finding. Running the structural test here as well
                # relabelled every snow-closed settlement as a boundary
                # artefact, which both hid the real result and disabled the
                # saturation guard that depends on counting them.
                status = "vehicle access lost in these conditions"
            elif nearest_any_m <= local_road_m:
                status = "road nearby but not connected within the study extent"
            else:
                status = "no motorable road nearby"
        row = {
            "name": s.get("name") or "unnamed settlement",
            "osm_id": s.get("osm_id"),
            "lon": s["position"][0], "lat": s["position"][1],
            "elevation_m": s.get("elevation_m"),
            "population": s.get("population"),
            "ttes_min": float(t),
            "ttes_effective_min": float(t_eff),
            "snap_distance_m": round(snap_m, 0) if np.isfinite(snap_m) else None,
            "reachable": bool(np.isfinite(t)),
            "status": status,
            "nearest_road_m": (
                round(nearest_any_m, 0) if np.isfinite(nearest_any_m) else None
            ),
        }
        result.rows.append(row)
        if not np.isfinite(t):
            result.unreachable.append(row["name"])
            if status.startswith("road nearby"):
                result.edge_effect.append(row["name"])
            elif status == "no motorable road nearby":
                result.off_network.append(row["name"])
            else:
                result.snow_closed.append(row["name"])

    far_snaps = sum(
        1 for r in result.rows
        if r["snap_distance_m"] is not None and r["snap_distance_m"] > 500
    )
    result.caveats = [
        "Free-flow travel times on an unrestricted graph: no junction "
        "delays, turn restrictions, one-way streets or traffic. Absolute "
        "minutes are optimistic; the change between conditions and the "
        "order in which places lose access are the trustworthy outputs.",
        f"Essential services here means {', '.join(kinds)}: "
        f"{len(fac)} facilities, all unverified OSM records.",
        f"Settlements are snapped to the routable core, the road components "
        f"that actually contain a facility, within {max_snap_m:.0f} m. "
        "Snapping to the nearest node of any component would put a "
        "settlement on a disconnected service loop and report it as cut "
        "off when it is not.",
        condition.basis or "",
    ]
    if far_snaps:
        result.caveats.append(
            f"{far_snaps} settlements lie more than 500 m from the nearest "
            "road node and were snapped to it. Their times exclude that "
            "final approach."
        )
    if result.edge_effect:
        result.caveats.append(
            f"{len(result.edge_effect)} settlements sit beside a road that "
            "is not connected to any hospital within the study extent: "
            f"{', '.join(sorted(result.edge_effect)[:6])}"
            f"{' and others' if len(result.edge_effect) > 6 else ''}. "
            "Their connecting route almost certainly runs outside the "
            "bounding box. They are reported separately and must NOT be "
            "read as isolated; that would be a finding about GEOFF's study "
            "boundary presented as a finding about the valley."
        )
    if result.off_network:
        result.caveats.append(
            f"{len(result.off_network)} settlements have no motorable road "
            "within 1.5 km. In Himachal Pradesh many hamlets are genuinely "
            "reached on foot, so this may be real rather than a data gap, "
            "but GEOFF cannot distinguish the two from OSM alone."
        )
    result.caveats = [c for c in result.caveats if c]
    # Saturation guard: when the class-uniform closure model has shut
    # almost everything, the run carries no information about which places
    # are worse off, and presenting it as a result would be misleading.
    n_real = len(result.rows) - len(result.edge_effect) - len(result.off_network)
    if n_real > 0 and len(result.reachable) / n_real < 0.1:
        result.saturated = True
        result.saturation_note = (
            f"Vehicle access is lost for {100 * (1 - len(result.reachable) / n_real):.0f}% "
            "of settlements at this depth. The closure model shuts a whole "
            "road class at once, and because nearly every settlement reaches "
            "the network through a local road, they all fail together. That "
            "cliff is a property of the thresholds, not of the valley. Use "
            "the effective times, which allow movement over closed segments "
            "on foot, and treat the vehicle figure as 'no normal vehicle "
            "access' rather than as a ranking."
        )
    log.info("TTES (%s): %s%s", condition.name, result.stats(),
             " [SATURATED]" if result.saturated else "")
    return result


def accessibility_under_conditions(
    net: RoadNetwork,
    settlements: Sequence[dict[str, Any]],
    facilities: Sequence[dict[str, Any]],
    snow_depths_cm: Sequence[float] = (0, 10, 20, 30, 45),
) -> dict[str, Any]:
    """Run TTES across a range of snow depths and report how access degrades.

    This is the comparison the absolute numbers cannot give. Reporting the
    *ratio* to the clear-weather baseline, and the depth at which each
    settlement is cut off, sidesteps the free-flow optimism: both sides of
    the comparison carry the same bias, so it largely cancels.
    """
    runs: dict[float, TTESResult] = {}
    for cm in snow_depths_cm:
        cond = RoadCondition.clear() if cm <= 0 else RoadCondition.from_snow(cm)
        runs[float(cm)] = time_to_essential_services(
            net, settlements, facilities, cond
        )

    base = runs[float(min(snow_depths_cm))]
    base_by_name = {r["name"]: r["ttes_min"] for r in base.rows}

    # Settlements that were never reachable at the baseline cannot "lose"
    # access, and listing them as cut off at 0 cm put twelve boundary
    # artefacts at the head of the most actionable table in the whole
    # application.
    never_reachable = {
        r["name"] for r in base.rows if not r["reachable"]
    }
    cutoff: dict[str, float | None] = {}
    for name in base_by_name:
        if name in never_reachable:
            continue
        cutoff[name] = None
        for cm in sorted(runs):
            row = next((r for r in runs[cm].rows if r["name"] == name), None)
            if row and not np.isfinite(row["ttes_min"]):
                cutoff[name] = cm
                break

    trajectory = []
    for cm in sorted(runs):
        r = runs[cm]
        st = r.stats()
        eff = np.array(
            [x["ttes_effective_min"] for x in r.rows
             if np.isfinite(x["ttes_effective_min"])], dtype=float,
        )
        trajectory.append({
            "snow_cm": cm,
            "median_min": st.get("median_min"),
            "p90_min": st.get("p90_min"),
            "n_isolated": st.get("n_isolated", 0),
            "over_critical": st.get("over_critical"),
            "median_effective_min": (
                round(float(np.median(eff)), 1) if eff.size else None
            ),
            "p90_effective_min": (
                round(float(np.percentile(eff, 90)), 1) if eff.size else None
            ),
            "saturated": r.saturated,
        })

    first_losses = sorted(
        ((n, c) for n, c in cutoff.items() if c is not None),
        key=lambda t: t[1],
    )
    return {
        "runs": runs,
        "trajectory": trajectory,
        "cutoff_depth_cm": cutoff,
        "first_to_lose_access": [
            {"name": n, "cut_off_at_cm": c} for n, c in first_losses[:12]
        ],
        "never_cut_off": [n for n, c in cutoff.items() if c is None],
        "excluded_never_reachable": sorted(never_reachable),
        "saturation": [
            {"snow_cm": cm, "note": runs[cm].saturation_note}
            for cm in sorted(runs) if runs[cm].saturated
        ],
        "interpretation": (
            "The depth at which each settlement loses road access is the "
            "most decision-relevant output here, because it converts a "
            "snowfall forecast directly into a list of places and a "
            "deadline. The absolute travel times carry the free-flow "
            "optimism described in the caveats; the cut-off depths depend "
            "only on the closure thresholds, which are stated planning "
            "assumptions."
        ),
    }


#: Settlements snap into the routable core within this distance; past it,
#: the road is treated as absent rather than stretched across country.
_SNAP_LIMIT_M = 2000.0


def _reachable_without_edge(
    graph: Any, start: int, u: int, v: int
) -> set[int]:
    """Nodes reachable from ``start`` when the edge ``u``-``v`` is removed.

    A breadth-first walk rather than a graph copy: the sweep asks the same
    question once per candidate bridge, and copying a 20,000-node graph each
    time is the expensive part of the naive approach.
    """
    seen = {start}
    stack = [start]
    while stack:
        here = stack.pop()
        for nxt in graph.neighbors(here):
            if (here == u and nxt == v) or (here == v and nxt == u):
                continue
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def isolation_report(
    net: RoadNetwork,
    settlements: Sequence[dict[str, Any]],
    facilities: Sequence[dict[str, Any]],
    condition: RoadCondition,
) -> dict[str, Any]:
    """Which single road segments, if lost, isolate the most people.

    A corridor valley has few alternatives, so one segment often carries
    everything above it. Finding those segments is the practical output: it
    turns "the valley is vulnerable" into a list of places to watch.

    Removing an edge can only cut anyone off if that edge is a bridge in the
    road graph: any other removal leaves the network connected, so every
    route survives and the accessibility calculation would return unchanged.
    The sweep therefore evaluates the bridges on the through route and
    splits the graph along each one, which gives exactly the same result as
    rerunning the whole calculation per edge for a fraction of the cost.
    """
    import networkx as nx

    apply_condition(net, condition)
    base = time_to_essential_services(net, settlements, facilities, condition)
    base_isolated = set(base.unreachable)

    if len(base.rows) != len(settlements):
        raise RuntimeError(
            "isolation_report expected one accessibility row per settlement"
        )

    kinds = tuple(ESSENTIAL_KINDS)
    fac_nodes: set[int] = set()
    for f in facilities:
        if f.get("kind") not in kinds:
            continue
        n = net.nearest_node(f["position"][0], f["position"][1])
        if n is not None:
            fac_nodes.add(n)

    #: The segment classes the report claims to cover: physical bridges and
    #: the through route. A residential bridge inside a housing loop is a
    #: local dead end, not a corridor failure, and is left out as before.
    candidates = {
        frozenset((a, b)): d
        for a, b, d in net.graph.edges(data=True)
        if d.get("is_bridge") or d["road_class"] in ("trunk", "primary", "secondary")
    }

    #: Where each already-reachable settlement attaches to the core. Only
    #: these can be newly cut off; places that were unreachable before the
    #: removal are reported separately as ``already_isolated``.
    settlements_at: dict[int, list[int]] = {}
    for i, s in enumerate(settlements):
        node = net.nearest_node(
            s["position"][0], s["position"][1], restrict_to=net.core_nodes
        )
        if node is not None:
            snap_m = net.snap_distance_m(node, s["position"][0], s["position"][1])
            if snap_m > _SNAP_LIMIT_M:
                node = None
        if node is not None and base.rows[i]["reachable"]:
            settlements_at.setdefault(node, []).append(i)

    tested = 0
    results = []
    for a, b in nx.bridges(net.graph):
        key = frozenset((a, b))
        if a == b or key not in candidates:
            continue
        tested += 1
        # ``nx.bridges`` guarantees the two sides are now separate
        # components. Whichever side holds no facility loses its route;
        # if both sides keep one, the corridor has redundancy here.
        side = _reachable_without_edge(net.graph, a, a, b)
        if side & fac_nodes:
            other = _reachable_without_edge(net.graph, b, a, b)
            if not other & fac_nodes:
                side = other
            else:
                continue
        rows = [i for node in side for i in settlements_at.get(node, ())]
        if not rows:
            continue
        newly = {base.rows[i]["name"] for i in rows}
        pop = sum(
            (row.get("population") or 0)
            for row in base.rows if row["name"] in newly
        )
        d = candidates[key]
        results.append({
            "osm_id": d.get("osm_id"),
            "name": d.get("name") or "unnamed",
            "road_class": d["road_class"],
            "is_bridge": bool(d.get("is_bridge")),
            "settlements_isolated": sorted(newly),
            "n_settlements": len(newly),
            "known_population_affected": pop,
            "lon": net.node_coords[a][0], "lat": net.node_coords[a][1],
        })

    results.sort(key=lambda r: (-r["n_settlements"], -r["known_population_affected"]))
    log.info("tested %d bridge segments for isolation impact", tested)
    return {
        "condition": condition.name,
        "segments_tested": tested,
        "candidate_segments": len(candidates),
        "critical_segments": results[:15],
        "n_critical": len(results),
        "already_isolated": sorted(base_isolated),
        "note": (
            "Only segments that are bridges in the road graph are tested, "
            "because removing any other segment leaves every route intact "
            "and cannot isolate anyone. That covers the bridges and trunk, "
            "primary and secondary segments that carry the valley's "
            "through traffic. Population figures count only the settlements "
            "with an OSM population tag, so they are lower bounds, not "
            "estimates."
        ),
    }
