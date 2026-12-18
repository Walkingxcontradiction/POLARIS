/**
 * Terrain relief overlay for the Overview map.
 *
 * Built from the /terrain-grid elevation raster (Copernicus DEM GLO-30 via the
 * backend). It used to be a white hillshade image laid over the satellite
 * textures with `mix-blend-mode: multiply`, but the overlay lives in its own
 * z-indexed Leaflet pane — a separate stacking context — so the blend had
 * nothing to multiply against and the layer showed as a flat pale sheet at
 * full opacity until the user dragged "Surface opacity" down.
 *
 * Now the shading is baked into ordinary RGBA alpha, so it composites the
 * same way in any pane:
 *   - shaded slopes get a dark blue-black veil (alpha up to ~0.7),
 *   - sunlit slopes get a very faint white lift,
 *   - elevation is tinted by a hypsometric ramp (deep teal low -> pale high),
 *   - contour lines every 250 m mark the elevation bands.
 * The vertical exaggeration slider is the z-factor applied to the elevation
 * gradient before the shading is worked out — the same lever a 3D terrain
 * viewer uses.
 */

export const EXAGGERATION_MIN = 0.5;
export const EXAGGERATION_MAX = 3.0;
export const EXAGGERATION_DEFAULT = 2.0;

/** Contour spacing in metres of elevation. */
export const CONTOUR_STEP_M = 250;

const CLAY = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

function lerp(a, b, t) {
  return a + (b - a) * t;
}

/** Hypsometric tint: deep teal at the valley floor to pale blue-white on the ridges. */
function elevationTint(t) {
  const x = CLAY(t, 0, 1);
  const lo = [18, 70, 92];
  const mid = [74, 112, 138];
  const hi = [222, 236, 250];
  if (x < 0.5) {
    const k = x / 0.5;
    return [lerp(lo[0], mid[0], k), lerp(lo[1], mid[1], k), lerp(lo[2], mid[2], k)];
  }
  const k = (x - 0.5) / 0.5;
  return [lerp(mid[0], hi[0], k), lerp(mid[1], hi[1], k), lerp(mid[2], hi[2], k)];
}

/**
 * Data URL for the relief overlay (RGBA with transparency, normal blending).
 */
