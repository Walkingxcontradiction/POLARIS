r"""Satellite imagery for the digital twin.

Why a raster mosaic rather than a tile layer
--------------------------------------------
The twin renders its surface through deck.gl's ``TerrainLayer``, which takes
one image. Adding a second, separately-projected tile layer underneath it
would show a basemap that does not follow the terrain at close range, and the
mismatch is most obvious exactly where a reader looks hardest: ridges and
road cuttings. So the imagery is fetched as tiles, mosaicked, cropped to the
DEM's bounding box and resampled onto the DEM grid. Every pixel of the drape
then carries the terrain's own georeferencing, and the drape moves with the
mesh.

Resolution
----------
A Web-Mercator tile is 256 px. At zoom ``z`` the ground resolution at
latitude :math:`\phi` is

.. math:: r = \frac{156543.03 \cos\phi}{2^{z}} \ \text{m/px}

which at 32.2 N is 16 m at z13, 8 m at z14, 4 m at z15 and 1 m at z17. The
full study area is about 0.45 by 0.35 degrees, so the whole valley at z15
would be 1,350 tiles: more than a polite client should ask for in one go.
The occupancy is therefore capped and the zoom reduced to fit, and the
genuinely high zooms are offered for close-ups where the tile count is
small.

Provenance
----------
Esri World Imagery is a composite of Maxar, Earthstar Geographics and
contributor imagery, served without a key under Esri's terms, which require
attribution and prohibit bulk redistribution. GEOFF stores the mosaic in its
local cache and attributes it wherever it is drawn. This is not a Sentinel-2
scene: the source catalogue's Sentinel entries describe the analysis
imagery, whereas this is a viewing basemap. The distinction is stated in the
layer label so a reader does not mistake one for the other.
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.sources.imagery")

TILE_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/"
    "MapServer/tile/{z}/{y}/{x}"
)
ATTRIBUTION = "Esri World Imagery (Maxar, Earthstar Geographics, and contributors)"
TILE_PX = 256

#: A full-valley mosaic at z15 would be ~1,350 requests. Capping the total
#: keeps a page load from turning into a scrape; the zoom is reduced until
#: the count fits.
DEFAULT_MAX_TILES = 420


@dataclass
class Basemap:
    """A georeferenced RGB mosaic clipped to a bounding box."""

    rgb: np.ndarray                       # (rows, cols, 3) uint8
    bbox: tuple[float, float, float, float]
    zoom: int
    resolution_m: float
    n_tiles: int
    attribution: str = ATTRIBUTION
    cached: bool = False
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "shape": list(self.rgb.shape),
            "bbox": list(self.bbox),
            "zoom": self.zoom,
            "resolution_m": round(self.resolution_m, 1),
            "n_tiles": self.n_tiles,
            "cached": self.cached,
        }


def tile_resolution_m(lat: float, zoom: int) -> float:
    """Ground resolution of one pixel at a latitude and zoom."""
    return 156_543.03 * math.cos(math.radians(lat)) / (2 ** zoom)


def _lon_to_tile_x(lon: float, z: int) -> float:
    return (lon + 180.0) / 360.0 * (2 ** z)


def _lat_to_tile_y(lat: float, z: int) -> float:
    r = math.radians(max(min(lat, 85.05112878), -85.05112878))
    return (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * (2 ** z)


def tiles_for_bbox(
    bbox: tuple[float, float, float, float], z: int
) -> tuple[range, range, int]:
    """Tile indices covering a bbox, plus how many tiles that is."""
    w, s, e, n = bbox
    x0 = int(math.floor(_lon_to_tile_x(w, z)))
    x1 = int(math.floor(_lon_to_tile_x(e, z)))
    # y grows southward, so north gives the smaller index
    y0 = int(math.floor(_lat_to_tile_y(n, z)))
    y1 = int(math.floor(_lat_to_tile_y(s, z)))
    n_tiles = (x1 - x0 + 1) * (y1 - y0 + 1)
    return range(x0, x1 + 1), range(y0, y1 + 1), n_tiles


def choose_zoom(
    bbox: tuple[float, float, float, float],
    preferred: int,
    max_tiles: int = DEFAULT_MAX_TILES,
) -> tuple[int, int]:
    """Highest zoom at or below ``preferred`` that fits inside the tile cap."""
    z = preferred
    while z > 6:
        _, _, n = tiles_for_bbox(bbox, z)
        if n <= max_tiles:
            return z, n
        z -= 1
    _, _, n = tiles_for_bbox(bbox, 6)
    return 6, n


def _cache_dir() -> Path:
    return gcfg.GEOFF_CACHE / "imagery"


def _mosaic_cache_path(bbox, z: int) -> Path:
    key = "_".join(f"{v:.5f}" for v in bbox).replace(".", "p").replace("-", "m")
    return _cache_dir() / f"mosaic_{key}_z{z}"


def _prune_tiles() -> int:
    """Delete the intermediate tile files.

    The mosaic is the cache; the tiles are scaffolding. Keeping 420 full-size
    JPEGs on disk for a 2 megapixel drape is the kind of thing that fills a
    laptop without anybody noticing, and this project's cache directory is
    already hundreds of megabytes.
    """
    removed = 0
    d = _cache_dir()
    if not d.exists():
        return 0
    for p in d.glob("*.jpg"):
        # Tiles are named "{z}_{x}_{y}.jpg". Mosaics start with "mosaic_" and
        # are the cache itself: an earlier glob of "*_*_*.jpg" matched them
        # too, so every visit deleted its own mosaic and refetched the lot.
        if p.name.startswith("mosaic_"):
            continue
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _tile_cache_path(z: int, x: int, y: int) -> Path:
    return _cache_dir() / f"{z}_{x}_{y}.jpg"


def _fetch_tile(z: int, x: int, y: int, timeout: float = 20.0) -> bytes | None:
    p = _tile_cache_path(z, x, y)
    if p.exists() and p.stat().st_size > 0:
        return p.read_bytes()
    url = TILE_URL.format(z=z, x=x, y=y)
    req = Request(url, headers={
        "User-Agent": f"{gcfg.APP_NAME}/{gcfg.VERSION} (research; contact via project)",
        "Accept": "image/jpeg,image/*",
    })
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        log.warning("imagery tile %d/%d/%d failed: %s", z, x, y, exc)
        return None
    if not data:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return data


def _decode(data: bytes) -> np.ndarray | None:
    import cv2

    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return None
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def _crop_window(
    bbox: tuple[float, float, float, float], z: int
) -> tuple[int, int, int, int, int, int]:
    """Pixel window of the bbox inside the global tile grid at zoom ``z``."""
    w, s, e, n = bbox
    gx0 = _lon_to_tile_x(w, z) * TILE_PX
    gx1 = _lon_to_tile_x(e, z) * TILE_PX
    gy0 = _lat_to_tile_y(n, z) * TILE_PX
    gy1 = _lat_to_tile_y(s, z) * TILE_PX
    tx0 = int(math.floor(gx0 / TILE_PX))
    ty0 = int(math.floor(gy0 / TILE_PX))
    return (
        int(round(gx0 - tx0 * TILE_PX)), int(round(gy0 - ty0 * TILE_PX)),
        max(1, int(round(gx1 - gx0))), max(1, int(round(gy1 - gy0))),
        tx0, ty0,
    )


def fetch_basemap(
    bbox: tuple[float, float, float, float],
    zoom: int = 14,
    max_tiles: int = DEFAULT_MAX_TILES,
    force: bool = False,
    allow_partial: bool = True,
    max_dim: int = 2200,
) -> Basemap | None:
    """Fetch a mosaic over ``bbox``, from cache where possible.

    ``max_dim`` caps the longest side of the stored image. The Drape only
    ever needs a couple of thousand pixels across because the DEM underneath
    is coarser than that, and an uncapped mosaic of this valley at z14 is 75
    megabytes, which is not a cache, it is a download.

    Returns ``None`` when nothing could be retrieved at all, so a caller can
    say imagery is unavailable rather than draw a black rectangle and call it
    satellite data.
    """
    import cv2

    t0 = time.time()
    z, n_wanted = choose_zoom(bbox, zoom, max_tiles=max_tiles)
    notes: list[str] = []
    if z < zoom:
        notes.append(
            f"zoom reduced from {zoom} to {z} to stay within {max_tiles} "
            "tiles for this extent"
        )

    base = _mosaic_cache_path(bbox, z)
    img_path, meta_path = base.with_suffix(".jpg"), base.with_suffix(".json")
    if img_path.exists() and meta_path.exists() and not force:
        try:
            rgb = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
            if rgb is not None:
                rgb = cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB)
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                return Basemap(
                    rgb=rgb, bbox=tuple(meta["bbox"]), zoom=int(meta["zoom"]),
                    resolution_m=float(meta["resolution_m"]),
                    n_tiles=int(meta["n_tiles"]), cached=True,
                    seconds=time.time() - t0,
                    notes=list(meta.get("notes", [])) + notes,
                )
        except Exception as exc:
            log.warning("imagery cache unreadable (%s); refetching", exc)

    xs, ys, _ = tiles_for_bbox(bbox, z)
    coords = [(x, y) for x in xs for y in ys]
    with ThreadPoolExecutor(max_workers=8) as pool:
        blobs = list(pool.map(lambda c: _fetch_tile(z, c[0], c[1]), coords))

    got = sum(1 for b in blobs if b)
    if got == 0:
        log.warning("no imagery tiles retrieved for %s at z%d", bbox, z)
        return None
    if got < len(coords):
        notes.append(f"{len(coords) - got} of {len(coords)} tiles unavailable")
        if not allow_partial:
            return None

    # assemble the tile grid, leaving a mid-grey gap where a tile failed
    grid = np.full(
        (len(ys) * TILE_PX, len(xs) * TILE_PX, 3), 40, dtype=np.uint8
    )
    for (x, y), blob in zip(coords, blobs):
        if not blob:
            continue
        img = _decode(blob)
        if img is None:
            continue
        if img.shape[0] != TILE_PX or img.shape[1] != TILE_PX:
            import cv2

            img = cv2.resize(img, (TILE_PX, TILE_PX), interpolation=cv2.INTER_AREA)
        r0 = (y - ys.start) * TILE_PX
        c0 = (x - xs.start) * TILE_PX
        grid[r0:r0 + TILE_PX, c0:c0 + TILE_PX] = img

    ox, oy, wpx, hpx, _, _ = _crop_window(bbox, z)
    rgb = grid[oy:oy + hpx, ox:ox + wpx]
    if rgb.size == 0:
        return None

    src_res = tile_resolution_m(0.5 * (bbox[1] + bbox[3]), z)
    longest = max(rgb.shape[0], rgb.shape[1])
    if longest > max_dim:
        scale = max_dim / float(longest)
        rgb = cv2.resize(
            rgb, (max(1, int(rgb.shape[1] * scale)),
                  max(1, int(rgb.shape[0] * scale))),
            interpolation=cv2.INTER_AREA,
        )
        src_res = src_res / scale
        notes.append(
            f"stored at {max_dim} px on the long side; "
            f"{src_res:.1f} m per stored pixel"
        )

    bm = Basemap(
        rgb=np.ascontiguousarray(rgb),
        bbox=tuple(bbox), zoom=z,
        resolution_m=src_res,
        n_tiles=len(coords), seconds=time.time() - t0, notes=notes,
    )
    try:
        base.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(base.with_suffix(".jpg")), cv2.cvtColor(bm.rgb, cv2.COLOR_RGB2BGR),
                    [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        base.with_suffix(".json").write_text(json.dumps({
            "bbox": list(bm.bbox), "zoom": bm.zoom,
            "resolution_m": bm.resolution_m, "n_tiles": bm.n_tiles,
            "notes": bm.notes, "attribution": bm.attribution,
        }), encoding="utf-8")
    except Exception as exc:
        log.warning("could not cache imagery mosaic: %s", exc)
    finally:
        pruned = _prune_tiles()
        if pruned:
            log.info("pruned %d intermediate imagery tiles", pruned)

    log.info("imagery: %s", bm.summary())
    return bm


def resample_to_grid(
    rgb: np.ndarray,
    src_bbox: tuple[float, float, float, float],
    dst_bbox: tuple[float, float, float, float],
    shape: tuple[int, int],
) -> np.ndarray:
    """Warp a mosaic onto a target raster grid.

    Both boxes are EPSG:4326, so this is a linear stretch in longitude and
    latitude plus a resize: Web-Mercator's vertical distortion is under a
    pixel over a 0.35 degree box, well below the DEM's own 30 m posts.
    """
    import cv2

    sw, ss, se, sn = src_bbox
    dw, ds, de, dn = dst_bbox
    out_h, out_w = int(shape[0]), int(shape[1])
    canvas = np.zeros((out_h, out_w, 3), dtype=np.uint8)
    src_h, src_w = rgb.shape[:2]
    if src_h == 0 or src_w == 0:
        return canvas

    # Overlap of the source and target boxes, in degrees.
    ow, oe = max(sw, dw), min(se, de)
    os_, on = max(ss, ds), min(sn, dn)
    if oe <= ow or on <= os_:
        return canvas

    # Where the overlap sits inside each grid. Row 0 is north and column 0 is
    # west in both, so the target's window is measured from its north-west
    # corner (dn, dw) and the source's from its own.
    fx0 = (ow - dw) / max(de - dw, 1e-9)
    fx1 = (oe - dw) / max(de - dw, 1e-9)
    fy0 = (dn - on) / max(dn - ds, 1e-9)
    fy1 = (dn - os_) / max(dn - ds, 1e-9)
    c0 = max(0, min(int(round(fx0 * out_w)), out_w - 1))
    c1 = max(c0 + 1, min(int(round(fx1 * out_w)), out_w))
    r0 = max(0, min(int(round(fy0 * out_h)), out_h - 1))
    r1 = max(r0 + 1, min(int(round(fy1 * out_h)), out_h))

    sx0 = (ow - sw) / max(se - sw, 1e-9) * src_w
    sx1 = (oe - sw) / max(se - sw, 1e-9) * src_w
    sy0 = (sn - on) / max(sn - ss, 1e-9) * src_h
    sy1 = (sn - os_) / max(sn - ss, 1e-9) * src_h
    ix0, ix1 = int(round(sx0)), int(round(sx1))
    iy0, iy1 = int(round(sy0)), int(round(sy1))
    ix1 = max(ix0 + 1, min(ix1, src_w))
    iy1 = max(iy0 + 1, min(iy1, src_h))
    crop = rgb[iy0:iy1, ix0:ix1]
    if crop.size == 0:
        return canvas

    # Scale only the overlapping part into its own window, leaving anything
    # the source does not cover as zeros rather than smearing the edge.
    patch = cv2.resize(crop, (c1 - c0, r1 - r0), interpolation=cv2.INTER_AREA)
    canvas[r0:r1, c0:c1] = patch
    return canvas


def landmark_bbox(
    lon: float, lat: float, span_km: float = 4.0
) -> tuple[float, float, float, float]:
    """A square box around a point, sized in kilometres."""
    dy = span_km / 2.0 / 110.54
    dx = span_km / 2.0 / (111.32 * math.cos(math.radians(lat)))
    return (lon - dx, lat - dy, lon + dx, lat + dy)


def fetch_landmark(
    lon: float, lat: float, span_km: float = 4.0, zoom: int = 17,
    max_tiles: int = 180,
) -> Basemap | None:
    """High-resolution imagery around one place, for the close-up panel."""
    return fetch_basemap(
        landmark_bbox(lon, lat, span_km), zoom=zoom, max_tiles=max_tiles
    )
