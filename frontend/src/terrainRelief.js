/**
 * Terrain relief overlay for the Overview map.
 *
 * A hillshade computed from the /terrain-grid elevation raster (Copernicus
 * DEM GLO-30 via the backend) and laid over the current satellite textures
 * with `mix-blend-mode: multiply`, so the map reads as a lit 3D terrain
 * surface while the imagery underneath stays the same. The vertical
 * exaggeration slider is the z-factor applied to the elevation gradient
 * before the shading is worked out — the same lever a 3D terrain viewer uses.
 */

export const EXAGGERATION_MIN = 0.5;
export const EXAGGERATION_MAX = 3.0;
export const EXAGGERATION_DEFAULT = 1.5;

const CLAY = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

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
      const cW = Math.max(0, c - 1);
      const cE = Math.min(cols - 1, c + 1);
      const dCol = (cE - cW) * dLonM;
      const zN = Number(elev[rN]?.[c]);
      const zS = Number(elev[rS]?.[c]);
      const zW = Number(elev[r]?.[cW]);
      const zE = Number(elev[r]?.[cE]);
      const i = (r * cols + c) * 4;
      if (![zN, zS, zW, zE].every(Number.isFinite)) {
        img.data[i] = 255;
        img.data[i + 1] = 255;
        img.data[i + 2] = 255;
        img.data[i + 3] = 255;
        continue;
      }
      const dzdx = ((zE - zW) / dCol) * zf; // east positive
      const dzdy = ((zN - zS) / dRow) * zf; // north positive
      const slope = Math.atan(Math.hypot(dzdx, dzdy));
      const aspect = Math.atan2(dzdy, -dzdx);
      const shade = cosZen * Math.cos(slope) + sinZen * Math.sin(slope) * Math.cos(azRad - aspect);
      // Push the lit/shadow contrast a little so relief reads on top of imagery,
      // and keep the floor above zero so valleys stay legible after multiply.
      const lit = CLAY(0.34 + 0.9 * CLAY(shade, 0, 1), 0, 1);
      const v = Math.round(lit * 255);
      img.data[i] = v;
      img.data[i + 1] = Math.min(255, Math.round(v * 1.02));
      img.data[i + 2] = Math.min(255, Math.round(v * 1.08));
      img.data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL("image/png");
}
