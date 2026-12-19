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
import { EMBEDDED } from "./embed.js";

const TABS = [
  { id: "storm", label: "Snow impact" },
  { id: "care", label: "Hospitals" },
  { id: "dispatch", label: "Responder" },
  { id: "clear", label: "No snow" },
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
      ? "bg-signal text-white"
      : risk === "high"
        ? "bg-ochre text-[#07111f]"
        : risk === "moderate"
          ? "bg-ochre/20 text-ochre"
          : "bg-glacier-soft text-glacier-dark";
  return (
    <span
      className={`shrink-0 rounded px-2 py-1 text-[12.5px] font-semibold ${styles}`}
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
          className={`font-display text-[40px] font-semibold leading-none tracking-[-0.02em] ${
            tone === "signal" ? "hero-num-signal" : "hero-num"
          }`}
        >
          {value}
        </span>
        <span className="mb-0.5 text-[14px] text-ink-soft">
          {unit}
        </span>
      </div>
      {sub && <p className="mt-2 text-[12px] text-ink-mute">{sub}</p>}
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
      <p className="kicker">Same route with no snow</p>
      <Hero value={base.value} unit={base.unit} sub={base.sub} />
      <p className="mt-3 max-w-[38ch] text-[13.5px] leading-relaxed text-ink-soft">
        Response time on open roads with no snow effect: the baseline before the storm.
      </p>
      {rs.approach_km > 0 && (
        <p className="mt-1.5 text-[12px] leading-snug text-ink-mute">
          Includes a {fmtDistance(rs.off_road_distance_m)} walked approach from the mapped road to the
          pin.
        </p>
      )}
      <dl className="mt-4 grid grid-cols-3 gap-3 border-t border-ink/15 pt-3">
        <div>
          <dt className="kicker text-[11px]">Unit</dt>
          <dd className="mt-1 text-[13px] font-medium leading-snug text-ink">{hub?.name || "—"}</dd>
        </div>
        <div>
          <dt className="kicker text-[11px]">Route</dt>
          <dd className="mt-1 text-[13px] leading-snug text-ink">
            {rs.distance_km != null ? `${rs.distance_km} km` : "—"}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[11px]">Roads</dt>
          <dd className="mt-1 text-[12px] leading-snug text-ink">{classes || "—"}</dd>
        </div>
      </dl>
      <p className="mt-4 border-t border-ink/15 pt-3 text-[11.5px] leading-relaxed text-ink-mute">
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
        <span className="text-[11px] text-ink-mute">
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
              <div className="flex items-baseline justify-between gap-2 text-[12px] leading-tight">
                <span className="flex min-w-0 items-center gap-1.5 text-ink">
                  <span
                    className="h-[7px] w-[7px] shrink-0 rounded-full"
                    style={{ background: color }}
                    aria-hidden="true"
                  />
                  <span className="truncate">{c.road_class_label}</span>
                </span>
                <span className="shrink-0 text-[11px] text-ink-mute">{speed}</span>
              </div>
              <div
                className="mt-1 flex h-[6px] w-full overflow-hidden rounded-sm bg-white/10"
                role="img"
                aria-label={`${c.road_class_label}: clear ${base.toFixed(1)} min, snow ${snow.toFixed(1)} min, added ${added.toFixed(1)} min`}
              >
                <div style={{ width: `${wBase}%`, background: "#56c4dc" }} title="Clear free-flow time" />
                <div style={{ width: `${wAdded}%`, background: color }} title="Modelled snow delay" />
              </div>
              <p className="mt-0.5 text-[11px] leading-tight text-ink-mute">
                {c.length_km} km · clear {base.toFixed(1)} → snow {snow.toFixed(1)} min
                {added > 0.05
                  ? ` · +${added.toFixed(1)} min (${c.closed ? "class shut, walked" : `×${Number(c.multiplier).toFixed(2)}`})`
                  : " · no delay"}
              </p>
            </li>
          );
        })}
      </ul>
      <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-mute">
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-[5px] w-3 rounded-sm bg-[#56c4dc]" aria-hidden="true" /> clear
          free-flow
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-[5px] w-3 rounded-sm bg-[#e28a3c]" aria-hidden="true" />{" "}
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
    <p className="mt-1 text-[11px] leading-relaxed text-ink-mute">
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
        <p className="kicker">Recommended for care</p>
        <p className="mt-2 text-[13px] leading-snug text-ink-soft">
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
      <p className="kicker">Recommended for care</p>
      <div className="mt-2 flex items-start justify-between gap-3">
        <h2 className="font-display text-[20px] font-semibold leading-snug text-ink">
          {hub.name}
        </h2>
        <span className="mt-1 flex shrink-0 items-center gap-1.5 border border-ink/20 px-2 py-1 text-[11px] font-medium text-ink-soft">
          <span className="h-2 w-2 rounded-full" style={{ background: hubColor(hub.type) }} aria-hidden="true" />
          {hub.type}
        </span>
      </div>
      <p className="mt-1 text-[13px] leading-snug text-ink-soft">{rec.capability}</p>

      <Hero
        value={eta.value}
        unit={eta.unit}
        tone={rec.vehicle_accessible ? "ink" : "signal"}
        sub={eta.sub}
      />
      <p className="mt-2.5 text-[12px] text-ink-soft">
        +{Number(rec.delay_min).toFixed(1)} min vs clear ({base.value} min)
        {rec.delay_multiplier != null ? ` · ×${Number(rec.delay_multiplier).toFixed(2)} delay` : ""}
        {rec.vehicle_accessible ? " · vehicle access" : " · walk only, no vehicle route"}
      </p>
      <ScoreLine option={rec} top={rec} />
      <p className="mt-1.5 text-[12.5px] leading-snug text-ink-soft">{rec.why}</p>
      <p className="mt-2 rounded-md border border-glacier/30 bg-glacier/[0.08] px-2.5 py-1.5 text-[13px] leading-relaxed text-[#bfe6f0]">
        Care route drawn on the map: {hub.name} → pin, coloured by modelled delay
      </p>

      {nearHosp && nearHosp.hub && nearHosp.hub.id !== hub.id && (
        <p className="mt-2.5 border-l-2 border-ochre pl-2.5 text-[12.5px] leading-snug text-ink-soft">
          <span className="font-semibold text-ink">Nearest hospital:</span> {nearHosp.hub.name} ·{" "}
          {Number(nearHosp.snow_eta_min).toFixed(1)} min
          {nearHosp.vehicle_accessible ? "" : " · walk only"}
          {hospitalOnly.length === 0
            ? ", no mapped Hospital is reachable, only clinics."
            : Number(nearHosp.score) > Number(rec.score)
              ? ": ranks below the recommended option on score."
              : ""}
        </p>
      )}

      {alternatives.length > 0 && (
        <div className="mt-3 border-t border-ink/15 pt-2.5">
          <h3 className="kicker">Ranked alternatives</h3>
          <ol className="mt-1.5 space-y-2">
            {alternatives.map((o) => (
              <li key={o.hub?.id || o.rank} className="flex gap-2.5">
                <span className="mt-[2px] w-4 shrink-0 text-[11.5px] font-semibold text-ink-mute">
                  {String(o.rank).padStart(2, "0")}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="flex min-w-0 items-center gap-1.5 text-[13px] font-medium leading-snug text-ink">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ background: hubColor(o.hub?.type) }}
                        aria-hidden="true"
                      />
                      <span className="truncate">{o.hub?.name}</span>
                    </span>
                    <span className="shrink-0 text-[12px] text-ink">
                      {Number(o.snow_eta_min).toFixed(1)} min
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] text-ink-mute">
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
        <p className="mt-1.5 text-[12px] leading-snug text-ink-soft">
          Every mapped Hospital and Clinic is routed from this pin on the same snow road model used
          for the ETA (Dijkstra over the real road graph, road classes slowed or shut by the snow
          depth). Score = travel time under current snow + {Number(cc.clinic_penalty_min ?? 12)} min
          for a Clinic (first aid, not definitive care) + {Number(cc.nursing_home_penalty_min ?? 60)} min
          for a Nursing home (not a hospital, and always ranked last) + {Number(cc.walk_only_penalty_min ?? 45)} min
          if there is no vehicle access. Lowest score is recommended; ties go to the shorter time,
          then a Hospital. Police posts are excluded.
        </p>
        <p className="mt-1.5 text-[12px] leading-snug text-ink-mute">
          {cc.caveat ||
            "Facility records are OpenStreetMap community records checked against OSM: presence does not confirm a facility is open, staffed or equipped. Simulation ranking only, not medical advice."}
        </p>
      </div>
    </div>
  );
}

function StormTab({ result }) {
  const ci = result.citizen_impact || {};
  const cond = result.conditions || {};
  const rs = result.route_summary || {};
  const veh = Number(rs.vehicle_km) || 0;
  const walkClosed = Number(rs.walk_closed_km) || 0;
  const approachKm = Number(rs.approach_km) || 0;
  const hasBreakdown = veh > 0 || walkClosed > 0 || approachKm > 0;
  return (
    <div>
      <p className="text-[14px] leading-snug text-ink">{etaModeLine(result)}</p>
      <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 border-t border-ink/15 pt-2.5 text-[11.5px] text-ink-mute">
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
              <li key={i} className="flex gap-2 text-[12.5px] leading-snug text-ink">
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
              <li key={i} className="flex gap-2.5 text-[12.5px] leading-snug text-ink-soft">
                <span className="mt-[1px] w-4 shrink-0 text-[11.5px] font-medium text-ink-mute">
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
      <p className="kicker">Fastest mapped responder</p>
      <div className="mt-2 flex items-start justify-between gap-3">
        <h2 className="font-display text-[20px] font-semibold leading-snug text-ink">
          {hub.name}
        </h2>
        <span className="mt-1 flex shrink-0 items-center gap-1.5 border border-ink/20 px-2 py-1 text-[11px] font-medium text-ink-soft">
          <span className="h-2 w-2 rounded-full" style={{ background: color }} aria-hidden="true" />
          {hub.type}
        </span>
      </div>
      <p className="mt-1.5 text-[13px] leading-snug text-ink-soft">{hub.assigned_as}</p>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2.5 border-t border-ink/15 pt-3">
        <div>
          <dt className="kicker text-[11px]">Coordinates</dt>
          <dd className="mt-0.5 text-[12.5px] text-ink">
            {hub.lat.toFixed(5)}, {hub.lng.toFixed(5)}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[11px]">Elevation</dt>
          <dd className="mt-0.5 text-[12.5px] text-ink">
            {hub.elevation_m != null ? `${Math.round(hub.elevation_m)} m` : "n/a"}
          </dd>
        </div>
        <div>
          <dt className="kicker text-[11px]">Road distance</dt>
          <dd className="mt-0.5 text-[12.5px] text-ink">{hub.road_distance_km} km</dd>
        </div>
        <div>
          <dt className="kicker text-[11px]">OSM record</dt>
          <dd className="mt-0.5 text-[12.5px] text-ink">{hub.osm_id}</dd>
        </div>
      </dl>

      {hub.type === "Police" && (
        <p className="mt-3 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[12.5px] leading-snug text-signal-dark">
          The fastest mapped responder here is a police post. It is not a medical facility and is
          not modelled as providing medical care.
        </p>
      )}

      {(veh > 0 || walkClosed > 0 || approachM > 0 || !result.off_road_rescue) && (
        <div className="mt-4 border-t border-ink/15 pt-3">
          <h3 className="kicker">How the route runs</h3>
          <dl className="mt-2 grid grid-cols-3 gap-x-4 gap-y-2">
            <div>
              <dt className="kicker text-[11px]">Driven</dt>
              <dd className="mt-0.5 text-[13px] text-ink">{veh > 0 ? `${veh.toFixed(1)} km` : "—"}</dd>
            </div>
            <div>
              <dt className="kicker text-[11px]">Walked on shut road</dt>
              <dd className="mt-0.5 text-[13px] text-ink">
                {walkClosed > 0 ? `${walkClosed.toFixed(1)} km` : "—"}
              </dd>
            </div>
            <div>
              <dt className="kicker text-[11px]">{result.off_road_rescue ? "Foot approach" : "Approach from road"}</dt>
              <dd className="mt-0.5 text-[13px] text-ink">
                {approachM > 0 ? fmtDistance(approachM) : "—"}
              </dd>
            </div>
          </dl>
          {!result.off_road_rescue && (
            <p className="mt-2.5 text-[12.5px] leading-snug text-ink-soft">
              {approachM > 0
                ? `The pin is beside the mapped road and is not off-road.${walkClosed > 0 && veh === 0 ? " At this depth the mapped road itself is modelled as closed, so that stretch is walked too." : ""} Because it is ${fmtDistance(approachM)} from the road line (driveways and building entrances are not in OpenStreetMap) that last hop is walked at 3 km/h and counted in the ETA.`
                : walkClosed > 0 && veh === 0
                  ? "The pin sits on the mapped road; at this depth that road is modelled as closed, so the route is walked."
                  : "The pin sits on the mapped road, so no approach walk is added."}
            </p>
          )}
        </div>
      )}

      {result.off_road_rescue && off && (
        <div className="mt-4 border-t border-ink/15 pt-3">
          <h3 className="kicker">On foot from the road head</h3>
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2.5">
            <div>
              <dt className="kicker text-[11px]">Foot approach</dt>
              <dd className="mt-0.5 text-[12.5px] text-ink">
                {(off.foot_approach_m / 1000).toFixed(1)} km · {off.foot_approach_min} min
              </dd>
            </div>
            <div>
              <dt className="kicker text-[11px]">Elevation gain</dt>
              <dd className="mt-0.5 text-[12.5px] text-ink">
                +{off.elevation_gain_on_approach_m} m
              </dd>
            </div>
            <div>
              <dt className="kicker text-[11px]">Road head</dt>
              <dd className="mt-0.5 text-[12.5px] text-ink">
                {off.road_head.lat.toFixed(4)}, {off.road_head.lng.toFixed(4)}
                {off.road_head.elevation_m != null
                  ? ` · ${Math.round(off.road_head.elevation_m)} m`
                  : ""}
              </dd>
            </div>
            <div>
              <dt className="kicker text-[11px]">Assumed foot speed</dt>
              <dd className="mt-0.5 text-[12.5px] text-ink">
                {off.assumed_foot_speed_kph} km/h
              </dd>
            </div>
          </dl>
          <p className="mt-2.5 text-[12.5px] leading-snug text-ink-soft">{off.assigned_unit_note}</p>
          <p className="mt-1.5 text-[12px] leading-snug text-ink-mute">{off.caveat}</p>
        </div>
      )}

      {extreme && (
        <p className="mt-4 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[12.5px] leading-snug text-signal-dark">
          At 100 cm the model treats every road class as overwhelmed: vehicle access is not modelled
          at this depth, whatever unit is shown.
        </p>
      )}

      <div className="mt-4 border-t border-ink/15 pt-3 text-[12px] leading-relaxed text-ink-mute">
        <span className="font-medium text-ink-soft">Community data: </span>
        an OpenStreetMap record checked against OSM is not confirmation that a facility is open,
        staffed or equipped. Mapped Ski Patrol (Gulmarg Ski Patrol Office / Hut, inside the study
        area) and fire-station records (nearest: Pattan, about 19 km away) are listed on the
        Model integrity and Infrastructure views, but are informational only and not part of the routing model or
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

/** Clear-road time against snow time for the same point, on one scale. */
function Comparison({ result }) {
  const clear = Number(result.baseline_eta_min);
  const snow = Number(result.snow_eta_min);
  const max = Math.max(clear, snow, 0.1);
  const critical = result.citizen_impact?.risk_level === "critical";
  const e = fmtEta(snow);
  const c = fmtEta(clear);
  const Bar = ({ v, color }) => (
    <div className="mt-2 h-2 bg-white/[0.07]">
      <div className="h-full transition-[width] duration-500" style={{ width: `${Math.max(1, (v / max) * 100)}%`, background: color }} />
    </div>
  );
  return (
    <dl className="mt-4 space-y-4">
      <div>
        <div className="flex items-end justify-between gap-3">
          <dt className="text-[14px] text-ink-soft">With {cmLabel(result.request.snowfall_cm)} of snow</dt>
          <dd className={`font-display text-[44px] font-semibold leading-none tracking-[-0.03em] ${critical ? "hero-num-signal" : "hero-num"}`}>
            {e.value}
            <span className="ml-1.5 text-[15px] font-medium tracking-normal text-ink-soft">{e.unit}</span>
          </dd>
        </div>
        <Bar v={snow} color={critical ? "#e5534b" : "#e9ae45"} />
        {e.sub && <p className="mt-1 text-right text-[12.5px] text-ink-mute">{e.sub}</p>}
      </div>
      <div>
        <div className="flex items-end justify-between gap-3">
          <dt className="text-[14px] text-ink-soft">On clear roads</dt>
          <dd className="font-display text-[22px] font-semibold leading-none text-ink">
            {c.value}
            <span className="ml-1.5 text-[14px] font-medium text-ink-soft">{c.unit}</span>
          </dd>
        </div>
        <Bar v={clear} color="#56c4dc" />
      </div>
    </dl>
  );
}

export default function Telemetry({ result, point, onHide, loading, lastUpdated, pinned, onPin, onUnpin }) {
  const [tab, setTab] = useState("storm");
  const risk = result?.citizen_impact?.risk_level || "low";
  const compare = compareWithPinned(result, pinned, risk);
  // A result belongs to the place it was run for. Until the new run returns,
  // never show the previous place's numbers under the new name.
  const same = (a, b) => Math.abs(Number(a) - Number(b)) < 1e-5;
  if (point && result?.request && !(same(result.request.lat, point.lat) && same(result.request.lng, point.lng))) {
    return (
      <section className="px-5 py-4" aria-busy="true" data-result-pending>
        <p className="text-[13px] text-ink-mute">Time for help to reach</p>
        <h1 className="mt-0.5 text-[20px] font-semibold leading-snug text-white">{point.label}</h1>
        <p className="mt-4 text-[14px] text-ink-soft">{loading ? "Running the road model for this point…" : "No result for this point."}</p>
        {loading && (
          <div className="mt-3 h-[2px] overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        )}
      </section>
    );
  }
  return (
    <section className="relative">
      {loading && (
        <div className="absolute inset-x-0 top-0 z-10 h-[2px] overflow-hidden bg-ink/10" aria-hidden="true">
          <div className="load-bar" />
        </div>
      )}
      <div className="px-5 pb-5 pt-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[13px] text-ink-mute">Time for help to reach</p>
            <h1 className="mt-0.5 text-[20px] font-semibold leading-snug text-white">{point?.label || "Selected point"}</h1>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <RiskTag risk={risk} />
            {onHide && (
              <button type="button" onClick={onHide} aria-label="Hide results" title="Hide results" className={`h-8 w-8 place-items-center rounded-md text-ink-mute transition-colors hover:bg-white/10 hover:text-white ${EMBEDDED ? "grid" : "hidden lg:grid"}`}>
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true">
                  <path d="m4 4 8 8M12 4l-8 8" />
                </svg>
              </button>
            )}
          </div>
        </div>
        <Comparison result={result} />
        <p className="mt-4 text-[13px] leading-snug text-ink-soft">
          From <span className="font-medium text-ink">{result.nearest_hub?.name || "the nearest mapped unit"}</span>
          {result.nearest_hub?.type ? ` (${result.nearest_hub.type.toLowerCase()})` : ""}, the fastest mapped responder.
        </p>
      </div>
      <div role="tablist" aria-label="Result details" className="sticky top-0 z-[5] flex justify-between overflow-x-auto border-y border-ink-line bg-paper px-3 [scrollbar-width:none]">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls="telemetry-panel"
            onClick={() => setTab(t.id)}
            className="bar-tab h-11 px-1 text-[12.5px] xl:px-1.5 xl:text-[13px] after:!inset-x-1"
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="telemetry-panel" aria-labelledby={`tab-${tab}`} className="px-5 py-4">
        {tab === "clear" && <ClearTab result={result} />}
        {tab === "storm" && <StormTab result={result} />}
        {tab === "dispatch" && <DispatchTab result={result} />}
        {tab === "care" && <CareTab result={result} />}
      </div>

      <div className="border-t border-ink/15 px-4 py-2.5 sm:px-5" data-scenario-strip>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="text-[11px] font-medium leading-relaxed text-ink-mute">
              {pinned ? (
                <>
                  Pinned <span className="text-ink">{pinned.point?.label || "point"}</span> ·{" "}
                  {Number(pinned.snowfall_cm)} cm · {fmtMin(pinned.eta_min)}
                  {pinned.risk ? ` · ${RISK_LABEL[pinned.risk] || pinned.risk}` : ""}
                </>
              ) : (
                "Pin this result, change the snow, then compare the two."
              )}
            </p>
            {compare && (
              <p className="mt-1 text-[11px] leading-relaxed tracking-[0.02em] text-ink-soft">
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
                className="btn-quiet"
              >
                Clear pin
              </button>
            )}
            {onPin && (
              <button
                type="button"
                onClick={() => onPin()}
                aria-label="Pin this scenario for comparison"
                className="btn-quiet"
              >
                Pin scenario
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-ink/15 px-4 py-2 text-[11px] text-ink-mute sm:px-5">
        <span className="flex items-center gap-1.5">
          <span
            className={`inline-block h-1.5 w-1.5 rounded-full ${loading ? "animate-pulse bg-ochre" : "bg-moss"}`}
            aria-hidden="true"
          />
          {loading ? "Recomputing" : `Updated ${lastUpdated ? lastUpdated.toLocaleTimeString() : "—"}`}
        </span>
        <span>Simulation only</span>
      </div>
      <div className="border-t border-ink/15 px-4 py-2.5 text-[11.5px] leading-snug text-ink-mute sm:px-5">
        {result.disclaimer}
        <p className="mt-1 text-[13px] leading-relaxed text-ink-mute/80">
          Imagery © Esri, Maxar, Earthstar Geographics · Roads © Esri, HERE, Garmin · Map data ©
          OpenStreetMap contributors (ODbL)
        </p>
      </div>
    </section>
  );
}
