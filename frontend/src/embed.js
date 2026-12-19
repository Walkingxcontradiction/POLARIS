/**
 * Panel mode: KangriLAB shows this map inside its storm page (?embed=lab).
 *
 * Lab to twin, "kangri:storm": snow depth, snowline shift, and the 52
 * settlements from the lab's full road-network run.
 * Twin to lab, "kangri:place": the selected point and its result.
 *
 * Only the lab's own addresses are listened to or answered.
 */
const LAB_ORIGINS = ["https://kangrilab.vercel.app", "http://localhost:5175", "http://127.0.0.1:5175"];

export const EMBEDDED =
  window.parent !== window && new URLSearchParams(window.location.search).get("embed") === "lab";

const post = (message) => {
  for (const origin of LAB_ORIGINS) window.parent.postMessage(message, origin);
};

/** Report the selected place and its result to the lab. */
export const sendPlace = (place) => EMBEDDED && post({ type: "kangri:place", ...place });

const finite = (v) => typeof v === "number" && Number.isFinite(v);

/** Listen to the lab. Returns an unsubscribe function. */
export function listenToLab({ onStorm, onDetails }) {
  if (!EMBEDDED) return undefined;
  const onMessage = (e) => {
    if (e.source !== window.parent || !LAB_ORIGINS.includes(e.origin)) return;
    const d = e.data;
    if (d?.type === "kangri:details") onDetails();
    if (d?.type === "kangri:storm" && finite(d.cm) && d.cm >= 0 && d.cm <= 100) {
      onStorm({
        cm: Math.round(d.cm),
        snowlineShiftM: finite(d.snowlineShiftM) ? d.snowlineShiftM : 0,
        settlements: (Array.isArray(d.settlements) ? d.settlements : []).filter((s) => finite(s?.lat) && finite(s?.lon)),
      });
    }
  };
  window.addEventListener("message", onMessage);
  post({ type: "kangri:twin-ready" });
  return () => window.removeEventListener("message", onMessage);
}
