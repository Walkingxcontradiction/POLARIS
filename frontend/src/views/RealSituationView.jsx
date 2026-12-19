import { useEffect, useRef, useState } from "react";
import { API_URL, extractError } from "../api.js";
import SituationMap from "../SituationMap.jsx";
import { RISK_LABEL, etaModeLine, fmtEta } from "../ui.js";

/** Short labels for the map's place chips. */
const SHORT_NAME = {
  market: "Market",
  gondola: "Gondola",
  tangmarg: "Hairpins",
  apharwat: "Apharwat",
};

/** One chip in the map's place selector. */
const chipClass = (on) =>
  `flex shrink-0 items-baseline gap-1.5 border px-2 py-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.12em] transition ${
    on ? "border-ink bg-ink text-paper" : "border-ink/25 text-ink-soft hover:border-ink hover:text-ink"
  }`;

/** Real situation view: the current forecast (live Open-Meteo, else labelled cached snapshot) exactly as issued, run through
 * the road model with no what-if levers. */

const num = (v, digits = 1) => {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const txt =
    digits === 0
      ? Math.abs(n).toLocaleString("en-GB", { maximumFractionDigits: 0 })
      : Math.abs(n).toFixed(digits);
  return n < 0 ? `−${txt}` : txt;
};

const periodLabel = (period) => {
  const parts = String(period || "").split(" to ");
  if (parts.length !== 2) return String(period || "—");
  const d = (s) => {
    const dt = new Date(`${String(s).slice(0, 10)}T00:00:00Z`);
    if (Number.isNaN(dt.getTime())) return String(s).slice(0, 10);
    return dt.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  };
  return `${d(parts[0])} → ${d(parts[1])}`;
};

const cm = (v) => {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${Number.isInteger(n) ? n : n.toFixed(1)} cm`;
};

const stampLabel = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const date = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${date}, ${time} UTC`;
};

const dateTimeLabel = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const date = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
  return `${date} · ${time} UTC`;
};

function Fact({ label, value, unit, sub }) {
  return (
    <div className="min-w-0">
      <p className="kicker text-[8.5px]">{label}</p>
      <p className="mt-1 font-display text-[22px] font-semibold leading-none tracking-[-0.01em] text-ink">
        {value}
        {unit && <span className="ml-1 font-mono text-[10px] font-medium uppercase tracking-[0.12em] text-ink-mute">{unit}</span>}
      </p>
      {sub && <p className="mt-1 font-mono text-[9px] leading-snug text-ink-mute">{sub}</p>}
    </div>
  );
}

function RiskTag({ risk }) {
  const styles =
    risk === "critical"
      ? "border-signal bg-signal text-paper"
      : risk === "high"
        ? "border-signal text-signal"
        : risk === "moderate"
          ? "border-ochre text-ochre"
          : "border-moss text-moss";
  return (
    <span
      className={`shrink-0 border px-2 py-0.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.16em] ${styles}`}
    >
      {RISK_LABEL[risk] || risk} risk
    </span>
  );
}

