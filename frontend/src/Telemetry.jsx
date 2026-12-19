import { useState } from "react";
import {
  RISK_LABEL,
  delayColor,
  etaModeLine,
  fmtDistance,
  fmtEta,
  hubColor,
  titleCase,
} from "./ui";

const TABS = [
  { id: "clear", n: "01", label: "Clear weather" },
  { id: "storm", n: "02", label: "Snowstorm" },
  { id: "dispatch", n: "03", label: "Emergency service" },
  { id: "care", n: "04", label: "Hospital choice" },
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
          className={`font-display text-[62px] font-semibold leading-[0.82] tracking-[-0.03em] sm:text-[72px] ${
            tone === "signal" ? "hero-num-signal" : "hero-num"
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

/** Visible traffic/delay model: clear free-flow time vs snow time for each
 *  road class (and walked stretch) along the assigned route. */
function DelayBreakdown({ delay }) {
  const rows = (Array.isArray(delay?.by_class) ? delay.by_class : []).filter(
    (c) => (Number(c.length_m) || 0) >= 1 || (Number(c.snow_min) || 0) > 0
  );
  if (rows.length === 0) return null;
  const maxSnow = Math.max(...rows.map((c) => Number(c.snow_min) || 0), 1e-6);
  return (
    <div className="mt-3 border-t border-ink/15 pt-2.5" data-route-delay>
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="kicker">Delay along the route</h3>
        <span className="font-mono text-[9px] text-ink-mute">
          {Number(delay.base_min).toFixed(1)} → {Number(delay.snow_min).toFixed(1)} min
          {delay.multiplier != null ? ` · ×${Number(delay.multiplier).toFixed(2)}` : ""}
        </span>
      </div>
      <ul className="mt-2 space-y-1.5">
        {rows.map((c) => {
          const base = Number(c.base_min) || 0;
          const snow = Number(c.snow_min) || 0;
          const added = Math.max(0, snow - base);
          const color = delayColor(c);
          const wBase = Math.max(1.5, (base / maxSnow) * 100);
          const wAdded = Math.max(0, (added / maxSnow) * 100);
          const speed =
            c.leg === "vehicle" && c.speed_clear_kph != null && c.speed_snow_kph != null
              ? `${Math.round(c.speed_clear_kph)} → ${Math.round(c.speed_snow_kph)} km/h`
              : c.speed_snow_kph != null
                ? `walked ${Math.round(c.speed_snow_kph)} km/h`
                : "";
          return (
            <li key={`${c.road_class}-${c.leg}-${c.closed}`}>
              <div className="flex items-baseline justify-between gap-2 text-[11px] leading-tight">
                <span className="flex min-w-0 items-center gap-1.5 text-ink">
                  <span
                    className="h-[7px] w-[7px] shrink-0 rounded-full"
                    style={{ background: color }}
                    aria-hidden="true"
                  />
                  <span className="truncate">{c.road_class_label}</span>
                </span>
                <span className="shrink-0 font-mono text-[9px] text-ink-mute">{speed}</span>
              </div>
              <div
                className="mt-1 flex h-[6px] w-full overflow-hidden rounded-sm bg-white/10"
                role="img"
                aria-label={`${c.road_class_label}: clear ${base.toFixed(1)} min, snow ${snow.toFixed(1)} min, added ${added.toFixed(1)} min`}
              >
                <div style={{ width: `${wBase}%`, background: "#38bdf8" }} title="Clear free-flow time" />
                <div style={{ width: `${wAdded}%`, background: color }} title="Modelled snow delay" />
              </div>
              <p className="mt-0.5 font-mono text-[8.5px] leading-tight text-ink-mute">
                {c.length_km} km · clear {base.toFixed(1)} → snow {snow.toFixed(1)} min
                {added > 0.05
                  ? ` · +${added.toFixed(1)} min (${c.closed ? "class shut, walked" : `×${Number(c.multiplier).toFixed(2)}`})`
                  : " · no delay"}
              </p>
            </li>
          );
        })}
      </ul>
      <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-[5px] w-3 rounded-sm bg-[#38bdf8]" aria-hidden="true" /> clear
          free-flow
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-[5px] w-3 rounded-sm bg-[#fb923c]" aria-hidden="true" />{" "}
          modelled snow delay
        </span>
        <span>free-flow model · not live traffic</span>
      </p>
    </div>
  );
}

/** Score chip for a hospital-choice option. */
function ScoreLine({ option, top }) {
  const p = option.penalty || {};
  return (
    <p className="mt-1 font-mono text-[9px] leading-relaxed text-ink-mute">
      Score <span className="text-ink">{Number(option.score).toFixed(1)}</span> ={" "}
      {Number(option.snow_eta_min).toFixed(1)} min travel
      {p.capability_min > 0 ? ` + ${p.capability_min} ${option.nursing_home ? "nursing home (not a hospital)" : "clinic"}` : ""}
      {p.walk_only_min > 0 ? ` + ${p.walk_only_min} walk-only` : ""}
      {!top && (
        <>
          {" · "}
          <span className="text-ink-soft">
            +{Math.max(0, Number(option.score) - Number(top.score)).toFixed(1)} vs recommended
          </span>
        </>
      )}
    </p>
  );
}

/** The hospital-choice algorithm on show: every mapped medical facility scored
 *  on its own snow route from this pin, with the arithmetic laid out. */
function CareTab({ result }) {
  const opts = Array.isArray(result.care_options) ? result.care_options : [];
  const rec = result.recommended_care || opts[0] || null;
  const nearHosp = result.nearest_hospital || null;
  const cc = result.care_choice || {};
  if (!rec) {
    return (
      <div>
        <p className="kicker">Hospital choice · scored, not guessed</p>
        <p className="mt-2 text-[12px] leading-snug text-ink-soft">
          No mapped Hospital or Clinic is reachable on the road network from this point at this snow
          depth.
        </p>
      </div>
    );
  }
  const hub = rec.hub || {};
  const eta = fmtEta(rec.snow_eta_min);
  const base = fmtEta(rec.clear_eta_min);
  const alternatives = opts.filter((o) => o.rank !== rec.rank);
  // Nursing homes are not hospitals (even when their OSM tag says hospital).
  const hospitalOnly = opts.filter((o) => o.type === "Hospital" && !o.nursing_home);
  return (
    <div data-care-choice>
      <p className="kicker">Hospital choice · scored, not guessed</p>
      <div className="mt-2 flex items-start justify-between gap-3">
        <h2 className="font-display text-[26px] font-semibold leading-[1.02] tracking-[-0.015em] text-ink sm:text-[29px]">
          {hub.name}
        </h2>
        <span className="mt-1 flex shrink-0 items-center gap-1.5 border border-ink/20 px-2 py-1 font-mono text-[9px] font-medium uppercase tracking-[0.14em] text-ink-soft">
          <span className="h-2 w-2 rounded-full" style={{ background: hubColor(hub.type) }} aria-hidden="true" />
          {hub.type}
        </span>
      </div>
      <p className="mt-1 text-[12px] leading-snug text-ink-soft">{rec.capability}</p>

      <Hero
        value={eta.value}
        unit={eta.unit}
        tone={rec.vehicle_accessible ? "ink" : "signal"}
        sub={eta.sub}
      />
      <p className="mt-2.5 font-mono text-[10.5px] uppercase tracking-[0.08em] text-ink-soft">
        +{Number(rec.delay_min).toFixed(1)} min vs clear ({base.value} min)
        {rec.delay_multiplier != null ? ` · ×${Number(rec.delay_multiplier).toFixed(2)} delay` : ""}
        {rec.vehicle_accessible ? " · vehicle access" : " · walk only, no vehicle route"}
      </p>
      <ScoreLine option={rec} top={rec} />
      <p className="mt-1.5 text-[11.5px] leading-snug text-ink-soft">{rec.why}</p>
      <p className="mt-2 rounded-md border border-glacier/30 bg-glacier/[0.08] px-2.5 py-1.5 font-mono text-[9px] uppercase leading-relaxed tracking-[0.06em] text-[#bfe6ff]">
        Care route drawn on the map: {hub.name} → pin, coloured by modelled delay
      </p>

      {nearHosp && nearHosp.hub && nearHosp.hub.id !== hub.id && (
        <p className="mt-2.5 border-l-2 border-ochre pl-2.5 text-[11.5px] leading-snug text-ink-soft">
          <span className="font-semibold text-ink">Nearest hospital:</span> {nearHosp.hub.name} ·{" "}
          {Number(nearHosp.snow_eta_min).toFixed(1)} min
          {nearHosp.vehicle_accessible ? "" : " · walk only"}
          {hospitalOnly.length === 0
            ? " — no mapped Hospital is reachable, only clinics."
            : Number(nearHosp.score) > Number(rec.score)
              ? " — ranks below the recommended option on score."
              : ""}
        </p>
      )}

      {alternatives.length > 0 && (
        <div className="mt-3 border-t border-ink/15 pt-2.5">
          <h3 className="kicker">Ranked alternatives</h3>
          <ol className="mt-1.5 space-y-2">
            {alternatives.map((o) => (
              <li key={o.hub?.id || o.rank} className="flex gap-2.5">
                <span className="mt-[2px] w-4 shrink-0 font-mono text-[10px] font-semibold text-ink-mute">
                  {String(o.rank).padStart(2, "0")}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="flex min-w-0 items-center gap-1.5 text-[12px] font-medium leading-snug text-ink">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ background: hubColor(o.hub?.type) }}
                        aria-hidden="true"
                      />
                      <span className="truncate">{o.hub?.name}</span>
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-ink">
                      {Number(o.snow_eta_min).toFixed(1)} min
                    </span>
                  </div>
                  <p className="mt-0.5 font-mono text-[8.5px] uppercase tracking-[0.08em] text-ink-mute">
                    {o.nursing_home ? "Nursing home (not a hospital)" : o.type}
                    {o.capability ? ` · ${String(o.capability).split(" — ")[1] || o.capability}` : ""}
                    {o.vehicle_accessible ? "" : " · walk only"}
                  </p>
                  <ScoreLine option={o} top={rec} />
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}

      <div className="mt-3 border-t border-ink/15 pt-2.5">
        <h3 className="kicker">How the choice is scored</h3>
        <p className="mt-1.5 text-[11px] leading-snug text-ink-soft">
          Every mapped Hospital and Clinic is routed from this pin on the same snow road model used
          for the ETA (Dijkstra over the real road graph, road classes slowed or shut by the snow
          depth). Score = travel time under current snow + {Number(cc.clinic_penalty_min ?? 12)} min
          for a Clinic (first aid, not definitive care) + {Number(cc.nursing_home_penalty_min ?? 60)} min
          for a Nursing home (not a hospital, and always ranked last) + {Number(cc.walk_only_penalty_min ?? 45)} min
          if there is no vehicle access. Lowest score is recommended; ties go to the shorter time,
          then a Hospital. Police posts are excluded.
        </p>
        <p className="mt-1.5 text-[10.5px] leading-snug text-ink-mute">
          {cc.caveat ||
            "Facility records are OpenStreetMap community records checked against OSM: presence does not confirm a facility is open, staffed or equipped. Simulation ranking only, not medical advice."}
        </p>
      </div>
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

      <DelayBreakdown delay={result.route_delay} />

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
        <span className="font-medium text-ink-soft">Community data: </span>
        an OpenStreetMap record checked against OSM is not confirmation that a facility is open,
        staffed or equipped. Mapped Ski Patrol (Gulmarg Ski Patrol Office / Hut, inside the study
        area) and fire-station records (nearest: Pattan, about 19 km away) are listed on the
        Sources tab and in Data, but are informational only and not part of the routing model or
        hospital ranking. Dispatch assignment and travel times are simulation estimates, not
        guaranteed response times; no live road-closure or traffic feed is connected, and ETAs are
        free-flow.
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
      <div role="tablist" aria-label="Response time views" className="grid grid-cols-4 border-b border-ink/15">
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
              className={`relative flex min-h-[50px] flex-col items-start justify-center gap-0.5 border-r border-ink/15 px-2 py-1.5 text-left transition last:border-r-0 sm:px-2.5 ${
                on
                  ? "bg-gradient-to-b from-glacier/25 to-transparent text-white"
                  : "text-ink-mute hover:bg-paper-dark/60 hover:text-ink"
              }`}
            >
              {on && (
                <span
                  className="absolute inset-x-0 top-0 h-[2px] bg-glacier shadow-[0_0_10px_rgba(56,189,248,0.9)]"
                  aria-hidden="true"
                />
              )}
              <span className={`font-mono text-[8px] tracking-[0.2em] ${on ? "text-[#9ed9ff]" : "text-ink-mute/70"}`}>
                {t.n}
              </span>
              <span className="font-mono text-[8px] font-medium uppercase leading-[1.25] tracking-[0.06em] sm:text-[9px] sm:tracking-[0.08em]">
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
        {tab === "care" && <CareTab result={result} />}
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
