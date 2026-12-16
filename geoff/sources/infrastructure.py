"""Infrastructure, settlement and service acquisition from OpenStreetMap.

GEOFF needs four things from OSM that nothing else supplies for a Himalayan
valley: the road corridor, the settlements along it, the health facilities
those settlements depend on, and the bridges and tunnels that are the single
points of failure on a mountain highway.

The main Overpass instance is often unreachable from restricted networks, so
this module tries a list of mirrors and records which one answered. Results
are cached, because the data changes slowly and the API is rate limited.

Verification status is carried throughout: an OSM hospital is a *mapped*
facility, and GEOFF marks every feature ``operational_status="unverified"``.
Nothing downstream may describe these as confirmed operating services.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance

log = get_logger("geoff.sources.infrastructure")

# Query kept deliberately explicit rather than generated, so a reader can see
# exactly what is requested and reproduce it by hand in Overpass Turbo.
OVERPASS_QUERY = """
[out:json][timeout:{timeout}];
(
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|track)(_link)?$"]({s},{w},{n},{e});
  node["place"~"^(city|town|village|hamlet|suburb)$"]({s},{w},{n},{e});
  node["amenity"~"^(hospital|clinic|doctors|pharmacy)$"]({s},{w},{n},{e});
  way["amenity"~"^(hospital|clinic|doctors)$"]({s},{w},{n},{e});
  node["amenity"~"^(police|fire_station)$"]({s},{w},{n},{e});
  way["amenity"~"^(police|fire_station)$"]({s},{w},{n},{e});
  node["healthcare"~"^(hospital|clinic|centre|doctor|doctors|pharmacy)$"]({s},{w},{n},{e});
  way["healthcare"~"^(hospital|clinic|centre|doctor|doctors|pharmacy)$"]({s},{w},{n},{e});
  node["emergency"="shelter"]({s},{w},{n},{e});
  node["power"~"^(substation|plant|generator)$"]({s},{w},{n},{e});
  way["power"="substation"]({s},{w},{n},{e});
  way["waterway"~"^(river|stream)$"]({s},{w},{n},{e});
  node["natural"="peak"]({s},{w},{n},{e});
  node["mountain_pass"="yes"]({s},{w},{n},{e});
  node["tourism"~"^(hotel|guest_house|hostel)$"]({s},{w},{n},{e});
);
out geom;
"""

FEATURE_KINDS = (
    "road", "settlement", "hospital", "clinic", "doctors", "pharmacy",
    "police", "fire_station", "shelter", "power", "river", "peak",
    "mountain_pass", "accommodation",
)


@dataclass
class OsmFeature:
    """One OSM feature, with verification status explicit."""

    osm_id: str
    kind: str
    lon: float
    lat: float
    name: str = ""
    tags: dict[str, Any] = field(default_factory=dict)
    geometry: list[tuple[float, float]] | None = None
    elevation_m: float | None = None
    operational_status: str = "unverified"

    @property
    def road_class(self) -> str:
        return str(self.tags.get("highway", ""))

    @property
    def is_bridge(self) -> bool:
        return str(self.tags.get("bridge", "no")).lower() not in ("no", "", "nan")

    @property
    def is_tunnel(self) -> bool:
        return str(self.tags.get("tunnel", "no")).lower() not in ("no", "", "nan")

    @property
    def population(self) -> int | None:
        for key in ("population", "population:total"):
            v = self.tags.get(key)
            if v is None:
                continue
            try:
                return int(float(str(v).replace(",", "")))
            except (TypeError, ValueError):
                continue
        return None

    @property
    def place_type(self) -> str:
        return str(self.tags.get("place", ""))

    @property
    def beds(self) -> int | None:
        for key in ("beds", "capacity:beds", "health_facility:beds"):
            v = self.tags.get(key)
            if v is None:
                continue
            try:
                return int(float(str(v)))
            except (TypeError, ValueError):
                continue
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["is_bridge"] = self.is_bridge
        d["is_tunnel"] = self.is_tunnel
        d["population"] = self.population
        return d


@dataclass
class InfrastructureBundle:
    """Everything retrieved from OSM for the study area."""

    features: list[OsmFeature] = field(default_factory=list)
    mirror_used: str = ""
    retrieved_at_utc: str = ""
    provenance: DatasetProvenance | None = None
    counts: dict[str, int] = field(default_factory=dict)

    def of_kind(self, *kinds: str) -> list[OsmFeature]:
        ks = set(kinds)
        return [f for f in self.features if f.kind in ks]

    @property
    def roads(self) -> list[OsmFeature]:
        return self.of_kind("road")

    @property
    def settlements(self) -> list[OsmFeature]:
        return self.of_kind("settlement")

    @property
    def health_facilities(self) -> list[OsmFeature]:
        return self.of_kind("hospital", "clinic", "doctors", "pharmacy")

    @property
    def emergency_services(self) -> list[OsmFeature]:
        return self.of_kind("police", "fire_station", "shelter")

    @property
    def rivers(self) -> list[OsmFeature]:
        return self.of_kind("river")

    def summary(self) -> dict[str, Any]:
        bridges = sum(1 for f in self.roads if f.is_bridge)
        tunnels = sum(1 for f in self.roads if f.is_tunnel)
        named_settlements = sum(1 for f in self.settlements if f.name)
        with_pop = sum(1 for f in self.settlements if f.population is not None)
        return {
            "n_features": len(self.features),
            "counts": dict(self.counts),
            "n_bridges": bridges,
            "n_tunnels": tunnels,
            "n_named_settlements": named_settlements,
            "n_settlements_with_population_tag": with_pop,
            "mirror_used": self.mirror_used,
            "retrieved_at_utc": self.retrieved_at_utc,
        }


def _classify(tags: dict[str, Any]) -> str:
    if "highway" in tags:
        return "road"
    if tags.get("place") in ("city", "town", "village", "hamlet", "suburb"):
        return "settlement"
    amenity = tags.get("amenity", "")
    if amenity in ("hospital", "clinic", "doctors", "pharmacy", "police", "fire_station"):
        return amenity
    # Health facilities mapped with the healthcare=* scheme only (no amenity
    # tag). Added 2026-12-16 for Gulmarg: in Jammu & Kashmir the PHC / CHC
    # buildings and nodes carry healthcare=centre plus a description, so the
    # earlier amenity-only query missed PHC Gulmarg, CHC Tangmarg, PHC Baba
    # Reshi, PHC Kunzar and PHC Hariwatnoo. Manali's cached bundle is
    # unaffected; a refreshed Manali fetch would simply find any facilities
    # tagged this way too.
    healthcare = tags.get("healthcare", "")
    if healthcare == "hospital":
        return "hospital"
    if healthcare in ("clinic", "centre"):
        return "clinic"
    if healthcare in ("doctor", "doctors"):
        return "doctors"
    if healthcare == "pharmacy":
        return "pharmacy"
    if tags.get("emergency") == "shelter":
        return "shelter"
    if tags.get("power") in ("substation", "plant", "generator"):
        return "power"
    if tags.get("waterway") in ("river", "stream"):
        return "river"
    if tags.get("natural") == "peak":
        return "peak"
    if tags.get("mountain_pass") == "yes":
        return "mountain_pass"
    if tags.get("tourism") in ("hotel", "guest_house", "hostel"):
        return "accommodation"
    return "other"


def _cache_path(area_key: str) -> Path:
    # Per-area cache; Manali keeps using the legacy GEOFF_CACHE location.
    return gcfg.area_cache_dir(area_key) / f"infrastructure_{area_key}.json"


def fetch_infrastructure(
    area_key: str = gcfg.DEFAULT_STUDY_AREA,
    force_refresh: bool = False,
    timeout_s: int = 120,
) -> InfrastructureBundle | None:
    """Retrieve infrastructure from OSM, trying each configured mirror."""
    area = gcfg.STUDY_AREAS[area_key]
    cache = _cache_path(area_key)

    if cache.exists() and not force_refresh:
        try:
            payload = json.loads(cache.read_text(encoding="utf-8"))
            bundle = _bundle_from_payload(payload, area)
            log.info("infrastructure from cache: %s", bundle.summary()["counts"])
            return bundle
        except Exception as exc:
            log.warning("infrastructure cache unreadable (%s); refetching", exc)

    w, s, e, n = area.bbox
    query = OVERPASS_QUERY.format(timeout=timeout_s, w=w, s=s, e=e, n=n)

    elements: list[dict[str, Any]] | None = None
    mirror_used = ""
    errors: list[str] = []
    for mirror in gcfg.OVERPASS_MIRRORS:
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(
                mirror,
                data=urllib.parse.urlencode({"data": query}).encode(),
                headers={"User-Agent": gcfg.USER_AGENT},
            )
            with urllib.request.urlopen(req, timeout=timeout_s + 60) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            got = payload.get("elements", [])
            # A mirror that answers with an empty element list has not
            # succeeded: over a populated valley this query always returns
            # hundreds of features, so an empty payload means the mirror
            # errored politely. Accepting it would silently produce an
            # infrastructure-free study area.
            if not got:
                remark = payload.get("remark", "no remark")
                errors.append(f"{mirror.split('/')[2]}: empty result ({remark[:60]})")
                log.warning(
                    "mirror %s returned 0 elements (%s); trying the next mirror",
                    mirror.split("/")[2], remark[:80],
                )
                continue
            elements = got
            mirror_used = mirror
            log.info(
                "Overpass mirror %s answered with %d elements in %.1fs",
                mirror.split("/")[2], len(elements), time.perf_counter() - t0,
            )
            break
        except Exception as exc:
            errors.append(f"{mirror.split('/')[2]}: {type(exc).__name__}")
            log.warning("mirror %s failed: %s", mirror.split("/")[2], exc)

    if elements is None:
        log.error(
            "every Overpass mirror failed (%s). GEOFF has no infrastructure "
            "data and will say so rather than inventing a road network.",
            "; ".join(errors),
        )
        return None

    features: list[OsmFeature] = []
    for el in elements:
        tags = el.get("tags") or {}
        kind = _classify(tags)
        if kind == "other":
            continue
        geom = el.get("geometry")
        if geom:
            coords = [
                (float(p["lon"]), float(p["lat"]))
                for p in geom if "lon" in p and "lat" in p
            ]
            if not coords:
                continue
            lon = sum(c[0] for c in coords) / len(coords)
            lat = sum(c[1] for c in coords) / len(coords)
        elif "lon" in el and "lat" in el:
            lon, lat, coords = float(el["lon"]), float(el["lat"]), None
        elif "center" in el:
            lon, lat = float(el["center"]["lon"]), float(el["center"]["lat"])
            coords = None
        else:
            continue

        status = "unverified"
        if str(tags.get("disused", "")).lower() == "yes":
            status = "tagged_disused"
        elif tags.get("highway") == "construction" or tags.get("construction"):
            status = "tagged_construction"
        elif tags.get("opening_hours"):
            status = "unverified (opening_hours tagged)"

        features.append(OsmFeature(
            osm_id=f"{el.get('type','?')}/{el.get('id','?')}",
            kind=kind, lon=lon, lat=lat,
            name=str(tags.get("name", "")),
            tags=tags, geometry=coords, operational_status=status,
        ))

    counts: dict[str, int] = {}
    for f in features:
        counts[f.kind] = counts.get(f.kind, 0) + 1

    import datetime as _dt

    bundle = InfrastructureBundle(
        features=features,
        mirror_used=mirror_used,
        retrieved_at_utc=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        counts=counts,
    )
    bundle.provenance = _infra_provenance(bundle, area, errors)

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({
            "features": [f.to_dict() for f in features],
            "mirror_used": mirror_used,
            "retrieved_at_utc": bundle.retrieved_at_utc,
            "counts": counts,
            "bbox": list(area.bbox),
        }, indent=1), encoding="utf-8")
        log.info("infrastructure cached to %s", cache.name)
    except Exception as exc:
        log.warning("could not cache infrastructure: %s", exc)

    log.info("infrastructure: %s", bundle.summary())
    return bundle


def _bundle_from_payload(payload: dict[str, Any], area) -> InfrastructureBundle:
    features = []
    for d in payload.get("features", []):
        d = dict(d)
        for drop in ("is_bridge", "is_tunnel", "population"):
            d.pop(drop, None)
        geom = d.get("geometry")
        if geom is not None:
            d["geometry"] = [tuple(p) for p in geom]
        features.append(OsmFeature(**d))
    bundle = InfrastructureBundle(
        features=features,
        mirror_used=payload.get("mirror_used", ""),
        retrieved_at_utc=payload.get("retrieved_at_utc", ""),
        counts=payload.get("counts", {}),
    )
    bundle.provenance = _infra_provenance(bundle, area, [], cached=True)
    return bundle


def _infra_provenance(
    bundle: InfrastructureBundle, area, errors: list[str], cached: bool = False
) -> DatasetProvenance:
    s = bundle.summary()
    rec = DatasetProvenance(
        dataset_id="geoff__osm_infrastructure",
        provider="OpenStreetMap contributors",
        title="Roads, settlements, health and emergency services for the study area",
        access_status="cached" if cached else "live",
        spatial_resolution="vector geometry",
        temporal_resolution="continuously edited; snapshot at retrieval",
        geographic_coverage=f"bbox {list(area.bbox)} (EPSG:4326), {area.name}",
        temporal_coverage=bundle.retrieved_at_utc or "unknown",
        crs="EPSG:4326",
        licence="Open Database License (ODbL) 1.0; attribution required",
        citation="OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
        url=bundle.mirror_used,
        variables=sorted(bundle.counts.keys()),
        n_records=len(bundle.features),
        extra=s,
    )
    rec.add_step(
        f"Overpass query over {list(area.bbox)} via "
        f"{bundle.mirror_used.split('/')[2] if bundle.mirror_used else 'cache'}"
    )
    rec.add_step(f"Classified into GEOFF layers: {bundle.counts}")
    rec.add_step(
        "Every feature marked operational_status='unverified' unless an OSM tag "
        "states otherwise"
    )
    if errors:
        rec.add_step(f"Mirrors that failed first: {'; '.join(errors)}")
    rec.add_limitation(
        "OpenStreetMap is volunteer-contributed. In this valley the main "
        "highway is well mapped, but village link roads and mountain tracks "
        "are less complete, so accessibility results are optimistic where "
        "unmapped roads exist and pessimistic where mapped tracks are "
        "impassable in winter."
    )
    rec.add_limitation(
        "A mapped health facility is not a verified operating hospital. "
        f"{s['counts'].get('hospital', 0)} hospitals and "
        f"{s['counts'].get('clinic', 0)} clinics are mapped features, with no "
        "confirmation of beds, staffing, opening hours or winter operation."
    )
    if s["n_settlements_with_population_tag"] == 0:
        rec.add_limitation(
            "No settlement carries a population tag, so population exposure "
            "must be estimated from settlement class rather than counted. "
            "The estimate is a planning figure, not a census."
        )
    else:
        rec.add_limitation(
            f"Only {s['n_settlements_with_population_tag']} of "
            f"{s['counts'].get('settlement', 0)} settlements carry a population "
            "tag; the rest are estimated from settlement class."
        )
    rec.add_limitation(
        "No OSM tag records winter maintenance priority, which is what "
        "actually determines whether a mountain road stays open. GEOFF's "
        "closure model therefore infers passability from road class and snow "
        "depth, which is an assumption and not an observation."
    )
    return rec
