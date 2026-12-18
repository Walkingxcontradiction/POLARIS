/** Shared display helpers for the citizen app (same rules as the KangriNAV twin). */

export const DELAY_STOPS = [
  { id: "clear", max: 1.05, color: "#34d399", label: "No delay" },
  { id: "light", max: 1.6, color: "#fde047", label: "up to 1.6×" },
  { id: "heavy", max: 2.5, color: "#fb923c", label: "1.6–2.5×" },
  { id: "severe", max: 5.0, color: "#f43f5e", label: "2.5–5×" },
  { id: "extreme", max: Infinity, color: "#d946ef", label: "over 5×" },
];
export const WALKED_COLOR = "#d946ef";

/** Colour for one route delay row (or by-class entry). */
export function delayColor(seg) {
  if (!seg) return "#8fd0e6";
  if (seg.closed || seg.leg === "foot") return WALKED_COLOR;
  const m = Number(seg.multiplier);
  if (!Number.isFinite(m) || m <= 1.05) return "#34d399";
  const stop = DELAY_STOPS.find((s) => m <= s.max);
  return stop ? stop.color : "#d946ef";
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

export const RISK_LABEL = { low: "Low", moderate: "Moderate", high: "High", critical: "Critical" };

/** Split an ETA in minutes into a big value and a small unit / sub-line. */
export function fmtEta(min) {
  if (min == null || !Number.isFinite(Number(min))) return { value: "—", unit: "", sub: "" };
  const v = Number(min);
  if (v < 100) return { value: v.toFixed(1), unit: "min", sub: "" };
  const h = Math.floor(v / 60);
  const m = Math.round(v - h * 60);
  return { value: String(Math.round(v)), unit: "min", sub: `≈ ${h} h ${String(m).padStart(2, "0")} min` };
}

/** A short plain-language word for the lying snow depth, in cm. */
export function snowWord(cm) {
  const v = Number(cm);
  if (!Number.isFinite(v) || v <= 0) return "Bare road";
  if (v < 10) return "Dusting";
  if (v < 25) return "Heavy snow";
  if (v < 50) return "Severe snow";
  if (v < 100) return "Deep snow";
  return "Extreme · whiteout";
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

export function fmtMin(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n < 100) return `${n.toFixed(1)} min`;
  const h = Math.floor(n / 60);
  const m = Math.round(n - h * 60);
  return `${Math.round(n)} min (≈ ${h} h ${String(m).padStart(2, "0")} min)`;
}

/**
 * One plain sentence explaining how the route is split between driving and
 * walking, built from the per-leg route summary so a pin beside a road is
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

export const LEG_LABEL = { vehicle: "Driven", foot: "Walked", approach: "Foot approach" };
