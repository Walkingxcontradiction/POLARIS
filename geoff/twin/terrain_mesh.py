r"""Terrain preparation for the Manali digital twin.

Design decision: GPU terrain, not a CPU mesh
--------------------------------------------
The study area DEM is 699 by 900 cells. Triangulating it directly gives about
1.25 million triangles, which is too much geometry to serialise into a browser
component and far too much to rebuild whenever a camera moves.

Instead GEOFF encodes the elevation grid as a **Terrain-RGB** image and lets
deck.gl's ``TerrainLayer`` build the mesh on the GPU. The elevation is packed
into the three colour channels:

.. math:: z = -10000 + 0.1\,(65536 R + 256 G + B)

That is the Mapbox Terrain-RGB convention, it gives 0.1 m vertical resolution
over a range of about 6,500 km, and it is lossless for a DEM quantised to
decimetres. The payload is a single PNG of a few hundred kilobytes rather than
tens of megabytes of vertex data, and the terrain is real, at full DEM
resolution, not a decimated approximation.

A second image supplies the surface colour. Rather than depend on a satellite
basemap that may be unavailable, GEOFF renders its own: a hypsometric tint
keyed to Himalayan elevation bands, multiplied by an analytical hillshade, so
ridges, spurs and valley floors read clearly. Snow cover and hazard fields are
composited into this texture when the view asks for them, which means the
visualisation is driven by the data rather than decorated to look as if it is.

Hillshade
---------
Standard Horn-gradient hillshade:

.. math::

    H = 255\,[\cos z_{sun}\cos s + \sin z_{sun}\sin s\,\cos(az_{sun} - a)]

with slope :math:`s` and aspect :math:`a` from the terrain derivatives POLARIS
already computes, so the twin and the research pipeline share one definition of
slope rather than each having its own.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.twin.terrain")

#: Vertical quantisation of the encoded elevation image, in metres.
#: See :func:`encode_terrain_rgb` for why this is 1 m and not the Mapbox
#: convention's 0.1 m.
DEFAULT_VERTICAL_STEP_M = 1.0

#: Mapbox Terrain-RGB decoder at the standard 0.1 m step. Use
#: :func:`elevation_decoder` to get the decoder matching the step actually
#: used; a decoder that disagrees with the encoder scales the whole landscape
#: by a constant and produces mountains of the wrong height that still look
#: entirely plausible.
ELEVATION_DECODER = {
    "rScaler": 6553.6,
    "gScaler": 25.6,
    "bScaler": 0.1,
    "offset": -10000.0,
}


def encode_terrain_rgb(
    elevation: np.ndarray, step_m: float = DEFAULT_VERTICAL_STEP_M
) -> np.ndarray:
    """Pack an elevation grid into an RGB image, Terrain-RGB convention.

    ``step_m`` is the vertical quantisation. The Mapbox convention uses
    0.1 m, which GEOFF does not default to, for a concrete reason: at 0.1 m
    the blue channel wraps every 25.6 m of elevation, so over mountain
    terrain it becomes high-frequency noise that PNG cannot compress. The
    same grid is 862 KB at 0.1 m and 602 KB at 1 m. Since the source DEM has
    30 m horizontal posts, half a metre of vertical error is far below its
    own uncertainty and invisible in the rendered mesh, so 1 m buys a 30%
    smaller payload for nothing that can be seen. Pass 0.1 where the exact
    convention is required.

    Returns a uint8 array of shape (rows, cols, 3). Non-finite cells are
    filled with the grid median before packing, because a NaN would decode to
    a spike of several kilometres and tear the mesh.
    """
    z = np.asarray(elevation, dtype=np.float64)
    bad = ~np.isfinite(z)
    if bad.any():
        z = z.copy()
        z[bad] = float(np.nanmedian(z))
        log.info("filled %d non-finite DEM cells before encoding", int(bad.sum()))

    v = np.rint((z + 10000.0) / step_m).astype(np.int64)
    v = np.clip(v, 0, 256 ** 3 - 1)
    r = (v >> 16) & 0xFF
    g = (v >> 8) & 0xFF
    b = v & 0xFF
    return np.dstack([r, g, b]).astype(np.uint8)


def decode_terrain_rgb(
    rgb: np.ndarray, step_m: float = DEFAULT_VERTICAL_STEP_M
) -> np.ndarray:
    """Inverse of :func:`encode_terrain_rgb`, for verifying the round trip."""
    a = np.asarray(rgb).astype(np.float64)
    return -10000.0 + step_m * (
        65536.0 * a[..., 0] + 256.0 * a[..., 1] + a[..., 2]
    )


def elevation_decoder(step_m: float = DEFAULT_VERTICAL_STEP_M) -> dict[str, float]:
    """The ``elevationDecoder`` deck.gl's TerrainLayer needs for ``step_m``."""
    return {
        "rScaler": 65536.0 * step_m,
        "gScaler": 256.0 * step_m,
        "bScaler": step_m,
        "offset": -10000.0,
    }


