"""Copernicus products: DEM GLO-30, Sentinel-1/2 discovery, ERA5 reanalysis.

The DEM and land-cover paths are implemented end to end because they are
static, small over a regional bbox and served as COGs. Sentinel-1 and
Sentinel-2 are exposed as discovery plus a single-scene reader, because a
scientifically defensible wet-snow or snow-index retrieval needs radiometric
calibration and cloud screening that this build does not perform; the Earth
Observation Explorer therefore shows the scenes and their metadata rather than
deriving a feature from them.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

import config
from polaris.geospatial.raster_ops import RasterProduct, open_cog_window
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .base import AcquisitionResult, Provider
from .stac import COLLECTIONS, StacDiscovery, sign_href

log = get_logger("acquisition.copernicus")


class CopernicusDemProvider(Provider):
    """Copernicus DEM GLO-30 elevation, mosaicked over the region."""

    provider_id = "cop_dem"
    organisation = "ESA Copernicus via Microsoft Planetary Computer"
    collection = "cop-dem-glo-30"

    def availability(self) -> tuple[bool, str]:
        return StacDiscovery("planetary_computer", self.ledger).availability()

    def fetch(
        self, bbox: Sequence[float] | None = None, max_items: int = 12, **_: Any
    ) -> AcquisitionResult | None:
        if bbox is None:
            raise ValueError("bbox is required")
        spec = COLLECTIONS[self.collection]
        disc = StacDiscovery("planetary_computer", self.ledger)
        items = disc.search(self.collection, bbox, "1900-01-01/2100-01-01", limit=max_items)
        if not items:
            self.unavailable(
                dataset_id=f"copernicus__{self.provider_id}", title=spec["title"],
                reason="no Copernicus DEM tiles found for this bbox",
                limitations=list(spec["limitations"]),
            )
            return None

        tiles: list[RasterProduct] = []
        for it in items:
            href = next((sign_href(it.assets[a]) for a in spec["assets"] if a in it.assets), None)
            if href is None:
                continue
            prod = open_cog_window(href, tuple(float(v) for v in bbox), max_size=1200)
            if prod is not None:
                tiles.append(prod)

        if not tiles:
            self.unavailable(
                dataset_id=f"copernicus__{self.provider_id}", title=spec["title"],
                reason=f"{len(items)} DEM tiles discovered but none readable",
                limitations=list(spec["limitations"]),
            )
            return None

        # Tiles arrive as separate windows; take the largest as the canonical
        # frame and average co-located tiles of identical shape into it.
        best = max(tiles, key=lambda p: p.values.size)
        same = [t.values for t in tiles if t.values.shape == best.values.shape]
        elev = np.nanmean(np.stack(same), axis=0) if len(same) > 1 else best.values

        rec = DatasetProvenance(
            dataset_id=f"copernicus__{self.provider_id}",
            provider=spec["provider"], title=spec["title"], access_status="live",
            spatial_resolution=f"{spec['spatial_resolution_m']:.0f} m",
            temporal_resolution="static",
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage="2011-2015 acquisition epoch (TanDEM-X)",
            crs=str(best.crs), licence=spec["licence"], citation=spec["citation"],
            variables=["elevation_m"], limitations=list(spec["limitations"]),
            extra={"n_tiles_discovered": len(items), "n_tiles_read": len(tiles),
                   "source_resolution_m": spec["spatial_resolution_m"]},
        )
        rec.add_step(f"Retrieved {len(tiles)} DEM windows and averaged {len(same)} co-shaped tiles")
        rec.add_step("Slope, aspect and curvature are derived downstream by Horn's method on the analysis grid")
        rec.add_limitation(
            "Deriving slope from a DEM resampled to a 5 km analysis cell "
            "systematically understates local gradient. Slope on the analysis grid "
            "is a regional descriptor, not a road-segment gradient."
        )
        self.ledger.register(rec, replace=True)

        payload = {
            "elevation_m": RasterProduct(
                "elevation_m", elev, best.bbox, str(best.crs), "m",
                source_resolution_m=spec["spatial_resolution_m"], provenance=rec,
            )
        }
        return AcquisitionResult(payload=payload, provenance=rec)


class LandCoverProvider(Provider):
    """Impact Observatory annual land cover, reduced to impervious and forest fractions."""

    provider_id = "io_lulc"
    organisation = "Impact Observatory via Microsoft Planetary Computer"
    collection = "io-lulc-annual-v02"

    # IO LULC v02 class codes
    CLASS_WATER, CLASS_TREES, CLASS_FLOODED, CLASS_CROPS = 1, 2, 4, 5
    CLASS_BUILT, CLASS_BARE, CLASS_SNOW, CLASS_CLOUDS, CLASS_RANGELAND = 7, 8, 9, 10, 11

    def availability(self) -> tuple[bool, str]:
        return StacDiscovery("planetary_computer", self.ledger).availability()

    def fetch(
        self, bbox: Sequence[float] | None = None, year: int = 2021, **_: Any
    ) -> AcquisitionResult | None:
        if bbox is None:
            raise ValueError("bbox is required")
        spec = COLLECTIONS[self.collection]
        disc = StacDiscovery("planetary_computer", self.ledger)
        items = disc.search(
            self.collection, bbox, f"{year}-01-01/{year}-12-31", limit=8
        )
        if not items:
            self.unavailable(
                dataset_id=f"copernicus__{self.provider_id}", title=spec["title"],
                reason=f"no land-cover items found for {year} and this bbox",
                limitations=list(spec["limitations"]),
            )
            return None

        prod = None
        for it in items:
            href = next((sign_href(it.assets[a]) for a in spec["assets"] if a in it.assets), None)
            if href is None:
                continue
            prod = open_cog_window(href, tuple(float(v) for v in bbox), max_size=1200)
            if prod is not None:
                break
        if prod is None:
            self.unavailable(
                dataset_id=f"copernicus__{self.provider_id}", title=spec["title"],
                reason="land-cover items discovered but none readable",
                limitations=list(spec["limitations"]),
            )
            return None

        classes = np.round(prod.values)
        built = (classes == self.CLASS_BUILT).astype(float)
        trees = (classes == self.CLASS_TREES).astype(float)
        built[~np.isfinite(prod.values)] = np.nan
        trees[~np.isfinite(prod.values)] = np.nan

        rec = DatasetProvenance(
            dataset_id=f"copernicus__{self.provider_id}",
            provider=spec["provider"], title=spec["title"], access_status="live",
            spatial_resolution=f"{spec['spatial_resolution_m']:.0f} m",
            temporal_resolution=spec["temporal_resolution"],
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage=str(year), crs=str(prod.crs),
            licence=spec["licence"], citation=spec["citation"],
            variables=["impervious_frac", "forest_frac"],
            limitations=list(spec["limitations"]),
            extra={"source_resolution_m": spec["spatial_resolution_m"], "year": year},
        )
        rec.add_step(f"Read {year} land-cover classification over the region")
        rec.add_step(
            "Reduced classes to binary built (class 7) and trees (class 2) masks; "
            "fractions follow from areal aggregation onto the analysis grid"
        )
        rec.add_limitation(
            "An annual composite cannot represent the winter surface state. "
            "Impervious and forest fractions are treated as static exposure, which "
            "is reasonable, but the 'snow/ice' class of this product is not used "
            "because its annual compositing makes it uninformative for a single event."
        )
        self.ledger.register(rec, replace=True)

        payload = {
            "impervious_frac": RasterProduct(
                "impervious_frac", built, prod.bbox, str(prod.crs), "fraction",
                source_resolution_m=spec["spatial_resolution_m"], provenance=rec),
            "forest_frac": RasterProduct(
                "forest_frac", trees, prod.bbox, str(prod.crs), "fraction",
                source_resolution_m=spec["spatial_resolution_m"], provenance=rec),
        }
        return AcquisitionResult(payload=payload, provenance=rec)


class Era5Provider(Provider):
    """ERA5 hourly single-level reanalysis for temperature and wind.

    The Planetary Computer ERA5 mirror is a Zarr store, so this path needs
    xarray with zarr support. When that is missing the dataset is reported
    unavailable; there is no fabricated substitute.
    """

    provider_id = "era5"
    organisation = "ECMWF via Microsoft Planetary Computer"
    collection = "era5-pds"

    def availability(self) -> tuple[bool, str]:
        if config.DATA_MODE == "synthetic":
            return False, "POLARIS_DATA_MODE=synthetic: network access disabled by configuration"
        try:
            import xarray  # noqa: F401
            import zarr  # noqa: F401
        except Exception as exc:
            return False, f"xarray with zarr support is required for ERA5 ({exc})"
        return StacDiscovery("planetary_computer", self.ledger).availability()

    def fetch(
        self, bbox: Sequence[float] | None = None, window: str | None = None, **_: Any
    ) -> AcquisitionResult | None:
        if bbox is None or window is None:
            raise ValueError("bbox and window are required")
        spec = COLLECTIONS[self.collection]
        try:  # pragma: no cover - requires network
            import xarray as xr

            disc = StacDiscovery("planetary_computer", self.ledger)
            items = disc.search(self.collection, bbox, window, limit=6)
            if not items:
                raise RuntimeError("no ERA5 items for this window")

            w, s, e, n = (float(v) for v in bbox)
            start, end = window.split("/")
            frames: dict[str, np.ndarray] = {}
            ref_bbox = (w, s, e, n)

            for it in items:
                for var in spec["assets"]:
                    if var not in it.assets:
                        continue
                    href = sign_href(it.assets[var])
                    ds = xr.open_zarr(href, consolidated=True)
                    name = list(ds.data_vars)[0]
                    da = ds[name]
                    lon_name = "lon" if "lon" in da.dims else "longitude"
                    lat_name = "lat" if "lat" in da.dims else "latitude"
                    lons = da[lon_name].values
                    sel_lon = slice(w % 360, e % 360) if lons.max() > 180 else slice(w, e)
                    lats = da[lat_name].values
                    sel_lat = slice(n, s) if lats[0] > lats[-1] else slice(s, n)
                    sub = da.sel({lon_name: sel_lon, lat_name: sel_lat})
                    if "time" in sub.dims:
                        sub = sub.sel(time=slice(start, end))
                    arr = np.asarray(sub.values, dtype=float)
                    frames[var] = arr
            if not frames:
                raise RuntimeError("ERA5 items discovered but no variable could be read")
        except Exception as exc:
            self.unavailable(
                dataset_id=f"copernicus__{self.provider_id}", title=spec["title"],
                reason=f"ERA5 retrieval failed: {exc}",
                limitations=list(spec["limitations"]),
                citation=spec["citation"], licence=spec["licence"],
            )
            return None

        rec = DatasetProvenance(
            dataset_id=f"copernicus__{self.provider_id}",
            provider=spec["provider"], title=spec["title"], access_status="live",
            spatial_resolution=f"{spec['spatial_resolution_m']:.0f} m (0.25 degree)",
            temporal_resolution=spec["temporal_resolution"],
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage=window, crs="EPSG:4326",
            licence=spec["licence"], citation=spec["citation"],
            variables=sorted(frames.keys()), limitations=list(spec["limitations"]),
            extra={"source_resolution_m": spec["spatial_resolution_m"]},
        )
        rec.add_step(f"Opened ERA5 Zarr stores for {len(frames)} variables over {window}")
        rec.add_limitation(
            "ERA5 is a reanalysis: a numerical weather model constrained by "
            "assimilated observations. Treating it as ground truth for local "
            "extremes would overstate its resolution and its independence from "
            "the satellite products also used here."
        )
        self.ledger.register(rec, replace=True)

        payload: dict[str, RasterProduct] = {}
        for var, arr in frames.items():
            red = arr
            if red.ndim == 3:
                red = np.nanmean(red, axis=0)
            payload[var] = RasterProduct(
                var, red, ref_bbox, "EPSG:4326", "SI",
                source_resolution_m=spec["spatial_resolution_m"], provenance=rec,
            )
        return AcquisitionResult(payload=payload, provenance=rec)


class SentinelDiscoveryProvider(Provider):
    """Sentinel-1 and Sentinel-2 scene discovery for the Earth Observation Explorer.

    Intentionally discovery only. A defensible wet-snow index from Sentinel-1
    needs radiometric terrain correction and a dry-snow reference scene, and a
    Sentinel-2 snow index needs cloud screening; neither is implemented, so no
    feature is derived and nothing claims to be a snow retrieval.
    """

    provider_id = "sentinel_discovery"
    organisation = "ESA Copernicus via Microsoft Planetary Computer"

    def availability(self) -> tuple[bool, str]:
        return StacDiscovery("planetary_computer", self.ledger).availability()

    def fetch(
        self, bbox: Sequence[float] | None = None, window: str | None = None,
        collections: Sequence[str] = ("sentinel-1-grd", "sentinel-2-l2a"), **_: Any,
    ) -> AcquisitionResult | None:
        if bbox is None or window is None:
            raise ValueError("bbox and window are required")
        disc = StacDiscovery("planetary_computer", self.ledger)
        found: dict[str, list[Any]] = {}
        for coll in collections:
            items = disc.search(coll, bbox, window, limit=40)
            rec = disc.collection_provenance(coll, items, bbox, window)
            rec.add_step(
                "Discovery only in this build: no feature is derived from these "
                "scenes because calibrated retrieval is not implemented"
            )
            rec.add_limitation(
                "Listed for inspection and planning. No value in the POLARIS "
                "feature table originates from this collection."
            )
            self.ledger.register(rec, replace=True)
            if items:
                found[coll] = items
        if not found:
            return None
        rec_any = disc.collection_provenance(
            list(found)[0], found[list(found)[0]], bbox, window
        )
        return AcquisitionResult(payload=found, provenance=rec_any)
