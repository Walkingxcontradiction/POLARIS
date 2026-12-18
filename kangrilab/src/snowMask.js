/**
 * Elevation-gated snow mask for KangriLAB's valley maps.
 *
 * Same rule as the twin and phone app: snow is only drawn where the forecast
 * says snow can fall. The terrain grid from /v1/terrain-grid is compared with
 * the cached forecast snowline (freezing level) from /v1/forecast. Grid rows
 * run north -> south; columns west -> east.
 */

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
 * Data URL for the ground-accumulation overlay shown inside the Leaflet map:
 * snow-white where the ground is at or above the snowline, fully transparent
 * below it. Alpha is binary (0 or 255) so the satellite imagery underneath
 * keeps its colour; the map's scaling softens the boundary and the caller
 * scales the whole layer's opacity with the storm's fresh snow.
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
  let above = 0;
  for (let r = 0; r < rows; r++) {
    const row = grid.elevations[r];
    for (let c = 0; c < cols; c++) {
      const z = Number(row[c]);
      const i = (r * cols + c) * 4;
      if (z < snowline) continue;
      above += 1;
      img.data[i] = 238;
      img.data[i + 1] = 244;
      img.data[i + 2] = 250;
      img.data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return { url: canvas.toDataURL("image/png"), shareAbove: above / (rows * cols) };
}