export function reliefOverlayUrl(grid, exaggeration = EXAGGERATION_DEFAULT) {
  if (!grid || !grid.available || !Array.isArray(grid.elevations) || !grid.elevations.length) return null;
  const elev = grid.elevations;
  const rows = elev.length;
  const cols = elev[0]?.length || 0;
  if (rows < 3 || cols < 3) return null;

  const b = Array.isArray(grid.bbox) && grid.bbox.length === 4 ? grid.bbox : [74.22, 33.93, 74.54, 34.26];
  const midLat = (((Number(b[1]) + Number(b[3])) / 2) * Math.PI) / 180;
  const dLonM = Math.max(1, ((Number(b[2]) - Number(b[0])) / (cols - 1)) * 111320 * Math.cos(midLat));
  const dLatM = Math.max(1, ((Number(b[3]) - Number(b[1])) / (rows - 1)) * 110540);

  const zf = CLAY(Number(exaggeration) || EXAGGERATION_DEFAULT, EXAGGERATION_MIN, EXAGGERATION_MAX);

  // Elevation range for the tint and the contour bands (ignore no-data values).
  let zMin = Infinity;
  let zMax = -Infinity;
  for (let r = 0; r < rows; r++) {
    const row = elev[r];
    for (let c = 0; c < cols; c++) {
      const z = Number(row?.[c]);
      if (Number.isFinite(z)) {
        if (z < zMin) zMin = z;
        if (z > zMax) zMax = z;
      }
    }
  }
  if (!Number.isFinite(zMin) || !Number.isFinite(zMax) || zMax - zMin < 1) return null;

  const canvas = document.createElement("canvas");
  canvas.width = cols;
  canvas.height = rows;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const img = ctx.createImageData(cols, rows);

  // Classic NW light (azimuth 315 deg), 45 deg above the horizon.
  const zRad = (45 * Math.PI) / 180;
  const azRad = (315 * Math.PI) / 180;
  const cosZen = Math.cos(zRad);
  const sinZen = Math.sin(zRad);

  for (let r = 0; r < rows; r++) {
    const rN = Math.max(0, r - 1); // north (image up)
    const rS = Math.min(rows - 1, r + 1);
    const dRow = (rS - rN) * dLatM;
    for (let c = 0; c < cols; c++) {
      const i = (r * cols + c) * 4;
      const z = Number(elev[r]?.[c]);
      const cW = Math.max(0, c - 1);
      const cE = Math.min(cols - 1, c + 1);
      const zN = Number(elev[rN]?.[c]);
      const zS = Number(elev[rS]?.[c]);
      const zW = Number(elev[r]?.[cW]);
      const zE = Number(elev[r]?.[cE]);
      if (![z, zN, zS, zW, zE].every(Number.isFinite)) {
        img.data[i + 3] = 0; // no-data: fully transparent, never an opaque sheet
        continue;
      }
      const dCol = (cE - cW) * dLonM;
      const dzdx = ((zE - zW) / dCol) * zf; // east positive
      const dzdy = ((zN - zS) / dRow) * zf; // north positive
      const slope = Math.atan(Math.hypot(dzdx, dzdy));
      const aspect = Math.atan2(dzdy, -dzdx);
      const shade = cosZen * Math.cos(slope) + sinZen * Math.sin(slope) * Math.cos(azRad - aspect);

      // 1. shadow veil: flat ground (shade = cosZen) has none, shaded faces darken.
      const flat = cosZen;
      const darkAlpha = CLAY(((flat + 0.12 - shade) / (flat + 0.55)) * 0.78, 0, 0.72);
      // 2. elevation tint, constant weight so tone follows height.
      const t = (z - zMin) / (zMax - zMin);
      const tint = elevationTint(t);
      const tintAlpha = 0.2;
      // 3. faint lift on sunlit faces.
      const liftAlpha = CLAY((shade - flat - 0.12) * 0.9, 0, 0.1);
      // 4. contour lines where the 250 m band changes to the east or south.
      const bandHere = Math.floor(z / CONTOUR_STEP_M);
      const bandE = Math.floor(zE / CONTOUR_STEP_M);
      const bandS = Math.floor(zS / CONTOUR_STEP_M);
      const contour = bandHere !== bandE || bandHere !== bandS ? 0.3 : 0;

      // Composite the layers into one normal-blend RGBA pixel.
      // a) shadow (dark blue-black)
      const c1 = [4, 10, 22];
      let a = darkAlpha;
      let cr = c1[0] * a;
      let cg = c1[1] * a;
      let cb = c1[2] * a;
      // b) elevation tint
      const sa = tintAlpha * (1 - a);
      cr += tint[0] * sa;
      cg += tint[1] * sa;
      cb += tint[2] * sa;
      a += sa;
      // c) sunlit lift
      const la = liftAlpha * (1 - a);
      cr += 255 * la;
      cg += 255 * la;
      cb += 255 * la;
      a += la;
      // d) contour line (ink)
      const ka = contour;
      cr = cr * (1 - ka) + 10 * ka;
      cg = cg * (1 - ka) + 20 * ka;
      cb = cb * (1 - ka) + 34 * ka;
      a = a * (1 - ka) + ka;

      if (a <= 0.004) {
        img.data[i + 3] = 0;
        continue;
      }
      img.data[i] = Math.round(CLAY(cr / a, 0, 255));
      img.data[i + 1] = Math.round(CLAY(cg / a, 0, 255));
      img.data[i + 2] = Math.round(CLAY(cb / a, 0, 255));
      img.data[i + 3] = Math.round(CLAY(a, 0, 1) * 255);
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL("image/png");
}
