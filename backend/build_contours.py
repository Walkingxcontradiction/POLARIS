"""Draw the real Gulmarg contour lines (Copernicus GLO-30 DEM) as a light SVG
used behind the KANGRI apps. Elevations come from the same grid the model uses.

    python backend/build_contours.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import contourpy
import numpy as np
from scipy.ndimage import gaussian_filter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from engine import GulmargEngine  # noqa: E402

# West, south, east, north: Apharwat ridge to the Tangmarg road.
WINDOW = (74.29, 33.995, 74.45, 34.095)
STEP_M = 100
WIDTH = 1600


def main() -> None:
    engine = GulmargEngine()
    z = engine.terrain_z
    w, s, e, n = engine.terrain_bbox
    rows, cols = z.shape
    lon = np.linspace(w, e, cols)
    lat = np.linspace(n, s, rows)
    c = (lon >= WINDOW[0]) & (lon <= WINDOW[2])
    r = (lat >= WINDOW[1]) & (lat <= WINDOW[3])
    sub = gaussian_filter(z[np.ix_(r, c)], 2.2)
    height = int(WIDTH * (WINDOW[3] - WINDOW[1]) / ((WINDOW[2] - WINDOW[0]) * np.cos(np.radians(34.05))))
    gen = contourpy.contour_generator(
        np.linspace(0, WIDTH, sub.shape[1]), np.linspace(0, height, sub.shape[0]), sub
    )
    thin, bold = [], []
    for level in range(int(sub.min() // STEP_M + 1) * STEP_M, int(sub.max()), STEP_M):
        for line in gen.lines(level):
            if len(line) < 24:
                continue
            pts = line[::4] if len(line) > 40 else line[::2]
            pts = np.vstack([pts, line[-1]])
            d = "M" + "L".join(f"{x:.0f} {y:.0f}" for x, y in pts)
            (bold if level % 500 == 0 else thin).append(d)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" fill="none" stroke="#56c4dc">'
        f'<path stroke-opacity=".13" d="{"".join(thin)}"/>'
        f'<path stroke-opacity=".26" d="{"".join(bold)}"/></svg>'
    )
    for app in ("frontend", "kangrilab", "kangrinav-app"):
        out = ROOT / app / "public" / "contours.svg"
        out.write_text(svg, encoding="utf-8")
    print(f"{len(svg) / 1024:.0f} KB, {len(thin) + len(bold)} lines, {sub.min():.0f}-{sub.max():.0f} m")


if __name__ == "__main__":
    main()
