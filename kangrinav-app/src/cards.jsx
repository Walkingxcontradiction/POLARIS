import { fmtUtc } from "./core.js";
import { useMemo } from "react";
import { RISK_LABEL, delayColor, fmtDistance, fmtEta, fmtKm, fmtMin, snowWord } from "./ui.js";

export const TWIN_URL = "https://kangrinav-twin.vercel.app";
export const LAB_URL = "https://kangrilab.vercel.app";

/* ------------------------------------------------------------ snow (forecast only) */

/** Deterministic pseudo-random numbers so the decorative flakes do not jump on re-render. */
function seeded(n, seed) {
  const out = [];
  let s = seed;
  for (let i = 0; i < n; i++) {
    s = (s * 1664525 + 1013904223) % 4294967296;
    out.push(s / 4294967296);
  }
  return out;
}

/** Decorative snowfall. The parent renders this ONLY when the cached forecast says it is snowing now. */
export function SnowFlakes({ count = 16 }) {
  const flakes = useMemo(() => {
    const r = seeded(count * 4, 20261218);
    return Array.from({ length: count }, (_, i) => ({
      left: `${Math.round(r[i * 4] * 100)}%`,
      size: 2 + Math.round(r[i * 4 + 1] * 3),
      delay: `${(r[i * 4 + 2] * 2.4).toFixed(2)}s`,
      duration: `${(1.9 + r[i * 4 + 3] * 1.8).toFixed(2)}s`,
      drift: `${Math.round(-22 + r[i * 4] * 30)}px`,
    }));
  }, [count]);
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true" data-snowfall>
      {flakes.map((f, i) => (
        <span
          key={i}
          className="snow-flake"
          style={{
            left: f.left,
            width: f.size,
            height: f.size,
            animationDelay: f.delay,
            animationDuration: f.duration,
            "--drift": f.drift,
          }}
        />
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------------- forecast */

function fmtNum(v, dec = 1) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(dec);
}

export function ForecastCard({ forecast, snowingNow, stale }) {
  if (!forecast) return null;
  const cur = forecast.current || {};
  const isLive = forecast.source === "live";
  // Core's computed freshness (LIVE / CACHED / STALE ...), never inferred from the source alone.
  const status = forecast.data_status?.forecast?.status || (isLive ? "LIVE" : stale ? "STALE" : "CACHED");
  const staleReasons = forecast.data_status?.forecast?.reasons || [];
  const chipTone =
    status === "LIVE"
      ? "border-glacier/60 bg-glacier/15 text-[#bdefff]"
      : status === "STALE"
      ? "border-signal/60 bg-signal/15 text-[#ffd0c2]"
      : "border-[#fbbf24]/55 bg-[#fbbf24]/10 text-[#fde9b8]";
  const obs = forecast.observation || null;
  const shownAt = forecast.retrieved_at_utc
    ? fmtUtc(forecast.retrieved_at_utc)
    : null;
  const obsAt = obs?.observed_at_utc
    ? fmtUtc(obs.observed_at_utc)
    : null;
  return (
    <section className="sheet relative overflow-hidden px-4 pb-4 pt-4" data-forecast-card>
      <span className="pointer-events-none absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-glacier via-[#7dd3fc] to-violet" aria-hidden="true" />
      {snowingNow && <SnowFlakes />}
      <div className="relative flex items-start justify-between gap-3">
        <div>
          <p className="kicker flex items-center gap-1.5 text-[#8fd8ff]">
            <span className={`inline-block h-1.5 w-1.5 rounded-full ${snowingNow ? "animate-pulse bg-glacier" : "bg-ink-mute"}`} aria-hidden="true" />
            Right now at Gulmarg town · forecast
          </p>
          <div className="mt-2 flex items-end gap-2.5">
            <span className="font-display text-[44px] font-semibold leading-[0.85] tracking-[-0.03em] text-white">
              {fmtNum(cur.temperature_c, 1)}°
            </span>
            <span className="mb-1 text-[13px] font-medium text-ink-soft">{cur.weather || "—"}</span>
          </div>
          <p className="mt-2 text-[12px] leading-relaxed text-ink-soft" data-snow-now>
            {snowingNow
              ? `Snow is falling now: ${fmtNum(cur.snowfall_cm, 2)} cm in this forecast hour.`
              : "The forecast says it is not snowing right now."}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <span className={`chip ${chipTone}`} data-forecast-source={forecast.source || "snapshot"} data-forecast-status={status}>
            {status === "LIVE" ? "Live forecast" : status === "STALE" ? "Stale forecast" : "Cached forecast"}
          </span>
          {status === "STALE" && (
            <p className="mt-1.5 max-w-[150px] text-[10px] leading-snug text-[#ffd0c2]">
              Out of date{staleReasons[0] ? `: ${staleReasons[0]}` : ""}. Do not read these numbers as current.
            </p>
          )}
        </div>
      </div>

      <dl className="relative mt-3.5 grid grid-cols-3 gap-2">
        {[
          { l: "Snow next 24 h", v: fmtNum(forecast.next_24h_snowfall_cm, 2), u: "cm" },
          { l: "Snow next 48 h", v: fmtNum(forecast.next_48h_snowfall_cm, 2), u: "cm" },
          {
            // Snow level sits ~300 m below the forecast freezing level (Core's rule of thumb).
            l: "Snow level",
            v: (forecast.snow_level_m ?? forecast.snowline_m) != null ? Math.round(forecast.snow_level_m ?? forecast.snowline_m).toLocaleString() : "—",
            u: "m",
          },
        ].map((f) => (
          <div key={f.l} className="rounded-[9px] border border-white/10 bg-white/[0.035] px-2.5 py-2">
            <dt className="font-mono text-[7.5px] font-medium uppercase leading-snug tracking-[0.12em] text-ink-mute">{f.l}</dt>
            <dd className="mt-1 font-display text-[20px] font-semibold leading-none text-white">
              {f.v}
              <span className="ml-1 font-mono text-[8.5px] font-normal uppercase tracking-[0.1em] text-ink-mute">{f.u}</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="relative mt-3 text-[11px] leading-relaxed text-ink-mute" data-forecast-note>
        {isLive
          ? `${forecast.provider} · live fetch${shownAt ? ` ${shownAt}` : ""} · forecast model output, not an observation. Snow depth is modelled, not measured. Snow animation appears only when the forecast says snow is falling now.`
          : `${forecast.provider} · cached snapshot${shownAt ? ` fetched ${shownAt}` : ""} · live fetch unavailable, so this is the bundled fallback · forecast, not an observation. Snow animation appears only when the forecast says snow is falling now.`}
      </p>
      {obs && (
        <p className="relative mt-2 rounded-[8px] border border-white/10 bg-white/[0.03] px-2.5 py-2 text-[11px] leading-relaxed text-ink-soft" data-observation-check>
          Real observation cross-check: {obs.station || "Srinagar airport"} METAR {obs.temperature_c ?? "—"}°C
          {obs.weather ? ` (${obs.weather})` : ""}{obsAt ? ` at ${obsAt}` : ""} · {obs.elevation_m ?? 1655} m
          {obs.distance_km != null ? `, about ${obs.distance_km} km away` : ""}, not Gulmarg. A regional check only.
          {forecast.data_status?.observation?.status === "STALE" ? " This report is more than 6 h old." : ""}
        </p>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------------ picker */

/** Compact ETA for place chips: "7.3 min", "21.6 min", "14 h 35 min". */
function etaShort(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n < 100) return `${n.toFixed(1)} min`;
  const h = Math.floor(n / 60);
  const m = Math.round(n - h * 60);
  return `${h} h ${String(m).padStart(2, "0")} min`;
}

export function PlacePicker({ places, value, onChange, customPoint }) {
  const items = [...places.map((p) => ({ id: p.id, name: p.name, note: p.note, eta: p.snow_eta_min })),
    ...(customPoint ? [customPoint] : [])];
  return (
    <section className="sheet px-4 pb-4 pt-4" data-place-picker>
      <p className="kicker text-[#c4b5fd]">Step 2 · Or pick a known place</p>
      <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">Pick the closest place</h2>
      <div className="mt-3 grid grid-cols-2 gap-2" role="group" aria-label="Places">
        {items.map((p) => {
          const on = value === p.id;
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => onChange(p.id)}
              aria-pressed={on}
              className={`flex min-h-[62px] flex-col items-start justify-center rounded-[10px] border px-3 py-2 text-left transition ${
                on
                  ? "border-glacier bg-glacier/[0.16] shadow-[inset_0_0_0_1px_rgba(56,189,248,0.35)]"
                  : "border-white/12 bg-white/[0.03] hover:border-white/30"
              }`}
            >
              <span className={`text-[13px] font-semibold leading-tight ${on ? "text-white" : "text-ink"}`}>{p.name}</span>
              <span className="mt-0.5 font-mono text-[8px] uppercase leading-snug tracking-[0.08em] text-ink-mute">{p.note}</span>
              {p.eta != null && (
                <span className="mt-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] text-[#8fd8ff]">
                  ≈ {etaShort(p.eta)} under forecast snow
                </span>
              )}
            </button>
          );
        })}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------------- depth */

export function DepthControl({ value, forecastCm, onChange, chains, onChains, fromLink }) {
  const isForecast = forecastCm != null && Math.abs(Number(value) - Number(forecastCm)) < 0.05;
  const pct = Math.max(0, Math.min(100, (Number(value) / 100) * 100));
  const chips = [
    { label: `Forecast · ${Math.round(forecastCm)} cm`, v: Math.round(forecastCm) },
    { label: "Bare · 0 cm", v: 0 },
    { label: "25 cm", v: 25 },
    { label: "50 cm", v: 50 },
    { label: "75 cm", v: 75 },
  ];
  return (
    <section className="sheet px-4 pb-4 pt-4" data-depth-control>
      <div className="flex items-center justify-between gap-3">
        <p className="kicker text-[#8fd8ff]">Step 3 · How deep is the snow?</p>
        <span className={`chip shrink-0 ${isForecast ? "border-moss/50 text-moss" : "border-glacier/60 text-[#9ed9ff]"}`}>
          {fromLink ? "From a shared link" : isForecast ? "Forecast depth" : "What-if depth"}
        </span>
      </div>
      <h2 className="mt-1.5 font-display text-[20px] font-semibold leading-tight tracking-[-0.01em] text-white">
        {snowWord(value)} ·{" "}
        <span className="whitespace-nowrap">
          <span className="hero-num">{Math.round(Number(value))}</span>
          <span className="ml-1 font-mono text-[11px] font-normal uppercase tracking-[0.12em] text-ink-mute">cm lying</span>
        </span>
      </h2>
      <input
        type="range"
        min="0"
        max="100"
        step="1"
        value={Math.round(Number(value))}
        onChange={(e) => onChange(Number(e.target.value))}
        className="lever mt-3"
        style={{ "--pct": `${pct}%` }}
        aria-label="Lying snow depth in cm"
        aria-valuetext={`${Math.round(Number(value))} centimetres, ${snowWord(value)}`}
      />
      <div className="flex justify-between font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute" aria-hidden="true">
        <span>0 cm</span>
        <span>100 cm</span>
      </div>
      <div className="mt-3 flex flex-wrap gap-1.5">
        {chips.map((c) => (
          <button
            key={c.label}
            type="button"
            onClick={() => onChange(c.v)}
            className={`inline-flex min-h-[38px] items-center rounded-full border px-3 py-1.5 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] transition ${
              Math.round(Number(value)) === c.v
                ? "border-glacier bg-glacier/20 text-white"
                : "border-white/12 text-ink-soft hover:border-white/35 hover:text-white"
            }`}
          >
            {c.label}
          </button>
        ))}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={chains}
        aria-label="Snow chains (hypothetical)"
        onClick={() => onChains(!chains)}
        className="mt-3.5 flex w-full items-center justify-between gap-3 rounded-[10px] border border-white/12 bg-white/[0.03] px-3 py-2.5 text-left"
      >
        <span>
          <span className="block text-[12.5px] font-semibold text-ink">Snow chains (hypothetical)</span>
          <span className="mt-0.5 block text-[10.5px] leading-snug text-ink-mute">
            Assumption, not validated: chains lower the closure threshold on minor roads by half. Higher road classes are unchanged.
          </span>
        </span>
        <span className={`relative h-6 w-11 shrink-0 rounded-full border transition ${chains ? "border-glacier bg-glacier/40" : "border-white/20 bg-white/10"}`} aria-hidden="true">
          <span className={`absolute top-1/2 h-4 w-4 -translate-y-1/2 rounded-full bg-white transition-all ${chains ? "left-[22px]" : "left-[3px]"}`} />
        </span>
      </button>
      <p className="mt-2.5 text-[11px] leading-relaxed text-ink-mute">
        {isForecast
          ? "Depth starts at the current forecast's modelled snow depth at Gulmarg town - a forecast, not a gauge reading."
          : "Depth is set by you for a what-if scenario, not a weather forecast."}
      </p>
    </section>
  );
}

/* -------------------------------------------------------------------------- care */

export function CareCard({ result, loading, who = "you" }) {
  if (!result) return null;
  const rc = result.recommended_care;
  const eta = fmtEta(rc.snow_eta_min);
  const impact = result.citizen_impact || {};
  const risk = impact.risk_level || "low";
  const riskColor =
    risk === "critical" ? "border-signal/60 text-[#ffb3a3]" : risk === "high" ? "border-[#fb923c]/60 text-[#fdba74]" : risk === "moderate" ? "border-ochre/60 text-ochre" : "border-moss/60 text-moss";
  const closed = rc.vehicle_accessible === false;
  return (
    <section className="sheet relative overflow-hidden px-4 pb-4 pt-5" data-care-card>
      <span className={`pointer-events-none absolute inset-x-0 top-0 h-[3px] ${closed ? "bg-gradient-to-r from-signal via-[#fb923c] to-violet" : "bg-gradient-to-r from-moss via-glacier to-violet"}`} aria-hidden="true" />
      <div className="flex items-start justify-between gap-3">
        <p className="kicker text-signal">Step 4 · Best mapped place for care</p>
        {loading && <span className="font-mono text-[8px] uppercase tracking-[0.12em] text-glacier">Updating…</span>}
      </div>
      <div className="mt-2 flex items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-display text-[23px] font-semibold leading-tight tracking-[-0.01em] text-white" data-care-name>
            {rc.hub.name}
          </h2>
          <p className="mt-1 text-[11.5px] leading-snug text-ink-soft">{rc.capability}</p>
        </div>
        <span className={`chip shrink-0 ${riskColor}`}>{RISK_LABEL[risk] || risk} risk</span>
      </div>

      <div className="mt-3 flex items-end gap-2">
        <span className={`font-display text-[64px] font-semibold leading-[0.82] tracking-[-0.035em] ${closed ? "hero-num-signal" : "hero-num"}`} data-care-eta>
          {eta.value}
        </span>
        <div className="mb-1.5">
          <span className="block font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-ink-mute">{eta.unit}</span>
          {eta.sub && <span className="mt-0.5 block font-mono text-[9px] uppercase tracking-[0.08em] text-ink-soft">{eta.sub}</span>}
        </div>
      </div>
      <p className="mt-1.5 font-mono text-[9px] uppercase tracking-[0.1em] text-ink-soft">
        Time to reach {who} in this snow
      </p>

      <dl className="mt-3.5 grid grid-cols-3 gap-2">
        <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-2.5 py-2">
          <dt className="font-mono text-[7.5px] font-medium uppercase leading-snug tracking-[0.12em] text-ink-mute">Clear weather</dt>
          <dd className="mt-1 font-display text-[17px] font-semibold leading-none text-ink">{fmtMin(rc.clear_eta_min)}</dd>
        </div>
        <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-2.5 py-2">
          <dt className="font-mono text-[7.5px] font-medium uppercase leading-snug tracking-[0.12em] text-ink-mute">Snow adds</dt>
          <dd className="mt-1 font-display text-[17px] font-semibold leading-none text-ink">+{fmtMin(rc.delay_min)}</dd>
        </div>
        <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-2.5 py-2">
          <dt className="font-mono text-[7.5px] font-medium uppercase leading-snug tracking-[0.12em] text-ink-mute">Vehicle access</dt>
          <dd className={`mt-1 font-display text-[17px] font-semibold leading-none ${closed ? "text-[#ffb3a3]" : "text-moss"}`}>
            {closed ? "No" : "Yes"}
          </dd>
        </div>
      </dl>

      <p className="mt-3 rounded-[9px] border border-white/10 bg-white/[0.03] px-3 py-2.5 text-[12px] leading-relaxed text-ink-soft" data-impact-text>
        {impact.road_status_text}
      </p>
      {rc.why && (
        <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
          <span className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-soft">Why this place · </span>
          {rc.why}
        </p>
      )}
    </section>
  );
}

export function AlternativesList({ options, penaltyInfo }) {
  if (!Array.isArray(options) || !options.length) return null;
  const clinic = penaltyInfo?.clinic_penalty_min ?? 12;
  const walk = penaltyInfo?.walk_only_penalty_min ?? 45;
  return (
    <section className="sheet px-4 pb-4 pt-4" data-alternatives>
      <p className="kicker">Every mapped place, ranked</p>
      <ul className="mt-2.5 flex flex-col gap-1.5">
        {options.map((o) => {
          const on = o.recommended;
          return (
            <li
              key={o.hub.id}
              className={`flex items-center justify-between gap-3 rounded-[10px] border px-3 py-2.5 ${
                on ? "border-glacier/50 bg-glacier/[0.1]" : "border-white/10 bg-white/[0.025]"
              }`}
            >
              <div className="min-w-0">
                <p className={`truncate text-[12.5px] font-semibold leading-tight ${on ? "text-white" : "text-ink"}`}>
                  {o.hub.name}
                  {on && <span className="ml-2 rounded-full border border-glacier/60 px-1.5 py-0.5 font-mono text-[7px] font-semibold uppercase tracking-[0.1em] text-[#9ed9ff]">Recommended</span>}
                </p>
                <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                  {o.nursing_home || o.hub.nursing_home ? "Nursing home · not a hospital · last priority" : o.hub.type} · {o.vehicle_accessible ? "vehicle can reach" : "no vehicle access"}
                  {o.hub.operational_status ? ` · ${o.hub.operational_status}` : ""}
                </p>
              </div>
              <div className="shrink-0 text-right">
                <p className="font-display text-[19px] font-semibold leading-none text-white">{fmtMin(o.snow_eta_min)}</p>
                <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">clear {fmtMin(o.clear_eta_min)}</p>
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-2.5 text-[10.5px] leading-relaxed text-ink-mute">
        Score = travel time in this snow + {clinic} min for a clinic (first aid, not definitive care) + a nursing-home
        penalty (a nursing home is not a hospital, so it is always ranked last) + {walk} min when no vehicle can get
        through. Police posts are excluded. Ranking is simulation only, not medical advice. Every mapped facility is an
        OpenStreetMap community record (checked against OSM; that does not confirm it is open or staffed).
      </p>
    </section>
  );
}

export function NearestHospital({ nh }) {
  if (!nh || !nh.hub) return null;
  return (
    <section className="sheet px-4 pb-4 pt-4" data-nearest-hospital>
      <p className="kicker text-[#c4b5fd]">If it needs a hospital</p>
      <div className="mt-2 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate font-display text-[17px] font-semibold leading-tight text-white">{nh.hub.name}</p>
          <p className="mt-0.5 text-[11px] leading-snug text-ink-soft">{nh.capability}</p>
          <p className="mt-1 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
            nearest hospital on the map · {nh.vehicle_accessible ? "vehicle can reach" : "no vehicle access in this snow"}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className="font-display text-[25px] font-semibold leading-none text-white">{fmMinPlain(nh.snow_eta_min)}</p>
          <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">clear {fmtMin(nh.clear_eta_min)}</p>
        </div>
      </div>
    </section>
  );
}

function fmMinPlain(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n >= 100 ? `${Math.round(n)} min` : `${n.toFixed(1)} min`;
}

/* ------------------------------------------------------------------------- delay */

/** Sum route length by leg from delay rows (vehicle / foot / approach). */
function kmByLeg(byClass) {
  const out = { vehicle: 0, foot: 0, approach: 0, other: 0 };
  for (const r of byClass || []) {
    const km = Number(r.length_km);
    if (!Number.isFinite(km)) continue;
    if (r.leg in out) out[r.leg] += km;
    else out.other += km;
  }
  return out;
}

export function routeLine(careRoute) {
  if (!careRoute) return "";
  const rows = careRoute.route_delay?.by_class || [];
  const km = kmByLeg(rows);
  const bits = [];
  if (km.vehicle > 0.005) bits.push(`Drive ${fmtKm(km.vehicle)} on open road.`);
  else bits.push("No road on this route is open to vehicles at this depth.");
  if (km.foot > 0.005) bits.push(`${km.vehicle > 0.005 ? "Then walk" : "Walk"} ${fmtKm(km.foot)} where the road class is shut.`);
  if (km.approach > 0.005) bits.push(`Last ${fmtDistance(km.approach * 1000)} is a foot approach to the door.`);
  if (careRoute.bridges > 0) bits.push(`${careRoute.bridges} bridge${careRoute.bridges > 1 ? "s" : ""} crossed.`);
  return bits.join(" ");
}

export function DelayCard({ careRoute, delayModel, hubName }) {
  if (!careRoute) return null;
  const rows = careRoute.route_delay?.by_class || [];
  const total = careRoute.route_delay || {};
  return (
    <div className="mt-3" data-route-delay>
      <div className="flex flex-wrap items-end justify-between gap-2">
        <p className="text-[12px] leading-relaxed text-ink-soft">
          <span className="font-semibold text-ink">Route to {hubName}: </span>
          {routeLine(careRoute)}
        </p>
      </div>
      <div className="mt-2.5 flex flex-wrap gap-1.5 font-mono text-[8.5px] uppercase tracking-[0.08em]">
        <span className="rounded-full border border-white/12 px-2 py-1 text-ink-soft">{fmtKm(careRoute.distance_km)} total</span>
        <span className="rounded-full border border-white/12 px-2 py-1 text-ink-soft">clear {fmtMin(total.base_min)}</span>
        <span className="rounded-full border border-white/12 px-2 py-1 text-ink-soft">in snow {fmtMin(total.snow_min)}</span>
        <span className="rounded-full border border-[#fb923c]/50 px-2 py-1 text-[#fdba74]">+{fmtMin(total.added_min)} delay</span>
      </div>
      {rows.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1.5">
          {rows.map((r, i) => {
            const c = delayColor(r);
            const km = Number(r.length_km);
            const pct = Math.max(4, Math.min(100, (km / (Number(careRoute.distance_km) || 1)) * 100));
            return (
              <li key={`${r.road_class}-${r.leg}-${i}`} className="rounded-[9px] border border-white/10 bg-[#0a1220]/70 px-3 py-2">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="flex min-w-0 items-center gap-2 text-[11.5px] font-medium text-ink">
                    <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: c }} aria-hidden="true" />
                    <span className="truncate">{r.road_class_label}</span>
                  </span>
                  <span className="shrink-0 font-mono text-[10px] text-ink-soft">
                    {fmtKm(km)} · +{fmtMin(r.added_min)}
                  </span>
                </div>
                <p className="mt-0.5 font-mono text-[8px] uppercase leading-snug tracking-[0.08em] text-ink-mute">
                  {r.leg === "foot" ? "walked" : r.leg === "approach" ? "foot approach" : "driven"}
                  {r.closed ? ` · road class shut above ${Math.round(r.closure_threshold_cm)} cm` : ""}
                  {r.speed_snow_kph != null ? ` · modelled at ${Number(r.speed_snow_kph).toFixed(0)} km/h in snow` : ""}
                </p>
                <div className="mt-1.5 h-[3px] w-full overflow-hidden rounded-full bg-white/[0.06]" aria-hidden="true">
                  <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: c }} />
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {delayModel?.note && (
        <p className="mt-2.5 text-[11px] leading-relaxed text-ink-mute">{delayModel.note}</p>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------------ valley */

export function OutlookCard({ valley, forecastCm }) {
  const pred = valley?.prediction;
  const model = valley?.model || {};
  const fallback = valley?.fallback || {};
  const cmp = valley?.comparison?.network_minus_surrogate || null;
  if (!pred) return null;
  // n_over_4h is deliberately never shown: that head is a constant in the fitted model.
  const nSett = pred.n_settlements != null ? pred.n_settlements : 52;
  const tiles = [
    { l: "Fresh snow \u00b7 heaviest 24 h", k: "loading_snow_cm", u: "cm", dec: 1 },
    { l: "Snow at the valley floor", k: "valley_snow_cm", u: "cm", dec: 1 },
    { l: "Median journey to care", k: "median_effective_min", u: "min", dec: 1 },
    { l: "Slowest tenth", k: "p90_effective_min", u: "min", dec: 1 },
    { l: "Over 2 h from care", k: "n_over_2h", u: `of ${nSett}`, dec: 0 },
    { l: "Losing vehicle access", k: "n_losing_access", u: `of ${nSett}`, dec: 0 },
  ];
  const r2 = model.mean_heldout_r2 != null ? Number(model.mean_heldout_r2).toFixed(3) : "\u2014";
  const nRuns = model.n_samples ?? "\u2014";
  return (
    <section className="sheet px-4 pb-4 pt-4" data-outlook-card data-outlook-method={valley?.method || ""}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="kicker text-signal">The whole valley</p>
          <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">KangriNAV outlook \u00b7 forecast as issued</h2>
        </div>
        <a href={LAB_URL} className="btn shrink-0 border-[#c4b5fd]/50 px-3 text-[#e4dcff] hover:border-[#c4b5fd] hover:bg-violet hover:text-[#12082b]" data-lab-link>
          KangriLAB \u2197
        </a>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2">
        {tiles.map((t) => (
          <div key={t.k} className="rounded-[9px] border border-white/10 bg-white/[0.035] px-3 py-2.5">
            <p className="font-mono text-[7.5px] font-medium uppercase leading-snug tracking-[0.12em] text-ink-mute">{t.l}</p>
            <p className="mt-1.5 font-display text-[24px] font-semibold leading-none text-white">
              {fmtVal(pred[t.k], t.dec)}
              <span className="ml-1 font-mono text-[8px] font-normal uppercase tracking-[0.1em] text-ink-mute">{t.u}</span>
            </p>
          </div>
        ))}
      </div>
      {fallback.used && (
        <p className="mt-2.5 rounded-[8px] border border-[#fbbf24]/45 bg-[#fbbf24]/[0.07] px-3 py-2 text-[10.5px] leading-relaxed text-[#fde9b8]" data-outlook-fallback>
          {fallback.label || "Surrogate estimate: the full road-network run was unavailable for this request."}
        </p>
      )}
      <p className="mt-2.5 text-[10.5px] leading-relaxed text-ink-mute">
        {fallback.used ? (
          <>Surrogate estimate: the full road-network run was unavailable for this request.</>
        ) : (
          <>
            Full road-network run: the forecast baseline ({forecastCm != null ? `${Math.round(forecastCm)} cm` : "\u2014"} lying snow at
            Gulmarg town) moved by the Storm Lab levers, then Dijkstra from every mapped clinic and hospital over the drivable road graph
            to all {nSett} mapped settlements. A fixed graph calculation, not AI \u2014 and not a weather forecast or live road status.
          </>
        )}{" "}
        The fitted surrogate emulator ({model.family || "gradient boosting"}, {nRuns} training runs, held-out R\u00b2 {r2}) is
        reported beside it as a comparison
        {cmp && cmp.n_losing_access != null
          ? ` (at these levers it differs from the network run by ${fmtVal(Math.abs(cmp.n_losing_access), 1)} settlements losing access)`
          : ""}
        . Push the storm harder in{" "}
        <a href={LAB_URL} className="underline decoration-white/30 underline-offset-2 hover:text-white">KangriLAB</a> to see where
        the valley breaks \u2014 then open that storm here with a link.
      </p>
    </section>
  );
}

function fmtVal(v, dec = 1) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(dec);
}

/* --------------------------------------------------------------------- ai + limits */

export function AiCard({ result, chainsOn }) {
  const model = result?.valley_context?.model || {};
  const rc = result?.care_choice || {};
  const r2 = model.mean_heldout_r2 != null ? Number(model.mean_heldout_r2).toFixed(3) : "\u2014";
  return (
    <section className="sheet px-4 pb-4 pt-4" data-ai-role>
      <p className="kicker text-[#8fd8ff]">What is doing the work</p>
      <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">One road-network model, one fitted emulator</h2>
      <div className="mt-3 flex flex-col gap-2.5 text-[11.5px] leading-relaxed text-ink-soft">
        <div className="rounded-[9px] border border-white/10 bg-white/[0.03] px-3 py-2.5">
          <p className="font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-[#9ed9ff]">1 \u00b7 Road-network model \u2014 routes you and the valley outlook</p>
          <p className="mt-1">
            Dijkstra on the mapped OpenStreetMap road graph with this snow depth&apos;s speed factors and closure thresholds, then every
            mapped clinic and hospital is scored. The same graph run, across all mapped settlements, produces the valley outlook above.
            Not AI: a fixed graph calculation, so the same pin, depth and levers always give the same answer. ETAs are free-flow
            simulation and delays are modelled, not live traffic.
          </p>
        </div>
        <div className="rounded-[9px] border border-white/10 bg-white/[0.03] px-3 py-2.5">
          <p className="font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-[#c4b5fd]">2 \u00b7 Fitted surrogate \u2014 emulator, stress bench and comparison</p>
          <p className="mt-1">
            Gradient-boosted trees ({model.family || "gradient boosting"}, {model.n_samples ?? "\u2014"} full road-network training runs,
            held-out R\u00b2 {r2}) that emulate the road-network model in milliseconds. It is reported beside the valley outlook as a
            comparison, and it powers KangriLAB&apos;s stress bench and response curves. If a full road-network run is unavailable, its
            estimate is shown and labelled as a fallback. A neural-network candidate was trained too and lost the bake-off; it is never
            the outlook model. The surrogate never routes you.
          </p>
        </div>
        <p className="text-[10.5px] text-ink-mute">
          {rc.caveat || "Facility records are OpenStreetMap community records (checked against OSM; presence does not confirm open or staffed status). Simulation ranking only, not medical advice."}
          {chainsOn ? " Snow chains are a hypothetical lever, not a validated model." : ""}
        </p>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <a href={LAB_URL} className="btn flex-1 border-[#c4b5fd]/50 text-[#e4dcff] hover:border-[#c4b5fd] hover:bg-violet hover:text-[#12082b]">
          Open KangriLAB \u2197
        </a>
        <a href={TWIN_URL} className="btn flex-1 border-glacier/50 text-[#9ed9ff] hover:border-glacier hover:bg-glacier hover:text-[#04121e]">
          Digital twin \u2197
        </a>
      </div>
      <p className="mt-2.5 text-[11px] leading-relaxed text-ink-mute">
        KangriNAV phone app \u00b7 KangriLAB \u00b7 KangriNAV digital twin \u2014 three front doors, one API, one model at kangrinav-api.vercel.app
      </p>
    </section>
  );
}
