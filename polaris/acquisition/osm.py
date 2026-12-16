"""OpenStreetMap infrastructure via the Overpass API.

OSM is the source of road geometry, emergency facilities and power
infrastructure. The distinction the build directive insists on, between mapped
and verified operational infrastructure, is enforced here: every feature
carries ``mapped=True`` and ``operational_status="unverified"`` unless OSM tags
state otherwise. Nothing downstream may treat an OSM substation as a confirmed
energised asset.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import config
from polaris.utilities.caching import disk_cache
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .base import AcquisitionResult, Provider

log = get_logger("acquisition.osm")

OSM_LIMITATIONS = [
    "OpenStreetMap is volunteer-contributed. Completeness varies by region and "
    "by feature class; rural road attribution and power infrastructure are less "
    "complete than urban road geometry.",
    "A mapped feature is not a verified operational asset. POLARIS marks every "
    "OSM feature operational_status='unverified' and no result may describe "
    "these as confirmed in-service infrastructure.",
    "Road classification tags (highway=*) are a proxy for functional importance, "
    "not a measured traffic volume or capacity.",
    "Emergency facility capacity (beds, shelter places) is rarely tagged, so "
    "capacity used in optimisation is an assumption, not an observation.",
]

ROAD_CLASS_WEIGHTS = {
    "motorway": 1.00, "trunk": 0.85, "primary": 0.70, "secondary": 0.50,
    "tertiary": 0.35, "unclassified": 0.20, "residential": 0.15,
    "motorway_link": 0.60, "trunk_link": 0.55, "primary_link": 0.45,
    "secondary_link": 0.35, "tertiary_link": 0.25,
}
PRIMARY_CLASSES = ("motorway", "trunk", "primary", "motorway_link", "trunk_link")


@dataclass
class OsmFeature:
    """A single OSM feature with explicit verification status."""

    osm_id: str
    kind: str                      # road | hospital | shelter | substation | fire | police
    lon: float
    lat: float
    tags: dict[str, Any] = field(default_factory=dict)
    geometry: list[tuple[float, float]] | None = None  # lon/lat vertices for ways
    mapped: bool = True
    operational_status: str = "unverified"

    @property
    def road_class(self) -> str:
        return str(self.tags.get("highway", ""))

    @property
    def importance_weight(self) -> float:
        return ROAD_CLASS_WEIGHTS.get(self.road_class, 0.2)

    @property
    def is_bridge(self) -> bool:
        return str(self.tags.get("bridge", "no")).lower() not in ("no", "", "nan")


_OVERPASS_QUERY = """
[out:json][timeout:{timeout}];
(
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"]({s},{w},{n},{e});
  node["amenity"="hospital"]({s},{w},{n},{e});
  way["amenity"="hospital"]({s},{w},{n},{e});
  node["amenity"="shelter"]({s},{w},{n},{e});
  node["emergency"="shelter"]({s},{w},{n},{e});
  node["amenity"="fire_station"]({s},{w},{n},{e});
  node["amenity"="police"]({s},{w},{n},{e});
  node["power"="substation"]({s},{w},{n},{e});
  way["power"="substation"]({s},{w},{n},{e});
  node["power"="plant"]({s},{w},{n},{e});
);
out geom;
"""


def _classify(tags: dict[str, Any]) -> str:
    if "highway" in tags:
        return "road"
    amenity = tags.get("amenity", "")
    if amenity == "hospital":
        return "hospital"
    if amenity == "shelter" or tags.get("emergency") == "shelter":
        return "shelter"
    if amenity == "fire_station":
        return "fire"
    if amenity == "police":
        return "police"
    power = tags.get("power", "")
    if power == "substation":
        return "substation"
    if power == "plant":
        return "power_plant"
    return "other"


class OverpassProvider(Provider):
    """Queries Overpass for the infrastructure layers POLARIS needs."""

    provider_id = "osm_overpass"
    organisation = "OpenStreetMap contributors (via Overpass API)"

    def availability(self) -> tuple[bool, str]:
        if config.DATA_MODE == "synthetic":
            return False, "POLARIS_DATA_MODE=synthetic: network access disabled by configuration"
        try:
            import requests  # noqa: F401
        except Exception:
            return False, "requests is not installed"
        return True, "ready"

    @disk_cache("osm_overpass")
    def _query(self, bbox: tuple[float, float, float, float], timeout: int) -> dict[str, Any] | None:
        w, s, e, n = bbox
        q = _OVERPASS_QUERY.format(w=w, s=s, e=e, n=n, timeout=timeout)
        resp = self.http_post(
            config.OVERPASS_URL, data={"data": q},
            headers={"User-Agent": "POLARIS/1.0 (research prototype)"},
            timeout=float(timeout + 20),
        )
        if resp is None:
            return None
        try:
            return resp.json()
        except Exception as exc:
            log.warning("Overpass response was not JSON: %s", exc)
            return None

    def fetch(
        self, bbox: Sequence[float] | None = None, timeout: int = 120, **_: Any
    ) -> AcquisitionResult | None:
        if bbox is None:
            raise ValueError("bbox is required")
        payload = self._query(tuple(float(v) for v in bbox), timeout)
        if payload is None:
            self.unavailable(
                dataset_id="osm__infrastructure",
                title="OpenStreetMap infrastructure (roads, facilities, power)",
                reason="Overpass API request failed or returned no JSON",
                limitations=list(OSM_LIMITATIONS),
            )
            return None

        elements = payload.get("elements", [])
        features: list[OsmFeature] = []
        for el in elements:
            tags = el.get("tags", {}) or {}
            kind = _classify(tags)
            if kind == "other":
                continue
            geom = el.get("geometry")
            if geom:
                coords = [(float(p["lon"]), float(p["lat"])) for p in geom
                          if "lon" in p and "lat" in p]
                if not coords:
                    continue
                lon = sum(c[0] for c in coords) / len(coords)
                lat = sum(c[1] for c in coords) / len(coords)
            elif "lon" in el and "lat" in el:
                lon, lat = float(el["lon"]), float(el["lat"])
                coords = None
            elif "center" in el:
                lon, lat = float(el["center"]["lon"]), float(el["center"]["lat"])
                coords = None
            else:
                continue
            # OSM operational tags, where present, are the only grounds for
            # moving a feature off 'unverified'.
            status = "unverified"
            if str(tags.get("disused", "")).lower() == "yes" or "disused:power" in tags:
                status = "tagged_disused"
            elif str(tags.get("construction", "")) or tags.get("highway") == "construction":
                status = "tagged_construction"
            elif str(tags.get("operational_status", "")):
                status = f"osm_tag:{tags['operational_status']}"
            features.append(
                OsmFeature(
                    osm_id=f"{el.get('type','?')}/{el.get('id','?')}",
                    kind=kind, lon=lon, lat=lat, tags=tags,
                    geometry=coords, operational_status=status,
                )
            )

        counts: dict[str, int] = {}
        for f in features:
            counts[f.kind] = counts.get(f.kind, 0) + 1

        rec = DatasetProvenance(
            dataset_id="osm__infrastructure",
            provider=self.organisation,
            title="OpenStreetMap infrastructure (roads, facilities, power)",
            access_status="live" if features else "unavailable",
            spatial_resolution="vector geometry (no fixed resolution)",
            temporal_resolution="continuously edited snapshot",
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage="snapshot at acquisition time",
            crs="EPSG:4326",
            licence="Open Database License (ODbL) 1.0; attribution required",
            citation="OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
            url=config.OVERPASS_URL,
            variables=sorted(counts.keys()),
            n_records=len(features),
            limitations=list(OSM_LIMITATIONS),
            extra={"feature_counts": counts},
        )
        rec.add_step(f"Overpass query over bbox {list(bbox)} returned {len(elements)} elements")
        rec.add_step(f"Classified into POLARIS layers: {counts}")
        rec.add_step("All features marked operational_status='unverified' unless OSM tags state otherwise")
        if not features:
            rec.failure_reason = "Overpass returned no matching infrastructure features"
        self.ledger.register(rec, replace=True)
        if not features:
            return None
        return AcquisitionResult(payload=features, provenance=rec)