def hillshade(
    elevation: np.ndarray,
    cell_size_m: float,
    sun_azimuth_deg: float = 315.0,
    sun_elevation_deg: float = 45.0,
    z_factor: float = 1.0,
) -> np.ndarray:
    """Analytical hillshade in 0..1, from Horn gradients."""
    from polaris.geospatial.raster_ops import terrain_derivatives

    deriv = terrain_derivatives(np.asarray(elevation, dtype=float), cell_size_m)
    slope = np.radians(deriv["slope_deg"]) * z_factor
    # Aspect is undefined where the ground is flat, and the convention is to
    # return NaN there. Mathematically the aspect term vanishes anyway,
    # because sin(slope) is zero, but 0 * NaN is NaN in floating point, so
    # the NaN propagates and a flat valley floor or a lake surface renders
    # as a hole in the texture. Substituting any finite aspect is safe
    # precisely because its coefficient is zero.
    aspect = np.radians(np.nan_to_num(deriv["aspect_deg"], nan=0.0))
    zen = np.radians(90.0 - sun_elevation_deg)
    az = np.radians(sun_azimuth_deg)
    hs = np.cos(zen) * np.cos(slope) + np.sin(zen) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(np.nan_to_num(hs, nan=float(np.cos(zen))), 0.0, 1.0)


def multi_hillshade(
    elevation: np.ndarray, cell_size_m: float, smooth_px: float = 1.2
) -> np.ndarray:
    """Hillshade from several sun azimuths, averaged.

    A single light source leaves slopes facing away from it flat and
    unreadable, which in this valley hides whole catchments. Averaging four
    azimuths keeps every aspect legible while preserving the sense of relief.
    This is a cartographic choice about readability, not an illumination model.

    ``smooth_px`` lightly blurs the elevation **before** computing gradients.
    The Copernicus DEM is quantised to 1 m, and on the gentle mid-slopes that
    step is comparable to the real relief between neighbouring cells, so the
    raw gradients produce terracing: contour-following bands that look like
    landforms and are not. Smoothing the shading input removes them. The
    elevation used for the mesh itself is never smoothed, so the terrain
    geometry stays exactly as measured.
    """
    z = np.asarray(elevation, dtype=float)
    if smooth_px > 0:
        import cv2

        k = int(max(3, round(smooth_px * 4) | 1))
        z = cv2.GaussianBlur(z.astype(np.float32), (k, k), smooth_px).astype(float)

    shades = [
        hillshade(z, cell_size_m, az, elev)
        for az, elev in ((315.0, 42.0), (45.0, 55.0), (135.0, 32.0), (225.0, 48.0))
    ]
    weights = np.array([0.50, 0.22, 0.14, 0.14])
    stack = np.dstack(shades)
    hs = (stack * weights).sum(axis=2) / weights.sum()

    # Stretch to the full 0..1 range. The weighted mean of four sources spans
    # only about 0.19..0.75, so without this the relief is washed out no
    # matter how strongly it is applied.
    lo, hi = np.percentile(hs, [1.0, 99.0])
    if hi - lo > 1e-6:
        hs = (hs - lo) / (hi - lo)
    return np.clip(hs, 0.0, 1.0)


