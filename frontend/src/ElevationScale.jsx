/**
 * Vertical elevation scale for the map: the study area's real height range,
 * with the forecast snow level, the freezing level and the selected point on
 * it. Ground above the snow level is shaded, because that is where the model
 * lets snow fall.
 */

/** Bilinear elevation at a coordinate from the /terrain-grid response. */
export function elevationAt(grid, lat, lng) {
  const z = grid?.elevations;
  const b = grid?.bbox;
  if (!Array.isArray(z) || !z.length || !Array.isArray(b)) return null;
  const rows = z.length;
  const cols = z[0].length;
  const x = ((lng - b[0]) / (b[2] - b[0])) * (cols - 1);
  const y = ((b[3] - lat) / (b[3] - b[1])) * (rows - 1);
  if (!(x >= 0 && y >= 0 && x <= cols - 1 && y <= rows - 1)) return null;
  const c = Math.min(cols - 2, Math.floor(x));
  const r = Math.min(rows - 2, Math.floor(y));
  const fx = x - c;
  const fy = y - r;
  const v =
    z[r][c] * (1 - fx) * (1 - fy) + z[r][c + 1] * fx * (1 - fy) + z[r + 1][c] * (1 - fx) * fy + z[r + 1][c + 1] * fx * fy;
  return Number.isFinite(v) ? v : null;
}

const H = 250;
const GAP = 30;

export default function ElevationScale({ forecast, pointM }) {
  const lo = Number(forecast?.min_elevation_m);
  const hi = Number(forecast?.max_elevation_m);
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return null;
  const y = (m) => ((hi - Math.min(hi, Math.max(lo, m))) / (hi - lo)) * H;
  const snow = forecast.snow_level_m;
  const marks = [
    { id: "freeze", label: "Freezing level", m: forecast.freezing_level_m, color: "#56c4dc" },
    { id: "snow", label: "Snow level", m: snow, color: "#f1f6fa" },
    { id: "point", label: "Your point", m: pointM, color: "#e9ae45" },
  ]
    .filter((k) => k.m != null && Number.isFinite(Number(k.m)))
    .map((k) => ({ ...k, m: Number(k.m), at: y(Number(k.m)) }))
    .sort((a, b) => a.at - b.at);
  // Keep labels readable when two levels sit close together.
  let prev = -Infinity;
  for (const k of marks) {
    k.text = Math.max(k.at, prev + GAP);
    prev = k.text;
  }
  const over = prev - (H - 8);
  if (over > 0) for (const k of marks) k.text -= over;
  const ticks = [];
  for (let m = Math.ceil(lo / 500) * 500; m <= hi; m += 500) ticks.push(m);
  return (
    <figure
      className="pointer-events-none absolute left-3 top-[76px] z-[845] hidden rounded-lg bg-[#07111f]/85 py-3 pl-3 pr-4 md:[@media(min-height:620px)]:block"
      aria-label={marks.map((k) => `${k.label} ${Math.round(k.m)} metres`).join(", ")}
      data-elevation-scale
    >
      <svg width="176" height={H + 8} viewBox={`0 -4 176 ${H + 8}`} aria-hidden="true">
        {snow != null && forecast.snow_possible && <rect x="36" y="0" width="10" height={y(snow)} fill="#f1f6fa" opacity="0.5" />}
        <rect x="36" y="0" width="10" height={H} fill="none" stroke="#8a9db3" />
        {ticks.map((m) => (
          <g key={m}>
            <path d={`M31 ${y(m)}h5`} stroke="#8a9db3" />
            <text x="27" y={y(m) + 4} textAnchor="end" fontSize="11" fill="#b7c5d4" fontFamily="Inter, sans-serif">
              {m}
            </text>
          </g>
        ))}
        {marks.map((k) => (
          <g key={k.id}>
            <path d={`M32 ${k.at}H54L64 ${k.text}`} stroke={k.color} strokeWidth="2" fill="none" />
            <text x="69" y={k.text + 1} fontSize="12" fontWeight="600" fill={k.color} fontFamily="Inter, sans-serif">
              {Math.round(k.m).toLocaleString("en-GB")} m
            </text>
            <text x="69" y={k.text + 14} fontSize="11" fill="#b7c5d4" fontFamily="Inter, sans-serif">
              {k.label}
            </text>
          </g>
        ))}
      </svg>
    </figure>
  );
}