function PlaceCard({ place, index, active, onShowOnMap }) {
  const impact = place.citizen_impact || {};
  if (place.error) {
    return (
      <article className="border border-signal/40 bg-signal-soft/40 px-4 py-4">
        <h4 className="font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-ink">{place.name}</h4>
        <p className="mt-1.5 text-[11.5px] leading-snug text-signal-dark">{place.error}</p>
      </article>
    );
  }
  const eta = fmtEta(place.snow_eta_min);
  const base = fmtEta(place.baseline_eta_min);
  const hub = place.nearest_hub || {};
  const offRoad = Boolean(place.off_road_rescue);
  return (
    <article
      className={`flex flex-col border bg-paper-light/70 px-4 py-4 transition-colors ${
        active ? "border-signal" : "border-ink/15"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <span
            className={`mt-0.5 grid h-[22px] w-[22px] shrink-0 place-items-center rounded-full border font-mono text-[10px] font-semibold leading-none ${
              active ? "border-paper bg-signal text-paper" : "border-ink bg-paper text-ink"
            }`}
            aria-hidden="true"
          >
            {index}
          </span>
          <div className="min-w-0">
            <h4 className="font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-ink">
              {place.name}
            </h4>
            <p className="mt-0.5 font-mono text-[8.5px] uppercase tracking-[0.12em] text-ink-mute">{place.note}</p>
          </div>
        </div>
        <RiskTag risk={impact.risk_level} />
      </div>

      <div className="mt-3 flex flex-wrap items-end gap-x-2.5 gap-y-1">
        <span className="font-display text-[46px] font-semibold leading-[0.82] tracking-[-0.03em] text-ink">
          {eta.value}
        </span>
        <span className="mb-1 font-mono text-[10px] font-medium uppercase tracking-[0.2em] text-ink-mute">min</span>
        <span className="mb-1 ml-auto text-right font-mono text-[9.5px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
          clear {base.value} min
          {place.delay_multiplier != null && (
            <>
              <br />×{num(place.delay_multiplier, 2)} delay
            </>
          )}
        </span>
      </div>
      {eta.sub && <p className="mt-1 font-mono text-[10px] text-ink-mute">{eta.sub}</p>}

      <p className="mt-3 border-t border-ink/10 pt-2.5 text-[11.5px] leading-snug text-ink">
        <span className="font-semibold">{hub.name || "—"}</span>
        {hub.type ? ` · ${hub.type}` : ""}
        {offRoad ? " · road head for foot approach" : ""}
      </p>
      {hub.type === "Police" && (
        <p className="mt-1 text-[10.5px] leading-snug text-ink-mute">
          Police post — the fastest mapped responder here, but not a medical facility.
        </p>
      )}
      {place.recommended_care?.hub && (
        <p className="mt-1.5 border-l-2 border-glacier/60 pl-2 text-[11px] leading-snug text-ink-soft">
          <span className="font-semibold text-ink">Best medical option:</span>{" "}
          {place.recommended_care.hub.name} · {place.recommended_care.type} ·{" "}
          {Number(place.recommended_care.snow_eta_min).toFixed(1)} min · score{" "}
          {Number(place.recommended_care.score).toFixed(1)}
          {place.recommended_care.vehicle_accessible ? "" : " · walk only"}
        </p>
      )}
      <p className="mt-1 text-[11px] leading-snug text-ink-soft">{impact.road_status_text}</p>
      <p className="mt-1.5 text-[10.5px] leading-snug text-ink-mute">{etaModeLine(place)}</p>
      <button
        type="button"
        onClick={() => onShowOnMap?.(place.id)}
        className="mt-3.5 inline-flex items-center gap-1.5 self-start border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
      >
        {active ? "Showing on the map" : "Show route on the map"}
        <span aria-hidden="true">↑</span>
      </button>
    </article>
  );
}

/** Result for a point the user clicked on the map: the same road model run at
 *  the forecast's own lying snow depth, with the simulated route drawn on the map. */
function CustomPointPanel({ point, status, result, error, lying, onRetry, onClear }) {
  const impact = result?.citizen_impact || {};
  const hub = result?.nearest_hub || {};
  const eta = fmtEta(result?.snow_eta_min);
  const base = fmtEta(result?.baseline_eta_min);
  const rs = result?.route_summary || {};
  const warnings = Array.isArray(impact.blockage_warnings) ? impact.blockage_warnings : [];
  const advice = Array.isArray(impact.safety_advice)
    ? impact.safety_advice.filter((a) => !/simulation estimate only/i.test(String(a)))
    : [];
  const km = (v) => (v == null || !Number.isFinite(Number(v)) ? null : num(v, 2));
  // Use vehicle_km (actually driven), not driven_km (the whole road leg, driven or walked).
  const routeBits = [
    rs.distance_km != null ? `${km(rs.distance_km)} km route` : null,
    Number(rs.vehicle_km) > 0 ? `drive ${km(rs.vehicle_km)} km` : null,
    Number(rs.walk_closed_km) > 0 ? `walk ${km(rs.walk_closed_km)} km` : null,
    Number(rs.approach_km) > 0 ? `foot approach ${km(rs.approach_km)} km` : null,
    Number(rs.bridges_crossed) > 0
      ? `${rs.bridges_crossed} bridge${Number(rs.bridges_crossed) === 1 ? "" : "s"} crossed`
      : null,
  ].filter(Boolean);

  return (
    <div
      className="border-b border-ink/15 bg-paper-light px-4 py-4 sm:px-7 sm:py-5"
      aria-live="polite"
      aria-label="Simulated response time for your clicked point"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div>
          <p className="kicker text-signal">Your clicked point · simulated response time</p>
          <p className="mt-1 font-mono text-[10px] uppercase leading-relaxed tracking-[0.08em] text-ink-soft">
            {point.lat.toFixed(5)}, {point.lng.toFixed(5)} · at the forecast&apos;s {cm(lying)} lying
            snow · chains off
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {result && <RiskTag risk={impact.risk_level} />}
          <button
            type="button"
            onClick={onClear}
            className="border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
          >
            Clear point ✕
          </button>
        </div>
      </div>

      {status === "loading" && !result && (
        <div className="mt-3">
          <p className="text-[12px] leading-snug text-ink-soft">
            Running the road model from the nearest mapped responder to your point at {cm(lying)} of
            lying snow…
          </p>
          <div className="mt-2 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </div>
      )}

      {status === "error" && !result && (
        <div className="mt-3 border-l-2 border-signal bg-signal-soft/50 px-3 py-2.5">
          <p className="text-[12px] leading-snug text-signal-dark">
            Could not simulate this point: {error}
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </div>
      )}

      {result && (
        <>
          <div className="mt-3 grid gap-x-7 gap-y-4 border-t border-ink/15 pt-3 md:grid-cols-[minmax(0,0.8fr)_minmax(0,1.25fr)_minmax(0,1fr)]">
            <div>
              <p className="kicker text-[8.5px]">Response time</p>
              <div className="mt-1 flex flex-wrap items-end gap-x-2.5 gap-y-1">
                <span className="font-display text-[54px] font-semibold leading-[0.82] tracking-[-0.03em] text-ink">
                  {eta.value}
                </span>
                <span className="mb-1 font-mono text-[10px] font-medium uppercase tracking-[0.2em] text-ink-mute">
                  min
                </span>
              </div>
              {eta.sub && <p className="mt-1 font-mono text-[10px] text-ink-mute">{eta.sub}</p>}
              <p className="mt-2 font-mono text-[9.5px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                clear {base.value} min · ×{num(result.delay_multiplier, 2)} delay
                <br />
                {status === "loading" ? "updating…" : `delay +${num(result.delay_min, 1)} min`}
              </p>
              {routeBits.length > 0 && (
                <p className="mt-2 font-mono text-[9px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                  {routeBits.join(" · ")}
                </p>
              )}
            </div>

            <div className="min-w-0">
              <p className="kicker text-[8.5px]">Nearest mapped responder</p>
              <p className="mt-1.5 text-[13px] leading-snug text-ink">
                <span className="font-semibold">{hub.name || "—"}</span>
                {hub.type ? ` · ${hub.type}` : ""}
              </p>
              {hub.type === "Police" && (
                <p className="mt-1 text-[10.5px] leading-snug text-ink-mute">
                  Police post — the fastest mapped responder here, but not a medical facility.
                </p>
              )}
              <p className="mt-1.5 text-[11.5px] leading-snug text-ink-soft">
                {impact.road_status_text}
              </p>
              <p className="mt-1.5 text-[10.5px] leading-snug text-ink-mute">
                {etaModeLine(result)}
              </p>
              {result.recommended_care?.hub && (
                <p className="mt-2 border-l-2 border-glacier/60 pl-2 text-[11px] leading-snug text-ink-soft">
                  <span className="font-semibold text-ink">Best medical option:</span>{" "}
                  {result.recommended_care.hub.name} ({result.recommended_care.type}) ·{" "}
                  {Number(result.recommended_care.snow_eta_min).toFixed(1)} min · score{" "}
                  {Number(result.recommended_care.score).toFixed(1)}
                  {result.recommended_care.vehicle_accessible ? "" : " · walk only"}
                  <span className="block font-mono text-[9px] uppercase tracking-[0.08em] text-ink-mute">
                    {result.recommended_care.why}
                  </span>
                  {result.road_delay && (
                    <span className="mt-1 block font-mono text-[9px] uppercase tracking-[0.08em] text-ink-mute">
                      Delay model on responder route: {Number(result.road_delay.base_min).toFixed(1)} →{" "}
                      {Number(result.road_delay.snow_min).toFixed(1)} min (
                      {result.road_delay.by_class
                        .map((c) => `${c.road_class_label} ${c.closed ? "shut/walked" : `×${Number(c.multiplier).toFixed(2)}`}`)
                        .join(" · ")}
                      )
                    </span>
                  )}
                </p>
              )}
            </div>

            <div className="min-w-0">
              {warnings.length > 0 && (
                <>
                  <p className="kicker text-[8.5px]">Blockage warnings</p>
                  <ul className="mt-1.5 space-y-1.5">
                    {warnings.map((w, i) => (
                      <li key={i} className="flex gap-2 text-[11px] leading-snug text-ink-soft">
                        <span className="mt-[6px] h-[5px] w-[5px] shrink-0 bg-signal" aria-hidden="true" />
                        <span>{w}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {advice.length > 0 && (
                <>
                  <p className="kicker mt-2.5 text-[8.5px]">Safety advice</p>
                  <ul className="mt-1.5 space-y-1.5">
                    {advice.map((a, i) => (
                      <li key={i} className="flex gap-2 text-[11px] leading-snug text-ink-soft">
                        <span className="mt-[6px] h-[5px] w-[5px] shrink-0 bg-ochre" aria-hidden="true" />
                        <span>{a}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </div>
          <p className="mt-3 border-t border-ink/10 pt-2 font-mono text-[9px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            Simulation only: free-flow estimate from mapped roads at the forecast&apos;s own {cm(lying)}{" "}
            lying snow, no traffic, ploughing progress or driver behaviour. Not a live dispatch time —
            in an emergency call the local authorities.
          </p>
        </>
      )}
    </div>
  );
}

function ValleyCard({ label, value, unit, sub, dark }) {
  return (
    <div
      className={`flex min-h-[92px] flex-col justify-between border px-3 py-2.5 ${
        dark ? "border-ink bg-ink text-paper" : "border-ink/15 bg-paper-light/70"
      }`}
    >
      <p
        className={`font-mono text-[8.5px] font-medium uppercase leading-snug tracking-[0.13em] ${
          dark ? "text-paper/60" : "text-ink-mute"
        }`}
      >
        {label}
      </p>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className="font-display text-[30px] font-semibold leading-none tracking-[-0.02em]">{value}</span>
        <span
          className={`font-mono text-[9px] font-medium uppercase tracking-[0.1em] ${
            dark ? "text-paper/60" : "text-ink-mute"
          }`}
        >
          {unit}
        </span>
      </div>
      {sub && (
        <p
          className={`mt-1.5 font-mono text-[8.5px] uppercase tracking-[0.1em] ${
            dark ? "text-paper/50" : "text-ink-mute/80"
          }`}
        >
          {sub}
        </p>
      )}
    </div>
  );
}

function Frame({ children }) {
  return (
    <div className="thin-scroll h-full overflow-y-auto bg-[#070c18]">
      <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-3 px-3 py-4 sm:gap-4 sm:px-5 sm:py-6">
        {children}
      </div>
    </div>
  );
}

function LoadingOrError({ error, onRetry }) {
  if (error) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Real situation unavailable</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 border border-ink bg-ink px-3 py-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </section>
      </Frame>
    );
  }
  return (
    <Frame>
      <section className="sheet p-5">
        <p className="kicker">Loading</p>
        <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">
          Running the current forecast as issued through the road model…
        </p>
        <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
          <div className="load-bar" />
        </div>
      </section>
    </Frame>
  );
}

export default function RealSituationView({ onOpenLab, grid }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [seq, setSeq] = useState(0);
  const attemptsRef = useRef(0);
  // Which place's route is highlighted on the map (null = all four equal).
  const [activeId, setActiveId] = useState(null);
  // Bumped on every explicit pick so the map flies to the place (or back out).
  const [focusSeq, setFocusSeq] = useState(0);
  const mapSectionRef = useRef(null);
  // A point the user clicked on the map (null = show the four places).
  const [customPoint, setCustomPoint] = useState(null);
  const [customResult, setCustomResult] = useState(null);
  // "idle" | "loading" | "done" | "error"
  const [customStatus, setCustomStatus] = useState("idle");
  const [customError, setCustomError] = useState(null);
  const customSeqRef = useRef(0);
  const customAbortRef = useRef(null);
  // Abort an in-flight click simulation if the view unmounts.
  useEffect(() => () => customAbortRef.current?.abort(), []);

  const clearCustom = () => {
    customAbortRef.current?.abort();
    customSeqRef.current += 1;
    setCustomPoint(null);
    setCustomResult(null);
    setCustomStatus("idle");
    setCustomError(null);
  };
  const choosePlace = (id) => {
    clearCustom();
    setActiveId(id);
    setFocusSeq((s) => s + 1);
  };

  useEffect(() => {
    let cancelled = false;
    let retryTimer = null;
    (async () => {
      try {
        const res = await fetch(`${API_URL}/v1/situation`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (cancelled) return;
        attemptsRef.current = 0;
        setData(json);
        setError(null);
      } catch (e) {
        if (cancelled) return;
        // A cold serverless function refuses the first requests; keep trying
        // for about a minute before offering a manual retry.
        if (attemptsRef.current < 20) {
          attemptsRef.current += 1;
          setError(
            `Waiting for the backend at ${API_URL} to respond (${e.message || "network error"}). Retrying automatically…`
          );
          retryTimer = window.setTimeout(() => setSeq((s) => s + 1), 3000);
        } else {
          setError(`Could not load the real-situation snapshot (${e.message || "network error"}).`);
        }
      }
    })();
    return () => {
      cancelled = true;
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, [seq]);

  const retry = () => {
    attemptsRef.current = 0;
    setError(null);
    setSeq((s) => s + 1);
  };

  if (!data) return <LoadingOrError error={error} onRetry={retry} />;

  if (data.available === false) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Real situation</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">
            {data.reason || "No forecast is available from the backend (live fetch failed and no snapshot is bundled)."}
          </p>
        </section>
      </Frame>
    );
  }

  const f = data.forecast || {};
  const isLive = f.source === "live";
  const obs = f.observation || null;
  const cur = f.current || {};
  const lying = Number(data.lying_snow_cm);
  const snowing = Boolean(data.snowing);
  const snowline = f.snowline_m != null ? `${num(f.snowline_m, 0)} m` : "—";
  const snowlineOn = f.snow_possible === true;
  const classes = Array.isArray(data.road_classes) ? data.road_classes : [];
  const shut = classes.filter((c) => c.closed);
  const open = classes.filter((c) => !c.closed && Number(c.factor) > 0 && Number(c.factor) < 1);
  const places = Array.isArray(data.places) ? data.places : [];
  const outlook = data.outlook || null;
  const pred = outlook?.prediction || null;
  const model = outlook?.model || {};
  const outlookFallback = outlook?.fallback || {};
  const outlookIsFallback = outlook?.method === "surrogate_fallback" || outlookFallback.used === true;
  const outlookCmp = outlook?.comparison?.network_minus_surrogate || null;
  const outlookSurro = outlook?.surrogate?.prediction || null;
  const nSett = pred?.n_settlements != null ? pred.n_settlements : 52;
  const nFac = pred?.n_facilities != null ? pred.n_facilities : null;
  const joinLabels = (arr) => arr.map((c) => c.label).join(", ");
  const factorPct = open.length ? Math.round(Number(open[0].factor) * 100) : null;
  const refElev = Math.round(Number(f.reference_elevation_m) || 2650);
  const mapPlaces = places.filter((p) => !p.error);
  const activePlace = activeId == null ? null : mapPlaces.find((p) => p.id === activeId) || null;

  // Run the road model for a clicked map point at the forecast's own snow depth
  // (the same depth as the four places above, chains off). A newer click aborts
  // an older request so the pin and result always belong to the last click.
  const runCustomPoint = async (pt) => {
    customAbortRef.current?.abort();
    const controller = new AbortController();
    customAbortRef.current = controller;
    const mySeq = ++customSeqRef.current;
    setActiveId(null);
    setCustomPoint(pt);
    setCustomResult(null);
    setCustomStatus("loading");
    setCustomError(null);
    try {
      const res = await fetch(`${API_URL}/v1/simulate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lat: pt.lat,
          lng: pt.lng,
          snowfall_cm: Number.isFinite(lying) ? lying : 0,
          is_snowing: snowing,
        }),
        signal: controller.signal,
      });
      let json = null;
      try {
        json = await res.json();
      } catch {
        /* non-JSON error body */
      }
      if (!res.ok) throw new Error(extractError(json, res.status));
      if (mySeq !== customSeqRef.current) return;
      setCustomResult(json);
      setCustomStatus("done");
    } catch (e) {
      if (e.name === "AbortError") return;
      if (mySeq !== customSeqRef.current) return;
      setCustomStatus("error");
      setCustomError(e.message || "Request failed. Is the backend running?");
    }
  };
  const handleMapClick = (lat, lng) => {
    runCustomPoint({ lat: Number(lat.toFixed(6)), lng: Number(lng.toFixed(6)) });
  };
  const retryCustom = () => {
    if (customPoint) runCustomPoint(customPoint);
  };

  // A card below the map asks to see its route: highlight it and bring the map
  // back into view inside this view's scroll container.
  const showOnMap = (id) => {
    choosePlace(id);
    const node = mapSectionRef.current;
    const scroller = node?.closest(".thin-scroll");
    if (!node || !scroller) return;
    const top = node.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 10;
    scroller.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  };

  return (
    <Frame>
      {/* ---------------- header ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker text-signal">02 — Real situation · forecast as issued</p>
            <h2 className="mt-2 font-display text-[32px] font-semibold leading-[1.0] tracking-[-0.02em] text-ink sm:text-[42px]">
              What the forecast says, right now
            </h2>
          </div>
          <span
            className={`mt-1 border px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.16em] ${isLive ? "border-glacier bg-glacier-soft/60 text-glacier-dark" : "border-ochre/60 bg-ochre/10 text-signal-dark"}`}
            data-forecast-source={f.source || "snapshot"}
          >
            {f.label || (isLive ? "Live Open-Meteo forecast" : "External forecast product (cached)")}
          </span>
        </div>
        <p className="mt-3 max-w-[76ch] text-[13px] leading-relaxed text-ink-soft">
          {isLive ? (
            <>
              This view takes the <strong className="font-semibold text-ink">live Open-Meteo forecast</strong>{" "}
              (fetched {stampLabel(f.live_fetched_at_utc || f.retrieved_at_utc)}) exactly as issued — no
              levers, no invented snow — and runs the same road model on the forecast&apos;s own snow
              depth: the same forecast snow the Overview map shows by default. It is a forecast (model
              output), not an observation: snow depth is modelled, not measured.
            </>
          ) : (
            <>
              The live fetch failed, so this view takes the bundled{" "}
              <strong className="font-semibold text-ink">cached forecast snapshot</strong>{" "}
              {f.live_error ? `(${f.live_error}) ` : ""}exactly as issued — no levers, no invented snow —
              and runs the same road model on the forecast&apos;s own snow depth. It is a cached
              forecast, not live data and not an observation.
            </>
          )}
        </p>
        <div
          className="mt-3 max-w-[86ch] border-l-2 border-ochre bg-paper-dark/50 px-3 py-2"
          data-observation-check
        >
          <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink-mute">
            Real observation cross-check · regional, not Gulmarg
          </p>
          {obs ? (
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-soft">
              {obs.station || "Srinagar airport"} METAR: {obs.temperature_c ?? "—"}°C
              {obs.weather ? `, ${obs.weather}` : ""}, observed {stampLabel(obs.observed_at_utc)} at{" "}
              {obs.elevation_m ?? 1655} m
              {obs.distance_km != null ? `, about ${obs.distance_km} km from Gulmarg` : ""}. A real
              station observation, but in the valley — not at Gulmarg, and not used for the snow depth
              or snowline.
            </p>
          ) : (
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-soft">
              The Srinagar airport METAR observation is unavailable right now
              {f.observation_error ? ` (${f.observation_error})` : ""}. None is shown rather than a
              stale or invented one.
            </p>
          )}
        </div>
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1.5 border-t border-ink/15 pt-3 font-mono text-[9.5px] uppercase tracking-[0.1em] text-ink-mute">
          <span>
            Retrieved <span className="text-ink-soft">{stampLabel(f.retrieved_at_utc)}</span>
          </span>
          <span>
            Forecast hour <span className="text-ink-soft">{dateTimeLabel(f.now)}</span>
          </span>
          <span>
            Valid <span className="text-ink-soft">{periodLabel(f.period)}</span>
          </span>
          {f.fingerprint && (
            <span>
              Fingerprint <span className="text-ink-soft">{f.fingerprint}</span>
            </span>
          )}
          {f.is_stale && <span className="text-signal">Snapshot is stale for today&apos;s date</span>}
        </div>
      </section>

      {/* ---------------- map ---------------- */}
      <section ref={mapSectionRef} className="sheet overflow-hidden">
        <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2.5 px-4 pb-3 pt-4 sm:px-7 sm:pb-3.5 sm:pt-5">
          <div className="min-w-0">
            <p className="kicker text-signal">On the map · the forecast as issued</p>
            <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
              The forecast&apos;s own snow, place by place
            </h3>
            <p className="mt-1.5 max-w-[62ch] text-[11.5px] leading-snug text-ink-soft">
              Click anywhere on the map to simulate the emergency response time to that point, at the
              same {cm(lying)} of lying snow.
            </p>
          </div>
          <div
            className="flex flex-wrap items-center gap-1"
            role="group"
            aria-label="Highlight a place's route on the map"
          >
            <button
              type="button"
              onClick={() => choosePlace(null)}
              aria-pressed={activeId == null && !customPoint}
              className={chipClass(activeId == null && !customPoint)}
            >
              All four
            </button>
            {mapPlaces.map((p, i) => (
              <button
                key={p.id}
                type="button"
                onClick={() => choosePlace(p.id)}
                aria-pressed={activeId === p.id}
                className={chipClass(activeId === p.id)}
              >
                <span className={activeId === p.id ? "text-signal-soft" : "text-ink-mute"} aria-hidden="true">
                  {i + 1}
                </span>
                {SHORT_NAME[p.id] || p.name}
              </button>
            ))}
          </div>
        </div>

        <div className="relative h-[440px] w-full overflow-hidden border-y border-ink/15 bg-[#070c18] sm:h-[560px]">
          <SituationMap
            situation={data}
            grid={grid}
            activeId={activeId}
            focusSeq={focusSeq}
            onPick={choosePlace}
            customPoint={customPoint}
            customResult={customResult}
            onMapClick={handleMapClick}
          />
        </div>

        {customPoint && (
          <CustomPointPanel
            point={customPoint}
            status={customStatus}
            result={customResult}
            error={customError}
            lying={lying}
            onRetry={retryCustom}
            onClear={() => choosePlace(null)}
          />
        )}

        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 px-4 py-3 sm:px-7">
          <p className="max-w-[62ch] text-[11.5px] leading-snug text-ink-soft">
            {customPoint ? (
              <>
                <span className="font-semibold text-ink">Your clicked point</span> is pinned on the
                map and run through the road model at the forecast&apos;s own {cm(lying)} of lying
                snow. Click another point to move it, or pick a place above to go back to the four
                reference routes.
              </>
            ) : activePlace ? (
              <>
                <span className="font-semibold text-ink">{activePlace.name}</span> —{" "}
                {activePlace.nearest_hub?.name} → pin at {cm(lying)} lying snow:{" "}
                <span className="font-semibold text-ink">
                  {fmtEta(activePlace.snow_eta_min).value} min
                </span>{" "}
                (clear {fmtEta(activePlace.baseline_eta_min).value} min).{" "}
                {activePlace.citizen_impact?.road_status_text}
              </>
            ) : (
              <>
                All four routes are drawn from each place&apos;s nearest mapped responder at the
                forecast&apos;s own {cm(lying)} of lying snow. Pick a place above, on the map, or a
                card below to highlight its route — or click anywhere on the map to test a point.
              </>
            )}
          </p>
          <p className="max-w-[46ch] font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            Imagery © Esri, Maxar, Earthstar Geographics · Roads © Esri, HERE, Garmin, OSM
            contributors
          </p>
        </div>
      </section>

      {/* ---------------- conditions ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="grid gap-6 md:grid-cols-[minmax(0,0.85fr)_minmax(0,1.35fr)]">
          <div>
            <p className="kicker">At the forecast&apos;s current hour · {dateTimeLabel(f.now)}</p>
            <div className="mt-2 flex items-center gap-2">
              <span
                className={`inline-block h-2 w-2 rounded-full ${snowing ? "bg-glacier" : "bg-ink-mute/50"}`}
                aria-hidden="true"
              />
              <span className="font-display text-[26px] font-semibold leading-tight tracking-[-0.01em] text-ink sm:text-[30px]">
                {cur.weather || "Unknown"}
              </span>
            </div>
            <div className="mt-3 flex items-end gap-2.5">
              <span className="font-display text-[78px] font-semibold leading-[0.8] tracking-[-0.04em] text-ink sm:text-[92px]">
                {num(cur.temperature_c, 1)}
              </span>
              <span className="mb-2 font-mono text-[13px] font-medium uppercase tracking-[0.2em] text-ink-mute">°C</span>
            </div>
            <p className="mt-3 font-mono text-[10px] leading-relaxed text-ink-mute">
              Air temperature at {refElev} m in the forecast &middot; WMO code {cur.weather_code ?? "—"}
            </p>
          </div>

          <div>
            <div className="grid grid-cols-2 gap-x-5 gap-y-4 border-t border-ink/15 pt-4 sm:grid-cols-3 md:border-l md:border-t-0 md:pl-6 md:pt-0">
              <Fact label="Snowfall this hour" value={num(cur.snowfall_cm, 2)} unit="cm" />
              <Fact label="Precipitation this hour" value={num(cur.precipitation_mm, 1)} unit="mm" />
              <Fact label="Cloud cover" value={num(cur.cloud_pct, 0)} unit="%" />
              <Fact label="Wind · gust" value={num(cur.wind_kph, 1)} unit="km/h" sub={`gust ${num(cur.wind_gust_kph, 1)} km/h`} />
              <Fact label="Snow in next 24 h" value={num(f.next_24h_snowfall_cm, 2)} unit="cm" sub="forecast at Gulmarg town" />
              <Fact label="Snow in next 48 h" value={num(f.next_48h_snowfall_cm, 2)} unit="cm" sub="forecast at Gulmarg town" />
            </div>
          </div>
        </div>

        {/* the two numbers the road model and the map take from the forecast */}
        <div className="mt-6 grid gap-3 border-t border-ink/15 pt-4 sm:grid-cols-2">
          <div className="flex flex-col border-l-2 border-glacier bg-glacier-soft/50 px-3 py-3">
            <p className="kicker text-[8.5px]">Lying snow the model uses</p>
            <p className="mt-1 font-display text-[38px] font-semibold leading-none tracking-[-0.02em] text-glacier-dark">
              {cm(lying)}
            </p>
            <p className="mt-2 text-[11.5px] leading-snug text-ink-soft">
              The forecast&apos;s snow depth at Gulmarg town ({num(cur.snow_depth_m, 2)} m). Modelled by
              the forecast, not measured. Every route below is run at this depth.
            </p>
            <p className="mt-3 text-[10.5px] leading-snug text-ink-mute">
              The Overview map shows this same real forecast snow by default — the snow amount can
              only be changed in Snow Lab.
            </p>
            <button
              type="button"
              onClick={onOpenLab}
              className="mt-2 self-start border border-ink/40 px-3 py-1.5 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-signal hover:text-signal"
            >
              Change the snow in Snow Lab →
            </button>
          </div>
          <div className="flex flex-col border-l-2 border-ink/30 bg-paper-dark/50 px-3 py-3">
            <p className="kicker text-[8.5px]">Forecast snowline</p>
            <p className="mt-1 font-display text-[38px] font-semibold leading-none tracking-[-0.02em] text-ink">
              {snowline}
            </p>
            <p className="mt-2 text-[11.5px] leading-snug text-ink-soft">
              Snow falls on ground at or above this height.{" "}
              {snowlineOn
                ? `Of the study area's ${num(f.min_elevation_m, 0)}–${num(f.max_elevation_m, 0)} m terrain, the Overview map draws flakes and accumulation only above this line.`
                : "That is above the highest ground here, so the Overview map hides its snow layer."}
            </p>
          </div>
        </div>
      </section>

      {/* ---------------- places ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="kicker">The road model on the forecast&apos;s own snow</p>
            <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
              Place by place, no sliders
            </h3>
          </div>
          <p className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-mute">
            Lying snow <span className="text-ink">{cm(lying)}</span> &middot; chains off
          </p>
        </div>
        <p className="mt-2 max-w-[80ch] text-[12px] leading-relaxed text-ink-soft">
          Each place is the same simulation as the Overview, run once at the forecast&apos;s{" "}
          {cm(lying)} of real forecast snow rather than a Snow Lab depth. Clear-weather and forecast
          times come from the same route on the road graph.
        </p>
        <div className="mt-4 grid gap-2.5 border-t border-ink/15 pt-4 sm:grid-cols-2">
          {places.map((p, i) => (
            <PlaceCard
              key={p.id || p.name}
              place={p}
              index={i + 1}
              active={p.id != null && p.id === activeId}
              onShowOnMap={showOnMap}
            />
          ))}
        </div>
        <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">
          Times are free-flow estimates with no traffic, ploughing progress or driver behaviour.
          In an emergency, call the local authorities.
        </p>
      </section>

      {/* ---------------- road classes ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Road classes at {cm(lying)} of lying snow</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          Which roads the forecast shuts
        </h3>
        <p className="mt-2 max-w-[80ch] text-[12px] leading-relaxed text-ink-soft">
          {shut.length > 0 && open.length > 0 && (
            <>
              At {cm(lying)} the model shuts {shut.length === 1 ? "one road class" : `${shut.length} road classes`} to
              vehicles — {joinLabels(shut)}. The {open.length === 1 ? "higher class stays" : `${open.length} higher classes stay`} open,
              slowed to {factorPct}% of clear-road speed: {open.map((c) => `${c.label} ×${num(c.factor, 2)}`).join(", ")}.
              Where a route needs a shut class it is walked at 3 km/h.
            </>
          )}
          {shut.length > 0 && open.length === 0 && (
            <>
              At {cm(lying)} every mapped road class is shut to vehicles: {joinLabels(shut)}. All
              movement on the network is walked at 3 km/h.
            </>
          )}
          {shut.length === 0 && (
            <>At {cm(lying)} no road class is shut; each class is slowed as listed below.</>
          )}
        </p>
        <div className="mt-4">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-ink/20">
                <th
                  scope="col"
                  className="py-1.5 pr-3 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute"
                >
                  Road class
                </th>
                <th
                  scope="col"
                  className="hidden py-1.5 pr-3 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute sm:table-cell"
                >
                  Shut at lying snow
                </th>
                <th
                  scope="col"
                  className="py-1.5 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute"
                >
                  At {cm(lying)}
                </th>
              </tr>
            </thead>
            <tbody>
              {classes.map((c) => (
                <tr key={c.class} className="border-b border-ink/10 last:border-b-0">
                  <th scope="row" className="py-2.5 pr-3 align-top text-[12px] font-medium text-ink">
                    {c.label}
                    {/* On phones the threshold moves under the class name so the status stays in view. */}
                    <span className="mt-0.5 block font-mono text-[9px] font-medium uppercase tracking-[0.1em] text-ink-mute sm:hidden">
                      Shuts at ≥ {num(c.closes_at_cm, 0)} cm
                    </span>
                  </th>
                  <td className="hidden whitespace-nowrap py-2.5 pr-3 font-mono text-[11px] text-ink-soft sm:table-cell">
                    ≥ {num(c.closes_at_cm, 0)} cm
                  </td>
                  <td className="whitespace-nowrap py-2.5 text-right sm:text-left">
                    {c.closed ? (
                      <span className="border border-signal/60 bg-signal-soft/60 px-2 py-0.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-signal-dark">
                        Shut to vehicles
                      </span>
                    ) : (
                      <span className="border border-moss/50 px-2 py-0.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-moss">
                        Open · slowed ×{num(c.factor, 2)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">
          Closure thresholds are KangriNAV planning assumptions applied to the forecast snow depth,
          not published criteria from any road authority, and not a live road-closure report.
        </p>
      </section>

      {/* ---------------- valley outlook ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6" data-twin-outlook data-outlook-method={outlook?.method || ""}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="kicker">Valley-wide · full road-network run on the unmodified forecast</p>
            <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
              The valley, forecast as issued
            </h3>
          </div>
          <button
            type="button"
            onClick={onOpenLab}
            className="border border-ink bg-ink px-3 py-1.5 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Open Snow Lab →
          </button>
        </div>
        <p className="mt-2 max-w-[84ch] text-[12px] leading-relaxed text-ink-soft">
          <span className="mr-1.5 inline-block border border-glacier bg-glacier-soft px-1.5 py-0.5 align-[1px] font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-glacier-dark">
            {outlookIsFallback ? "Fallback" : "Road network"}
          </span>
          {outlookIsFallback ? (
            <>
              The full road-network run was unavailable for this request, so these numbers are the
              fitted {model.family || "gradient boosting"} surrogate emulator&apos;s estimate, shown
              and labelled as a fallback. It is not a weather forecast and not live road status.
            </>
          ) : (
            <>
              This block is not AI: it is the full road-network run with all five levers at their
              defaults — the same numbers Snow Lab opens on. The bundled forecast baseline (the snapshot the model was fitted to, not the live weather) is downscaled, fresh
              snow is computed, then Dijkstra runs from every mapped clinic and hospital over the
              drivable road graph to all {nSett} mapped settlements{nFac ? ` (${nFac} facilities)` : ""}.
              A fitted {model.family || "gradient boosting"} surrogate emulator
              ({model.n_samples ?? "—"} full-network training runs, mean held-out R²{" "}
              {num(model.mean_heldout_r2, 3)}) is reported beside it as a comparison only; a neural
              network (MLP) was trained on the same runs, scored lower, and is shown for comparison
              in Snow Lab. Not a weather forecast and not a live road-closure report.
            </>
          )}
        </p>
        {outlookIsFallback && outlookFallback.label && (
          <p className="mt-3 border-l-2 border-ochre bg-paper-dark/60 px-3 py-2 text-[11.5px] leading-snug text-ink-soft" data-outlook-fallback>
            {outlookFallback.label}
          </p>
        )}
        {pred ? (
          <>
            <div className="mt-4 grid gap-2 border-t border-ink/15 pt-4 sm:grid-cols-2 lg:grid-cols-3">
              <ValleyCard
                dark
                label="Fresh snow, heaviest 24 h"
                value={num(pred.loading_snow_cm, 1)}
                unit="cm"
                sub={outlookIsFallback ? "surrogate fallback estimate" : `full road-network run${nSett ? ` · ${nSett} settlements` : ""}`}
              />
              <ValleyCard label="Snow at the valley floor" value={num(pred.valley_snow_cm, 1)} unit="cm" sub="period total" />
              <ValleyCard label="Rain at the valley floor" value={num(pred.valley_rain_mm, 1)} unit="mm" sub="period total" />
              <ValleyCard label="Median journey to care" value={num(pred.median_effective_min, 1)} unit="min" sub={`across ${nSett} settlements`} />
              <ValleyCard label="Slowest tenth, journey to care" value={num(pred.p90_effective_min, 1)} unit="min" sub="90th percentile" />
              <ValleyCard
                label="Settlements losing vehicle access"
                value={pred.n_losing_access != null ? String(Math.round(Number(pred.n_losing_access))) : "—"}
                unit={`of ${nSett}`}
                sub="rounded to whole settlements"
              />
            </div>
            {outlookSurro && !outlookIsFallback && (
              <p className="mt-3 border-l-2 border-ink/25 pl-3 font-mono text-[9px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute" data-surrogate-compare>
                Surrogate emulator at the same levers, comparison only:{" "}
                <span className="text-ink-soft">{num(outlookSurro.loading_snow_cm, 1)} cm</span> fresh snow ·{" "}
                <span className="text-ink-soft">{num(outlookSurro.n_losing_access, 1)}</span> of {nSett} losing access
                {outlookCmp?.n_losing_access != null
                  ? ` · differs from the road-network run by ${Number(outlookCmp.n_losing_access) > 0 ? "+" : ""}${num(outlookCmp.n_losing_access, 1)} settlements`
                  : ""}
                . It drives the live model panel in Snow Lab and the stress bench in KangriLAB, not the numbers above.
              </p>
            )}
            {data.note && (
              <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">{data.note}</p>
            )}
          </>
        ) : (
          <p className="mt-3 border-l-2 border-ochre bg-paper-dark/60 px-3 py-2 text-[11.5px] leading-snug text-ink-soft">
            The valley-wide outlook is unavailable: neither the road-network reference data nor the
            surrogate model artifact is loaded on the backend.
          </p>
        )}
      </section>

      {/* ---------------- what real means ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Read this before quoting a number</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          What &ldquo;real&rdquo; means here — and what it does not
        </h3>
        <div className="mt-4 grid gap-x-8 gap-y-3.5 border-t border-ink/15 pt-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">
              {isLive ? "A real forecast, fetched live" : "A real forecast, cached fallback"}
            </h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              {isLive
                ? `The weather inputs are fetched live from Open-Meteo (${f.provider || "Open-Meteo"}) when this page asks, at ${stampLabel(f.live_fetched_at_utc || f.retrieved_at_utc)}. It is an external forecast product (model output): live, but still a forecast — not an observation.`
                : `The live Open-Meteo fetch is unavailable${f.live_error ? ` (${f.live_error})` : ""}, so the weather inputs are the bundled cached forecast snapshot — ${f.provider || "Open-Meteo"} — retrieved ${stampLabel(f.retrieved_at_utc)}. It is an external forecast product: not live and not a weather observation.`}
              {obs
                ? ` A real METAR observation from ${obs.station || "Srinagar airport"} (${obs.elevation_m ?? 1655} m, about ${obs.distance_km ?? 36} km away) is attached as a regional cross-check only.`
                : " No observation cross-check is available right now."}
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Modelled snow, not a measurement</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              The {cm(lying)} of lying snow and the {snowline} snowline are the forecast model&apos;s
              numbers. No snow gauge, road sensor or satellite snow reading is used.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">No live road closures or traffic</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              Which road classes are shut comes from KangriNAV snow-depth thresholds applied to the
              forecast depth — not from a road-authority advisory or police report, and no live traffic
              feed is connected. Check the{" "}
              <a
                href="https://trafficpolice.jk.gov.in/advisory.html"
                target="_blank"
                rel="noreferrer"
                className="underline decoration-ochre underline-offset-2 hover:text-signal-dark"
              >
                official J&amp;K Traffic Police advisories
              </a>{" "}
              before travelling.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Simulation ETAs</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              Free-flow estimates from mapped roads and assumed speeds: no traffic, ploughing
              progress or driver behaviour. They are not dispatch times or a guarantee of response.
              In an emergency call the local authorities.
            </p>
          </div>
        </div>
        <p className="mt-4 border-t border-ink/15 pt-3 text-[11.5px] leading-relaxed text-ink-soft">
          <strong className="font-semibold text-ink">Where the AI appears on this tab:</strong> nowhere in
          the primary numbers. The valley-wide outlook is the full road-network run; the fitted surrogate
          emulator appears only as a labelled comparison line beneath it (and as a labelled fallback if
          that run is unavailable). The forecast, the snow depth, the road classes, the map and every
          place or clicked-point response time are computed on the road graph without AI.
        </p>
        <p className="mt-3 border-t border-ink/10 pt-3 font-mono text-[9px] uppercase tracking-[0.12em] text-ink-mute/80">
          Forecast data: {f.provider || "Open-Meteo"} · {isLive ? "live fetch" : "cached snapshot"} fingerprint {f.fingerprint || "—"}
          {obs ? ` · observation ${obs.icao || "VISR"} METAR ${obs.observed_at_utc || ""}` : ""}
        </p>
      </section>
    </Frame>
  );
}