def valley_depth(
    elevation: np.ndarray, radius_px: float = 24.0
) -> np.ndarray:
    """How far below its neighbourhood each cell sits, normalised to 0..1.

    This approximates the ambient occlusion of enclosed terrain: a valley
    floor sees less of the sky than a ridge and should be darker. Hillshade
    alone cannot express it, because a flat valley floor and a flat summit
    plateau have identical slope and aspect and therefore identical shading.
    Without this, deep gorges look the same brightness as high plateaux and
    the sense of depth collapses, which in a valley this steep is most of
    the terrain's character.
    """
    import cv2

    z = np.asarray(elevation, dtype=np.float32)
    broad = cv2.GaussianBlur(z, (0, 0), radius_px)
    rel = broad - z                    # positive where the cell sits low
    scale = np.percentile(np.abs(rel), 97.0)
    if scale < 1e-6:
        return np.zeros_like(z, dtype=float)
    return np.clip(rel / scale, 0.0, 1.0).astype(float)


def _ramp_abs(
    stops: list[tuple[float, tuple[int, int, int]]], values: np.ndarray
) -> np.ndarray:
    """Interpolate a colour ramp keyed to absolute values, not normalised ones."""
    pos = np.array([s[0] for s in stops], dtype=float)
    cols = np.array([s[1] for s in stops], dtype=float)
    out = np.empty(values.shape + (3,), dtype=float)
    for c in range(3):
        out[..., c] = np.interp(values, pos, cols[:, c])
    return out


def _ramp(stops: list[tuple[float, tuple[int, int, int]]], t: np.ndarray) -> np.ndarray:
    """Interpolate a colour ramp at normalised positions ``t`` in 0..1."""
    pos = np.array([s[0] for s in stops], dtype=float)
    cols = np.array([s[1] for s in stops], dtype=float)
    out = np.empty(t.shape + (3,), dtype=float)
    for c in range(3):
        out[..., c] = np.interp(t, pos, cols[:, c])
    return out


#: Hypsometric tint for the western Himalaya, keyed to ABSOLUTE elevation in
#: metres rather than to the normalised range of whatever grid is loaded.
#: Normalising to the local minimum and maximum would repaint the same
#: mountain differently whenever the study boundary moved, and would put
#: snow-white on 4,000 m slopes simply because nothing higher was in frame.
#: Fixed bands mean a colour always denotes the same altitude.
#:
#: The palette is deliberately dark and cool. The twin sits inside a
#: midnight-blue interface, and a pale cartographic map glares against it;
#: more to the point, a darker surface lets the data overlays, which are the
#: reason the twin exists, carry the bright end of the range.
HYPSOMETRIC_STOPS_M: list[tuple[float, tuple[int, int, int]]] = [
    (1200.0, (30, 51, 41)),       # deep valley floor, in shadow much of the day
    (1900.0, (44, 71, 50)),       # Manali town, orchards and deodar
    (2400.0, (66, 88, 56)),       # upper forest
    (2900.0, (96, 102, 63)),      # treeline scrub
    (3300.0, (124, 110, 76)),     # alpine pasture, the Rohtang approach
    (3800.0, (122, 112, 97)),     # bare ground and moraine
    (4300.0, (134, 134, 136)),    # rock
    (4800.0, (158, 166, 178)),    # permanent snow begins
    (5400.0, (196, 206, 219)),
    (6200.0, (226, 234, 244)),    # summits, not pure white: blown
                                  # highlights would erase their modelling
]

