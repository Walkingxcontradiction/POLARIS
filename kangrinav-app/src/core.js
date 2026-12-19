/**
 * Kangri Core helpers for the citizen app.
 *
 * The phone app consumes Core's outputs (situation, point simulation) and
 * shows the provenance block that arrives with every result. When Core cannot
 * be reached, the last situation cached on this device may be shown — clearly
 * labelled as cached, never passed off as live, and never invented.
 */

const SITUATION_KEY = "kangrinav.core.situation.v1";

/** Persist the last successful situation payload with the time it was received. */
export function cacheSituation(data) {
  try {
    window.localStorage.setItem(SITUATION_KEY, JSON.stringify({ savedAt: new Date().toISOString(), data }));
  } catch {
    /* storage full or blocked: caching is best-effort */
  }
}

/** Read the last cached situation, or null. */
export function readCachedSituation() {
  try {
    const raw = window.localStorage.getItem(SITUATION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.data || !Array.isArray(parsed.data.places)) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function clearCachedSituation() {
  try {
    window.localStorage.removeItem(SITUATION_KEY);
  } catch {
    /* ignore */
  }
}

/** "2026-12-18T17:02:11+00:00" -> "18 Dec, 17:02 UTC" (falls back to the raw string). */
export function fmtUtc(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return (
    d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) +
    " UTC"
  );
}

/** One-line provenance summary from a Core `contract` block. */
export function provenanceLine(contract) {
  if (!contract) return "";
  const parts = [
    contract.source_label || contract.source,
    contract.core_version ? `Kangri Core ${contract.core_version}` : null,
    contract.model_version ? `model ${contract.model_version}` : null,
    contract.generated_at_utc ? `computed ${fmtUtc(contract.generated_at_utc)}` : null,
    contract.cached ? "served from cache" : null,
  ].filter(Boolean);
  return parts.join(" · ");
}

/**
 * Forecast conditions vs hypothetical what-if, read from the Core contract.
 * `basis` is set by Kangri Core on every citizen simulation result.
 */
export function basisLine(contract) {
  const b = contract?.basis;
  if (contract?.hypothetical === true) return "Hypothetical what-if: these conditions differ from the forecast as issued";
  if (b === "forecast_depth") return "Forecast conditions: lying snow from the current forecast (live fetch or labelled snapshot), no what-if";
  if (b === "road_network_fresh_snow") return "Forecast as issued: fresh snow from the full road-network outlook over the forecast baseline";
  if (b === "surrogate_fresh_snow") return "Forecast as issued: surrogate estimate (full road-network run unavailable)";
  if (b === "forecast_as_issued") return "Forecast as issued: no what-if levers";
  return "";
}

/** Forecast-snapshot provenance from a Core `contract` block. */
export function forecastLine(contract) {
  const f = contract?.forecast;
  if (!f) return "";
  const parts = [
    f.source === "live" ? "live Open-Meteo forecast" : f.label || "forecast snapshot",
    f.fingerprint ? `fingerprint ${f.fingerprint}` : null,
    f.period ? `window ${f.period}` : null,
    f.is_stale ? "marked stale" : null,
  ].filter(Boolean);
  return parts.join(" · ");
}
