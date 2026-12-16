"""Deck.gl layer data for the Manali digital twin.

Turns the OSM infrastructure bundle and GEOFF's modelled fields into the
arrays a browser component draws. Three principles govern what goes in:

**Everything drawn is traceable.** Each feature carries its OSM id, so any
marker on the twin can be checked against the source. Features GEOFF has not
verified carry ``operational_status: "unverified"`` and the view says so;
a hospital marker means OSM records a hospital there, not that GEOFF has
confirmed it is open.

**Nothing is invented to fill a gap.** Only three of the 132 settlements in
the study area carry a population tag. GEOFF draws the three with their
populations and the rest without, rather than estimating the missing 129 and
drawing them all the same size. A map that looks complete when the data is
not is worse than one that visibly has holes.

**Elevation is attached from the DEM, not from OSM.** OSM elevation tags are
sparse and inconsistent. Draping every feature on the Copernicus DEM gives
one consistent vertical datum, which matters because the twin is 3D and a
marker floating 200 m above its hillside is immediately, obviously wrong.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.twin.layers")

#: Marker styling per feature kind. Radii are in METRES on the ground, not
#: pixels, so a marker keeps its real footprint as the camera moves; the
#: pixel clamps in the component stop them vanishing when zoomed out or
#: swallowing the valley when zoomed in. The values are deliberately small:
#: a 150 m circle covers a whole village at close range and stops being a
#: marker at all. Colours come from the GEOFF palette so the
#: twin and the rest of the interface agree; ice-blue and cyan for the
#: everyday network, amber for care and rescue, which is where the eye should
#: go first in an emergency view.
KIND_STYLE: dict[str, dict[str, Any]] = {
    "hospital":     {"color": [255, 183, 77],  "radius": 78, "priority": 1,
                     "label": "Hospital"},
    "clinic":       {"color": [255, 205, 120], "radius": 58, "priority": 2,
                     "label": "Clinic"},
    "doctors":      {"color": [245, 212, 160], "radius": 48,  "priority": 3,
                     "label": "Doctor"},
    "pharmacy":     {"color": [226, 205, 170], "radius": 40,  "priority": 4,
                     "label": "Pharmacy"},
    "police":       {"color": [125, 211, 252], "radius": 52,  "priority": 3,
                     "label": "Police"},
    "fire_station": {"color": [252, 146, 108], "radius": 52,  "priority": 2,
                     "label": "Fire station"},
    "shelter":      {"color": [167, 243, 208], "radius": 48,  "priority": 3,
                     "label": "Shelter"},
    "settlement":   {"color": [203, 213, 225], "radius": 60, "priority": 2,
                     "label": "Settlement"},
    "mountain_pass":{"color": [248, 180, 217], "radius": 66, "priority": 2,
                     "label": "Mountain pass"},
    "peak":         {"color": [148, 163, 184], "radius": 32,  "priority": 5,
                     "label": "Peak"},
    "accommodation":{"color": [148, 163, 184], "radius": 26,  "priority": 6,
                     "label": "Accommodation"},
    "power":        {"color": [196, 181, 253], "radius": 40,  "priority": 4,
                     "label": "Power"},
}

#: Road rendering by OSM class. Width is in metres so it scales with the
#: terrain rather than staying a constant number of pixels as the camera
#: pulls back, which would turn the valley into a solid mat of lines.
ROAD_STYLE: dict[str, dict[str, Any]] = {
    "trunk":        {"color": [255, 214, 140], "width": 26, "tier": "primary"},
    "primary":      {"color": [255, 204, 120], "width": 22, "tier": "primary"},
    "secondary":    {"color": [226, 232, 240], "width": 16, "tier": "secondary"},
    "tertiary":     {"color": [186, 200, 216], "width": 12, "tier": "secondary"},
    "unclassified": {"color": [148, 163, 184], "width": 8,  "tier": "local"},
    "residential":  {"color": [140, 155, 175], "width": 7,  "tier": "local"},
    "service":      {"color": [120, 134, 152], "width": 5,  "tier": "local"},
    "track":        {"color": [122, 118, 104], "width": 5,  "tier": "track"},
    "path":         {"color": [116, 125, 136], "width": 3,  "tier": "track"},
    "footway":      {"color": [116, 125, 136], "width": 3,  "tier": "track"},
    "steps":        {"color": [116, 125, 136], "width": 3,  "tier": "track"},
}
_ROAD_DEFAULT = {"color": [130, 142, 158], "width": 6, "tier": "local"}

RIVER_STYLE = {
    "river":  {"color": [96, 165, 250], "width": 18},
    "stream": {"color": [125, 190, 250], "width": 7},
    "canal":  {"color": [110, 180, 250], "width": 9},
}
_RIVER_DEFAULT = {"color": [110, 180, 250], "width": 6}


@dataclass
class TwinLayers:
    """Everything the browser component draws, plus what it must disclose."""

    points: list[dict[str, Any]] = field(default_factory=list)
    roads: list[dict[str, Any]] = field(default_factory=list)
    rivers: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    disclosures: list[str] = field(default_factory=list)
    attribution: str = ""

    def summary(self) -> dict[str, Any]:
        return {
            "points": len(self.points),
            "road_segments": len(self.roads),
            "river_segments": len(self.rivers),
            "by_kind": dict(self.counts),
            "disclosures": list(self.disclosures),
        }


def _drape(terrain, lon, lat) -> np.ndarray:
    """Attach DEM elevation to coordinates, returning metres."""
    if terrain is None:
        return np.zeros(np.size(lon), dtype=float)
    return np.asarray(terrain.sample_bilinear(lon, lat), dtype=float)


def _simplify(coords: list[tuple[float, float]], tol_deg: float) -> list[list[float]]:
    """Drop vertices that add nothing at the twin's viewing scale.

    Douglas-Peucker on the OSM geometry. The study area holds 666 road ways
    and 632 river segments at full OSM vertex density; sending every vertex
    makes the component sluggish to no visible benefit, because the extra
    detail is far below one screen pixel. The tolerance is in degrees, about
    2 m at this latitude by default, which is finer than the DEM cell the
    lines are draped on.
    """
    if len(coords) <= 2:
        return [[float(x), float(y)] for x, y in coords]

    pts = np.asarray(coords, dtype=float)
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        ab = b - a
        norm = float(np.hypot(*ab))
        seg = pts[i + 1:j]
        if norm < 1e-12:
            d = np.hypot(*(seg - a).T)
        else:
            # explicit 2-D scalar cross: numpy 2 removed np.cross for
            # 2-vectors, and the 3-D form would need padding on every call
            rel = seg - a
            d = np.abs(ab[0] * rel[:, 1] - ab[1] * rel[:, 0]) / norm
        k = int(np.argmax(d))
        if d[k] > tol_deg:
            idx = i + 1 + k
            keep[idx] = True
            stack.append((i, idx))
            stack.append((idx, j))
    return [[float(x), float(y)] for x, y in pts[keep]]


def _clip_to_bbox(
    coords: list[tuple[float, float]], bbox: tuple[float, float, float, float]
) -> list[list[list[float]]]:
    """Split a polyline into the pieces that lie inside ``bbox``.

    OSM ways do not stop at a study boundary: a river queried for the upper
    Beas valley arrives with its whole downstream course attached, and drawn
    against terrain that stops at the boundary it hangs in empty space, which
    looks like a rendering fault rather than a data extent.

    Segments crossing the boundary are cut at the crossing point rather than
    dropped, so a road does not visibly stop short of the edge it actually
    reaches. Returns a list of pieces, because a way may leave and re-enter.
    """
    w, s_, e, n = bbox

    def inside(pt: tuple[float, float]) -> bool:
        return w <= pt[0] <= e and s_ <= pt[1] <= n

    def crossing(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
        """Point where segment a-b meets the boundary, by bisection.

        Bisection rather than analytic clipping: it is a handful of
        iterations on a short segment, it cannot produce the degenerate
        cases that Cohen-Sutherland corner handling is riddled with, and
        20 steps resolve the crossing to well under a metre.
        """
        lo, hi = 0.0, 1.0
        a_in = inside(a)
        for _ in range(20):
            mid = 0.5 * (lo + hi)
            pt = (a[0] + (b[0] - a[0]) * mid, a[1] + (b[1] - a[1]) * mid)
            if inside(pt) == a_in:
                lo = mid
            else:
                hi = mid
        t = 0.5 * (lo + hi)
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    pieces: list[list[list[float]]] = []
    current: list[list[float]] = []
    for i, pt in enumerate(coords):
        if inside(pt):
            if not current and i > 0 and not inside(coords[i - 1]):
                cx, cy = crossing(coords[i - 1], pt)
                current.append([float(cx), float(cy)])
            current.append([float(pt[0]), float(pt[1])])
        else:
            if current:
                cx, cy = crossing(coords[i - 1], pt)
                current.append([float(cx), float(cy)])
                if len(current) >= 2:
                    pieces.append(current)
                current = []
    if len(current) >= 2:
        pieces.append(current)
    return pieces


#: Kinds that may carry an always-on text label. Everything else is still
#: drawn, clickable and in the tooltip; it simply does not shout its name.
#: Peaks and accommodation are excluded deliberately: there are 88 and 207 of
#: them, they are not what the twin is for, and labelling them buries the
#: hospitals.
LABELLED_KINDS = frozenset({
    "hospital", "clinic", "mountain_pass", "settlement",
    "police", "fire_station", "shelter",
})


def _dedupe_labels(
    points: list[dict[str, Any]],
    min_separation_deg: float = 0.013,
    max_labels: int = 20,
) -> None:
    """Mark which points may carry a text label, by greedy spatial thinning.

    Manali town holds seven health facilities within a few hundred metres.
    Labelling all of them writes seven names over the same pixels and the
    result is unreadable, which is worse than labelling one, because an
    unreadable pile also obscures the terrain beneath it.

    Points are taken in priority order (hospitals before clinics, settlements
    with a known population before those without) and a point is labelled
    only if no already-labelled point lies within ``min_separation_deg``,
    about 1.2 km here, up to ``max_labels`` in total. Everything keeps its
    marker, its tooltip and its inspector entry; only the always-on text is
    thinned, because text is the one thing that cannot overlap and remain
    useful.
    """
    for p in points:
        p["label_visible"] = False

    chosen: list[tuple[float, float]] = []
    ordered = sorted(
        (p for p in points
         if p.get("name") and p["kind"] in LABELLED_KINDS),
        key=lambda q: (q["priority"], -(q.get("population") or 0)),
    )
    for p in ordered:
        if len(chosen) >= max_labels:
            break
        lon, lat = p["position"][0], p["position"][1]
        if any(abs(lon - cl) < min_separation_deg and abs(lat - ca) < min_separation_deg
               for cl, ca in chosen):
            continue
        p["label_visible"] = True
        chosen.append((lon, lat))


def build_twin_layers(
    bundle,
    terrain=None,
    simplify_tolerance_deg: float = 2e-5,
    include_kinds: Iterable[str] | None = None,
    study_bbox: tuple[float, float, float, float] | None = None,
) -> TwinLayers:
    """Convert an infrastructure bundle into deck.gl-ready layer data.

    ``study_bbox`` clips geometry to the study area. Without it, ways whose
    OSM extent runs past the boundary are drawn beyond the edge of the
    terrain and appear to float.
    """
    if study_bbox is None:
        study_bbox = gcfg.STUDY_AREAS[gcfg.DEFAULT_STUDY_AREA].bbox
    layers = TwinLayers()
    counts: dict[str, int] = {}
    wanted = set(include_kinds) if include_kinds else None

    # ---- point features -----------------------------------------------
    point_kinds = set(KIND_STYLE)
    pts = [f for f in bundle.features if f.kind in point_kinds]
    if wanted:
        pts = [f for f in pts if f.kind in wanted]
    if study_bbox:
        bw, bs, be, bn = study_bbox
        pts = [f for f in pts if bw <= f.lon <= be and bs <= f.lat <= bn]
    if pts:
        lons = np.array([f.lon for f in pts], dtype=float)
        lats = np.array([f.lat for f in pts], dtype=float)
        elevs = _drape(terrain, lons, lats)
        n_with_pop = 0
        for f, z in zip(pts, elevs):
            style = KIND_STYLE[f.kind]
            pop = f.tags.get("population")
            try:
                pop = int(str(pop)) if pop is not None else None
            except (TypeError, ValueError):
                pop = None
            if pop:
                n_with_pop += 1
            layers.points.append({
                "osm_id": f.osm_id,
                "kind": f.kind,
                "kind_label": style["label"],
                "name": f.name or style["label"],
                "position": [float(f.lon), float(f.lat), float(z)],
                "elevation_m": round(float(z), 0),
                "color": list(style["color"]),
                "radius": style["radius"],
                "priority": style["priority"],
                "population": pop,
                "beds": f.tags.get("beds"),
                "operational_status": f.operational_status,
                # OSM's own elevation tag, kept separately so the twin can be
                # cross-checked against an independent figure where one exists
                "osm_ele": f.tags.get("ele"),
            })
            counts[f.kind] = counts.get(f.kind, 0) + 1

        _dedupe_labels(layers.points)
        n_settle = counts.get("settlement", 0)
        if n_settle and n_with_pop < n_settle:
            layers.disclosures.append(
                f"{n_with_pop} of {n_settle} settlements carry a population "
                "tag in OpenStreetMap. GEOFF draws the rest at a uniform size "
                "rather than estimating their populations, so settlement "
                "marker size is not a population scale."
            )

    # ---- roads ----------------------------------------------------------
    bbox = tuple(study_bbox) if study_bbox else None
    for f in bundle.roads:
        if not f.geometry or len(f.geometry) < 2:
            continue
        pieces = _clip_to_bbox(f.geometry, bbox) if bbox else [list(map(list, f.geometry))]
        style = ROAD_STYLE.get(f.road_class, _ROAD_DEFAULT)
        for piece in pieces:
            simp = _simplify([(c[0], c[1]) for c in piece], simplify_tolerance_deg)
            if len(simp) < 2:
                continue
            arr = np.asarray(simp, dtype=float)
            z = _drape(terrain, arr[:, 0], arr[:, 1])
            layers.roads.append({
                "osm_id": f.osm_id,
                "name": f.name,
                "road_class": f.road_class or "unknown",
                "tier": style["tier"],
                "path": [[p[0], p[1], float(zz)] for p, zz in zip(simp, z)],
                "color": list(style["color"]),
                "width": style["width"],
                "is_bridge": f.is_bridge,
                "is_tunnel": f.is_tunnel,
                "min_elevation_m": round(float(np.min(z)), 0),
                "max_elevation_m": round(float(np.max(z)), 0),
            })
    counts["road"] = len(layers.roads)

    # ---- rivers ---------------------------------------------------------
    for f in bundle.rivers:
        if not f.geometry or len(f.geometry) < 2:
            continue
        waterway = str(f.tags.get("waterway", ""))
        style = RIVER_STYLE.get(waterway, _RIVER_DEFAULT)
        pieces = _clip_to_bbox(f.geometry, bbox) if bbox else [list(map(list, f.geometry))]
        for piece in pieces:
            simp = _simplify([(c[0], c[1]) for c in piece], simplify_tolerance_deg)
            if len(simp) < 2:
                continue
            arr = np.asarray(simp, dtype=float)
            z = _drape(terrain, arr[:, 0], arr[:, 1])
            layers.rivers.append({
                "osm_id": f.osm_id,
                "name": f.name,
                "waterway": waterway or "unknown",
                "path": [[p[0], p[1], float(zz)] for p, zz in zip(simp, z)],
                "color": list(style["color"]),
                "width": style["width"],
            })
    counts["river"] = len(layers.rivers)

    bridges = sum(1 for r in layers.roads if r["is_bridge"])
    if bridges:
        layers.disclosures.append(
            f"{bridges} road segments are tagged as bridges. Bridges are the "
            "single points whose loss severs a valley corridor, so they are "
            "drawn distinctly, but GEOFF has no data on their condition, "
            "load rating or flood clearance."
        )
    layers.disclosures.append(
        "Every feature is as recorded in OpenStreetMap and is marked "
        "unverified. A marker means OSM records a feature there; it is not a "
        "confirmation that the facility exists, is open, or is staffed."
    )
    if terrain is not None:
        layers.disclosures.append(
            "Feature elevations are sampled from the Copernicus DEM rather "
            "than taken from OSM tags, so every feature shares one vertical "
            "datum. Where OSM also records an elevation, both are shown."
        )

    layers.counts = counts
    layers.attribution = (
        "Infrastructure: OpenStreetMap contributors, ODbL. "
        "Terrain: Copernicus DEM GLO-30, ESA."
    )
    log.info("twin layers: %s", layers.summary())
    return layers


def cross_check_elevations(layers: TwinLayers) -> dict[str, Any]:
    """Compare DEM elevations against OSM ``ele`` tags where both exist.

    An independent check on the terrain. OSM elevation tags are usually
    surveyed or taken from signage, so agreement with the Copernicus DEM is
    evidence that the DEM is correctly georeferenced over this area. It is a
    weak check, since both can be wrong, but a large systematic offset would
    show up here and nowhere else in the pipeline.
    """
    pairs: list[tuple[str, float, float, bool]] = []
    for p in layers.points:
        tag = p.get("osm_ele")
        if tag is None:
            continue
        try:
            osm_z = float(str(tag).split()[0])
        except (TypeError, ValueError):
            continue
        # Peaks AND mountain passes are both sharp relief: a summit is a
        # local maximum and a col a saddle, and a 30 m cell averages the
        # ground around either. Splitting on "peak" alone put six passes in
        # the supposedly gentle group and made that group look worse than
        # the summits, which is how this classification got corrected.
        pairs.append((
            p.get("name") or p["kind"], osm_z, float(p["elevation_m"]),
            p["kind"] in ("peak", "mountain_pass"),
        ))

    if not pairs:
        return {"n": 0, "note": "no OSM elevation tags to compare against"}

    def _stats(rows: list[tuple[str, float, float, bool]]) -> dict[str, Any]:
        if not rows:
            return {"n": 0}
        d = np.array([dem - osm for _, osm, dem, _ in rows], dtype=float)
        return {
            "n": len(rows),
            "mean_difference_m": round(float(d.mean()), 1),
            "median_difference_m": round(float(np.median(d)), 1),
            "rmse_m": round(float(np.sqrt((d ** 2).mean())), 1),
            "within_30m_pct": round(float(100.0 * (np.abs(d) <= 30).mean()), 1),
        }

    peaks = [r for r in pairs if r[3]]
    others = [r for r in pairs if not r[3]]
    worst = sorted(pairs, key=lambda t: abs(t[2] - t[1]), reverse=True)[:5]

    out: dict[str, Any] = {
        "all": _stats(pairs),
        # Sharp relief (summits and cols) is separated from gentle ground. A
        # 30 m cell averages the terrain around a sharp feature, so it reads
        # low there by construction; that is a sampling property rather than
        # a georeferencing error.
        "sharp_relief": _stats(peaks),
        "gentle_relief": _stats(others),
        "largest_disagreements": [
            {"name": n, "osm_ele_m": o, "dem_m": d, "difference_m": round(d - o, 0),
             "is_peak": pk}
            for n, o, d, pk in worst
        ],
    }
    out.update(_stats(pairs))      # keep the flat keys for convenience
    n_gentle = out["gentle_relief"]["n"]
    out["interpretation"] = (
        "DEM minus OSM tag. Summits and cols are separated from gentle "
        "ground because a 30 m cell averages the terrain around a sharp "
        "feature and reads low there by construction, which is a sampling "
        "property and not a georeferencing error."
    )
    if n_gentle < 5:
        out["caveat"] = (
            f"Only {n_gentle} tagged features sit on gentle ground, which is "
            "too few to estimate a georeferencing bias. Almost every OSM "
            "elevation tag in this area is on a peak or a pass, so this "
            "check mostly measures how a 30 m DEM samples sharp relief "
            "rather than whether it is correctly registered. Read it as weak "
            "corroboration that the DEM is in the right place, not as a "
            "vertical accuracy assessment."
        )
    else:
        out["caveat"] = (
            "The gentle-relief figure is the meaningful check on "
            "georeferencing; a median near zero there indicates correct "
            "registration over this area."
        )
    return out