#: Shadows are tinted towards cold blue and lit faces towards warm light.
#: Neutral grey shading reads as flat however strong it is; the eye takes
#: the hue shift as depth. This is a rendering choice, not data.
_SHADOW_TINT = np.array([0.74, 0.82, 1.04])
_LIGHT_TINT = np.array([1.06, 1.02, 0.94])


@dataclass
class TerrainTextures:
    """The images and metadata the browser component needs."""

    bbox: tuple[float, float, float, float]
    elevation_png: bytes
    surface_png: bytes
    shape: tuple[int, int]
    elevation_range: tuple[float, float]
    cell_size_m: float
    vertical_step_m: float = DEFAULT_VERTICAL_STEP_M
    elevation_decoder: dict[str, float] = field(
        default_factory=lambda: elevation_decoder()
    )
    attribution: str = ""
    overlays_applied: list[str] = field(default_factory=list)
    roundtrip_max_error_m: float | None = None

    def elevation_data_url(self) -> str:
        return "data:image/png;base64," + base64.b64encode(self.elevation_png).decode()

    def surface_data_url(self) -> str:
        return "data:image/png;base64," + base64.b64encode(self.surface_png).decode()

    def bounds_for_deck(self) -> list[float]:
        w, s, e, n = self.bbox
        return [w, s, e, n]

    def summary(self) -> dict[str, Any]:
        return {
            "shape": list(self.shape),
            "elevation_range_m": [round(v, 1) for v in self.elevation_range],
            "cell_size_m": round(self.cell_size_m, 1),
            "vertical_step_m": self.vertical_step_m,
            "elevation_png_kb": round(len(self.elevation_png) / 1024, 1),
            "surface_png_kb": round(len(self.surface_png) / 1024, 1),
            "overlays": list(self.overlays_applied),
            "roundtrip_max_error_m": self.roundtrip_max_error_m,
            "attribution": self.attribution,
        }


