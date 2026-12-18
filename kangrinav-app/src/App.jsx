import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api.js";
import { basisLine, cacheSituation, forecastLine, fmtUtc, provenanceLine, readCachedSituation } from "./core.js";
import RouteMap from "./RouteMap.jsx";
import {
  AiCard,
  AlternativesList,
  CareCard,
  DelayCard,
  DepthControl,
  ForecastCard,
  LAB_URL,
  NearestHospital,
  OutlookCard,
  PlacePicker,
  TWIN_URL,
} from "./cards.jsx";

/** Accepted area for shared links (same bounds as the KangriNAV twin). */
const BOUNDS = { minLat: 33.92, maxLat: 34.27, minLng: 74.21, maxLng: 74.55 };
const MAX_DEPTH = 100;

/** Read a hand-off from KangriLAB or the twin: ?lat=…&lng=…&cm=… */
function readLink() {
  try {
    const q = new URLSearchParams(window.location.search);
    if (!q.has("cm") && !(q.has("lat") && q.has("lng"))) return null;
    const cmRaw = q.has("cm") ? Number(q.get("cm")) : NaN;
    const cm = Number.isFinite(cmRaw) ? Math.max(0, Math.min(MAX_DEPTH, Math.round(cmRaw))) : null;
    const lat = Number(q.get("lat"));
    const lng = Number(q.get("lng"));
    let point = null;
    if (
      Number.isFinite(lat) &&
      Number.isFinite(lng) &&
      lat >= BOUNDS.minLat &&
      lat <= BOUNDS.maxLat &&
      lng >= BOUNDS.minLng &&
      lng <= BOUNDS.maxLng
    ) {
      point = { lat, lng };
    }
    return { cm, point };
  } catch {
    return null;
  }
}
const LINK = readLink();

function matchesPreset(places, lat, lng) {
  return (places || []).find((p) => Math.abs(p.lat - lat) < 6e-4 && Math.abs(p.lng - lng) < 6e-4) || null;
}

/* --------------------------------------------------------------------- shell */

function Brand() {
  return (
    <span className="flex min-w-0 items-center gap-2.5">
      <span className="brand-mark flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px]" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
          <path d="M3 18.5 9.6 7.2 13.3 13.6 15.8 9.6 21 18.5" stroke="#ffffff" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          <circle cx="18.4" cy="5.8" r="2" fill="#ffffff" />
        </svg>
      </span>
      <span className="flex min-w-0 flex-col items-start">
        <span className="font-display text-[19px] font-semibold leading-none tracking-[0.04em] text-white">
          Kangri<span className="bg-gradient-to-r from-[#7dd3fc] to-[#38bdf8] bg-clip-text text-transparent">NAV</span>
        </span>
        <span className="mt-1.5 whitespace-nowrap font-mono text-[7.5px] font-medium uppercase leading-none tracking-[0.15em] text-[#8b9cb5]">
          Gulmarg winter help · phone app
        </span>
      </span>
    </span>
  );
}

function Frame({ children, stickyBar }) {
  return (
    <div className="phone-bg relative flex min-h-[100svh] flex-col overflow-x-hidden font-sans text-ink">
      <header className="sticky top-0 z-[900] border-b border-white/[0.07] bg-[#070c18]/90 backdrop-blur-md">
        <div className="mx-auto flex w-full max-w-[520px] items-center justify-between gap-2 px-4 py-2.5">
          <a href="/" aria-label="KangriNAV phone app home" className="flex min-w-0 items-center text-left">
            <Brand />
          </a>
          <a
            href={LAB_URL}
            className="chip min-h-[38px] shrink-0 border-[#c4b5fd]/45 px-3 py-1.5 text-[8px] text-[#e4dcff] transition hover:border-[#c4b5fd] hover:bg-violet hover:text-[#12082b]"
          >
            KangriLAB ↗
          </a>
        </div>
      </header>
      <main className="relative z-10 mx-auto flex w-full max-w-[520px] flex-1 flex-col gap-3 px-3.5 pb-28 pt-3.5 sm:px-4">{children}</main>
      {stickyBar}
    </div>
  );
}

