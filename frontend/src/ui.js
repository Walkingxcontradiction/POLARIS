/** Shared display helpers for the dashboard. */

export const HUB_COLORS = { Hospital: "#f3efe4", Clinic: "#e2a63a", Police: "#7fb6d4" };
export const hubColor = (type) => HUB_COLORS[type] || "#b7a8d6";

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

export function titleCase(s) {
  const str = String(s || "").replace(/_/g, " ");
  return str ? str[0].toUpperCase() + str.slice(1) : "";
}

export function etaModeLine(result) {
  if (!result) return "";
  if (result.off_road_rescue) return "Off-road: vehicle to the road head, then on foot.";
  if (result.eta_mode === "mixed_vehicle_and_foot")
    return "Mixed: vehicle where roads are open, on foot where they are closed.";
  return "Vehicle on open roads.";
}
