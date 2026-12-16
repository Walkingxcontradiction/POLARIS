"""STAC-based dataset discovery against Microsoft Planetary Computer and NASA CMR.

Discovery and retrieval are deliberately separate. :meth:`StacDiscovery.search`
returns item metadata only, which is what the Earth Observation Explorer page
shows so an operator can see exactly which scenes exist for a region and window
before any pixels move. Asset retrieval then happens per selected item.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import config
from polaris.utilities.caching import disk_cache
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .base import AcquisitionResult, Provider

log = get_logger("acquisition.stac")

try:  # pragma: no cover
    from pystac_client import Client

    HAS_PYSTAC_CLIENT = True
except Exception:  # pragma: no cover
    Client = None  # type: ignore[assignment]
    HAS_PYSTAC_CLIENT = False

try:  # pragma: no cover
    import planetary_computer as pc

    HAS_PC = True
except Exception:  # pragma: no cover
    pc = None  # type: ignore[assignment]
    HAS_PC = False


# Collections POLARIS knows how to interpret. Keeping this table in code rather
# than hardcoding collection strings at call sites means the Earth Observation
# Explorer can enumerate what the platform actually supports.
COLLECTIONS: dict[str, dict[str, Any]] = {
    "modis-10A1-061": {
        "catalogue": "planetary_computer",
        "title": "MODIS/Terra Snow Cover Daily L3 Global 500m (MOD10A1 v061)",
        "provider": "NASA LP DAAC / Microsoft Planetary Computer",
        "variable": "snow_cover",
        "assets": ["NDSI_Snow_Cover"],
        "spatial_resolution_m": 500.0,
        "temporal_resolution": "daily",
        "licence": "NASA open data (public domain)",
        "citation": "Hall, D. K. and G. A. Riggs. MODIS/Terra Snow Cover Daily L3 Global 500m SIN Grid, Version 61. NSIDC.",
        "limitations": [
            "Optical sensor: cloud obscuration leaves large data gaps in winter storm conditions, which is exactly when the hazard is present.",
            "NDSI snow detection degrades over forest canopy and in complex terrain shadow.",
        ],
    },
    "gpm-imerg-hhr": {
        "catalogue": "planetary_computer",
        "title": "GPM IMERG Half-Hourly Precipitation (Final/Late Run)",
        "provider": "NASA GES DISC / Microsoft Planetary Computer",
        "variable": "precipitation",
        "assets": ["precipitationCal", "precipitation"],
        "spatial_resolution_m": 11_000.0,
        "temporal_resolution": "30 minutes",
        "licence": "NASA open data (public domain)",
        "citation": "Huffman, G. J. et al. GPM IMERG Final Precipitation L3. NASA GES DISC.",
        "limitations": [
            "Satellite precipitation retrievals are least reliable for frozen precipitation over cold land surfaces, the regime of interest here.",
            "Nominal 0.1 degree grid is coarser than the analysis grid in most configurations.",
        ],
    },
    "sentinel-1-grd": {
        "catalogue": "planetary_computer",
        "title": "Sentinel-1 Ground Range Detected SAR",
        "provider": "ESA Copernicus / Microsoft Planetary Computer",
        "variable": "sar_backscatter",
        "assets": ["vv", "vh"],
        "spatial_resolution_m": 10.0,
        "temporal_resolution": "6 to 12 day repeat",
        "licence": "Copernicus open access (CC-BY-like, attribution required)",
        "citation": "European Space Agency, Copernicus Sentinel-1 mission.",
        "limitations": [
            "Revisit interval often exceeds the duration of a single winter event, so coverage of the peak may be absent.",
            "Wet-snow backscatter interpretation requires calibration not performed here.",
        ],
    },
    "sentinel-2-l2a": {
        "catalogue": "planetary_computer",
        "title": "Sentinel-2 Level-2A Surface Reflectance",
        "provider": "ESA Copernicus / Microsoft Planetary Computer",
        "variable": "multispectral",
        "assets": ["B03", "B04", "B08", "B11", "SCL"],
        "spatial_resolution_m": 10.0,
        "temporal_resolution": "5 day repeat (two satellites)",
        "licence": "Copernicus open access",
        "citation": "European Space Agency, Copernicus Sentinel-2 mission.",
        "limitations": ["Optical: cloud cover during winter storms is severe."],
    },
    "landsat-c2-l2": {
        "catalogue": "planetary_computer",
        "title": "Landsat Collection 2 Level-2 Surface Reflectance",
        "provider": "USGS / Microsoft Planetary Computer",
        "variable": "multispectral",
        "assets": ["green", "nir08", "swir16", "qa_pixel"],
        "spatial_resolution_m": 30.0,
        "temporal_resolution": "16 day repeat",
        "licence": "USGS public domain",
        "citation": "U.S. Geological Survey, Landsat Collection 2.",
        "limitations": ["16 day repeat rarely samples the peak of a short event."],
    },
    "cop-dem-glo-30": {
        "catalogue": "planetary_computer",
        "title": "Copernicus DEM GLO-30",
        "provider": "ESA Copernicus / Microsoft Planetary Computer",
        "variable": "elevation",
        "assets": ["data"],
        "spatial_resolution_m": 30.0,
        "temporal_resolution": "static",
        "licence": "Copernicus DEM licence (free for any use with attribution)",
        "citation": "European Space Agency, Copernicus DEM GLO-30.",
        "limitations": [
            "A surface model, not a bare-earth terrain model: canopy and buildings bias elevation upward in places.",
        ],
    },
    "io-lulc-annual-v02": {
        "catalogue": "planetary_computer",
        "title": "Impact Observatory Annual Land Use Land Cover (10m)",
        "provider": "Impact Observatory / Microsoft Planetary Computer",
        "variable": "landcover",
        "assets": ["data"],
        "spatial_resolution_m": 10.0,
        "temporal_resolution": "annual",
        "licence": "CC BY 4.0",
        "citation": "Impact Observatory, Esri, Microsoft. Annual Land Cover.",
        "limitations": ["Annual composite: cannot represent seasonal state."],
    },
    "era5-pds": {
        "catalogue": "planetary_computer",
        "title": "ERA5 Reanalysis (Planet OS Public Dataset mirror)",
        "provider": "ECMWF / Microsoft Planetary Computer",
        "variable": "atmospheric_reanalysis",
        "assets": ["surface_air_temperature", "eastward_wind_at_10_metres",
                   "northward_wind_at_10_metres", "precipitation_amount_1hour_Accumulation"],
        "spatial_resolution_m": 31_000.0,
        "temporal_resolution": "hourly",
        "licence": "Copernicus/ECMWF licence",
        "citation": "Hersbach, H. et al. ERA5 hourly data on single levels. Copernicus Climate Change Service.",
        "limitations": [
            "A reanalysis is a model product constrained by observations, not a direct measurement.",
            "0.25 degree grid cannot resolve local extremes relevant to a single substation or road.",
        ],
    },
    "viirs-black-marble": {
        "catalogue": "nasa_cmr",
        "title": "VIIRS Black Marble Nighttime Lights (VNP46A2)",
        "provider": "NASA LAADS DAAC",
        "variable": "nighttime_lights",
        "assets": ["Gap_Filled_DNB_BRDF-Corrected_Radiance"],
        "spatial_resolution_m": 500.0,
        "temporal_resolution": "daily",
        "licence": "NASA open data (public domain)",
        "citation": "Roman, M. O. et al. NASA's Black Marble nighttime lights product suite.",
        "limitations": [
            "Radiance drops are an indirect proxy for electrical outage and are confounded by snow surface albedo, moonlight and cloud.",
            "Requires NASA Earthdata authentication.",
        ],
    },
}


@dataclass
class StacItemSummary:
    """Metadata for one discovered STAC item, with no pixels attached."""

    item_id: str
    collection: str
    datetime: str
    bbox: list[float]
    cloud_cover: float | None = None
    assets: dict[str, str] = field(default_factory=dict)
    properties: dict[str, Any] = field(default_factory=dict)

    def to_row(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "collection": self.collection,
            "datetime": self.datetime,
            "cloud_cover": self.cloud_cover,
            "n_assets": len(self.assets),
        }


class StacDiscovery(Provider):
    """STAC search against a configured catalogue."""

    provider_id = "stac"
    organisation = "Microsoft Planetary Computer / NASA CMR"

    def __init__(self, catalogue: str = "planetary_computer", ledger=None) -> None:
        super().__init__(ledger)
        self.catalogue = catalogue
        self.url = (
            config.PC_STAC_URL if catalogue == "planetary_computer"
            else config.EARTHDATA_CMR_URL
        )

    def availability(self) -> tuple[bool, str]:
        if not HAS_PYSTAC_CLIENT:
            return False, "pystac-client is not installed"
        if config.DATA_MODE == "synthetic":
            return False, "POLARIS_DATA_MODE=synthetic: network access disabled by configuration"
        return True, "ready"

    # -- discovery ---------------------------------------------------------
    @disk_cache("stac_search")
    def _search_raw(
        self,
        collection: str,
        bbox: tuple[float, float, float, float],
        window: str,
        limit: int,
        query: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        client = Client.open(
            self.url,
            modifier=pc.sign_inplace if (HAS_PC and self.catalogue == "planetary_computer") else None,
        )
        search = client.search(
            collections=[collection],
            bbox=list(bbox),
            datetime=window,
            query=query,
            max_items=limit,
        )
        items = []
        for item in search.items():
            items.append(
                {
                    "id": item.id,
                    "collection": item.collection_id,
                    "datetime": str(item.datetime),
                    "bbox": list(item.bbox) if item.bbox else [],
                    "properties": {
                        k: v for k, v in item.properties.items()
                        if isinstance(v, (int, float, str, bool)) or v is None
                    },
                    "assets": {k: a.href for k, a in item.assets.items()},
                }
            )
        return items

    def search(
        self,
        collection: str,
        bbox: Sequence[float],
        window: str,
        limit: int = 50,
        max_cloud: float | None = None,
        force_refresh: bool = False,
    ) -> list[StacItemSummary]:
        usable, reason = self.availability()
        if not usable:
            log.info("STAC search skipped (%s)", reason)
            return []
        query = None
        if max_cloud is not None:
            query = {"eo:cloud_cover": {"lt": max_cloud}}
        try:
            raw = self._search_raw(
                collection, tuple(float(v) for v in bbox), window, limit, query,
                force_refresh=force_refresh,
            )
        except Exception as exc:
            log.warning("STAC search failed for %s: %s", collection, exc)
            return []
        out = []
        for d in raw:
            props = d.get("properties", {})
            out.append(
                StacItemSummary(
                    item_id=d["id"],
                    collection=d.get("collection") or collection,
                    datetime=d.get("datetime", ""),
                    bbox=d.get("bbox", []),
                    cloud_cover=props.get("eo:cloud_cover"),
                    assets=d.get("assets", {}),
                    properties=props,
                )
            )
        log.info("STAC %s: %d items for %s", collection, len(out), window)
        return out

    def collection_provenance(
        self, collection: str, items: list[StacItemSummary],
        bbox: Sequence[float], window: str,
    ) -> DatasetProvenance:
        """Build the provenance record for a discovered collection."""
        spec = COLLECTIONS.get(collection, {})
        status = "live" if items else "unavailable"
        res_m = spec.get("spatial_resolution_m")
        rec = DatasetProvenance(
            dataset_id=f"stac__{collection}",
            provider=spec.get("provider", self.organisation),
            title=spec.get("title", collection),
            access_status=status,  # type: ignore[arg-type]
            spatial_resolution=f"{res_m:.0f} m" if res_m else "unknown",
            temporal_resolution=spec.get("temporal_resolution", "unknown"),
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage=window,
            crs="EPSG:4326 (query); native per item",
            licence=spec.get("licence", "unknown"),
            citation=spec.get("citation", ""),
            url=self.url,
            variables=[spec.get("variable", "unknown")],
            n_records=len(items),
            limitations=list(spec.get("limitations", [])),
            failure_reason=None if items else "STAC search returned no items for this bbox and window",
            extra={
                "catalogue": self.catalogue,
                "collection": collection,
                "item_ids": [i.item_id for i in items[:50]],
                "source_resolution_m": res_m,
            },
        )
        rec.add_step(f"STAC search on {self.url} for collection {collection}, window {window}")
        if items:
            dts = sorted(i.datetime for i in items if i.datetime)
            if dts:
                rec.add_step(f"Discovered {len(items)} items spanning {dts[0]} to {dts[-1]}")
            clouds = [i.cloud_cover for i in items if i.cloud_cover is not None]
            if clouds:
                rec.extra["mean_cloud_cover"] = round(sum(clouds) / len(clouds), 2)
                rec.add_step(f"Mean reported cloud cover across items: {rec.extra['mean_cloud_cover']}%")
        return rec

    def fetch(self, **kwargs: Any) -> AcquisitionResult | None:
        """Discovery only; pixel retrieval lives in the per-variable providers."""
        collection = kwargs["collection"]
        bbox = kwargs["bbox"]
        window = kwargs["window"]
        items = self.search(collection, bbox, window, kwargs.get("limit", 50),
                            kwargs.get("max_cloud"))
        rec = self.collection_provenance(collection, items, bbox, window)
        self.ledger.register(rec, replace=True)
        if not items:
            return None
        return AcquisitionResult(payload=items, provenance=rec)


def available_collections(catalogue: str | None = None) -> dict[str, dict[str, Any]]:
    if catalogue is None:
        return dict(COLLECTIONS)
    return {k: v for k, v in COLLECTIONS.items() if v.get("catalogue") == catalogue}


def sign_href(href: str) -> str:
    """Sign a Planetary Computer asset href when the SDK is installed."""
    if HAS_PC:
        try:
            return pc.sign(href)
        except Exception as exc:
            log.warning("href signing failed: %s", exc)
    return href