/* ---------------------------------------------------------------------- app */

export default function App() {
  // ---- shared situation (cached forecast + fixed reference places) ----
  const [situation, setSituation] = useState(null);
  const [sitError, setSitError] = useState(null);
  const [sitCached, setSitCached] = useState(null);
  const [sitSeq, setSitSeq] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setSitError(null);
    setSitCached(null);
    getJson("/v1/situation")
      .then((d) => {
        if (cancelled) return;
        if (!d || d.available === false) throw new Error(d?.reason || "Situation is not available");
        setSituation(d);
        cacheSituation(d);
      })
      .catch((e) => {
        if (cancelled) return;
        // Core unreachable: fall back to the last situation cached on this
        // device, clearly labelled. Never fabricate a prediction.
        if (e?.network) {
          const cached = readCachedSituation();
          if (cached) {
            setSituation(cached.data);
            setSitCached({ savedAt: cached.savedAt });
            return;
          }
        }
        setSitError(e.message || "Could not reach Kangri Core");
      });
    return () => {
      cancelled = true;
    };
  }, [sitSeq]);

  const places = situation?.places || [];
  const forecast = situation?.forecast || null;
  const forecastCm = situation ? Math.min(MAX_DEPTH, Math.max(0, Math.round(Number(situation.lying_snow_cm) || 0))) : null;

  // ---- user inputs: place, lying snow depth, hypothetical chains ----
  const [placeId, setPlaceId] = useState("market");
  const [customPoint, setCustomPoint] = useState(null);
  const [depth, setDepth] = useState(null);
  const [fromLink, setFromLink] = useState(false);
  const [chains, setChains] = useState(false);

  // Apply a KangriLAB / twin hand-off once the place list is known.
  useEffect(() => {
    if (!situation) return;
    if (LINK?.cm != null) {
      setDepth((d) => (d == null ? LINK.cm : d));
      setFromLink(true);
    }
    if (LINK?.point) {
      const preset = matchesPreset(places, LINK.point.lat, LINK.point.lng);
      if (preset) setPlaceId(preset.id);
      else {
        setCustomPoint({ id: "shared", name: "Shared point", note: `${LINK.point.lat.toFixed(3)}, ${LINK.point.lng.toFixed(3)} · from a link`, lat: LINK.point.lat, lng: LINK.point.lng });
        setPlaceId("shared");
      }
    }
    setDepth((d) => (d == null ? Math.min(MAX_DEPTH, Math.max(0, Math.round(Number(situation.lying_snow_cm) || 0))) : d));
    // Only when the situation first arrives; later user edits win.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [situation]);

  const allPlaces = useMemo(() => [...places, ...(customPoint ? [customPoint] : [])], [places, customPoint]);
  const place = allPlaces.find((p) => p.id === placeId) || allPlaces[0] || null;
  const effectiveDepth = depth == null ? forecastCm : depth;

  // ---- simulate: one scenario for the chosen place and depth ----
  const [result, setResult] = useState(null);
  const [simState, setSimState] = useState({ loading: false, error: null });
  const simKey = place && effectiveDepth != null ? `${place.lat}|${place.lng}|${Math.round(effectiveDepth)}|${chains ? 1 : 0}` : null;

  useEffect(() => {
    if (simKey == null) return undefined;
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      setSimState({ loading: true, error: null });
      try {
        const data = await postJson(
          "/v1/simulate",
          { lat: place.lat, lng: place.lng, snowfall_cm: Math.round(Number(effectiveDepth)), has_chains: chains },
          ctrl.signal
        );
        setResult(data);
        setSimState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        // Do not leave a previous scenario's numbers on screen as if they
        // answered this one: clear them and say what happened.
        setResult(null);
        setSimState({ loading: false, error: e.message || "Simulation failed" });
      }
    }, 220);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // simKey captures every input to /simulate.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [simKey]);

  // ---- share this scenario ----
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(copyTimer.current), []);
  const shareLink = useCallback(async () => {
    if (!place || effectiveDepth == null) return;
    const url = `${window.location.origin}${window.location.pathname}?lat=${place.lat}&lng=${place.lng}&cm=${Math.round(Number(effectiveDepth))}`;
    try {
      if (navigator.share) {
        await navigator.share({ title: "KangriNAV · Gulmarg winter help", text: `${place.name} · ${Math.round(Number(effectiveDepth))} cm lying snow`, url });
        return;
      }
      await navigator.clipboard.writeText(url);
    } catch {
      /* share cancelled or clipboard blocked */
    }
    setCopied(true);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(false), 1800);
  }, [place, effectiveDepth]);

  // ---- first load / error states ----
  if (sitError) {
    return (
      <Frame>
        <section className="sheet mt-6 px-5 py-6" data-phone-error>
          <p className="kicker text-signal">KangriNAV cannot reach Kangri Core</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{sitError}</p>
          <button type="button" onClick={() => setSitSeq((s) => s + 1)} className="btn mt-4 w-full border-glacier bg-glacier text-[#04121e]">
            Try again
          </button>
        </section>
      </Frame>
    );
  }
  if (!situation || !place || effectiveDepth == null) {
    return (
      <Frame>
        <section className="sheet mt-6 px-5 py-6">
          <p className="kicker">KangriNAV · Gulmarg</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Reaching the shared KangriNAV model…</p>
          <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-white/10" aria-hidden="true">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-glacier" />
          </div>
        </section>
      </Frame>
    );
  }

  const snowingNow = Number(forecast?.current?.snowfall_cm) > 0;
  const careRoute = result?.care_route || null;
  const hub = careRoute?.hub || result?.recommended_care?.hub || null;
  const etaText = result?.recommended_care
    ? `${fmtBig(result.recommended_care.snow_eta_min)} min to ${result.recommended_care.hub.name}`
    : sitCached
      ? "Cached forecast — no new simulation"
      : simState.error
        ? "No result — Kangri Core unreachable"
        : "Loading the result…";

  return (
    <Frame
      stickyBar={
        <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[950] px-3.5 pb-[max(10px,env(safe-area-inset-bottom))]">
          <div className="pointer-events-auto mx-auto flex w-full max-w-[492px] items-center justify-between gap-2 rounded-[14px] border border-white/12 bg-[#0b1426]/95 px-3 py-2 shadow-[0_18px_40px_-14px_rgba(0,0,0,0.95)] backdrop-blur-md" data-sticky-result>
            <div className="min-w-0">
              <p className="font-mono text-[7.5px] font-medium uppercase tracking-[0.14em] text-ink-mute">Best place for care · simulation</p>
              <p className="truncate text-[12.5px] font-semibold text-white" data-sticky-text>
                {etaText}
              </p>
            </div>
            <button
              type="button"
              onClick={shareLink}
              className="btn min-h-[38px] shrink-0 border-glacier bg-glacier px-3 py-1.5 text-[#04121e] hover:bg-white"
              aria-label="Share this scenario link"
            >
              {copied ? "Copied" : "Share"}
            </button>
          </div>
        </div>
      }
    >
      <ForecastCard forecast={forecast} snowingNow={snowingNow} stale={Boolean(forecast?.is_stale)} />

      {sitCached && (
        <section className="sheet border-[#fbbf24]/40 px-4 py-3" data-core-degraded role="status">
          <p className="kicker text-[#fbbf24]">Cached on this device</p>
          <p className="mt-1 text-[12px] leading-relaxed text-ink-soft">
            Kangri Core is unreachable right now, so this is the last situation saved on this device (
            {fmtUtc(sitCached.savedAt)}). The forecast and place numbers may be out of date; no new prediction has been
            made.
          </p>
        </section>
      )}

      <PlacePicker
        places={places}
        value={placeId}
        onChange={(id) => {
          setPlaceId(id);
          setFromLink(false);
        }}
        customPoint={customPoint}
      />

      <DepthControl
        value={effectiveDepth}
        forecastCm={forecastCm}
        onChange={(v) => {
          setDepth(v);
          setFromLink(false);
        }}
        chains={chains}
        onChains={setChains}
        fromLink={fromLink}
      />

      {simState.error && (
        <p className="rounded-[10px] border border-signal/40 bg-signal/10 px-3 py-2 text-[12px] text-[#ffb3a3]" role="alert">
          {simState.error}
        </p>
      )}

      {result && (
        <>
          <CareCard result={result} loading={simState.loading} who="you" />

          <section className="sheet px-4 pb-4 pt-4" data-route-card>
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="kicker text-[#8fd8ff]">Step 4 · The route</p>
                <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">How the model gets there</h2>
              </div>
              {simState.loading && <span className="mt-1 font-mono text-[8px] uppercase tracking-[0.12em] text-glacier">Updating…</span>}
            </div>
            <div className="mt-3">
              <RouteMap
                coords={careRoute?.route_coords || result.route_coords}
                legs={careRoute?.route_legs || result.route_legs}
                origin={{ lat: place.lat, lng: place.lng }}
                hub={hub}
                fitKey={`${place.id}-${Math.round(Number(effectiveDepth))}-${chains ? 1 : 0}-${hub?.id || ""}`}
              />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
              <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-glacier" aria-hidden="true" /> You are here</span>
              <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-signal" aria-hidden="true" /> {hub?.name || "Place for care"}</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-glacier" aria-hidden="true" /> driven</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-[#e879f9]" aria-hidden="true" /> walked</span>
              <span className="flex items-center gap-1"><span className="h-[2px] w-4 rounded bg-moss" aria-hidden="true" /> foot approach</span>
            </div>
            <DelayCard careRoute={careRoute} delayModel={result.delay_model} hubName={hub?.name || "the recommended place"} />
          </section>

          <AlternativesList options={result.care_options} penaltyInfo={result.care_choice} />

          <NearestHospital nh={result.nearest_hospital} />

          <OutlookCard valley={result.valley_context} forecastCm={forecastCm} />

          <AiCard result={result} chainsOn={chains} />

          <CoreSource contract={result.contract} />

          <p className="px-1 pb-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-[#5d6f89]">
            {result.disclaimer ||
              "Simulation only. Travel times are free-flow model estimates from mapped roads and assumed speeds, with no traffic, ploughing progress or driver behaviour. Not a guarantee of response time. In an emergency call the local authorities."}
          </p>
        </>
      )}

      {!result && !simState.error && (
        <section className="sheet px-4 py-5">
          <p className="kicker text-[#8fd8ff]">Running the road model</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Routing from {place.name} at {Math.round(Number(effectiveDepth))} cm lying snow…</p>
          <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-white/10" aria-hidden="true">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-glacier" />
          </div>
        </section>
      )}
    </Frame>
  );
}

/** Provenance block: where the numbers on this screen came from (Kangri Core contract). */
function CoreSource({ contract }) {
  if (!contract) return null;
  const fLine = forecastLine(contract);
  const bLine = basisLine(contract);
  const assumptions = Array.isArray(contract.assumptions) ? contract.assumptions.slice(0, 4) : [];
  return (
    <section className="sheet px-4 py-3" data-core-provenance>
      <p className="kicker text-[#8fd8ff]">Where these numbers come from</p>
      {bLine && (
        <p
          className="mt-1.5 font-mono text-[8.5px] font-semibold uppercase leading-relaxed tracking-[0.08em] text-ink"
          data-basis
          data-hypothetical={contract.hypothetical === true ? "true" : "false"}
        >
          {bLine}
        </p>
      )}
      <p className="mt-1.5 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.08em] text-ink-soft">
        {provenanceLine(contract)}
      </p>
      {fLine && (
        <p className="mt-1 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">{fLine}</p>
      )}
      {assumptions.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-4 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
          {assumptions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function fmtBig(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n >= 100 ? String(Math.round(n)) : n.toFixed(1);
}
