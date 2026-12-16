"""NASA Earth-observation products: MODIS snow cover, GPM IMERG, VIIRS lights.

Retrieval goes through the Planetary Computer STAC catalogue where a mirror
exists, because it serves signed cloud-optimised assets without an Earthdata
login. VIIRS Black Marble has no open PC mirror and needs NASA Earthdata
authentication, so it is reported unavailable rather than substituted when
credentials are absent.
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

log = get_logger("acquisition.nasa")


class ModisSnowProvider(Provider):
    """MOD10A1 NDSI snow cover, composited over the event window."""

    provider_id = "modis_snow"
    organisation = "NASA LP DAAC via Microsoft Planetary Computer"
    collection = "modis-10A1-061"

    def availability(self) -> tuple[bool, str]:
        disc = StacDiscovery("planetary_computer", self.ledger)
        return disc.availability()

    def fetch(
        self,
        bbox: Sequence[float] | None = None,
        window: str | None = None,
        max_items: int = 14,
        **_: Any,
    ) -> AcquisitionResult | None:
        if bbox is None or window is None:
            raise ValueError("bbox and window are required")
        disc = StacDiscovery("planetary_computer", self.ledger)
        items = disc.search(self.collection, bbox, window, limit=max_items)
        if not items:
            self.unavailable(
                dataset_id=f"nasa__{self.provider_id}",
                title=COLLECTIONS[self.collection]["title"],
                reason="no MODIS snow items found for this bbox and window",
                limitations=list(COLLECTIONS[self.collection]["limitations"]),
            )
            return None

        layers: list[np.ndarray] = []
        dates: list[str] = []
        ref_bbox = None
        ref_crs = None
        for it in items:
            href = None
            for asset_key in COLLECTIONS[self.collection]["assets"]:
                if asset_key in it.assets:
                    href = sign_href(it.assets[asset_key])
                    break
            if href is None:
                continue
            prod = open_cog_window(href, tuple(float(v) for v in bbox))
            if prod is None:
                continue
            # NDSI snow cover: 0-100 valid, >100 are flags (cloud, water, fill)
            vals = np.where(prod.values <= 100.0, prod.values / 100.0, np.nan)
            layers.append(vals)
            dates.append(it.datetime)
            ref_bbox = ref_bbox or prod.bbox
            ref_crs = ref_crs or prod.crs

        if not layers:
            self.unavailable(
                dataset_id=f"nasa__{self.provider_id}",
                title=COLLECTIONS[self.collection]["title"],
                reason=(
                    f"{len(items)} MODIS items discovered but no asset could be read "
                    "(signing, network or rasterio failure)"
                ),
                limitations=list(COLLECTIONS[self.collection]["limitations"]),
            )
            return None

        shapes = {l.shape for l in layers}
        if len(shapes) > 1:
            target = max(shapes, key=lambda s: s[0] * s[1])
            layers = [l for l in layers if l.shape == target]

        stack = np.stack(layers)
        spec = COLLECTIONS[self.collection]
        rec = DatasetProvenance(
            dataset_id=f"nasa__{self.provider_id}",
            provider=spec["provider"],
            title=spec["title"],
            access_status="live",
            spatial_resolution=f"{spec['spatial_resolution_m']:.0f} m",
            temporal_resolution=spec["temporal_resolution"],
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage=window,
            crs=str(ref_crs),
            licence=spec["licence"],
            citation=spec["citation"],
            variables=["snow_cover_frac"],
            n_records=int(stack.size),
            limitations=list(spec["limitations"]),
            extra={"n_scenes": len(layers), "scene_dates": dates,
                   "source_resolution_m": spec["spatial_resolution_m"]},
        )
        rec.add_step(f"Retrieved {len(layers)} MOD10A1 scenes over {window}")
        rec.add_step("Masked NDSI values above 100 as cloud, water or fill, then scaled 0-100 to 0-1")
        valid = float(np.isfinite(stack).mean())
        rec.add_step(f"Valid-pixel fraction across the stack: {valid:.1%}")
        if valid < 0.5:
            rec.add_limitation(
                f"Only {valid:.0%} of pixel-days are cloud-free. Composite statistics "
                "over this window rest on a minority of observations."
            )
        self.ledger.register(rec, replace=True)

        products = {
            "snow_cover_frac_mean": np.nanmean(stack, axis=0),
            "snow_cover_frac_max": np.nanmax(stack, axis=0) if stack.size else None,
            "snow_cover_change": (
                np.nan_to_num(stack[-1]) - np.nan_to_num(stack[0])
                if len(stack) > 1 else np.zeros_like(stack[0])
            ),
        }
        payload = {
            name: RasterProduct(
                name=name, values=arr, bbox=ref_bbox, crs=str(ref_crs),
                units="fraction", source_resolution_m=spec["spatial_resolution_m"],
                acquisition_dates=dates, provenance=rec,
            )
            for name, arr in products.items() if arr is not None
        }
        return AcquisitionResult(payload=payload, provenance=rec)


class ImergPrecipProvider(Provider):
    """GPM IMERG precipitation accumulated over the event window."""

    provider_id = "gpm_imerg"
    organisation = "NASA GES DISC via Microsoft Planetary Computer"
    collection = "gpm-imerg-hhr"

    def availability(self) -> tuple[bool, str]:
        return StacDiscovery("planetary_computer", self.ledger).availability()

    def fetch(
        self, bbox: Sequence[float] | None = None, window: str | None = None,
        max_items: int = 48, **_: Any,
    ) -> AcquisitionResult | None:
        if bbox is None or window is None:
            raise ValueError("bbox and window are required")
        disc = StacDiscovery("planetary_computer", self.ledger)
        items = disc.search(self.collection, bbox, window, limit=max_items)
        spec = COLLECTIONS[self.collection]
        if not items:
            self.unavailable(
                dataset_id=f"nasa__{self.provider_id}",
                title=spec["title"],
                reason="no IMERG items found for this bbox and window",
                limitations=list(spec["limitations"]),
            )
            return None

        layers, dates, ref_bbox, ref_crs = [], [], None, None
        for it in items:
            href = next((sign_href(it.assets[a]) for a in spec["assets"] if a in it.assets), None)
            if href is None:
                continue
            prod = open_cog_window(href, tuple(float(v) for v in bbox))
            if prod is None:
                continue
            layers.append(prod.values)
            dates.append(it.datetime)
            ref_bbox = ref_bbox or prod.bbox
            ref_crs = ref_crs or prod.crs

        if not layers:
            self.unavailable(
                dataset_id=f"nasa__{self.provider_id}", title=spec["title"],
                reason=f"{len(items)} IMERG items discovered but none readable",
                limitations=list(spec["limitations"]),
            )
            return None

        shapes = {l.shape for l in layers}
        if len(shapes) > 1:
            target = max(shapes, key=lambda s: s[0] * s[1])
            layers = [l for l in layers if l.shape == target]
        stack = np.stack(layers)

        rec = DatasetProvenance(
            dataset_id=f"nasa__{self.provider_id}",
            provider=spec["provider"], title=spec["title"], access_status="live",
            spatial_resolution=f"{spec['spatial_resolution_m']:.0f} m (approximately 0.1 degree)",
            temporal_resolution=spec["temporal_resolution"],
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326)",
            temporal_coverage=window, crs=str(ref_crs),
            licence=spec["licence"], citation=spec["citation"],
            variables=["precip_total_mm", "precip_max_hourly_mm"],
            limitations=list(spec["limitations"]),
            extra={"n_granules": len(layers), "source_resolution_m": spec["spatial_resolution_m"]},
        )
        rec.add_step(f"Retrieved {len(layers)} IMERG granules over {window}")
        rec.add_step("Summed half-hourly rates to a window accumulation in mm")
        rec.add_limitation(
            "Frozen-precipitation retrieval skill is the weakest regime for "
            "passive-microwave precipitation estimation, which is the regime this "
            "study depends on. Accumulations here carry large unquantified bias."
        )
        self.ledger.register(rec, replace=True)

        payload = {
            "precip_total_mm": RasterProduct(
                "precip_total_mm", np.nansum(stack, axis=0) * 0.5, ref_bbox,
                str(ref_crs), "mm", source_resolution_m=spec["spatial_resolution_m"],
                acquisition_dates=dates, provenance=rec),
            "precip_max_hourly_mm": RasterProduct(
                "precip_max_hourly_mm", np.nanmax(stack, axis=0), ref_bbox,
                str(ref_crs), "mm/hour", source_resolution_m=spec["spatial_resolution_m"],
                acquisition_dates=dates, provenance=rec),
        }
        return AcquisitionResult(payload=payload, provenance=rec)


class BlackMarbleProvider(Provider):
    """VIIRS Black Marble nighttime lights. Requires NASA Earthdata credentials."""

    provider_id = "viirs_black_marble"
    organisation = "NASA LAADS DAAC"
    requires_credentials = True
    collection = "viirs-black-marble"

    def availability(self) -> tuple[bool, str]:
        if config.DATA_MODE == "synthetic":
            return False, "POLARIS_DATA_MODE=synthetic: network access disabled by configuration"
        has_creds = bool(
            config.EARTHDATA_TOKEN
            or (config.EARTHDATA_USER and config.EARTHDATA_PASS)
        )
        if not has_creds:
            return False, (
                "NASA Earthdata credentials absent. Set EARTHDATA_TOKEN, or "
                "EARTHDATA_USERNAME and EARTHDATA_PASSWORD, to enable VIIRS "
                "Black Marble retrieval."
            )
        return True, "ready"

    def fetch(self, bbox=None, window=None, **_: Any) -> AcquisitionResult | None:
        spec = COLLECTIONS[self.collection]
        # Deliberately conservative: LAADS requires an authenticated session and
        # a tile-level HDF5 workflow. Rather than ship an untested path, POLARIS
        # records the dataset as unavailable with the reason, which is what the
        # integrity rules require.
        self.unavailable(
            dataset_id=f"nasa__{self.provider_id}",
            title=spec["title"],
            reason=(
                "Retrieval not implemented in this build. VNP46A2 requires an "
                "authenticated LAADS DAAC session and tile-level HDF5 handling; "
                "shipping an untested path would risk reporting unverified data "
                "as observations. Nighttime-light features are therefore absent "
                "unless supplied through the synthetic generator."
            ),
            limitations=list(spec["limitations"]),
            citation=spec["citation"],
            licence=spec["licence"],
        )
        return None