def _png_bytes(arr: np.ndarray) -> bytes:
    """Encode a uint8 RGB or RGBA array as PNG.

    Uses OpenCV, which is markedly faster than Pillow for an image this size,
    and skips Pillow's optimise pass, which costs seconds for no benefit here.
    """
    import cv2

    a = np.ascontiguousarray(arr)
    if a.ndim == 3 and a.shape[2] == 3:
        a = cv2.cvtColor(a, cv2.COLOR_RGB2BGR)
    elif a.ndim == 3 and a.shape[2] == 4:
        a = cv2.cvtColor(a, cv2.COLOR_RGBA2BGRA)
    ok, buf = cv2.imencode(".png", a, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buf.tobytes()


def build_surface_texture(
    elevation: np.ndarray,
    cell_size_m: float,
    snow_depth_cm: np.ndarray | None = None,
    hazard_field: np.ndarray | None = None,
    hazard_label: str = "",
    shade_strength: float = 0.88,
    occlusion_strength: float = 0.42,
    exposure: float = 1.0,
    drape_rgb: np.ndarray | None = None,
    drape_opacity: float = 0.8,
    drape_label: str = "satellite imagery drape",
) -> tuple[np.ndarray, list[str]]:
    """Render the surface colour image, compositing any data overlays.

    Overlays are applied only when real fields are supplied. Nothing here
    invents a pattern to make the terrain look snowier or more hazardous than
    the data says, and every overlay applied is named in the returned list so
    the view can caption it.

    ``drape_rgb`` is a satellite basemap already warped onto the terrain's
    own grid. It is blended into the surface at ``drape_opacity`` and the
    analytical hillshade is turned down in proportion, because a photograph
    already carries its own illumination and applying the full hillshade on
    top double-shades every ridge. Snow and hazard overlays are composited
    afterwards, so a modelled snow field still sits on top of imagery.
    """
    z = np.asarray(elevation, dtype=float)

    # absolute-elevation tint, so a colour always means the same altitude
    rgb = _ramp_abs(HYPSOMETRIC_STOPS_M, z)
    applied: list[str] = ["hypsometric tint (absolute elevation)",
                          "multi-azimuth hillshade", "terrain occlusion"]

    drape_alpha = 0.0
    if drape_rgb is not None:
        d = np.asarray(drape_rgb, dtype=float)
        if d.ndim == 3 and d.shape[:2] != z.shape:
            import cv2

            d = cv2.resize(
                d.astype(np.uint8), (z.shape[1], z.shape[0]),
                interpolation=cv2.INTER_AREA,
            ).astype(float)
        if d.ndim == 3 and d.shape[:2] == z.shape and d.shape[2] >= 3:
            drape_alpha = float(np.clip(drape_opacity, 0.0, 1.0))
            if drape_alpha > 0.0:
                d_rgb = d[..., :3]
                rgb = rgb * (1.0 - drape_alpha) + d_rgb * drape_alpha
                applied = [
                    a.replace("hypsometric tint (absolute elevation)",
                              "hypsometric tint (under imagery)")
                    for a in applied
                ]
                applied.append(drape_label)

    if snow_depth_cm is not None:
        snow = np.asarray(snow_depth_cm, dtype=float)
        alpha = np.clip((snow - 2.0) / 58.0, 0.0, 1.0)[..., None]
        rgb = rgb * (1.0 - alpha) + np.array([243.0, 248.0, 255.0]) * alpha
        applied.append("modelled snow cover")

    if hazard_field is not None:
        h = np.asarray(hazard_field, dtype=float)
        if np.isfinite(h).any():
            span = np.nanmax(h) - np.nanmin(h)
            hn = (h - np.nanmin(h)) / span if span > 1e-9 else np.zeros_like(h)
            hn = np.clip(np.nan_to_num(hn), 0.0, 1.0)
            alpha = (hn ** 1.3)[..., None] * 0.62
            hazard_rgb = _ramp(
                [(0.0, (250, 206, 92)), (0.5, (242, 132, 48)), (1.0, (216, 56, 48))],
                hn,
            )
            rgb = rgb * (1.0 - alpha) + hazard_rgb * alpha
            applied.append(hazard_label or "hazard field")

    # shading: hillshade for form, occlusion for depth, hue shift for both
    shade = multi_hillshade(z, cell_size_m)
    occ = valley_depth(z)

    # Lit faces are capped close to 1.0. Allowing the multiplier past about
    # 1.15 blows out the snow zone to flat white, which destroys exactly the
    # detail the high ground needs, and lightens the whole image when the
    # interface around it is dark.
    lit = (1.0 - shade_strength) * 0.34 + shade_strength * (0.18 + 1.02 * shade)
    lit = lit * (1.0 - occlusion_strength * occ) * exposure
    tint = (
        _SHADOW_TINT[None, None, :] * (1.0 - shade[..., None])
        + _LIGHT_TINT[None, None, :] * shade[..., None]
    )
    if drape_alpha > 0.0:
        # Ease the shading and the hue shift towards neutral as imagery takes
        # over: a photograph lit by the sun at 10 a.m. should not also be lit
        # by an analytical hillshade at 315 degrees. A photograph is also
        # darker than the tint ramp, so lift it slightly to match.
        k = drape_alpha
        keep = 1.0 - 0.6 * k
        lit = 1.0 + (lit - 1.0) * keep
        lit = lit * (1.0 + 0.22 * k)
        tint = 1.0 + (tint - 1.0) * keep
    rgb = rgb * lit[..., None] * tint

    return np.clip(rgb, 0, 255).astype(np.uint8), applied


def build_terrain_textures(
    terrain,
    snow_depth_cm: np.ndarray | None = None,
    hazard_field: np.ndarray | None = None,
    hazard_label: str = "",
    verify_roundtrip: bool = True,
    vertical_step_m: float = DEFAULT_VERTICAL_STEP_M,
    drape_rgb: np.ndarray | None = None,
    drape_opacity: float = 0.8,
    drape_label: str = "satellite imagery drape",
    extra_attribution: str = "",
) -> TerrainTextures:
    """Prepare both images for the twin from a :class:`TerrainProduct`.

    ``verify_roundtrip`` decodes the encoded elevation and records the worst
    error in metres. It is on by default because a silent encoding error would
    deform the terrain in a way that still looks like mountains, and a
    plausible-looking wrong landscape is the hardest kind of error to notice.
    """
    z = np.asarray(terrain.elevation, dtype=float)
    rows, cols = z.shape
    w, s, e, n = terrain.bbox

    mean_lat = 0.5 * (s + n)
    span_x_m = (e - w) * 111_320.0 * np.cos(np.radians(mean_lat))
    span_y_m = (n - s) * 110_540.0
    cell_size_m = float(0.5 * (span_x_m / max(cols, 1) + span_y_m / max(rows, 1)))

    elev_rgb = encode_terrain_rgb(z, vertical_step_m)
    err = None
    if verify_roundtrip:
        err = float(np.nanmax(np.abs(decode_terrain_rgb(elev_rgb, vertical_step_m) - z)))
        if err > vertical_step_m * 0.75:
            log.warning("terrain encoding round trip is off by %.3f m", err)

    surface, applied = build_surface_texture(
        z, cell_size_m, snow_depth_cm, hazard_field, hazard_label,
        drape_rgb=drape_rgb, drape_opacity=drape_opacity,
        drape_label=drape_label,
    )

    attribution = (
        getattr(terrain, "attribution", "")
        or "Copernicus DEM GLO-30 (ESA, contains modified Copernicus data)"
    )
    if drape_rgb is not None and drape_opacity > 0 and extra_attribution:
        attribution = f"{attribution} | {extra_attribution}"

    tex = TerrainTextures(
        bbox=(float(w), float(s), float(e), float(n)),
        elevation_png=_png_bytes(elev_rgb),
        surface_png=_png_bytes(surface),
        shape=(rows, cols),
        elevation_range=(float(np.nanmin(z)), float(np.nanmax(z))),
        cell_size_m=cell_size_m,
        vertical_step_m=vertical_step_m,
        elevation_decoder=elevation_decoder(vertical_step_m),
        attribution=attribution,
        overlays_applied=applied,
        roundtrip_max_error_m=None if err is None else round(err, 4),
    )
    log.info("terrain textures: %s", tex.summary())
    return tex


def elevation_profile_along(
    terrain, lon0: float, lat0: float, lon1: float, lat1: float, n: int = 240
) -> dict[str, Any]:
    """Sample a terrain cross-section between two points.

    Used by the twin's measurement tool and by the road-corridor views, where
    the question is usually how much climbing a route involves rather than how
    far it goes.
    """
    lons = np.linspace(lon0, lon1, n)
    lats = np.linspace(lat0, lat1, n)
    # one vectorised bilinear call: `sample` is already vectorised, and
    # bilinear avoids the staircase that would inflate cumulative ascent
    z = np.asarray(terrain.sample_bilinear(lons, lats), dtype=float)

    mean_lat = float(0.5 * (lat0 + lat1))
    dx = (lons - lons[0]) * 111_320.0 * np.cos(np.radians(mean_lat))
    dy = (lats - lats[0]) * 110_540.0
    dist_m = np.sqrt(dx ** 2 + dy ** 2)

    dz = np.diff(z)
    return {
        "lons": lons.tolist(),
        "lats": lats.tolist(),
        "distance_m": dist_m.tolist(),
        "elevation_m": z.tolist(),
        "length_km": round(float(dist_m[-1]) / 1000.0, 2),
        "gain_m": round(float(np.nansum(dz[dz > 0])), 0),
        "loss_m": round(float(-np.nansum(dz[dz < 0])), 0),
        "min_m": round(float(np.nanmin(z)), 0),
        "max_m": round(float(np.nanmax(z)), 0),
        "mean_gradient_pct": round(
            float(100.0 * (z[-1] - z[0]) / max(dist_m[-1], 1.0)), 2
        ),
    }
