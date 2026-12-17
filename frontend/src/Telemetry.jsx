import { useState } from "react";
import { RISK_LABEL, etaModeLine, fmtDistance, fmtEta, hubColor, titleCase } from "./ui";

const TABS = [
  { id: "clear", n: "01", label: "Clear weather" },
  { id: "storm", n: "02", label: "Snowstorm" },
  { id: "dispatch", n: "03", label: "Emergency service" },
];

const cmLabel = (v) => `${Number.isInteger(Number(v)) ? Number(v) : Number(v).toFixed(1)} cm`;

/** Short, accurate label for the road status of the clicked pin. */
function statusLabel(status) {
  switch (status) {
    case "off_road":
      return "Off the road network";
    case "closed_to_vehicles":
      return "Road class shut";
    case "slowed":
      return "Slowed by snow";
    case "clear":
      return "Clear";
    default:
      return titleCase(status);
  }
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
      className={`shrink-0 border px-2 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-[0.18em] ${styles}`}
    >
      {RISK_LABEL[risk] || risk} risk
    </span>
  );
}

function Hero({ value, unit, tone = "ink", sub }) {
  return (
    <>
      <div className="mt-2.5 flex items-end gap-2.5">
        <span
          className={`font-display text-[60px] font-semibold leading-[0.82] tracking-[-0.03em] sm:text-[68px] ${
            tone === "signal" ? "text-signal" : "text-ink"
          }`}
        >
          {value}
        </span>
        <span className="mb-2 font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-ink-mute">
          {unit}
        </span>
      </div>
      {sub && <p className="mt-2 font-mono text-[11px] text-ink-mute">{sub}</p>}
    </>
  );
}

function ClearTab({ result }) {
  const base = fmtEta(result.baseline_eta_min);
  const rs = result.route_summary || {};
  const hub = result.nearest_hub;
  const classes = (rs.road_classes || []).map(titleCase).join(", ");
  return (
    <div>
      <p className="kicker">Before the snow · clear roads</p>
      <Hero value={base.value} unit={base.unit} sub={base.sub} />
      <p className="mt-3 max-w-[38ch] text-[13px] leading-relaxed text-ink-soft">
        Response time on open roads with no snow effect — the baseline before the storm.
      </p>
      {rs.approach_km > 0 && (
        <p className="mt-1.5 text-[11px] leading-snug text-ink-mute">
          Includes a {fmtDistance(rs.off_road_distance_m)} walked approach from the mapped road to the
          pin.
        </p>
      )}
      <dl className="mt-4 grid grid-cols-3 gap-3 border-t border-ink/15 pt-3">
        <div>
          <dt className="kicker text-[8.5px]">Unit</dt>
          <dd className="mt-1 text-[12px] font-medium leading-snug text-ink">{hub?.name || "—"}</dd>
        </div>
        <div>
          <dt className="kicker text-[8.5px]">Route</dt>
          <dd className="mt-1 font-mono text-[12px] leading-snug text-ink">
            {rs.distance_km != null ? `${rs.distance_km} km` : "—"}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[8.5px]">Roads</dt>
          <dd className="mt-1 font-mono text-[11px] leading-snug text-ink">{classes || "—"}</dd>
        </div>
      </dl>
      <p className="mt-4 border-t border-ink/15 pt-3 font-mono text-[10px] leading-relaxed text-ink-mute">
        The clear-weather ETA does not change with snow depth. It is the baseline the snowstorm is
        compared against.
      </p>
    </div>
  );
}

