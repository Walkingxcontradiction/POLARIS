/** Shared display helpers for the dashboard. */

export const HUB_COLORS = { Hospital: "#f3efe4", Clinic: "#e2a63a", Police: "#7fb6d4" };
export const hubColor = (type) => HUB_COLORS[type] || "#b7a8d6";

/**
 * Delay colour scale for the modelled traffic/delay layer. One stop per
 * snow-time multiplier (snow travel time / clear free-flow time along a road
 * segment); closed road classes (walked) get their own magenta.
 */
export const DELAY_STOPS = [
  { id: "clear", max: 1.05, color: "#34d399", label: "No delay" },
  { id: "light", max: 1.6, color: "#fde047", label: "up to 1.6×" },
  { id: "heavy", max: 2.5, color: "#fb923c", label: "1.6–2.5×" },
  { id: "severe", max: 5.0, color: "#f43f5e", label: "2.5–5×" },
  { id: "extreme", max: Infinity, color: "#d946ef", label: "over 5×" },
];
export const WALKED_COLOR = "#d946ef";

/** Colour for one route delay segment (or by-class row). */
export function delayColor(seg) {
  if (!seg) return "#8fd0e6";
  if (seg.closed || seg.leg === "foot") return WALKED_COLOR;
  const m = Number(seg.multiplier);
  if (!Number.isFinite(m)) return "#8fd0e6";
  const stop = DELAY_STOPS.find((s) => m <= s.max);
  return stop ? stop.color : DELAY_STOPS[DELAY_STOPS.length - 1].color;
}

export function delayBandLabel(seg) {
  if (!seg) return "";
  if (seg.closed) return "road class shut — walked";
  if (seg.leg === "foot") return "walked";
  const m = Number(seg.multiplier);
  if (!Number.isFinite(m) || m <= 1.05) return "no delay";
  const stop = DELAY_STOPS.find((s) => m <= s.max);
  return stop ? stop.label : "over 5×";
}

export const RISK_LABEL = {
  low: "Low",
  moderate: "Moderate",
  high: "High",
  critical: "Critical",
};

/** Split an ETA in minutes into a big value and a small unit / sub-line. */
export function fmtEta(min) {
  if (min == null || !Number.isFinite(min)) return { value: "—", unit: "", sub: "" };
  if (min < 100) return { value: min.toFixed(1), unit: "min", sub: "" };
  const h = Math.floor(min / 60);
  const m = Math.round(min - h * 60);
  return { value: String(Math.round(min)), unit: "min", sub: `≈ ${h} h ${String(m).padStart(2, "0")} min` };
}

/** A short plain-language word for the lying snow depth, in cm. */
export function snowWord(cm) {
  if (cm <= 0) return "Bare road";
  if (cm < 10) return "Dusting";
  if (cm < 25) return "Heavy snow";
  if (cm < 50) return "Severe snow";
  if (cm < 100) return "Deep snow";
  return "Extreme · whiteout";
}

/** Format a Storm Lab lever setting with its unit, e.g. "1.00×" or "−2.0 °C". */
export function fmtLever(key, v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  const signed = (d) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(d)}`;
  switch (key) {
    case "precip_multiplier":
      return `${n.toFixed(2)}×`;
    case "temperature_offset_c":
      return `${signed(1)} °C`;
    case "humidity_offset_pct":
      return `${signed(0)} %`;
    case "duration_multiplier":
      return `${n.toFixed(2)}×`;
    case "orographic_gradient_pct_per_km":
      return `${n.toFixed(0)} %`;
    default:
      return String(n);
  }
}

export function titleCase(s) {
  const str = String(s || "").replace(/_/g, " ");
  return str ? str[0].toUpperCase() + str.slice(1) : "";
}

/** Whole metres or kilometres, whichever reads better. */
export function fmtDistance(m) {
  const v = Number(m);
  if (!Number.isFinite(v)) return "—";
  if (v < 1000) return `${Math.round(v)} m`;
  return `${(v / 1000).toFixed(v >= 10000 ? 1 : 2)} km`;
}

/** Whole kilometres with a sensible number of decimals. */
export function fmtKm(km) {
  const v = Number(km);
  if (!Number.isFinite(v)) return "—";
  return `${v.toFixed(v < 0.1 ? 2 : 1)} km`;
}

/**
 * One plain sentence explaining how the route is split between driving and
 * walking. Built from the per-leg route summary so a pin beside a road is
 * never described as off-road.
 */
export function etaModeLine(result) {
  if (!result) return "";
  const rs = result.route_summary || {};
  const num = (v) => Number(v) || 0;
  const driven = num(rs.driven_km);
  const veh = num(rs.vehicle_km);
  const walkClosed = num(rs.walk_closed_km);
  const approach = num(rs.approach_km);
  const offRoad = Boolean(result.off_road_rescue);
  const offRoadM = num(rs.off_road_distance_m);
  const bits = [];

  if (offRoad) {
    bits.push(
      `Off the mapped road network — the pin is ${fmtDistance(offRoadM)} from the nearest drivable road.`
    );
    const toHead = [];
    if (veh > 0) toHead.push(`drive ${fmtKm(veh)}`);
    if (walkClosed > 0) {
      toHead.push(
        veh > 0
          ? `walk ${fmtKm(walkClosed)} where the road class is shut`
          : `walk ${fmtKm(walkClosed)} along the shut road`
      );
    }
    if (toHead.length) bits.push(`${toHead.join(", then ")} to the road head.`);
    if (approach > 0) bits.push(`Then a ${fmtKm(approach)} foot approach from the road head.`);
    return bits.join(" ");
  }

  bits.push("Beside the road — not off-road.");
  if (walkClosed > 0) {
    if (veh > 0) {
      bits.push(`Drive ${fmtKm(veh)}, then walk ${fmtKm(walkClosed)} where the road class is shut at this depth.`);
    } else {
      bits.push(`At this depth the ${fmtKm(driven)} of road is shut, so it is walked.`);
    }
  } else if (driven > 0) {
    bits.push(`Drive ${fmtKm(driven)} on open road.`);
  }
  if (approach > 0) {
    bits.push(
      `Last ${fmtDistance(offRoadM)} from the road to the pin is walked (driveways and entrances are not in OSM).`
    );
  }
  return bits.join(" ");
}
