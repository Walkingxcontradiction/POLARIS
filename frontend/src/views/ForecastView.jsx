/** Forecast view: the current Open-Meteo forecast (live fetch, labelled cached snapshot fallback), shown as issued. */

const dayLabel = (iso) => {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
};

const stampLabel = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const date = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${date}, ${time} UTC`;
};

const dateTimeLabel = (iso) => {
  // "2026-12-16T10:00:00Z"
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const date = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
  return `${date} · ${time} UTC`;
};

const num = (v, digits = 1) => {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const txt = Math.abs(n).toFixed(digits);
  return n < 0 ? `−${txt}` : txt;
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

function Frame({ children }) {
  return (
    <div className="thin-scroll h-full overflow-y-auto bg-[#070c18]">
      <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-3 px-3 py-4 sm:gap-4 sm:px-5 sm:py-6">
        {children}
      </div>
    </div>
  );
}

export default function ForecastView({ forecast, error, onRetry }) {
  if (error) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Forecast unavailable</p>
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
  if (!forecast) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker">Loading</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Fetching the current forecast from Open-Meteo…</p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </section>
      </Frame>
    );
  }
  if (!forecast.available) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker">Forecast</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">
            No forecast snapshot is bundled with this build of the backend.
          </p>
        </section>
      </Frame>
    );
  }

  const f = forecast;
  const cur = f.current || {};
  const isLive = f.source === "live";
  const obs = f.observation || null;
  const daily = Array.isArray(f.daily) ? f.daily : [];
  const today = f.now ? String(f.now).slice(0, 10) : null;
  const maxDailySnow = Math.max(1, ...daily.map((d) => Number(d.snowfall_cm) || 0));

  // Next 48 hourly snowfall bars from the forecast's "now" hour.
  const hourly = f.hourly || {};
  const times = f.times || [];
  const start = Number.isFinite(Number(f.now_index)) ? Number(f.now_index) : 0;
  const wind = [];
  for (let i = start; i < Math.min(start + 48, times.length); i++) {
    wind.push({
      time: times[i],
      snow: Number(hourly.snowfall_cm?.[i]) || 0,
      temp: hourly.temperature_c?.[i],
    });
  }
  const maxHourSnow = Math.max(0.05, ...wind.map((h) => h.snow));
  const windTotal = wind.reduce((sum, h) => sum + h.snow, 0);
  const snowing = Number(cur.snowfall_cm) > 0;

  return (
    <Frame>
      {/* ---------------- header ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker text-signal">03 — Forecast weather</p>
            <h2 className="mt-2 font-display text-[32px] font-semibold leading-[1.0] tracking-[-0.02em] text-ink sm:text-[42px]">
              What the forecast says, as issued
            </h2>
          </div>
          <span
            className={`mt-1 border px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.16em] ${isLive ? "border-glacier bg-glacier-soft/60 text-glacier-dark" : "border-ochre/60 bg-ochre/10 text-signal-dark"}`}
            data-forecast-source={f.source || "snapshot"}
          >
            {f.label || (isLive ? "Live Open-Meteo forecast" : "External forecast product (cached)")}
          </span>
        </div>
        <p className="mt-3 max-w-[72ch] text-[13px] leading-relaxed text-ink-soft">
          {f.provider}.{" "}
          {isLive ? (
            <>
              This is a <strong className="font-semibold text-ink">live forecast fetched from Open-Meteo</strong>{" "}
              for Gulmarg town at {stampLabel(f.live_fetched_at_utc || f.retrieved_at_utc)} — a forecast
              (model output), not an observation. Snow depth is modelled, not measured.
            </>
          ) : (
            <>
              The live fetch failed, so this is the bundled{" "}
              <strong className="font-semibold text-ink">cached forecast snapshot</strong> for Gulmarg town
              {f.live_error ? ` (${f.live_error})` : ""} — a forecast, not an observation and not live data.
            </>
          )}{" "}
          <strong className="font-semibold text-ink">No AI is used on this tab:</strong> the numbers
          below are the external forecast as issued. It is the product the road model reacts to in
          Snow Lab — where the five levers modify it — and runs unmodified in Real situation. Its
          freezing level sets the snowline for the map&apos;s snow layer.
        </p>
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1.5 border-t border-ink/15 pt-3 font-mono text-[9.5px] uppercase tracking-[0.1em] text-ink-mute">
          <span>
            Retrieved <span className="text-ink-soft">{stampLabel(f.retrieved_at_utc)}</span>
          </span>
          <span>
            Valid <span className="text-ink-soft">{String(f.period || "").replace(" to ", " → ")}</span>
          </span>
          <span>
            Timezone <span className="text-ink-soft">{f.timezone || "UTC"}</span>
          </span>
          {f.fingerprint && (
            <span>
              Fingerprint <span className="text-ink-soft">{f.fingerprint}</span>
            </span>
          )}
          {f.is_stale && <span className="text-signal">Snapshot is stale for today&apos;s date</span>}
        </div>
      </section>

      {/* ---------------- current ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="grid gap-6 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.3fr)]">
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
              Air temperature at {Math.round(Number(f.reference_elevation_m) || 2650)} m in the
              forecast &middot; WMO code {cur.weather_code ?? "—"}
            </p>
          </div>

          <div>
            <div className="grid grid-cols-2 gap-x-5 gap-y-4 border-t border-ink/15 pt-4 sm:grid-cols-3 md:border-l md:border-t-0 md:pl-6 md:pt-0">
              <Fact label="Snowfall this hour" value={num(cur.snowfall_cm, 2)} unit="cm" />
              <Fact label="Precipitation this hour" value={num(cur.precipitation_mm, 1)} unit="mm" />
              <Fact label="Snow depth on ground" value={num(cur.snow_depth_m, 2)} unit="m" sub="forecast, not measured" />
              <Fact label="Freezing level" value={num(cur.freezing_level_m, 0)} unit="m" sub="sets the snowline" />
              <Fact label="Wind · gust" value={num(cur.wind_kph, 1)} unit="km/h" sub={`gust ${num(cur.wind_gust_kph, 1)} km/h`} />
              <Fact label="Cloud cover" value={num(cur.cloud_pct, 0)} unit="%" />
            </div>
          </div>
        </div>

        <div
          className="mt-5 border-l-2 border-ochre bg-paper-dark/50 px-3 py-2.5"
          data-observation-check
        >
          <p className="kicker text-[8.5px]">Real observation cross-check · regional, not Gulmarg</p>
          {obs ? (
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-soft">
              {obs.station || "Srinagar airport"} METAR ({(obs.source || "aviationweather.gov").toString()}):{" "}
              {obs.temperature_c ?? "—"}°C{obs.weather ? `, ${obs.weather}` : ""}, observed{" "}
              {stampLabel(obs.observed_at_utc)} at {obs.elevation_m ?? 1655} m
              {obs.distance_km != null ? `, about ${obs.distance_km} km from Gulmarg` : ""}. This is a
              real station observation, but it is in the valley at Srinagar airport — not at Gulmarg,
              and it is not used for the snow depth or snowline.
              {obs.raw_report ? <span className="mt-1 block font-mono text-[9px] text-ink-mute">{obs.raw_report}</span> : null}
            </p>
          ) : (
            <p className="mt-1 text-[11.5px] leading-relaxed text-ink-soft">
              The Srinagar airport METAR observation is unavailable right now
              {f.observation_error ? ` (${f.observation_error})` : ""}. No observation is shown rather
              than a stale or invented one.
            </p>
          )}
        </div>

        <div className="mt-6 grid gap-4 border-t border-ink/15 pt-4 sm:grid-cols-3">
          <div className="border-l-2 border-glacier bg-glacier-soft/50 px-3 py-2.5">
            <p className="kicker text-[8.5px]">Forecast snowline</p>
            <p className="mt-1 font-display text-[30px] font-semibold leading-none tracking-[-0.02em] text-glacier-dark">
              {f.snowline_m != null ? `${num(f.snowline_m, 0)} m` : "—"}
            </p>
            <p className="mt-1.5 text-[11px] leading-snug text-ink-soft">
              Snow falls on ground at or above this height. {f.snowline_basis || ""}.
            </p>
          </div>
          <Fact
            label="Next 24 h snowfall"
            value={num(f.next_24h_snowfall_cm, 2)}
            unit="cm"
            sub="sum of hourly snowfall at Gulmarg town"
          />
          <Fact
            label="Next 48 h snowfall"
            value={num(f.next_48h_snowfall_cm, 2)}
            unit="cm"
            sub="sum of hourly snowfall at Gulmarg town"
          />
        </div>
        <p className="mt-4 border-t border-ink/15 pt-3 text-[11.5px] leading-relaxed text-ink-soft">
          {f.snow_possible ? (
            <>
              With the snowline at {num(f.snowline_m, 0)} m and terrain in the study area ranging{" "}
              {num(f.min_elevation_m, 0)}–{num(f.max_elevation_m, 0)} m, snow is possible on the
              high ground right now. The Overview map only draws falling flakes and accumulation on
              ground at or above this line.
            </>
          ) : (
            <>
              The snowline is above the highest ground in the study area ({num(f.max_elevation_m, 0)} m),
              so snow is not forecast anywhere in the study area right now: the Overview map hides
              its snow layer, and a 100 cm scenario is labelled as a what-if only.
            </>
          )}
        </p>
      </section>

      {/* ---------------- next 48 hours ---------------- */}
      {wind.length > 0 && (
        <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <p className="kicker">Next 48 hours</p>
              <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                Hourly forecast snowfall
              </h3>
            </div>
            <p className="font-mono text-[10px] uppercase tracking-[0.1em] text-ink-mute">
              48 h total <span className="text-ink">{windTotal.toFixed(2)} cm</span> &middot; peak hour{" "}
              <span className="text-ink">{maxHourSnow.toFixed(2)} cm</span>
            </p>
          </div>
          <div className="mt-4 flex h-[132px] items-end gap-[2px] border-b border-ink/20 pb-0" role="img" aria-label="Hourly forecast snowfall for the next 48 hours">
            {wind.map((h, i) => {
              const pct = h.snow > 0 ? Math.max(4, (h.snow / maxHourSnow) * 100) : 1.5;
              const hh = String(h.time || "").slice(11, 13);
              return (
                <div
                  key={h.time || i}
                  className="group relative flex h-full flex-1 items-end"
                  title={`${h.time} UTC · ${h.snow.toFixed(2)} cm${h.temp != null ? ` · ${num(h.temp, 1)} °C` : ""}`}
                >
                  <div
                    className={`w-full ${h.snow > 0 ? "bg-glacier" : "bg-ink/15"} ${i % 6 === 0 ? "rounded-t-[1px]" : ""}`}
                    style={{ height: `${pct}%` }}
                  />
                </div>
              );
            })}
          </div>
          <div className="relative mt-1 h-[12px] font-mono text-[8.5px] uppercase tracking-[0.08em] text-ink-mute" aria-hidden="true">
            {wind
              .map((h, i) => ({ h, i }))
              .filter(({ h }) => String(h.time || "").slice(11, 16) === "00:00")
              .map(({ h, i }) => {
                // Bars are evenly spaced flex children, so bar i sits at the
                // centre of ((i + 0.5) / n) of the plot width.
                const pct = ((i + 0.5) / wind.length) * 100;
                return (
                  <span
                    key={h.time}
                    className="absolute top-0 whitespace-nowrap"
                    style={{
                      left: `${pct}%`,
                      transform: pct > 80 ? "translateX(-88%)" : pct < 12 ? "translateX(-12%)" : "translateX(-50%)",
                    }}
                  >
                    <span className="mr-1 inline-block h-[4px] w-px bg-ink/40 align-middle" />
                    {dayLabel(String(h.time).slice(0, 10))} 00:00
                  </span>
                );
              })}
          </div>
          <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
            Bars show forecast snowfall per hour at Gulmarg town (2,650 m) from the current forecast (live Open-Meteo when reachable, else the labelled cached snapshot).
            Hover a bar for the hour and temperature. Snowfall at higher ground is not resolved by
            this point forecast.
          </p>
        </section>
      )}

      {/* ---------------- daily ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Day by day</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          Daily forecast at Gulmarg town
        </h3>
        <div className="thin-scroll mt-4 overflow-x-auto">
          <table className="w-full min-w-[640px] border-collapse text-left">
            <thead>
              <tr className="border-b border-ink/20">
                {["Day", "Weather", "Snowfall", "Precip.", "Min / max", "Freezing level max"].map((h) => (
                  <th
                    key={h}
                    scope="col"
                    className="py-1.5 pr-4 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute last:pr-0"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {daily.map((d) => {
                const isToday = d.date === today;
                const snow = Number(d.snowfall_cm) || 0;
                return (
                  <tr
                    key={d.date}
                    className={`border-b border-ink/10 align-middle last:border-b-0 ${
                      isToday ? "bg-glacier-soft/45" : ""
                    }`}
                  >
                    <th scope="row" className="whitespace-nowrap py-2.5 pr-4 font-mono text-[11px] font-medium text-ink">
                      {dayLabel(d.date)}
                      {isToday && (
                        <span className="ml-1.5 bg-ink px-1 py-0.5 font-mono text-[7.5px] font-semibold uppercase tracking-[0.14em] text-paper">
                          Today
                        </span>
                      )}
                    </th>
                    <td className="py-2.5 pr-4 text-[12px] text-ink-soft">{d.weather || "—"}</td>
                    <td className="whitespace-nowrap py-2.5 pr-4">
                      <div className="flex items-center gap-2">
                        <span className={`w-[62px] shrink-0 whitespace-nowrap text-right font-mono text-[11.5px] ${snow > 0 ? "text-ink" : "text-ink-mute"}`}>
                          {snow.toFixed(2)} cm
                        </span>
                        <span className="block h-[6px] w-[88px] shrink-0 bg-ink/10" aria-hidden="true">
                          <span
                            className="block h-full bg-glacier"
                            style={{ width: `${snow > 0 ? Math.max(4, (snow / maxDailySnow) * 100) : 0}%` }}
                          />
                        </span>
                      </div>
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-[11.5px] text-ink-soft">
                      {num(d.precip_mm, 1)} mm
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-[11.5px] text-ink-soft">
                      {num(d.tmin_c, 1)} / {num(d.tmax_c, 1)} °C
                    </td>
                    <td className="whitespace-nowrap py-2.5 font-mono text-[11.5px] text-ink-soft">
                      {d.freezing_level_max_m != null ? `${num(d.freezing_level_max_m, 0)} m` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-4 border-t border-ink/15 pt-3 text-[11px] leading-relaxed text-ink-mute">
          {f.note} Freezing level is the height where the forecast air temperature crosses 0 °C; it is
          used as the snowline. Snowfall is liquid-equivalent converted by the forecast model, not a
          measured snow depth.
        </p>
        <p className="mt-2 font-mono text-[9px] uppercase tracking-[0.12em] text-ink-mute/80">
          Forecast data: Open-Meteo (national NWP models) · snapshot fingerprint {f.fingerprint || "—"}
        </p>
      </section>
    </Frame>
  );
}
