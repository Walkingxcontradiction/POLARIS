"""Terrain acquisition for the study area.

Copernicus DEM GLO-30 is the working terrain source: global, 30 m, free, no
credentials, and served as cloud-optimised GeoTIFFs through the Planetary
Computer so a mountain bounding box can be read as a window instead of
downloading a continent.

The DEM is the geometric foundation of everything downstream: the digital
twin's mesh, slope and aspect, the elevation bands used for forecast
downscaling, and the terrain context for avalanche susceptibility. It is
therefore fetched once and cached as a compressed NumPy archive with its
provenance record.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance

log = get_logger("geoff.sources.terrain")

try:
    import planetary_computer as pc
    import pystac_client
    HAS_PC = True
except Exception:  # pragma: no cover
    HAS_PC = False

try:
    import rasterio
    from rasterio.windows import from_bounds
    HAS_RASTERIO = True
except Exception:  # pragma: no cover
    HAS_RASTERIO = False


@dataclass
class TerrainProduct:
    """A DEM over the study area, in geographic coordinates."""

    elevation: np.ndarray                    # (rows, cols), metres
    bbox: tuple[float, float, float, float]  # EPSG:4326
    crs: str = "EPSG:4326"
    source_collection: str = ""
    native_resolution_m: float = 30.0
    tile_ids: list[str] = field(default_factory=list)
    provenance: DatasetProvenance | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return tuple(self.elevation.shape)  # type: ignore[return-value]

    def stats(self) -> dict[str, float]:
        a = self.elevation[np.isfinite(self.elevation)]
        if a.size == 0:
            return {}
        return {
            "min_m": float(a.min()), "max_m": float(a.max()),
            "mean_m": float(a.mean()), "relief_m": float(a.max() - a.min()),
            "median_m": float(np.median(a)),
        }

    def lonlat_grids(self) -> tuple[np.ndarray, np.ndarray]:
        rows, cols = self.shape
        w, s, e, n = self.bbox
        lon = np.linspace(w, e, cols)
        lat = np.linspace(n, s, rows)      # row 0 is north
        return lon, lat

    def sample(self, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        """Nearest-neighbour elevation lookup at arbitrary points.

        Nearest neighbour reports a real DEM cell value, unaltered, which is
        what point queries should return. For a continuous profile along a
        line use :meth:`sample_bilinear` instead; see the note there.
        """
        lon = np.atleast_1d(np.asarray(lon, dtype=float))
        lat = np.atleast_1d(np.asarray(lat, dtype=float))
        rows, cols = self.shape
        w, s, e, n = self.bbox
        ci = np.clip(((lon - w) / max(e - w, 1e-12) * (cols - 1)).round().astype(int), 0, cols - 1)
        ri = np.clip(((n - lat) / max(n - s, 1e-12) * (rows - 1)).round().astype(int), 0, rows - 1)
        return self.elevation[ri, ci]

    def sample_bilinear(self, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        """Bilinearly interpolated elevation lookup.

        Required for cross-sections and route gradients. Sampling a profile
        more finely than the DEM with nearest neighbour produces a staircase,
        and because cumulative ascent sums every positive step, those risers
        are counted as real climbing. On a 16 km Himalayan corridor sampled at
        67 m intervals the staircase can add hundreds of metres of phantom
        ascent, which would misstate exactly the quantity a route assessment
        turns on. Interpolation removes the artefact.
        """
        lon = np.atleast_1d(np.asarray(lon, dtype=float))
        lat = np.atleast_1d(np.asarray(lat, dtype=float))
        rows, cols = self.shape
        w, s, e, n = self.bbox
        fx = np.clip((lon - w) / max(e - w, 1e-12) * (cols - 1), 0, cols - 1)
        fy = np.clip((n - lat) / max(n - s, 1e-12) * (rows - 1), 0, rows - 1)
        x0 = np.floor(fx).astype(int)
        y0 = np.floor(fy).astype(int)
        x1 = np.minimum(x0 + 1, cols - 1)
        y1 = np.minimum(y0 + 1, rows - 1)
        tx = fx - x0
        ty = fy - y0
        z = self.elevation
        top = z[y0, x0] * (1 - tx) + z[y0, x1] * tx
        bot = z[y1, x0] * (1 - tx) + z[y1, x1] * tx
        return top * (1 - ty) + bot * ty


def _cache_path(area_key: str, collection: str, max_size: int) -> Path:
    # Per-area cache. For Manali this resolves to the legacy GEOFF_CACHE
    # (including when a test monkeypatches it); see geoff_config.area_cache_dir.
    return gcfg.area_cache_dir(area_key) / f"terrain_{area_key}_{collection}_{max_size}.npz"


def fetch_terrain(
    area_key: "str | Any" = gcfg.DEFAULT_STUDY_AREA,
    collection: str = "cop-dem-glo-30",
    max_size: int = 900,
    force_refresh: bool = False,
) -> TerrainProduct | None:
    """Fetch and mosaic the DEM over the study area.

    ``max_size`` caps the raster edge length. At 900 over a 0.45 degree box the
    effective sampling is roughly 50 m, finer than the 500 m analysis grid and
    enough for a detailed mesh, without pulling a 3600x3600 tile per degree.

    Returns None and logs the reason when the DEM cannot be retrieved. The
    caller then has no terrain, which GEOFF reports rather than substituting a
    generated surface.
    """
    # Accept either a study-area key or a StudyArea itself. Requiring the key
    # while every other function in GEOFF passes the object is a trap, and
    # the KeyError it raises prints the whole dataclass without explaining
    # what was wrong.
    if not isinstance(area_key, str):
        area = area_key
        area_key = area.key
    else:
        area = gcfg.STUDY_AREAS[area_key]
    cache = _cache_path(area_key, collection, max_size)

    if cache.exists() and not force_refresh:
        try:
            z = np.load(cache, allow_pickle=True)
            prod = TerrainProduct(
                elevation=z["elevation"],
                bbox=tuple(float(v) for v in z["bbox"]),
                source_collection=str(z["collection"]),
                native_resolution_m=float(z["native_res"]),
                tile_ids=[str(t) for t in z["tiles"]],
                meta=json.loads(str(z["meta"])),
            )
            prod.provenance = _terrain_provenance(prod, area, cached=True)
            log.info("terrain from cache: %s %s", prod.shape, prod.stats())
            return prod
        except Exception as exc:
            log.warning("terrain cache unreadable (%s); refetching", exc)

    if not (HAS_PC and HAS_RASTERIO):
        log.error(
            "terrain retrieval needs pystac-client, planetary-computer and "
            "rasterio. Install them, or GEOFF runs without terrain."
        )
        return None

    t0 = time.perf_counter()
    try:
        client = pystac_client.Client.open(gcfg.MPC_STAC, modifier=pc.sign_inplace)
        search = client.search(collections=[collection], bbox=list(area.bbox), limit=20)
        items = list(search.items())
    except Exception as exc:
        log.error("STAC search for %s failed: %s", collection, exc)
        return None

    if not items:
        log.error("no %s tiles found over %s", collection, area.bbox)
        return None

    w, s, e, n = area.bbox
    aspect = (n - s) / max(e - w, 1e-12)
    out_w = int(max_size)
    out_h = int(max_size * aspect)
    mosaic = np.full((out_h, out_w), np.nan, dtype=np.float32)
    native_res = 30.0
    tile_ids: list[str] = []

    for item in items:
        asset = item.assets.get("data")
        if asset is None:
            continue
        try:
            with rasterio.open(asset.href) as src:
                # intersect the tile with the study bbox
                tw, ts, te, tn = src.bounds
                iw, is_, ie, in_ = max(w, tw), max(s, ts), min(e, te), min(n, tn)
                if ie <= iw or in_ <= is_:
                    continue
                native_res = float(abs(src.transform.a)) * 111_320.0
                win = from_bounds(iw, is_, ie, in_, src.transform)
                # read at the mosaic's sampling density for this sub-window
                sub_w = max(1, int(round((ie - iw) / (e - w) * out_w)))
                sub_h = max(1, int(round((in_ - is_) / (n - s) * out_h)))
                data = src.read(
                    1, window=win, out_shape=(sub_h, sub_w), masked=True,
                )
                arr = np.ma.filled(data.astype(np.float32), np.nan)
                # place into the mosaic
                c0 = int(round((iw - w) / (e - w) * out_w))
                r0 = int(round((n - in_) / (n - s) * out_h))
                c1, r1 = min(c0 + sub_w, out_w), min(r0 + sub_h, out_h)
                if c1 <= c0 or r1 <= r0:
                    continue
                block = mosaic[r0:r1, c0:c1]
                incoming = arr[: r1 - r0, : c1 - c0]
                mosaic[r0:r1, c0:c1] = np.where(
                    np.isnan(block), incoming, np.fmax(block, incoming)
                )
                tile_ids.append(item.id)
        except Exception as exc:
            log.warning("tile %s unreadable: %s", item.id, exc)

    if not tile_ids or not np.isfinite(mosaic).any():
        log.error("no DEM tile could be read over the study area")
        return None

    coverage = float(np.isfinite(mosaic).mean())
    if coverage < 1.0:
        # fill small gaps between tile seams by nearest-finite interpolation
        from polaris.geospatial.raster_ops import fill_missing

        mosaic, _ = fill_missing(mosaic)

    prod = TerrainProduct(
        elevation=mosaic,
        bbox=(w, s, e, n),
        source_collection=collection,
        native_resolution_m=native_res,
        tile_ids=sorted(set(tile_ids)),
        meta={
            "n_tiles": len(set(tile_ids)),
            "coverage_before_fill": round(coverage, 4),
            "fetch_seconds": round(time.perf_counter() - t0, 2),
            "output_shape": [out_h, out_w],
            "effective_sampling_m": round((e - w) * 111_320.0 / out_w, 1),
        },
    )
    prod.provenance = _terrain_provenance(prod, area, cached=False)

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            cache, elevation=mosaic, bbox=np.array(prod.bbox),
            collection=collection, native_res=native_res,
            tiles=np.array(prod.tile_ids, dtype=object),
            meta=json.dumps(prod.meta),
        )
        log.info("terrain cached to %s", cache.name)
    except Exception as exc:
        log.warning("could not cache terrain: %s", exc)

    log.info(
        "terrain: %s from %d tiles in %.1fs, %s",
        prod.shape, len(prod.tile_ids), prod.meta["fetch_seconds"], prod.stats(),
    )
    return prod


def _terrain_provenance(
    prod: TerrainProduct, area, cached: bool
) -> DatasetProvenance:
    st = prod.stats()
    rec = DatasetProvenance(
        dataset_id=f"geoff__terrain_{prod.source_collection}",
        provider="ESA Copernicus via Microsoft Planetary Computer",
        title="Copernicus DEM GLO-30 over the study area",
        access_status="cached" if cached else "live",
        spatial_resolution=f"{prod.native_resolution_m:.0f} m native, resampled to "
                           f"{prod.meta.get('effective_sampling_m', '?')} m",
        temporal_resolution="static",
        geographic_coverage=f"bbox {list(prod.bbox)} (EPSG:4326), {area.name}",
        temporal_coverage="2011-2015 TanDEM-X acquisition epoch",
        crs="EPSG:4326",
        licence="Copernicus DEM licence; free for any use with attribution",
        citation="European Space Agency, Copernicus DEM GLO-30.",
        url=gcfg.MPC_STAC,
        variables=["elevation"],
        n_records=int(prod.elevation.size),
        extra={"tiles": prod.tile_ids, "stats": st, **prod.meta},
    )
    rec.add_step(
        f"STAC search of {prod.source_collection} over {list(prod.bbox)}, "
        f"{len(prod.tile_ids)} tile(s) matched"
    )
    rec.add_step(
        "Windowed read of each tile restricted to the study bbox, resampled to "
        f"{prod.meta.get('output_shape')} and mosaicked by maximum where tiles overlap"
    )
    if st:
        rec.add_step(
            f"Elevation range {st['min_m']:.0f} to {st['max_m']:.0f} m "
            f"({st['relief_m']:.0f} m relief), mean {st['mean_m']:.0f} m"
        )
    rec.add_limitation(
        "Copernicus DEM is a surface model, not bare earth. Forest canopy and "
        "buildings are included in the elevation, which in the forested lower "
        "Beas valley biases the surface upward by roughly tree height."
    )
    rec.add_limitation(
        "Steep Himalayan slopes are where interferometric DEMs are least "
        "reliable, because of radar layover and shadow in the source data."
    )
    rec.add_limitation(
        "The acquisition epoch is 2011-2015, so the terrain predates recent "
        "road construction, including sections of the Atal Tunnel approach."
    )
    rec.add_limitation(
        f"Resampled from {prod.native_resolution_m:.0f} m to about "
        f"{prod.meta.get('effective_sampling_m', '?')} m for tractability. "
        "Resampling reduces detail; it does not add any."
    )
    return rec
