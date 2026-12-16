/**
 * Elevation-gated snow mask.
 *
 * Snow is only drawn where the forecast says snow can fall: the terrain grid
 * from /terrain-grid is compared with the forecast snowline (freezing level)
 * from /forecast. Grid rows run north -> south; columns west -> east.
 */

const clamp01 = (v) => Math.max(0, Math.min(1, v));

function validInput(grid, snowlineM) {
  if (!grid || !grid.available || !Array.isArray(grid.elevations) || !grid.elevations.length) return false;
  if (snowlineM == null) return false;
  const s = Number(snowlineM);
  return Number.isFinite(s);
}

/** Leaflet bounds [[south, west], [north, east]] for the terrain grid. */
export function gridBounds(grid) {
  const b = grid?.bbox;
  if (!Array.isArray(b) || b.length !== 4) return [[33.93, 74.22], [34.26, 74.54]];
  return [
    [b[1], b[0]],
    [b[3], b[2]],
  ];
}

/**
 * Soft alpha mask (one pixel per terrain-grid cell, white where snow can
 * fall). Used to clip the falling-flake canvas.
 */
export function buildSnowMask(grid, snowlineM) {
  if (!validInput(grid, snowlineM)) return null;
  const snowline = Number(snowlineM);
  const rows = grid.elevations.length;
  const cols = grid.elevations[0].length;
  const canvas = document.createElement("canvas");
  canvas.width = cols;
  canvas.height = rows;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const img = ctx.createImageData(cols, rows);
  let above = 0;
  for (let r = 0; r < rows; r++) {
    const row = grid.elevations[r];
    for (let c = 0; c < cols; c++) {
      const z = Number(row[c]);
      // Strictly no flakes below the snowline; the cut fades in over the first
      // 160 m above it so the edge reads as a soft contour, not a hard line.
      const a = z < snowline ? 0 : clamp01((z - snowline + 60) / 160);
      if (z >= snowline) above += 1;
      const i = (r * cols + c) * 4;
      img.data[i] = 255;
      img.data[i + 1] = 255;
      img.data[i + 2] = 255;
      img.data[i + 3] = Math.round(a * 255);
    }
  }
  ctx.putImageData(img, 0, 0);
  return { canvas, rows, cols, bbox: grid.bbox, shareAbove: above / (rows * cols) };
}

/**
 * Data URL for the ground-accumulation overlay shown inside the Leaflet map
 * (one image over the study-area bounds): snow-white where the ground is at
 * or above the snowline, fully transparent below it.
 *
 * Alpha is deliberately binary (0 or 255). Canvas PNG export stores
 * semi-transparent pixels with degraded colour, which darkened the satellite
 * imagery underneath; opaque cells keep their exact colour, and the map's
 * bilinear scaling softens the boundary while the caller scales the whole
 * layer's opacity with the lying-snow slider.
 */
export function snowOverlayUrl(grid, snowlineM) {
  if (!validInput(grid, snowlineM)) return null;
  const snowline = Number(snowlineM);
  const rows = grid.elevations.length;
  const cols = grid.elevations[0].length;
  const canvas = document.createElement("canvas");
  canvas.width = cols;
  canvas.height = rows;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const img = ctx.createImageData(cols, rows);
  for (let r = 0; r < rows; r++) {
    const row = grid.elevations[r];
    for (let c = 0; c < cols; c++) {
      const z = Number(row[c]);
      const i = (r * cols + c) * 4;
      if (z < snowline) continue;
      img.data[i] = 238;
      img.data[i + 1] = 244;
      img.data[i + 2] = 250;
      img.data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL("image/png");
}