function StormTab({ result, risk }) {
  const snow = fmtEta(result.snow_eta_min);
  const ci = result.citizen_impact || {};
  const cond = result.conditions || {};
  const rs = result.route_summary || {};
  const mult = result.delay_multiplier;
  const delay = result.delay_min;
  const veh = Number(rs.vehicle_km) || 0;
  const walkClosed = Number(rs.walk_closed_km) || 0;
  const approachKm = Number(rs.approach_km) || 0;
  const hasBreakdown = veh > 0 || walkClosed > 0 || approachKm > 0;
  return (
    <div>
      <div className="flex items-start justify-between gap-3">
        <p className="kicker pt-1">In this scenario · {cmLabel(result.request.snowfall_cm)} lying snow</p>
        <RiskTag risk={risk} />
      </div>
      <Hero value={snow.value} unit={snow.unit} tone={risk === "critical" ? "signal" : "ink"} sub={snow.sub} />
      <p className="mt-2.5 font-mono text-[10.5px] uppercase tracking-[0.08em] text-ink-soft">
        +{Number(delay).toFixed(1)} min vs clear
        {mult != null ? ` · ×${Number(mult).toFixed(2)} delay` : ""}
      </p>
      <p className="mt-1.5 text-[12.5px] leading-snug text-ink">{etaModeLine(result)}</p>
      <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 border-t border-ink/15 pt-2.5 font-mono text-[10px] uppercase tracking-[0.08em] text-ink-mute">
        <span>
          Regime <span className="text-ink">{cond.regime}</span>
        </span>
        <span>
          Status <span className="text-ink">{statusLabel(ci.road_status)}</span>
        </span>
        {hasBreakdown && (
          <span>
            Legs{" "}
            <span className="text-ink">
              {[
                veh > 0 ? `${veh.toFixed(1)} km driven` : null,
                walkClosed > 0 ? `${walkClosed.toFixed(1)} km walked` : null,
                approachKm > 0 ? `${Math.round(Number(rs.off_road_distance_m) || approachKm * 1000)} m approach` : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </span>
        )}
      </div>

      {ci.blockage_warnings?.length > 0 && (
        <div className="mt-3 border-t border-ink/15 pt-2.5">
          <h3 className="kicker">Blocked &amp; slowed</h3>
          <ul className="mt-1.5 space-y-1.5">
            {ci.blockage_warnings.map((w, i) => (
              <li key={i} className="flex gap-2 text-[11.5px] leading-snug text-ink">
                <span className="mt-[6px] h-[5px] w-[5px] shrink-0 bg-signal" aria-hidden="true" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {ci.safety_advice?.length > 0 && (
        <div className="mt-3 border-t border-ink/15 pt-2.5">
          <h3 className="kicker">What to do</h3>
          <ol className="mt-1.5 space-y-1.5">
            {ci.safety_advice.map((a, i) => (
              <li key={i} className="flex gap-2.5 text-[11.5px] leading-snug text-ink-soft">
                <span className="mt-[1px] w-4 shrink-0 font-mono text-[9.5px] font-medium text-ink-mute">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <span>{a}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

function DispatchTab({ result }) {
  const hub = result.nearest_hub;
  const off = result.off_road_details;
  const rs = result.route_summary || {};
  if (!hub) return null;
  const color = hubColor(hub.type);
  const extreme = Number(result.request.snowfall_cm) >= 100;
  const veh = Number(rs.vehicle_km) || 0;
  const walkClosed = Number(rs.walk_closed_km) || 0;
  const approachM = Number(rs.approach_km) > 0 ? Number(rs.off_road_distance_m) || Number(rs.approach_km) * 1000 : 0;
  return (
    <div>
      <p className="kicker">Emergency service · who responds</p>
      <div className="mt-2 flex items-start justify-between gap-3">
        <h2 className="font-display text-[29px] font-semibold leading-[1.02] tracking-[-0.015em] text-ink sm:text-[33px]">
          {hub.name}
        </h2>
        <span className="mt-1 flex shrink-0 items-center gap-1.5 border border-ink/20 px-2 py-1 font-mono text-[9px] font-medium uppercase tracking-[0.14em] text-ink-soft">
          <span className="h-2 w-2 rounded-full" style={{ background: color }} aria-hidden="true" />
          {hub.type}
        </span>
      </div>
      <p className="mt-1.5 text-[12px] leading-snug text-ink-soft">{hub.assigned_as}</p>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2.5 border-t border-ink/15 pt-3">
        <div>
          <dt className="kicker text-[8.5px]">Coordinates</dt>
          <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
            {hub.lat.toFixed(5)}, {hub.lng.toFixed(5)}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[8.5px]">Elevation</dt>
          <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
            {hub.elevation_m != null ? `${Math.round(hub.elevation_m)} m` : "n/a"}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[8.5px]">Road distance</dt>
          <dd className="mt-0.5 font-mono text-[11.5px] text-ink">{hub.road_distance_km} km</dd>
        </div>
        <div>
          <dt className="kicker text-[8.5px]">OSM record</dt>
          <dd className="mt-0.5 font-mono text-[11.5px] text-ink">{hub.osm_id}</dd>
        </div>
      </dl>

      {hub.type === "Police" && (
        <p className="mt-3 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
          The fastest mapped responder here is a police post. It is not a medical facility and is
          not modelled as providing medical care.
        </p>
      )}

      {(veh > 0 || walkClosed > 0 || approachM > 0 || !result.off_road_rescue) && (
        <div className="mt-4 border-t border-ink/15 pt-3">
          <h3 className="kicker">How the route runs</h3>
          <dl className="mt-2 grid grid-cols-3 gap-x-4 gap-y-2">
            <div>
              <dt className="kicker text-[8.5px]">Driven</dt>
              <dd className="mt-0.5 font-mono text-[12px] text-ink">{veh > 0 ? `${veh.toFixed(1)} km` : "—"}</dd>
            </div>
            <div>
              <dt className="kicker text-[8.5px]">Walked on shut road</dt>
              <dd className="mt-0.5 font-mono text-[12px] text-ink">
                {walkClosed > 0 ? `${walkClosed.toFixed(1)} km` : "—"}
              </dd>
            </div>
            <div>
              <dt className="kicker text-[8.5px]">{result.off_road_rescue ? "Foot approach" : "Approach from road"}</dt>
              <dd className="mt-0.5 font-mono text-[12px] text-ink">
                {approachM > 0 ? fmtDistance(approachM) : "—"}
              </dd>
            </div>
          </dl>
          {!result.off_road_rescue && (
            <p className="mt-2.5 text-[11.5px] leading-snug text-ink-soft">
              {approachM > 0
                ? `The pin is beside the mapped road and is not off-road.${walkClosed > 0 && veh === 0 ? " At this depth the mapped road itself is modelled as closed, so that stretch is walked too." : ""} Because it is ${fmtDistance(approachM)} from the road line — driveways and building entrances are not in OpenStreetMap — that last hop is walked at 3 km/h and counted in the ETA.`
                : walkClosed > 0 && veh === 0
                  ? "The pin sits on the mapped road; at this depth that road is modelled as closed, so the route is walked."
                  : "The pin sits on the mapped road, so no approach walk is added."}
            </p>
          )}
        </div>
      )}

      {result.off_road_rescue && off && (
        <div className="mt-4 border-t border-ink/15 pt-3">
          <h3 className="kicker">Off-road · foot from the road head</h3>
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2.5">
            <div>
              <dt className="kicker text-[8.5px]">Foot approach</dt>
              <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
                {(off.foot_approach_m / 1000).toFixed(1)} km · {off.foot_approach_min} min
              </dd>
            </div>
            <div>
              <dt className="kicker text-[8.5px]">Elevation gain</dt>
              <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
                +{off.elevation_gain_on_approach_m} m
              </dd>
            </div>
            <div>
              <dt className="kicker text-[8.5px]">Road head</dt>
              <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
                {off.road_head.lat.toFixed(4)}, {off.road_head.lng.toFixed(4)}
                {off.road_head.elevation_m != null
                  ? ` · ${Math.round(off.road_head.elevation_m)} m`
                  : ""}
              </dd>
            </div>
            <div>
              <dt className="kicker text-[8.5px]">Assumed foot speed</dt>
              <dd className="mt-0.5 font-mono text-[11.5px] text-ink">
                {off.assumed_foot_speed_kph} km/h
              </dd>
            </div>
          </dl>
          <p className="mt-2.5 text-[11.5px] leading-snug text-ink-soft">{off.assigned_unit_note}</p>
          <p className="mt-1.5 text-[11px] leading-snug text-ink-mute">{off.caveat}</p>
        </div>
      )}

      {extreme && (
        <p className="mt-4 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
          At 100 cm the model treats every road class as overwhelmed: vehicle access is not modelled
          at this depth, whatever unit is shown.
        </p>
      )}

      <div className="mt-4 border-t border-ink/15 pt-3 text-[10.5px] leading-relaxed text-ink-mute">
        <span className="font-medium text-ink-soft">Unverified: </span>
        an OpenStreetMap record is not confirmation that a facility is open, staffed or equipped. No
        fire station or Ski Patrol base is mapped in this study area. Dispatch assignment and travel
        times are simulation estimates, not guaranteed response times.
      </div>
    </div>
  );
}

const fmtMin = (v) => {
  const n = Number(v);
  return Number.isFinite(n) ? `${n.toFixed(1)} min` : "—";
};

/** Read-only comparison between the pinned snapshot and the current result. */
function compareWithPinned(result, pinned, risk) {
  if (!pinned) return null;
  const etaNow = Number(result?.snow_eta_min);
  const pEta = Number(pinned.eta_min);
  if (!Number.isFinite(etaNow) || !Number.isFinite(pEta)) return null;
  const snowNow = Number(result?.request?.snowfall_cm);
  const nowHub = result?.nearest_hub?.name || "—";
  const pHub = pinned.hub || "—";
  const d = etaNow - pEta;
  const pct = pEta > 0 ? (d / pEta) * 100 : null;
  const sign = d > 0 ? "+" : d < 0 ? "−" : "±";
  const delta =
    Math.abs(d) < 0.05
      ? "no change"
      : `${sign}${Math.abs(d).toFixed(1)} min${pct != null ? ` (${sign}${Math.abs(pct).toFixed(0)}%)` : ""}`;
  return {
    nowLine: `Now ${Number.isFinite(snowNow) ? snowNow : "—"} cm · ${fmtMin(etaNow)} · ${delta} vs pinned`,
    riskLine: `${RISK_LABEL[pinned.risk] || pinned.risk || "—"} → ${RISK_LABEL[risk] || risk}`,
    hubLine: pHub !== nowHub ? `${pHub} → ${nowHub}` : null,
  };
}

export default function Telemetry({ result, loading, lastUpdated, pinned, onPin, onUnpin }) {
  const [tab, setTab] = useState("clear");
  const risk = result?.citizen_impact?.risk_level || "low";
  const compare = compareWithPinned(result, pinned, risk);
  return (
    <section className="sheet pointer-events-auto relative overflow-hidden">
      {loading && (
        <div className="absolute inset-x-0 top-0 z-10 h-[2px] overflow-hidden bg-ink/10" aria-hidden="true">
          <div className="load-bar" />
        </div>
      )}
      <div role="tablist" aria-label="Response time views" className="grid grid-cols-3 border-b border-ink/15">
        {TABS.map((t) => {
          const on = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-selected={on}
              aria-controls="telemetry-panel"
              onClick={() => setTab(t.id)}
              className={`flex min-h-[46px] flex-col items-start justify-center gap-0.5 border-r border-ink/15 px-2.5 py-1.5 text-left transition last:border-r-0 sm:px-3 ${
                on ? "bg-ink text-paper" : "text-ink-mute hover:bg-paper-dark/60 hover:text-ink"
              }`}
            >
              <span className={`font-mono text-[8px] tracking-[0.2em] ${on ? "text-paper/55" : "text-ink-mute/70"}`}>
                {t.n}
              </span>
              <span className="font-mono text-[8px] font-medium uppercase leading-[1.25] tracking-[0.1em] sm:text-[9px] sm:tracking-[0.13em]">
                {t.label}
              </span>
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id="telemetry-panel" aria-labelledby={`tab-${tab}`} className="p-4 sm:px-5 sm:py-4">
        {tab === "clear" && <ClearTab result={result} />}
        {tab === "storm" && <StormTab result={result} risk={risk} />}
        {tab === "dispatch" && <DispatchTab result={result} />}
      </div>

      <div className="border-t border-ink/15 px-4 py-2.5 sm:px-5" data-scenario-strip>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="font-mono text-[8.5px] font-medium uppercase leading-relaxed tracking-[0.1em] text-ink-mute">
              {pinned ? (
                <>
                  Pinned <span className="text-ink">{pinned.point?.label || "point"}</span> ·{" "}
                  {Number(pinned.snowfall_cm)} cm · {fmtMin(pinned.eta_min)}
                  {pinned.risk ? ` · ${RISK_LABEL[pinned.risk] || pinned.risk}` : ""}
                </>
              ) : (
                "Pin this result, change the snow in Snow Lab, and compare"
              )}
            </p>
            {compare && (
              <p className="mt-1 font-mono text-[9px] leading-relaxed tracking-[0.02em] text-ink-soft">
                {compare.nowLine}
                <br />
                risk {compare.riskLine}
                {compare.hubLine ? ` · unit ${compare.hubLine}` : ""}
              </p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {pinned && onUnpin && (
              <button
                type="button"
                onClick={onUnpin}
                className="border border-ink/30 px-2 py-1 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
              >
                Clear pin
              </button>
            )}
            {onPin && (
              <button
                type="button"
                onClick={() => onPin()}
                aria-label="Pin this scenario for comparison"
                className="border border-ink/30 px-2 py-1 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
              >
                Pin scenario
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-ink/15 bg-paper-dark/60 px-4 py-2 font-mono text-[9px] uppercase tracking-[0.14em] text-ink-mute sm:px-5">
        <span className="flex items-center gap-1.5">
          <span
            className={`inline-block h-1.5 w-1.5 rounded-full ${loading ? "animate-pulse bg-ochre" : "bg-moss"}`}
            aria-hidden="true"
          />
          {loading ? "Recomputing" : `Updated ${lastUpdated ? lastUpdated.toLocaleTimeString() : "—"}`}
        </span>
        <span>Simulation only</span>
      </div>
      <div className="border-t border-ink/15 px-4 py-2.5 text-[10px] leading-snug text-ink-mute sm:px-5">
        {result.disclaimer}
        <p className="mt-1 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute/80">
          Imagery © Esri, Maxar, Earthstar Geographics · Roads © Esri, HERE, Garmin · Map data ©
          OpenStreetMap contributors (ODbL)
        </p>
      </div>
    </section>
  );
}
