/**
 * Shareable scenario links.
 *
 * The selected point and the lying snow depth live in the query string
 * (`?lat=…&lng=…&cm=…`) so any scenario can be copied and reopened. The
 * active tab keeps living in the hash, exactly as before.
 */

export const SCENARIO_BOUNDS = {
  minLat: 33.92,
  maxLat: 34.27,
  minLng: 74.21,
  maxLng: 74.55,
};

/** Read a scenario from a query string. Returns null when nothing usable is there. */
export function readScenarioFromUrl(search = window.location.search) {
  try {
    const q = new URLSearchParams(search);
    const hasLat = q.has("lat");
    const hasLng = q.has("lng");
    const hasCm = q.has("cm");
    if (!hasLat && !hasLng && !hasCm) return null;

    const lat = hasLat ? Number(q.get("lat")) : NaN;
    const lng = hasLng ? Number(q.get("lng")) : NaN;
    const cmRaw = hasCm ? Number(q.get("cm")) : NaN;

    const inBounds =
      Number.isFinite(lat) &&
      Number.isFinite(lng) &&
      lat >= SCENARIO_BOUNDS.minLat &&
      lat <= SCENARIO_BOUNDS.maxLat &&
      lng >= SCENARIO_BOUNDS.minLng &&
      lng <= SCENARIO_BOUNDS.maxLng;
    const point = inBounds ? { lat, lng } : null;
    const cm = Number.isFinite(cmRaw) ? Math.max(0, Math.min(100, Math.round(cmRaw))) : null;
    if (!point && cm == null) return null;
    return { point, cm };
  } catch {
    return null;
  }
}

/** Absolute URL for the given scenario, keeping the current tab (hash). */
export function scenarioUrl({ lat, lng, cm, hash = window.location.hash } = {}) {
  const url = new URL(window.location.href);
  if (Number.isFinite(Number(lat)) && Number.isFinite(Number(lng))) {
    url.searchParams.set("lat", Number(lat).toFixed(6));
    url.searchParams.set("lng", Number(lng).toFixed(6));
  }
  if (Number.isFinite(Number(cm))) {
    url.searchParams.set("cm", String(Math.round(Number(cm))));
  }
  url.hash = hash || "";
  return url.toString();
}

/** Keep the address bar in step with the scenario without adding history entries. */
export function writeScenarioToUrl({ lat, lng, cm }) {
  try {
    const next = scenarioUrl({ lat, lng, cm, hash: window.location.hash });
    if (next !== window.location.href) {
      window.history.replaceState(null, "", next);
    }
  } catch {
    /* history API unavailable — sharing still works through scenarioUrl() */
  }
}

/** Copy text to the clipboard, falling back to a hidden textarea where needed. */
export async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* permission denied or insecure context: try the legacy path */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}
