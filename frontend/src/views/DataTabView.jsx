import { useEffect, useMemo, useRef, useState } from "react";
import { API_URL, AUDIENCE_HEADERS } from "../api.js";
import { downloadFile, toCsv } from "../download.js";

/** 05 — Data view: every dataset the dashboard holds, as tables, plus raw JSON. */

const num = (v, digits = 1) => {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const txt =
    digits === 0
      ? Math.abs(n).toLocaleString("en-GB", { maximumFractionDigits: 0 })
      : Math.abs(n).toFixed(digits);
  return n < 0 ? `−${txt}` : txt;
};

const cm = (v) => {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${Number.isInteger(n) ? n : n.toFixed(1)} cm`;
};

const stampLabel = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })} UTC`;
};

const dateTimeLabel = (iso) => {
  const d = new Date(String(iso).endsWith("Z") || /[+-]\d\d:?\d\d$/.test(String(iso)) ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const date = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
  return `${date} · ${time} UTC`;
};

const dayLabel = (iso) => {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
};

const WMO_CODES = {
  0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
  45: "Fog", 48: "Depositing rime fog",
  51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
  56: "Light freezing drizzle", 57: "Dense freezing drizzle",
  61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
  66: "Light freezing rain", 67: "Heavy freezing rain",
  71: "Slight snow fall", 73: "Moderate snow fall", 75: "Heavy snow fall",
  77: "Snow grains", 80: "Slight rain showers", 81: "Moderate rain showers",
  82: "Violent rain showers", 85: "Slight snow showers", 86: "Heavy snow showers",
  95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
};

const wmo = (c) => WMO_CODES[c] || (c == null ? "—" : `Code ${c}`);

const TARGET_LABELS = {
  loading_snow_cm: "Fresh snow, heaviest 24 h (cm)",
  valley_snow_cm: "Snow at the valley floor (cm, period total)",
  valley_rain_mm: "Rain at the valley floor (mm)",
  median_effective_min: "Median journey to care (min)",
  p90_effective_min: "Slowest tenth, journey to care (min)",
  n_over_2h: "Settlements over 2 h from care (count)",
  n_over_4h: "Settlements over 4 h from care (count)",
  n_losing_access: "Settlements losing vehicle access (count)",
};

const HN = ({ children, className = "" }) => (
  <th
    scope="col"
    className={`whitespace-nowrap py-1.5 pr-4 text-left font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute ${className}`}
  >
    {children}
  </th>
);

const HOUR_COLS = [
  { key: "temperature_c", label: "Temp °C", digits: 1 },
  { key: "snowfall_cm", label: "Snowfall cm", digits: 2 },
  { key: "precipitation_mm", label: "Precip mm", digits: 1 },
  { key: "snow_depth_m", label: "Depth m", digits: 2 },
  { key: "freezing_level_m", label: "Freezing lvl m", digits: 0 },
  { key: "wind_kph", label: "Wind km/h", digits: 1 },
  { key: "cloud_pct", label: "Cloud %", digits: 0 },
];

function Frame({ children }) {
  return (
    <div className="thin-scroll h-full overflow-y-auto bg-[#070c18]">
      <div className="mx-auto flex w-full max-w-[1180px] flex-col gap-3 px-3 py-4 sm:gap-4 sm:px-5 sm:py-6">
        {children}
      </div>
    </div>
  );
}

function Section({ kicker, title, note, children, right }) {
  return (
    <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p className="kicker">{kicker}</p>
          <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
            {title}
          </h3>
        </div>
        {right}
      </div>
      {note && <p className="mt-2 max-w-[80ch] text-[12px] leading-relaxed text-ink-soft">{note}</p>}
      <div className="mt-4 border-t border-ink/15 pt-4">{children}</div>
    </section>
  );
}

function RawLink({ path }) {
  return (
    <a
      href={`${API_URL}${path}`}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-baseline gap-1 border border-ink/25 px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
    >
      {path} <span aria-hidden="true">↗</span>
    </a>
  );
}

/** Download the table's rows as a CSV file (client-side, no backend call). */
function CsvButton({ onClick, label = "Download CSV", title }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title || label}
      className="inline-flex items-baseline gap-1 border border-ink/25 px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
    >
      {label} <span aria-hidden="true">↓</span>
    </button>
  );
}

/** Table wrapper that scrolls horizontally on narrow screens. */
function Scroll({ min = 720, children }) {
  return (
    <div className="thin-scroll overflow-x-auto">
      <div style={{ minWidth: min }}>{children}</div>
    </div>
  );
}

