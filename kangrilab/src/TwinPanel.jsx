import { useEffect, useRef, useState } from "react";

/**
 * The digital twin as the storm page's map. The lab sends it each storm result
 * (snow depth, snowline shift, the 52 settlements) and it sends back the place
 * the user picks, which is shown here in the lab.
 */

/** Temperature falls about 6.5 °C per km, so a warmer column lifts the snowline. */
const LAPSE_C_PER_KM = 6.5;
export const snowlineShift = (offsetC) => Math.round(((Number(offsetC) || 0) / LAPSE_C_PER_KM) * 1000);

const min = (v) => (Number(v) >= 100 ? Math.round(Number(v)) : Number(v).toFixed(1));

export default function TwinPanel({ url, start, cm, temperatureOffset, settlements, running }) {
  const frame = useRef(null);
  const origin = new URL(url).origin;
  const [src] = useState(() => `${url}/?embed=lab&lat=${start.lat}&lng=${start.lng}`);
  const [ready, setReady] = useState(false);
  const [place, setPlace] = useState(null);
  const shift = snowlineShift(temperatureOffset);

  useEffect(() => {
    const onMessage = (e) => {
      if (e.origin !== origin || e.source !== frame.current?.contentWindow) return;
      if (e.data?.type === "kangri:twin-ready") setReady(true);
      if (e.data?.type === "kangri:place") setPlace(e.data);
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [origin]);

  useEffect(() => {
    if (!ready || cm == null) return;
    frame.current?.contentWindow?.postMessage(
      { type: "kangri:storm", cm, snowlineShiftM: shift, settlements: settlements || [] },
      origin
    );
  }, [ready, cm, shift, settlements, origin]);

  const current = place && !place.loading && place.cm === cm && place.snowMin != null;
  return (
    <section className="sheet flex min-h-0 flex-1 flex-col overflow-hidden" aria-label="Digital twin" data-twin-panel>
      <div className="relative h-[60svh] min-h-[420px] bg-[#0a1626] lg:h-auto lg:flex-1">
        <iframe ref={frame} src={src} title="Digital twin map of Gulmarg under the current storm" className="absolute inset-0 h-full w-full border-0" />
      </div>
      <div className="flex min-h-[92px] flex-wrap items-center gap-x-7 gap-y-3 border-t border-ink-line px-5 py-3.5" aria-live="polite" data-twin-place>
        <div className="min-w-[150px]">
          <p className="text-[13px] text-ink-mute">Time for help to reach</p>
          <p className="text-[17px] font-semibold text-white">{place?.label || start.label}</p>
        </div>
        {place?.error ? (
          <p className="flex-1 text-[13px] text-[#ffb3a3]">{place.error}</p>
        ) : current ? (
          <>
            <p className="text-[13px] text-ink-mute">
              This storm
              <span className="block text-[22px] font-semibold leading-tight text-white">{min(place.snowMin)} <span className="text-[13px] font-normal text-ink-soft">min</span></span>
            </p>
            <p className="text-[13px] text-ink-mute">
              Clear roads
              <span className="block text-[22px] font-semibold leading-tight text-white">{min(place.clearMin)} <span className="text-[13px] font-normal text-ink-soft">min</span></span>
            </p>
            <p className="min-w-[180px] flex-1 basis-0 text-[13px] leading-snug text-ink-soft">
              From {place.from}. {place.vehicle ? "A vehicle can get through." : "No vehicle route at this depth, so part or all of it is walked."}
            </p>
          </>
        ) : (
          <p className="flex-1 text-[13px] text-glacier">{running || !ready ? "Waiting for the storm result…" : "Running this place…"}</p>
        )}
        <button
          type="button"
          className="btn-quiet"
          disabled={!current}
          onClick={() => frame.current?.contentWindow?.postMessage({ type: "kangri:details" }, origin)}
        >
          Route details
        </button>
      </div>
    </section>
  );
}