export default function DataTabView({ meta, metaError, onRetryMeta, forecast, forecastError, onRetryForecast, grid }) {
  const [situation, setSituation] = useState(null);
  const [surrogate, setSurrogate] = useState(null);
  const [sideError, setSideError] = useState(null);
  const [hourLimit, setHourLimit] = useState(24);
  const [hubFilter, setHubFilter] = useState("all");
  const [hubQuery, setHubQuery] = useState("");
  const sitAttempts = useRef(0);
  const surAttempts = useRef(0);
  const [sideSeq, setSideSeq] = useState(0);
  const [sideRetries, setSideRetries] = useState({ sit: 0, sur: 0 });

  // /situation and /surrogate are not loaded by App: fetch them when the tab needs them.
  useEffect(() => {
    let cancelled = false;
    let t1 = null;
    let t2 = null;
    (async () => {
      try {
        const res = await fetch(`${API_URL}/v1/situation`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const j = await res.json();
        if (cancelled) return;
        sitAttempts.current = 0;
        setSituation(j);
      } catch (e) {
        if (cancelled) return;
        if (sitAttempts.current < 20) {
          sitAttempts.current += 1;
          t1 = window.setTimeout(() => setSideRetries((s) => ({ ...s, sit: s.sit + 1 })), 3000);
        } else setSideError(e.message || "network error");
      }
    })();
    (async () => {
      try {
        const res = await fetch(`${API_URL}/v1/surrogate`, { headers: AUDIENCE_HEADERS });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const j = await res.json();
        if (cancelled) return;
        surAttempts.current = 0;
        setSurrogate(j);
      } catch (e) {
        if (cancelled) return;
        if (surAttempts.current < 20) {
          surAttempts.current += 1;
          t2 = window.setTimeout(() => setSideRetries((s) => ({ ...s, sur: s.sur + 1 })), 3000);
        } else setSideError(e.message || "network error");
      }
    })();
    return () => {
      cancelled = true;
      if (t1) window.clearTimeout(t1);
      if (t2) window.clearTimeout(t2);
    };
  }, [sideRetries.sit, sideRetries.sur, sideSeq]);

  const hourly = useMemo(() => {
    const f = forecast;
    if (!f?.available || !Array.isArray(f.times)) return [];
    const h = f.hourly || {};
    return f.times.map((t, i) => ({
      time: t,
      temperature_c: h.temperature_c?.[i],
      snowfall_cm: h.snowfall_cm?.[i],
      precipitation_mm: h.precipitation_mm?.[i],
      snow_depth_m: h.snow_depth_m?.[i],
      freezing_level_m: h.freezing_level_m?.[i],
      wind_kph: h.wind_kph?.[i],
      cloud_pct: h.cloud_pct?.[i],
      weather_code: h.weather_code?.[i],
    }));
  }, [forecast]);

  if (metaError && !meta) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Data unavailable</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{metaError}</p>
          <button
            type="button"
            onClick={onRetryMeta}
            className="mt-3 border border-ink bg-ink px-3 py-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </section>
      </Frame>
    );
  }
  if (!meta) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker">05 — Data</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Loading the dataset metadata…</p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </section>
      </Frame>
    );
  }

  const f = forecast?.available ? forecast : null;
  const graph = meta.graph || {};
  const terrain = meta.terrain || {};
  const tstats = terrain.stats || {};
  const hubs = Array.isArray(meta.hubs) ? meta.hubs : [];
  const responders = Array.isArray(meta.responders) ? meta.responders : [];
  const osmVer = meta.osm_verification || null;
  const fcLive = f?.source === "live";
  const fcObs = f?.observation || null;
  const hubTypes = [...new Set(hubs.map((h) => h.type))];
  const hubNeedle = hubQuery.trim().toLowerCase();
  const shownHubs = hubs.filter(
    (h) =>
      (hubFilter === "all" || h.type === hubFilter) &&
      (!hubNeedle ||
        `${h.name} ${h.type} ${h.osm_id} ${h.operational_status || ""}`.toLowerCase().includes(hubNeedle))
  );
  const surroMeta = meta.storm_lab?.surrogate || null;
  const metrics = surroMeta?.metrics || {};
  const bounds = surroMeta?.bounds || {};
  const specList = Object.entries(meta.storm_lab?.param_specs || {});
  const sitPlaces = Array.isArray(situation?.places) ? situation.places : [];
  const roadClasses = Array.isArray(situation?.road_classes) ? situation.road_classes : [];
  const shownHours = hourly.slice(0, hourLimit);
  const daily = Array.isArray(f?.daily) ? f.daily : [];
  const nowIdx = f?.now_index;

  const downloadHourlyCsv = () => {
    if (!hourly.length) return;
    const rows = [["time_utc", ...HOUR_COLS.map((c) => c.key), "weather_code", "weather"]];
    for (const r of hourly) {
      rows.push([r.time, ...HOUR_COLS.map((c) => r[c.key]), r.weather_code, wmo(r.weather_code)]);
    }
    downloadFile("kangrinav-forecast-hourly.csv", toCsv(rows), "text/csv");
  };
  const downloadHubsCsv = () => {
    if (!shownHubs.length) return;
    const rows = [["id", "name", "type", "lat", "lng", "elevation_m", "osm_id", "operational_status"]];
    for (const h of shownHubs) {
      rows.push([h.id, h.name, h.type, h.lat, h.lng, h.elevation_m, h.osm_id, h.operational_status]);
    }
    downloadFile("kangrinav-hubs.csv", toCsv(rows), "text/csv");
  };

  return (
    <Frame>
      {/* ---------------- header ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker text-signal">05 — Data</p>
            <h2 className="mt-2 font-display text-[32px] font-semibold leading-[1.0] tracking-[-0.02em] text-ink sm:text-[42px]">
              Every dataset, laid out
            </h2>
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <RawLink path="/v1/meta" />
            <RawLink path="/v1/forecast" />
            <RawLink path="/v1/situation" />
            <RawLink path="/v1/hubs" />
            <RawLink path="/v1/surrogate" />
            <RawLink path="/v1/terrain-grid" />
            <RawLink path="/docs" />
          </div>
        </div>
        <p className="mt-3 max-w-[76ch] text-[13px] leading-relaxed text-ink-soft">
          The tables below are the backend&apos;s own numbers, exactly as the dashboard receives
          them. The weather is fetched live from Open-Meteo when reachable (the bundled cached
          snapshot is the labelled fallback); it is a forecast, not an observation, and snow depth is
          modelled, not measured. The facilities are OpenStreetMap community records checked against
          OSM, and every travel time is a simulation. No live road-closure or traffic feed is
          connected.
        </p>
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1.5 border-t border-ink/15 pt-3 font-mono text-[9.5px] uppercase tracking-[0.1em] text-ink-mute">
          <span>
            Forecast source{" "}
            <span className="text-ink-soft" data-forecast-source={f?.source || "snapshot"}>
              {f ? (fcLive ? "live Open-Meteo" : "cached snapshot (fallback)") : "—"}
            </span>
          </span>
          <span>
            {fcLive ? "Fetched" : "Snapshot retrieved"} <span className="text-ink-soft">{stampLabel(f?.retrieved_at_utc)}</span>
          </span>
          <span>
            Observation <span className="text-ink-soft">{fcObs ? `${fcObs.icao || "VISR"} METAR ${fcObs.temperature_c ?? "—"}°C (regional, not Gulmarg)` : "unavailable"}</span>
          </span>
          <span>
            Surrogate <span className="text-ink-soft">{surroMeta?.family || "—"} · R² {num(surroMeta?.mean_heldout_r2, 3)}</span>
          </span>
          <span>
            Hubs <span className="text-ink-soft">{hubs.length} OSM records{osmVer?.checked_at_utc ? ` · checked ${stampLabel(osmVer.checked_at_utc)}` : ""}</span>
          </span>
        </div>
      </section>

      {/* ---------------- forecast hourly ---------------- */}
      <Section
        kicker={f && fcLive ? "Live forecast · hourly series" : "Forecast · hourly series (cached fallback)"}
        title="Open-Meteo at Gulmarg town, hour by hour"
        note={
          f
            ? `${f.provider || "Open-Meteo"} · ${hourly.length} hourly points (${String(f.period || "").replace(" to ", " → ")}) · ${fcLive ? `fetched live ${stampLabel(f.retrieved_at_utc)}` : `cached snapshot retrieved ${stampLabel(f.retrieved_at_utc)}; live fetch unavailable${f.live_error ? ` (${f.live_error})` : ""}`} — a forecast (model output), not an observation; snow depth is modelled, not measured.`
            : forecastError || "The forecast is not loaded yet."
        }
        right={
          <div className="flex flex-wrap items-center gap-2">
            {!f && onRetryForecast && (
              <button
                type="button"
                onClick={onRetryForecast}
                className="border border-ink bg-ink px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
              >
                Retry forecast
              </button>
            )}
            {f && hourly.length > 0 && (
              <CsvButton
                onClick={downloadHourlyCsv}
                label="Hourly CSV"
                title={`Download all ${hourly.length} hourly rows as CSV`}
              />
            )}
            <RawLink path="/v1/forecast" />
          </div>
        }
      >
        {f ? (
          <>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                ["Forecast hour (now_index)", `${nowIdx ?? "—"} · ${f.now ? dateTimeLabel(f.now) : "—"}`],
                ["Snowline", f.snowline_m != null ? `${num(f.snowline_m, 0)} m` : "—"],
                ["Snow possible", f.snow_possible ? "Yes — snow above the snowline" : "No — snowline above the terrain"],
                ["Current lying snow (depth)", cm(Number(f.current?.snow_depth_m) * 100)],
              ].map(([k, v]) => (
                <div key={k} className="border-l-2 border-ink/20 pl-3">
                  <p className="font-mono text-[8.5px] uppercase tracking-[0.13em] text-ink-mute">{k}</p>
                  <p className="mt-1 text-[12.5px] font-semibold leading-snug text-ink">{v}</p>
                </div>
              ))}
            </div>
            <Scroll min={860}>
              <table className="mt-4 w-full border-collapse text-left" data-table="forecast-hourly">
                <thead>
                  <tr className="border-b border-ink/20">
                    <HN>Time (UTC)</HN>
                    {HOUR_COLS.map((c) => (
                      <HN key={c.key} className="text-right">
                        {c.label}
                      </HN>
                    ))}
                    <HN>Weather (WMO)</HN>
                  </tr>
                </thead>
                <tbody>
                  {shownHours.map((r, i) => {
                    const isNow = i === nowIdx;
                    return (
                      <tr
                        key={r.time || i}
                        className={`border-b border-ink/10 last:border-b-0 ${isNow ? "bg-signal-soft/60" : ""}`}
                      >
                        <th scope="row" className="whitespace-nowrap py-1.5 pr-4 font-mono text-[10.5px] font-medium text-ink">
                          {dateTimeLabel(r.time)}
                          {isNow && (
                            <span className="ml-2 border border-signal/50 px-1 py-0.5 font-mono text-[7.5px] uppercase tracking-[0.1em] text-signal-dark">
                              Forecast hour
                            </span>
                          )}
                        </th>
                        {HOUR_COLS.map((c) => (
                          <td key={c.key} className="whitespace-nowrap py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">
                            {num(r[c.key], c.digits)}
                          </td>
                        ))}
                        <td className="whitespace-nowrap py-1.5 font-mono text-[10px] text-ink-mute">
                          {r.weather_code ?? "—"} · {wmo(r.weather_code)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </Scroll>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {hourLimit < hourly.length ? (
                <>
                  <button
                    type="button"
                    onClick={() => setHourLimit(hourly.length)}
                    className="border border-ink bg-ink px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
                  >
                    Show all {hourly.length} hours
                  </button>
                  <button
                    type="button"
                    onClick={() => setHourLimit((n) => Math.min(hourly.length, n + 24))}
                    className="border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
                  >
                    +24 more
                  </button>
                  <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">
                    Showing {shownHours.length} of {hourly.length}
                  </span>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => setHourLimit(24)}
                    className="border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
                  >
                    Collapse to 24 hours
                  </button>
                  <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">
                    All {hourly.length} hours shown
                  </span>
                </>
              )}
            </div>
            <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
              Units as issued by Open-Meteo: temperature °C, snowfall cm, precipitation mm, snow depth
              m, freezing level m, wind km/h, cloud %. Weather text mirrors the backend&apos;s WMO
              code map (backend/engine.py WMO_CODES).
            </p>
          </>
        ) : (
          <p className="border-l-2 border-ochre bg-paper-dark/60 px-3 py-2 text-[11.5px] leading-snug text-ink-soft">
            {forecastError || "The forecast has not loaded."}
          </p>
        )}
      </Section>

      {/* ---------------- forecast daily ---------------- */}
      <Section
        kicker={f && fcLive ? "Live forecast · daily summary" : "Forecast · daily summary (cached fallback)"}
        title="Day by day"
        note="Snowfall, precipitation, temperature range, peak wind, peak freezing level and weather text for each forecast day."
        right={<RawLink path="/v1/forecast" />}
      >
        {daily.length > 0 ? (
          <Scroll min={760}>
            <table className="w-full border-collapse text-left" data-table="forecast-daily">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Date</HN>
                  <HN className="text-right">Snowfall cm</HN>
                  <HN className="text-right">Precip mm</HN>
                  <HN className="text-right">Min °C</HN>
                  <HN className="text-right">Max °C</HN>
                  <HN className="text-right">Wind max km/h</HN>
                  <HN className="text-right">Freezing lvl max m</HN>
                  <HN>Weather</HN>
                </tr>
              </thead>
              <tbody>
                {daily.map((d) => (
                  <tr key={d.date} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="whitespace-nowrap py-2 pr-4 font-mono text-[10.5px] font-medium text-ink">
                      {dayLabel(d.date)}
                    </th>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.snowfall_cm, 2)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.precip_mm, 1)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.tmin_c, 1)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.tmax_c, 1)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.wind_max_kph, 1)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(d.freezing_level_max_m, 0)}</td>
                    <td className="whitespace-nowrap py-2 text-[11px] text-ink-soft">{d.weather || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">No daily rows loaded.</p>
        )}
      </Section>

      {/* ---------------- real situation: places ---------------- */}
      <Section
        kicker="Real situation · reference places"
        title="The current forecast as issued, run through the road model"
        note={
          situation?.available === false
            ? situation.reason || "No forecast is available from the backend (live fetch failed and no snapshot is bundled)."
            : situation
              ? `Forecast hour ${stampLabel(situation.forecast?.now)} · lying snow ${cm(situation.lying_snow_cm)} · snowing ${situation.snowing ? "yes" : "no"} · regime ${situation.regime || "—"} · chains off.`
              : sideError
                ? `Could not load /situation (${sideError}).`
                : "Loading /situation…"
        }
        right={
          <div className="flex items-center gap-2">
            {!situation && (
              <button
                type="button"
                onClick={() => setSideSeq((s) => s + 1)}
                className="border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
              >
                Retry
              </button>
            )}
            <RawLink path="/v1/situation" />
          </div>
        }
      >
        {sitPlaces.length > 0 ? (
          <Scroll min={900}>
            <table className="w-full border-collapse text-left" data-table="situation-places">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Place</HN>
                  <HN className="text-right">Lat, lng</HN>
                  <HN className="text-right">Clear min</HN>
                  <HN className="text-right">Snow min</HN>
                  <HN className="text-right">Delay min</HN>
                  <HN className="text-right">× delay</HN>
                  <HN className="text-right">Distance km</HN>
                  <HN>Nearest mapped responder</HN>
                  <HN>Mode · road status</HN>
                </tr>
              </thead>
              <tbody>
                {sitPlaces.map((p) => {
                  if (p.error) {
                    return (
                      <tr key={p.id || p.name} className="border-b border-ink/10 last:border-b-0">
                        <th scope="row" className="py-2 pr-4 text-[11.5px] font-semibold text-ink">{p.name}</th>
                        <td colSpan={8} className="py-2 text-[11px] text-signal-dark">{p.error}</td>
                      </tr>
                    );
                  }
                  return (
                    <tr key={p.id || p.name} className="border-b border-ink/10 last:border-b-0">
                      <th scope="row" className="py-2 pr-4 text-[11.5px] font-medium text-ink">
                        {p.name}
                        <span className="mt-0.5 block font-mono text-[9px] font-normal text-ink-mute">{p.note}</span>
                      </th>
                      <td className="whitespace-nowrap py-2 pr-4 text-right font-mono text-[10px] text-ink-soft">
                        {num(p.lat, 5)}, {num(p.lng, 5)}
                      </td>
                      <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(p.baseline_eta_min, 1)}</td>
                      <td className="py-2 pr-4 text-right font-mono text-[10.5px] font-semibold text-ink">{num(p.snow_eta_min, 1)}</td>
                      <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(p.delay_min, 1)}</td>
                      <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(p.delay_multiplier, 2)}</td>
                      <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(p.route_summary?.distance_km, 2)}</td>
                      <td className="py-2 pr-4 text-[11px] text-ink">
                        {p.nearest_hub?.name || "—"}
                        {p.nearest_hub?.type ? <span className="block font-mono text-[9px] text-ink-mute">{p.nearest_hub.type} · OSM record (community data)</span> : null}
                      </td>
                      <td className="max-w-[300px] py-2 text-[10.5px] leading-snug text-ink-soft">
                        <span className="font-mono text-[9px] uppercase tracking-[0.08em] text-ink-mute">{p.off_road_rescue ? "off-road foot approach" : p.eta_mode || "—"}</span>
                        <span className="mt-0.5 block">{p.citizen_impact?.road_status_text || "—"}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">{sideError ? `Could not load /situation (${sideError}).` : "Loading /situation…"}</p>
        )}
        <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
          Times are free-flow simulation estimates at the current forecast&apos;s lying snow, not live
          dispatch times. Each place&apos;s full route (route_coords, route_legs) is in /situation.
        </p>
      </Section>

      {/* ---------------- road classes ---------------- */}
      <Section
        kicker="Real situation · road classes"
        title="Which road classes are shut at the forecast's lying snow"
        note="KangriNAV planning thresholds applied to the forecast's own snow depth — not published road-authority criteria, not a live closure report, and no live traffic feed is connected. Official advisories: trafficpolice.jk.gov.in/advisory.html."
        right={<RawLink path="/v1/situation" />}
      >
        {roadClasses.length > 0 ? (
          <Scroll min={560}>
            <table className="w-full border-collapse text-left" data-table="road-classes">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Road class</HN>
                  <HN className="text-right">Shuts at ≥ cm</HN>
                  <HN>At {cm(situation?.lying_snow_cm)}</HN>
                  <HN className="text-right">Speed factor</HN>
                </tr>
              </thead>
              <tbody>
                {roadClasses.map((c) => (
                  <tr key={c.class} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-2 pr-4 text-[11.5px] font-medium text-ink">
                      {c.label}
                      <span className="ml-2 font-mono text-[9px] font-normal text-ink-mute">{c.class}</span>
                    </th>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(c.closes_at_cm, 0)}</td>
                    <td className="py-2 pr-4">
                      {c.closed ? (
                        <span className="border border-signal/60 bg-signal-soft/60 px-1.5 py-0.5 font-mono text-[8px] font-semibold uppercase tracking-[0.1em] text-signal-dark">
                          Shut to vehicles
                        </span>
                      ) : (
                        <span className="border border-moss/50 px-1.5 py-0.5 font-mono text-[8px] font-semibold uppercase tracking-[0.1em] text-moss">
                          Open · slowed
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">×{num(c.factor, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">{sideError ? `Could not load /situation (${sideError}).` : "Loading /situation…"}</p>
        )}
      </Section>

      {/* ---------------- graph & terrain ---------------- */}
      <Section
        kicker="Map data · road graph & terrain"
        title="The OpenStreetMap graph and Copernicus DEM behind every route"
        note="Road graph statistics and elevation-grid statistics from /meta and /terrain-grid. High tracks are excluded from the drivable network as snow-season non-drivable."
        right={
          <div className="flex flex-wrap gap-1.5">
            <RawLink path="/v1/meta" />
            <RawLink path="/v1/terrain-grid" />
          </div>
        }
      >
        <div className="grid gap-6 md:grid-cols-2">
          <div>
            <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Road graph (OpenStreetMap)</p>
            <table className="mt-2 w-full border-collapse text-left" data-table="graph">
              <tbody>
                {[
                  ["Nodes", Number(graph.nodes).toLocaleString("en-GB"), 0],
                  ["Edges", Number(graph.edges).toLocaleString("en-GB"), 0],
                  ["Core nodes", Number(graph.core_nodes).toLocaleString("en-GB"), 0],
                  ["Drivable nodes", Number(graph.drivable_nodes).toLocaleString("en-GB"), 0],
                  ["Drivable edges", Number(graph.drivable_edges).toLocaleString("en-GB"), 0],
                  ["Total mapped road length", `${num(graph.total_length_km, 1)} km`, 0],
                  ["High tracks excluded above", `${num(graph.high_track_elevation_m, 0)} m`, 0],
                  ["Off-road limit from nearest road", `${num(graph.drivable_snap_limit_m, 0)} m`, 0],
                ].map(([k, v]) => (
                  <tr key={k} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-1.5 pr-4 text-[11.5px] font-normal text-ink-soft">{k}</th>
                    <td className="py-1.5 text-right font-mono text-[11px] text-ink">{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {(Array.isArray(graph.warnings) && graph.warnings.length > 0) && (
              <div className="mt-3">
                <p className="font-mono text-[8.5px] uppercase tracking-[0.13em] text-ink-mute">Builder warnings</p>
                <ul className="mt-1 space-y-1">
                  {graph.warnings.map((w, i) => (
                    <li key={i} className="flex gap-2 text-[10.5px] leading-snug text-ink-soft">
                      <span className="mt-[5px] h-[5px] w-[5px] shrink-0 bg-ochre" aria-hidden="true" />
                      <span>{w}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
          <div>
            <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Terrain (Copernicus DEM GLO-30)</p>
            <table className="mt-2 w-full border-collapse text-left" data-table="terrain">
              <tbody>
                {[
                  ["Source", terrain.source || "—"],
                  ["Source grid (rows × cols)", Array.isArray(terrain.shape) ? terrain.shape.join(" × ") : "—"],
                  ["Study bbox (W, S, E, N)", Array.isArray(meta.area?.bbox) ? meta.area.bbox.join(", ") : Array.isArray(terrain.bbox) ? terrain.bbox.join(", ") : "—"],
                  ["Min elevation", `${num(tstats.min_m, 1)} m`],
                  ["Max elevation", `${num(tstats.max_m, 1)} m`],
                  ["Mean elevation", `${num(tstats.mean_m, 1)} m`],
                  ["Median elevation", `${num(tstats.median_m, 1)} m`],
                  ["Relief", `${num(tstats.relief_m, 1)} m`],
                  ["DEM tiles", Array.isArray(terrain.tiles) ? terrain.tiles.join(", ") : "—"],
                  ["Slope method", terrain.slope_method || "—"],
                ].map(([k, v]) => (
                  <tr key={k} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="w-[42%] py-1.5 pr-4 align-top text-[11.5px] font-normal text-ink-soft">{k}</th>
                    <td className="break-words py-1.5 text-right font-mono text-[10.5px] text-ink">{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {grid?.available && (
              <p className="mt-2 font-mono text-[9px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                Snow overlay grid: {grid.rows} × {grid.cols} (downsampled ×{grid.step} from {grid.source_rows} × {grid.source_cols}),
                min {num(grid.min_m, 0)} m, max {num(grid.max_m, 0)} m.
              </p>
            )}
          </div>
        </div>
      </Section>

      {/* ---------------- hubs ---------------- */}
      <Section
        kicker="Facilities · OpenStreetMap records"
        title="Mapped health facilities and police posts — OSM community records"
        note={`${hubs.length} OpenStreetMap hospital, clinic and police records that can be assigned as responders. ${osmVer?.checked_at_utc ? `Checked against live OSM on ${stampLabel(osmVer.checked_at_utc)}: ${osmVer.hubs_checked?.present_in_osm} of ${osmVer.hubs_checked?.count} records were found (${(osmVer.hubs_checked?.missing_from_osm || []).length} missing).` : "Not yet checked against live OSM."} A record being present means OSM has the feature — not that it is open, staffed or equipped.`}
        right={
          <div className="flex flex-wrap items-center gap-1.5">
            {hubs.length > 0 && (
              <CsvButton
                onClick={downloadHubsCsv}
                label="Hubs CSV"
                title="Download the shown hub records as CSV"
              />
            )}
            <RawLink path="/v1/hubs" />
          </div>
        }
      >
        {hubs.length > 0 ? (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
              <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Filter hubs by type">
                {["all", ...hubTypes].map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setHubFilter(t)}
                    aria-pressed={hubFilter === t}
                    className={`border px-2 py-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.12em] transition ${
                      hubFilter === t ? "border-ink bg-ink text-paper" : "border-ink/25 text-ink-soft hover:border-ink hover:text-ink"
                    }`}
                  >
                    {t === "all" ? `All ${hubs.length}` : `${t} ${hubs.filter((h) => h.type === t).length}`}
                  </button>
                ))}
              </div>
              <input
                type="search"
                value={hubQuery}
                onChange={(e) => setHubQuery(e.target.value)}
                placeholder="Search name, type or OSM id…"
                aria-label="Search hubs by name"
                className="min-w-[170px] flex-1 border border-ink/25 bg-paper-light/70 px-2 py-1 font-mono text-[10px] text-ink outline-none placeholder:text-ink-mute/80 focus:border-ink"
              />
            </div>
            <Scroll min={760}>
              <table className="w-full border-collapse text-left" data-table="hubs">
                <thead>
                  <tr className="border-b border-ink/20">
                    <HN>Id</HN>
                    <HN>Name</HN>
                    <HN>Type</HN>
                    <HN className="text-right">Lat, lng</HN>
                    <HN className="text-right">Elevation m</HN>
                    <HN>OSM id</HN>
                    <HN>Status</HN>
                  </tr>
                </thead>
                <tbody>
                  {shownHubs.map((h) => (
                    <tr key={h.id || h.osm_id} className="border-b border-ink/10 last:border-b-0">
                      <td className="whitespace-nowrap py-1.5 pr-4 font-mono text-[10px] text-ink-mute">{h.id}</td>
                      <th scope="row" className="py-1.5 pr-4 text-[11.5px] font-medium text-ink">{h.name}</th>
                      <td className="whitespace-nowrap py-1.5 pr-4 text-[11px] text-ink-soft">{h.type}</td>
                      <td className="whitespace-nowrap py-1.5 pr-4 text-right font-mono text-[10px] text-ink-soft">
                        {num(h.lat, 5)}, {num(h.lng, 5)}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(h.elevation_m, 0)}</td>
                      <td className="whitespace-nowrap py-1.5 pr-4 font-mono text-[10px] text-ink-soft">{h.osm_id}</td>
                      <td className="whitespace-nowrap py-1.5 text-[10.5px] text-ink-mute">{h.operational_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Scroll>
            <p className="mt-2 font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">
              Showing {shownHubs.length} of {hubs.length} records
            </p>
          </>
        ) : (
          <p className="text-[11.5px] text-ink-soft">No hub records loaded.</p>
        )}
      </Section>

      {/* ---------------- mapped emergency responders ---------------- */}
      <Section
        kicker="Emergency responders · checked against OSM"
        title="Ski Patrol and fire stations mapped in OpenStreetMap"
        note={
          responders.length
            ? `${responders.length} mapped records from the live OSM check${osmVer?.checked_at_utc ? ` on ${stampLabel(osmVer.checked_at_utc)}` : ""}: ${responders.filter((r) => r.type === "Ski Patrol" && r.within_study_area).length} Ski Patrol records inside the study area, ${responders.filter((r) => r.type === "Fire station").length} fire stations nearby. These are OSM community records: presence does not confirm the station is open, staffed or equipped. None is part of the routing model or the hospital ranking.`
            : "No OSM responder check has been run for this build. No fire station or Ski Patrol record is shown."
        }
        right={<RawLink path="/v1/hubs" />}
      >
        {responders.length > 0 ? (
          <Scroll min={700}>
            <table className="w-full border-collapse text-left" data-table="responders">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Name</HN>
                  <HN>Type</HN>
                  <HN className="text-right">Lat, lng</HN>
                  <HN className="text-right">From Gulmarg Market</HN>
                  <HN>In study area</HN>
                  <HN>In routing model</HN>
                </tr>
              </thead>
              <tbody>
                {responders.map((r) => (
                  <tr key={r.id || r.osm_id} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-2 pr-4 text-[11.5px] font-medium text-ink">
                      {r.osm_url ? (
                        <a href={r.osm_url} target="_blank" rel="noreferrer" className="underline decoration-ink/30 underline-offset-2 hover:decoration-ink">
                          {r.name}
                        </a>
                      ) : r.name}
                      <span className="mt-0.5 block font-mono text-[9px] font-normal text-ink-mute">{r.osm_id}</span>
                    </th>
                    <td className="py-2 pr-4 font-mono text-[10px] uppercase tracking-[0.06em] text-ink-soft">{r.type}</td>
                    <td className="whitespace-nowrap py-2 pr-4 text-right font-mono text-[10px] text-ink-soft">{num(r.lat, 5)}, {num(r.lng, 5)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(r.distance_from_gulmarg_market_km, 1)} km</td>
                    <td className="py-2 pr-4 font-mono text-[10px] uppercase tracking-[0.06em] text-ink-soft">{r.within_study_area ? "yes" : "no"}</td>
                    <td className="py-2 font-mono text-[10px] uppercase tracking-[0.06em] text-ink-mute">no — informational</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">No mapped responder records loaded.</p>
        )}
        <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
          OSM records checked live via Overpass{osmVer?.osm_base_timestamp ? ` (OSM data timestamp ${osmVer.osm_base_timestamp})` : ""}.
          Ski Patrol and fire stations are not emergency dispatch: in a real emergency call 112 (India ERSS), ambulance 108, fire 101, police 100.
        </p>
      </Section>

      {/* ---------------- storm lab levers ---------------- */}
      <Section
        kicker="Snow Lab · storm lever specifications"
        title="The five levers fed to the road network and the surrogate emulator"
        note="Parameter ranges, defaults and the scaler (mean, scale) applied before the gradient-boosting surrogate. The same levers modify the forecast for the full road-network outlook. Defaults are the forecast as issued."
        right={<RawLink path="/v1/meta" />}
      >
        {specList.length > 0 ? (
          <Scroll min={760}>
            <table className="w-full border-collapse text-left" data-table="lever-specs">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Lever</HN>
                  <HN>Key</HN>
                  <HN className="text-right">Default</HN>
                  <HN className="text-right">Min</HN>
                  <HN className="text-right">Max</HN>
                  <HN className="text-right">Step</HN>
                  <HN>Unit</HN>
                  <HN>Help</HN>
                </tr>
              </thead>
              <tbody>
                {specList.map(([key, s]) => (
                  <tr key={key} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-2 pr-4 text-[11.5px] font-medium text-ink">{s.label}</th>
                    <td className="whitespace-nowrap py-2 pr-4 font-mono text-[10px] text-ink-soft">{key}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink">{num(s.default, 2)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(s.min, 2)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(s.max, 2)}</td>
                    <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(s.step, 2)}</td>
                    <td className="whitespace-nowrap py-2 pr-4 text-[10.5px] text-ink-soft">{s.unit}</td>
                    <td className="max-w-[340px] py-2 text-[10.5px] leading-snug text-ink-mute">{s.help}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">No lever specifications loaded.</p>
        )}
      </Section>

      {/* ---------------- surrogate structure ---------------- */}
      <Section
        kicker="Surrogate emulator — structure"
        title="What the fitted model is made of"
        note={
          surrogate?.available
            ? `${surrogate.estimator} · ${surrogate.family} · ${surrogate.n_samples} training runs · mean held-out R² ${num(surrogate.mean_heldout_r2, 3)} · fingerprint ${surrogate.fingerprint} · trained ${stampLabel(surrogate.trained_at_utc)}. ${surrogate.note || ""}`
            : surroMeta
              ? `${surroMeta.family} · ${surroMeta.n_samples} training runs · mean held-out R² ${num(surroMeta.mean_heldout_r2, 3)}.`
              : sideError
                ? `Could not load /surrogate (${sideError}).`
                : "Loading /surrogate…"
        }
        right={
          <div className="flex items-center gap-2">
            {!surrogate && (
              <button
                type="button"
                onClick={() => setSideSeq((s) => s + 1)}
                className="border border-ink/30 px-2.5 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
              >
                Retry
              </button>
            )}
            <RawLink path="/v1/surrogate" />
          </div>
        }
      >
        {surrogate?.available ? (
          <>
            <div className="grid gap-3 sm:grid-cols-4">
              {[
                ["Target heads", surrogate.totals?.heads],
                ["Trees", surrogate.totals?.leaves != null ? surrogate.totals?.trees?.toLocaleString("en-GB") : surrogate.totals?.trees],
                ["Leaves", surrogate.totals?.leaves?.toLocaleString("en-GB")],
                ["Splits", surrogate.totals?.splits?.toLocaleString("en-GB")],
              ].map(([k, v]) => (
                <div key={k} className="border-l-2 border-ink/20 pl-3">
                  <p className="font-display text-[26px] font-semibold leading-none tracking-[-0.02em] text-ink">{v ?? "—"}</p>
                  <p className="mt-1 font-mono text-[8.5px] uppercase tracking-[0.13em] text-ink-mute">{k}</p>
                </div>
              ))}
            </div>

            <p className="mt-5 font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Standardised inputs</p>
            <Scroll min={620}>
              <table className="mt-2 w-full border-collapse text-left" data-table="surrogate-inputs">
                <thead>
                  <tr className="border-b border-ink/20">
                    <HN>Input</HN>
                    <HN>Key</HN>
                    <HN className="text-right">Scaler mean</HN>
                    <HN className="text-right">Scaler scale</HN>
                    <HN className="text-right">Default</HN>
                    <HN className="text-right">Min</HN>
                    <HN className="text-right">Max</HN>
                  </tr>
                </thead>
                <tbody>
                  {surrogate.inputs.map((inp) => (
                    <tr key={inp.key} className="border-b border-ink/10 last:border-b-0">
                      <th scope="row" className="py-1.5 pr-4 text-[11.5px] font-medium text-ink">{inp.label}</th>
                      <td className="whitespace-nowrap py-1.5 pr-4 font-mono text-[10px] text-ink-soft">{inp.key}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(inp.scaler_mean, 4)}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(inp.scaler_scale, 4)}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink">{num(inp.default, 2)}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(inp.min, 2)}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(inp.max, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Scroll>

            <p className="mt-5 font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Target heads</p>
            <Scroll min={900}>
              <table className="mt-2 w-full border-collapse text-left" data-table="surrogate-heads">
                <thead>
                  <tr className="border-b border-ink/20">
                    <HN>Target</HN>
                    <HN className="text-right">Trees</HN>
                    <HN className="text-right">Leaves</HN>
                    <HN className="text-right">Splits</HN>
                    <HN className="text-right">Depth</HN>
                    <HN className="text-right">Baseline</HN>
                    <HN className="text-right">Held-out R²</HN>
                    <HN className="text-right">MAE</HN>
                    <HN className="text-right">Std</HN>
                    <HN className="text-right">Clipped bounds</HN>
                  </tr>
                </thead>
                <tbody>
                  {surrogate.heads.filter((h) => h.key !== "n_over_4h").map((h) => {
                    const b = Array.isArray(h.bounds) ? h.bounds : bounds[h.key];
                    return (
                      <tr key={h.key} className="border-b border-ink/10 last:border-b-0">
                        <th scope="row" className="py-2 pr-4 text-[11.5px] font-medium text-ink">
                          {TARGET_LABELS[h.key] || h.key}
                        </th>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{h.n_trees}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{Number(h.leaves).toLocaleString("en-GB")}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{Number(h.n_splits).toLocaleString("en-GB")}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{h.depth ?? "—"}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(h.baseline, 3)}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink">{num(h.r2, 3)}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(h.mae, 3)}</td>
                        <td className="py-2 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(h.std, 3)}</td>
                        <td className="whitespace-nowrap py-2 pr-4 text-right font-mono text-[10px] text-ink-soft">
                          {Array.isArray(b) ? `${num(b[0], 2)} – ${num(b[1], 2)}` : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </Scroll>
            {surrogate.disclaimer && (
              <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">{surrogate.disclaimer}</p>
            )}
          </>
        ) : surroMeta ? (
          <Scroll min={560}>
            <table className="w-full border-collapse text-left" data-table="surrogate-metrics">
              <thead>
                <tr className="border-b border-ink/20">
                  <HN>Target</HN>
                  <HN className="text-right">Held-out R²</HN>
                  <HN className="text-right">MAE</HN>
                  <HN className="text-right">Std</HN>
                </tr>
              </thead>
              <tbody>
                {Object.keys(TARGET_LABELS).map((k) => (
                  <tr key={k} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-1.5 pr-4 text-[11.5px] font-normal text-ink">{TARGET_LABELS[k]}</th>
                    <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(metrics[k]?.r2, 3)}</td>
                    <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(metrics[k]?.mae, 3)}</td>
                    <td className="py-1.5 pr-4 text-right font-mono text-[10.5px] text-ink-soft">{num(metrics[k]?.std, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        ) : (
          <p className="text-[11.5px] text-ink-soft">{sideError ? `Could not load /surrogate (${sideError}).` : "Loading /surrogate…"}</p>
        )}
      </Section>

      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Raw data</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          Read the same tables as JSON
        </h3>
        <p className="mt-2 max-w-[76ch] text-[12px] leading-relaxed text-ink-soft">
          Every endpoint below is the backend&apos;s unmodified response. Open them in a new tab, or
          fetch them from the API at <span className="font-mono text-ink">{API_URL}</span>.
        </p>
        <div className="mt-4 flex flex-wrap gap-1.5 border-t border-ink/15 pt-4">
          <RawLink path="/health" />
          <RawLink path="/v1/meta" />
          <RawLink path="/v1/hubs" />
          <RawLink path="/v1/forecast" />
          <RawLink path="/v1/situation" />
          <RawLink path="/v1/surrogate" />
          <RawLink path="/v1/terrain-grid" />
          <RawLink path="/docs" />
        </div>
        <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">
          POST endpoints (<span className="font-mono">/simulate</span>, <span className="font-mono">/outlook</span>,{" "}
          <span className="font-mono">/surrogate/trace</span>) take a JSON body and are documented in{" "}
          <span className="font-mono">/docs</span>. See the Sources &amp; limits tab for what each
          dataset can and cannot tell you.
        </p>
      </section>
    </Frame>
  );
}
