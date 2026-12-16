import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  MapContainer,
  TileLayer,
  Polyline,
  CircleMarker,
  Marker,
  Tooltip,
  Popup,
  useMap,
  useMapEvents,
} from "react-leaflet";
import L from "leaflet";
import {
  AlertTriangle,
  Car,
  ChevronDown,
  Clock,
  Footprints,
  Gauge,
  Info,
  Layers,
  Loader2,
  MapPin,
  Mountain,
  PhoneCall,
  RefreshCw,
  Route,
  ShieldAlert,
  Siren,
  Snowflake,
  Sun,
} from "lucide-react";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:7860").replace(/\/+$/, "");

/** Map opens centred on Gulmarg town. */
const MAP_CENTRE = [34.0484, 74.3805];
/** Slightly inside the area the backend accepts, so clicks do not fall outside it. */
const MAX_BOUNDS = [
  [33.92, 74.21],
  [34.27, 74.55],
];

const PRESETS = [
  { id: "market", name: "Gulmarg Market", lat: 34.04897, lng: 74.39212, note: "Town centre · ~2,650 m" },
  { id: "gondola", name: "Gondola Phase 1", lat: 34.04564, lng: 74.38463, note: "G1 base station" },
  { id: "tangmarg", name: "Tangmarg Road Hairpins", lat: 34.053, lng: 74.4139, note: "Gulmarg–Tangmarg road" },
  { id: "apharwat", name: "Apharwat Ridge", lat: 34.02044, lng: 74.33699, note: "~4,140 m · off the drivable network" },
];

const TILES = {
  dark: [
    {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
      attribution:
        "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ &middot; Map data &copy; OpenStreetMap contributors",
      maxZoom: 16,
    },
    {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
      attribution: "",
      maxZoom: 16,
    },
  ],
  terrain: [
    {
      url: "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
      attribution:
        'Map data: &copy; OpenStreetMap contributors, SRTM | Map style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
      subdomains: "abc",
      maxZoom: 17,
    },
  ],
};

const HUB_COLORS = { Hospital: "#fb7185", Clinic: "#fbbf24", Police: "#38bdf8" };
const hubColor = (type) => HUB_COLORS[type] || "#a78bfa";

const RISK = {
  low: { label: "Low", chip: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300", dot: "ok" },
  moderate: { label: "Moderate", chip: "border-amber-500/40 bg-amber-500/15 text-amber-300", dot: "warn" },
  high: { label: "High", chip: "border-orange-500/40 bg-orange-500/15 text-orange-200", dot: "danger" },
  critical: { label: "Critical", chip: "border-rose-500/40 bg-rose-500/15 text-rose-200", dot: "danger" },
};

/** Storm Lab sliders shown in the advanced section, in display order. */
const STORM_ORDER = [
  "precip_multiplier",
  "temperature_offset_c",
  "humidity_offset_pct",
  "duration_multiplier",
  "orographic_gradient_pct_per_km",
];

function fmtEta(min) {
  if (min == null || !Number.isFinite(min)) return { value: "—", sub: "" };
  if (min < 100) return { value: min.toFixed(1), sub: "min" };
  const h = Math.floor(min / 60);
  const m = Math.round(min - h * 60);
  return { value: Math.round(min).toLocaleString(), sub: `min ≈ ${h} h ${String(m).padStart(2, "0")} min` };
}

function extractError(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(".") || "request"}: ${d.msg}`)
      .join("; ");
  }
  return `Request failed (HTTP ${status})`;
}

function etaModeLabel(result) {
  if (!result) return "";
  if (result.off_road_rescue) return "Off-road: vehicle to road head, then on foot";
  if (result.eta_mode === "mixed_vehicle_and_foot") return "Mixed: vehicle where open, on foot where closed";
  return "Vehicle on open roads";
}

const pinIcon = (cls) =>
  L.divIcon({
    className: "",
    html: `<div class="pulse-dot ${cls}"></div>`,
    iconSize: [14, 14],
    iconAnchor: [7, 7],
  });
const HUB_RING_ICON = L.divIcon({
  className: "",
  html: '<div class="hub-ring"><span></span></div>',
  iconSize: [38, 38],
  iconAnchor: [19, 19],
});
const ROAD_HEAD_ICON = L.divIcon({
  className: "",
  html: '<div class="road-head"></div>',
  iconSize: [12, 12],
  iconAnchor: [6, 6],
});

function MapFly({ target, seq }) {
  const map = useMap();
  useEffect(() => {
    if (!seq || !target) return;
    map.flyTo([target.lat, target.lng], Math.max(map.getZoom(), 14), { duration: 0.9 });
    // Only when a preset is chosen (seq changes), not on every map click.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seq]);
  return null;
}

function ClickCatcher({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}
function HubLayer({ hubs, assigned, onSimulate }) {
  return (
    <>
      {hubs.map((h) => (
        <CircleMarker
          key={h.id}
          center={[h.lat, h.lng]}
          radius={assigned && assigned.id === h.id ? 9.5 : 6.5}
          pathOptions={{
            color: "#0b1220",
            weight: 1.5,
            fillColor: hubColor(h.type),
            fillOpacity: 0.95,
          }}
        >
          <Tooltip direction="top" offset={[0, -6]} className="hub-tooltip" opacity={1}>
            {h.name} · {h.type}
          </Tooltip>
          <Popup>
            <div style={{ minWidth: 200 }}>
              <div style={{ fontWeight: 700, fontSize: 13 }}>{h.name}</div>
              <div style={{ color: "#94a3b8", marginBottom: 4 }}>
                {h.type}
                {h.elevation_m != null ? ` · ${Math.round(h.elevation_m)} m` : ""}
              </div>
              <div style={{ color: "#cbd5e1" }}>OSM {h.osm_id}</div>
              <div style={{ color: "#fbbf24", marginTop: 4 }}>{h.operational_status}</div>
              <button
                type="button"
                onClick={() => onSimulate(h.lat, h.lng)}
                style={{
                  marginTop: 8,
                  padding: "4px 10px",
                  borderRadius: 6,
                  border: "1px solid #0ea5e9",
                  background: "rgba(14,165,233,0.18)",
                  color: "#e0f2fe",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                Simulate for this location
              </button>
            </div>
          </Popup>
        </CircleMarker>
      ))}
      {assigned && (
        <Marker
          position={[assigned.lat, assigned.lng]}
          icon={HUB_RING_ICON}
          interactive={false}
          zIndexOffset={600}
        />
      )}
    </>
  );
}

function RouteLayer({ result }) {
  // react-leaflet sets pathOptions after the path element exists, so Leaflet's
  // className option is not applied on updates. Add the animation class to the
  // SVG element directly whenever the route or its mode changes.
  const lineRef = useRef(null);
  const coords = result?.route_coords || [];
  const onFoot = Boolean(result) && (result.eta_mode !== "vehicle" || result.off_road_rescue);
  const first = coords[0];
  const signature = `${coords.length}|${onFoot}|${first ? first.join(",") : ""}`;
  useEffect(() => {
    const el = lineRef.current?.getElement?.();
    if (!el) return;
    el.classList.remove("route-glow", "route-foot");
    el.classList.add(onFoot ? "route-foot" : "route-glow");
  }, [signature, onFoot]);
  if (!result || coords.length < 2) return null;
  const options = onFoot
    ? {
        color: "#fbbf24",
        weight: 6,
        dashArray: "1 10",
        lineCap: "round",
        lineJoin: "round",
      }
    : {
        color: "#38bdf8",
        weight: 5,
        dashArray: "12 8",
        lineCap: "round",
        lineJoin: "round",
      };
  const head =
    result.off_road_rescue && result.off_road_details && result.off_road_details.road_head
      ? result.off_road_details.road_head
      : null;
  return (
    <>
      <Polyline ref={lineRef} positions={coords} pathOptions={options} />
      {head && (
        <Marker position={[head.lat, head.lng]} icon={ROAD_HEAD_ICON} interactive={false} zIndexOffset={550}>
          <Tooltip direction="top" offset={[0, -8]} className="hub-tooltip" opacity={1}>
            Road head · {Math.round(head.elevation_m || 0)} m · foot approach starts here
          </Tooltip>
        </Marker>
      )}
    </>
  );
}

function Card({ children, className = "" }) {
  return (
    <section
      className={`pointer-events-auto rounded-xl border border-slate-700/70 bg-command-900/90 p-3.5 text-slate-100 shadow-xl shadow-black/50 backdrop-blur-md ${className}`}
    >
      {children}
    </section>
  );
}

function CardTitle({ icon: Icon, children, right }) {
  return (
    <div className="mb-2.5 flex items-center justify-between gap-2">
      <h2 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
        {Icon && <Icon className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />}
        {children}
      </h2>
      {right}
    </div>
  );
}

function EtaCard({ result, loading }) {
  const base = fmtEta(result?.baseline_eta_min);
  const snow = fmtEta(result?.snow_eta_min);
  const mode = etaModeLabel(result);
  const offRoad = Boolean(result?.off_road_rescue);
  return (
    <Card>
      <CardTitle
        icon={Clock}
        right={
          loading ? (
            <span className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wider text-sky-300">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" /> Simulating
            </span>
          ) : null
        }
      >
        Emergency response time
      </CardTitle>
      <div className="grid grid-cols-2 gap-2.5">
        <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/[0.07] p-2.5">
          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-300/90">
            <Sun className="h-3.5 w-3.5" aria-hidden="true" /> Clear weather ETA
          </div>
          <div className="mt-1.5 flex items-baseline gap-1 font-mono">
            <span className="text-3xl font-bold leading-none text-emerald-100">{base.value}</span>
            <span className="text-xs text-emerald-200/80">min</span>
          </div>
          <div className="mt-1 min-h-[14px] text-[10px] text-slate-400">No snow effect · free-flow</div>
        </div>
        <div className="rounded-lg border border-sky-500/30 bg-sky-500/[0.09] p-2.5">
          <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-sky-300/90">
            <Snowflake className="h-3.5 w-3.5" aria-hidden="true" /> Snowstorm ETA
          </div>
          <div className="mt-1.5 flex items-baseline gap-1 font-mono">
            <span
              className={`text-3xl font-bold leading-none ${
                offRoad ? "text-amber-200" : "text-sky-100"
              }`}
            >
              {snow.value}
            </span>
            <span className="text-xs text-sky-200/80">min</span>
          </div>
          <div className="mt-1 text-[10px] text-slate-300">
            {snow.sub ? `${snow.sub} · ` : "minutes · "}
            {result ? `+${Number(result.delay_min).toFixed(1)} min vs clear` : ""}
          </div>
        </div>
      </div>
      {result && (
        <div className="mt-2.5 flex items-start gap-1.5 rounded-md bg-slate-800/60 px-2 py-1.5 text-[11px] leading-snug text-slate-300">
          {offRoad ? (
            <Footprints className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" aria-hidden="true" />
          ) : (
            <Car className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-300" aria-hidden="true" />
          )}
          <span>
            {mode}
            {result.snow_vehicle_eta_min != null && result.eta_mode !== "vehicle" ? (
              <> · vehicle-only legs ≈ {Number(result.snow_vehicle_eta_min).toFixed(1)} min</>
            ) : null}
          </span>
        </div>
      )}
    </Card>
  );
}

function MultiplierCard({ result }) {
  const risk = RISK[result?.citizen_impact?.risk_level] || RISK.low;
  const mult = result?.delay_multiplier;
  return (
    <Card>
      <CardTitle
        icon={Gauge}
        right={
          result ? (
            <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${risk.chip}`}>
              {risk.label} risk
            </span>
          ) : null
        }
      >
        Delay multiplier
      </CardTitle>
      <div className="flex items-end justify-between gap-3">
        <div className="font-mono">
          <span className="text-4xl font-bold leading-none text-white">
            {mult != null && Number.isFinite(mult) ? `×${Number(mult).toFixed(2)}` : "—"}
          </span>
        </div>
        <div className="text-right text-[10px] leading-tight text-slate-400">
          snowstorm ETA ÷ clear-weather ETA
          <br />
          <span className="text-slate-500">comparative ratio · model estimate</span>
        </div>
      </div>
      {result && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-300">
          <span>
            <span className="text-slate-500">Lying snow </span>
            <span className="font-mono font-semibold text-sky-200">{result.request.snowfall_cm} cm</span>
          </span>
          <span>
            <span className="text-slate-500">Regime </span>
            <span className="font-medium text-slate-200">{result.conditions.regime}</span>
          </span>
          <span>
            <span className="text-slate-500">Chains </span>
            <span className="font-medium text-slate-200">
              {result.conditions.chains.applied ? "applied (low-class roads reopened)" : result.request.has_chains ? "selected · no effect here" : "off"}
            </span>
          </span>
        </div>
      )}
    </Card>
  );
}

function DispatchCard({ result }) {
  const hub = result?.nearest_hub;
  const off = result?.off_road_details;
  if (!hub) return null;
  const color = hubColor(hub.type);
  return (
    <Card>
      <CardTitle icon={Siren}>Assigned dispatch unit</CardTitle>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-base font-bold leading-tight text-white">{hub.name}</div>
          <div className="mt-0.5 text-[11px] leading-snug text-slate-400">{hub.assigned_as}</div>
        </div>
        <span
          className="shrink-0 rounded-md border px-2 py-0.5 text-[10px] font-semibold"
          style={{ borderColor: `${color}66`, color, background: `${color}1a` }}
        >
          {hub.type}
        </span>
      </div>
      <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
        <div>
          <dt className="text-slate-500">Coordinates</dt>
          <dd className="font-mono text-slate-200">
            {hub.lat.toFixed(5)}, {hub.lng.toFixed(5)}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Elevation</dt>
          <dd className="font-mono text-slate-200">
            {hub.elevation_m != null ? `${Math.round(hub.elevation_m)} m` : "n/a"}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Road distance</dt>
          <dd className="font-mono text-slate-200">{hub.road_distance_km} km</dd>
        </div>
        <div>
          <dt className="text-slate-500">OSM record</dt>
          <dd className="font-mono text-slate-200">{hub.osm_id}</dd>
        </div>
      </dl>
      {hub.type === "Police" && (
        <div className="mt-2 flex items-start gap-1.5 rounded-md border border-rose-500/30 bg-rose-500/[0.08] px-2 py-1.5 text-[10px] leading-snug text-rose-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            The fastest mapped responder here is a police post. It is not a medical facility and is not
            modelled as providing medical care.
          </span>
        </div>
      )}
      <div className="mt-2 flex items-start gap-1.5 rounded-md border border-amber-500/25 bg-amber-500/[0.06] px-2 py-1.5 text-[10px] leading-snug text-amber-200/90">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>
          Unverified: an OpenStreetMap record is not confirmation that the facility is open, staffed or
          equipped. No fire station or Ski Patrol base is mapped in this area.
        </span>
      </div>
      {result.off_road_rescue && off && (
        <div className="mt-2.5 rounded-lg border border-amber-500/30 bg-amber-500/[0.08] p-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-amber-300">
            <Footprints className="h-3.5 w-3.5" aria-hidden="true" /> Off-road rescue · foot approach
          </div>
          <dl className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
            <div>
              <dt className="text-slate-500">Foot approach</dt>
              <dd className="font-mono text-amber-100">
                {(off.foot_approach_m / 1000).toFixed(1)} km · {off.foot_approach_min} min
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Elevation gain</dt>
              <dd className="font-mono text-amber-100">+{off.elevation_gain_on_approach_m} m</dd>
            </div>
            <div>
              <dt className="text-slate-500">Road head (vehicle stops)</dt>
              <dd className="font-mono text-amber-100">
                {off.road_head.lat.toFixed(4)}, {off.road_head.lng.toFixed(4)}
                {off.road_head.elevation_m != null ? ` · ${Math.round(off.road_head.elevation_m)} m` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Assumed foot speed</dt>
              <dd className="font-mono text-amber-100">{off.assumed_foot_speed_kph} km/h</dd>
            </div>
          </dl>
          <p className="mt-1.5 text-[10px] leading-snug text-slate-300">{off.assigned_unit_note}</p>
          <p className="mt-1 text-[10px] leading-snug text-slate-400">{off.caveat}</p>
        </div>
      )}
    </Card>
  );
}

function ImpactCard({ result }) {
  const ci = result?.citizen_impact;
  const cond = result?.conditions;
  if (!ci) return null;
  const risk = RISK[ci.risk_level] || RISK.low;
  const statusLabels = {
    clear: "Road clear",
    slowed: "Slowed by snow",
    closed_to_vehicles: "Closed to vehicles",
    off_road: "Off-road",
  };
  return (
    <Card>
      <CardTitle
        icon={ShieldAlert}
        right={
          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${risk.chip}`}>
            {risk.label}
          </span>
        }
      >
        Citizen impact &amp; safety advisory
      </CardTitle>
      <div className="rounded-lg border border-slate-700/70 bg-slate-800/50 p-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-bold text-white">{statusLabels[ci.road_status] || ci.road_status}</span>
          <span className="font-mono text-[10px] text-slate-400">
            {result.request.lat.toFixed(5)}, {result.request.lng.toFixed(5)}
          </span>
        </div>
        <p className="mt-1 text-[11px] leading-snug text-slate-300">{ci.road_status_text}</p>
        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 font-mono text-[10px] text-slate-400">
          <span>Elevation {Math.round(ci.elevation_m)} m</span>
          <span>Terrain slope ≈ {ci.slope_deg}°</span>
          <span>Route {result.route_summary.distance_km} km</span>
        </div>
      </div>

      {ci.blockage_warnings.length > 0 && (
        <div className="mt-2.5">
          <h3 className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-orange-300/90">
            Blockage &amp; access warnings
          </h3>
          <ul className="space-y-1.5">
            {ci.blockage_warnings.map((w, i) => (
              <li key={i} className="flex gap-1.5 text-[11px] leading-snug text-slate-200">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-orange-300" aria-hidden="true" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-2.5">
        <h3 className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-rose-300/90">
          Actionable safety advice
        </h3>
        <ul className="space-y-1.5">
          {ci.safety_advice.map((a, i) => (
            <li key={i} className="flex gap-1.5 text-[11px] leading-snug text-slate-200">
              <PhoneCall className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-300" aria-hidden="true" />
              <span>{a}</span>
            </li>
          ))}
        </ul>
      </div>

      {cond && (
        <details className="group mt-2.5 rounded-md bg-slate-800/50 px-2.5 py-1.5 text-[11px]">
          <summary className="flex cursor-pointer list-none items-center justify-between text-slate-300">
            <span className="flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" /> Road conditions &amp; assumptions
            </span>
            <ChevronDown className="h-3.5 w-3.5 transition group-open:rotate-180" aria-hidden="true" />
          </summary>
          <div className="mt-1.5 space-y-1.5 text-[10px] leading-snug text-slate-400">
            <p>
              <span className="text-slate-300">Closed classes: </span>
              {cond.closed_classes.length ? cond.closed_classes.join(", ") : "none"}
            </p>
            <p>
              <span className="text-slate-300">Speed factors: </span>
              {Object.entries(cond.speed_factors)
                .map(([k, v]) => `${k} ${Number(v).toFixed(2)}×`)
                .join(" · ")}
            </p>
            <p>
              <span className="text-slate-300">Chains rule: </span>
              {cond.chains.rule}
            </p>
            {cond.assumptions.map((a, i) => (
              <p key={i}>• {a}</p>
            ))}
          </div>
        </details>
      )}
    </Card>
  );
}

const VALLEY_TARGETS = [
  ["loading_snow_cm", "Fresh snow · heaviest 24 h", "cm"],
  ["valley_snow_cm", "Snow at valley floor (2,650 m)", "cm"],
  ["median_effective_min", "Median journey to care", "min"],
  ["n_losing_access", "Settlements losing vehicle access", "of 52"],
  ["n_over_2h", "Settlements over 2 h from care", "of 52"],
  ["valley_rain_mm", "Rain at valley floor", "mm"],
];

function ValleyCard({ result, open }) {
  const vc = result?.valley_context;
  if (!vc) return null;
  const p = vc.prediction;
  const m = vc.model;
  return (
    <Card>
      <details open className="group">
        <summary className="flex cursor-pointer list-none items-center justify-between">
          <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
            <Mountain className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" /> Valley-wide outlook · Storm Lab surrogate
          </span>
          <ChevronDown className="h-3.5 w-3.5 text-slate-400 transition group-open:rotate-180" aria-hidden="true" />
        </summary>
        <div className="mt-2.5 grid grid-cols-2 gap-2">
          {VALLEY_TARGETS.map(([key, label, unit]) => (
            <div key={key} className="rounded-md border border-slate-700/60 bg-slate-800/40 px-2 py-1.5">
              <div className="text-[9.5px] uppercase leading-tight tracking-wider text-slate-400">{label}</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
                {p[key] != null ? Number(p[key]).toFixed(p[key] >= 100 ? 0 : 1) : "—"}{" "}
                <span className="text-[10px] font-normal text-slate-400">{unit}</span>
              </div>
            </div>
          ))}
        </div>
        <p className="mt-2 text-[10px] leading-snug text-slate-400">
          {m.family} surrogate fitted to {m.n_samples} full GEOFF runs for the cached 7-day forecast · mean held-out
          R² {m.mean_heldout_r2}. {vc.note}
        </p>
      </details>
    </Card>
  );
}

function Toggle({ checked, onChange, icon: Icon, title, desc }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-700/80 bg-slate-800/40 px-3 py-2.5 transition hover:border-slate-600">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="peer sr-only"
      />
      <span
        className={`relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition peer-focus-visible:ring-2 peer-focus-visible:ring-sky-400 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-slate-900 ${
          checked ? "bg-sky-500" : "bg-slate-600"
        }`}
        aria-hidden="true"
      >
        <span
          className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${
            checked ? "left-[18px]" : "left-0.5"
          }`}
        />
      </span>
      <span className="min-w-0">
        <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-100">
          <Icon className="h-3.5 w-3.5 shrink-0 text-sky-400" aria-hidden="true" /> {title}
        </span>
        <span className="mt-0.5 block text-[10px] leading-snug text-slate-400">{desc}</span>
      </span>
    </label>
  );
}

function LegendRow({ color, label }) {
  return (
    <div className="flex items-center gap-2">
      <span
        className="inline-block h-2.5 w-2.5 shrink-0 rounded-full border border-slate-950"
        style={{ background: color }}
      />
      {label}
    </div>
  );
}

function formatStormValue(v, spec, key) {
  const n = Number(v);
  if (key === "precip_multiplier" || key === "duration_multiplier") return `×${n.toFixed(2)}`;
  if (key === "temperature_offset_c") return `${n > 0 ? "+" : ""}${n.toFixed(1)} °C`;
  if (key === "humidity_offset_pct") return `${n > 0 ? "+" : ""}${n.toFixed(0)} pp`;
  return `${n} ${spec.unit || ""}`.trim();
}

export default function App() {
  const [meta, setMeta] = useState(null);
  const [metaError, setMetaError] = useState(null);
  const [metaSeq, setMetaSeq] = useState(0);
  const [hubs, setHubs] = useState([]);
  const [tileMode, setTileMode] = useState("dark");
  const [showHubs, setShowHubs] = useState(true);

  const [point, setPoint] = useState({
    lat: PRESETS[0].lat,
    lng: PRESETS[0].lng,
    label: PRESETS[0].name,
    presetId: PRESETS[0].id,
  });
  const [snowfall, setSnowfall] = useState(25);
  const [hasChains, setHasChains] = useState(false);
  const [isSnowing, setIsSnowing] = useState(true);
  const [storm, setStorm] = useState({});
  const [stormOpen, setStormOpen] = useState(false);
  const [flySeq, setFlySeq] = useState(0);

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [retrySeq, setRetrySeq] = useState(0);
  // Point selections run immediately; slider and toggle changes are debounced 300 ms.
  const immediateRef = useRef(true);

  const stormSpecs = meta?.storm_lab?.param_specs || {};

  // ---- load hubs, study area and model metadata; retry while the backend wakes
  const metaAttemptsRef = useRef(0);
  useEffect(() => {
    let cancelled = false;
    let retryTimer = null;
    (async () => {
      try {
        const res = await fetch(`${API_URL}/meta`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;
        metaAttemptsRef.current = 0;
        setMeta(data);
        setHubs(Array.isArray(data.hubs) ? data.hubs : []);
        const specs = data.storm_lab?.param_specs || {};
        const defaults = {};
        for (const k of STORM_ORDER) if (specs[k]) defaults[k] = Number(specs[k].default);
        setStorm(defaults);
        setMetaError(null);
      } catch (e) {
        if (cancelled) return;
        // A sleeping Hugging Face Space or a still-loading engine refuses the
        // first requests; keep trying for about a minute before giving up.
        if (metaAttemptsRef.current < 20) {
          metaAttemptsRef.current += 1;
          setMetaError(
            `Waiting for the backend at ${API_URL} to respond (${e.message || "network error"}). Retrying automatically…`
          );
          retryTimer = window.setTimeout(() => setMetaSeq((s) => s + 1), 3000);
        } else {
          setMetaError(
            `Could not load metadata and hub list from ${API_URL} (${e.message || "network error"}). Check that the backend is running and VITE_API_URL is correct.`
          );
        }
      }
    })();
    return () => {
      cancelled = true;
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, [metaSeq]);

  // ---- run the simulation, debounced 300 ms after the last control change --
  const netFailuresRef = useRef(0);
  const reqSeqRef = useRef(0);
  useEffect(() => {
    const delay = immediateRef.current ? 0 : 300;
    immediateRef.current = false;
    const controller = new AbortController();
    let retryTimer = null;
    const mySeq = ++reqSeqRef.current;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      setError(null);
      const body = {
        lat: point.lat,
        lng: point.lng,
        snowfall_cm: Number(snowfall),
        has_chains: hasChains,
        is_snowing: isSnowing,
      };
      const sp = {};
      for (const [k, v] of Object.entries(storm)) {
        if (typeof v === "number" && Number.isFinite(v)) sp[k] = v;
      }
      if (Object.keys(sp).length > 0) body.storm_params = sp;
      try {
        const res = await fetch(`${API_URL}/simulate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal: controller.signal,
        });
        let data = null;
        try {
          data = await res.json();
        } catch {
          /* non-JSON error body */
        }
        if (!res.ok) throw new Error(extractError(data, res.status));
        // Ignore a response that belongs to a superseded request.
        if (mySeq !== reqSeqRef.current) return;
        netFailuresRef.current = 0;
        setResult(data);
        setLastUpdated(new Date());
        setLoading(false);
      } catch (e) {
        if (e.name === "AbortError") return;
        if (mySeq !== reqSeqRef.current) return;
        // fetch() throws TypeError when the server cannot be reached at all
        // (still starting, or a sleeping Space waking up). Retry automatically
        // for about a minute before showing a manual Retry button.
        if (e instanceof TypeError && netFailuresRef.current < 20) {
          netFailuresRef.current += 1;
          setError(
            `Backend not reachable at ${API_URL} (${e.message || "network error"}). Retrying automatically…`
          );
          setLoading(true);
          retryTimer = window.setTimeout(() => {
            immediateRef.current = true;
            setRetrySeq((s) => s + 1);
          }, 2500);
          return;
        }
        setError(e.message || "Request failed. Is the backend running?");
        setLoading(false);
      }
    }, delay);
    return () => {
      window.clearTimeout(timer);
      if (retryTimer) window.clearTimeout(retryTimer);
      controller.abort();
    };
  }, [point, snowfall, hasChains, isSnowing, storm, retrySeq]);

  const pickPoint = useCallback((lat, lng) => {
    immediateRef.current = true;
    setPoint({
      lat: Number(lat.toFixed(6)),
      lng: Number(lng.toFixed(6)),
      label: "Custom point",
      presetId: null,
    });
  }, []);

  const selectPreset = (p) => {
    immediateRef.current = true;
    setPoint({ lat: p.lat, lng: p.lng, label: p.name, presetId: p.id });
    setFlySeq((s) => s + 1);
  };

  const retry = () => {
    netFailuresRef.current = 0;
    immediateRef.current = true;
    setRetrySeq((s) => s + 1);
  };

  const retryMeta = () => {
    metaAttemptsRef.current = 0;
    setMetaSeq((s) => s + 1);
  };

  const resetStorm = () => {
    const defaults = {};
    for (const k of STORM_ORDER) if (stormSpecs[k]) defaults[k] = Number(stormSpecs[k].default);
    setStorm(defaults);
  };

  const riskDot = result?.citizen_impact ? RISK[result.citizen_impact.risk_level]?.dot || "danger" : "";
  const pin = useMemo(() => pinIcon(riskDot), [riskDot]);
  const shownResult = error ? null : result;
  const hubCount = hubs.length;

  const tiles = TILES[tileMode];
  const assignedHub = shownResult?.nearest_hub || null;

  return (
    <div className="relative h-full w-full overflow-hidden bg-command-950 font-sans text-slate-100">
      {/* ============================== MAP ============================== */}
      <div className="absolute inset-0 z-0">
        <MapContainer
          center={MAP_CENTRE}
          zoom={13}
          minZoom={10}
          maxZoom={18}
          maxBounds={MAX_BOUNDS}
          maxBoundsViscosity={0.85}
          zoomControl={false}
          className="h-full w-full"
        >
          {tiles.map((t, i) => (
            <TileLayer key={`${tileMode}-${i}`} {...t} />
          ))}
          <ClickCatcher onPick={pickPoint} />
          <MapFly target={point} seq={flySeq} />
          {showHubs && <HubLayer hubs={hubs} assigned={assignedHub} onSimulate={pickPoint} />}
          <RouteLayer result={shownResult} />
          <Marker position={[point.lat, point.lng]} icon={pin} zIndexOffset={800}>
            <Tooltip direction="top" offset={[0, -10]} opacity={1} permanent>
              <span className="font-mono text-[10px]">
                {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
              </span>
            </Tooltip>
          </Marker>
        </MapContainer>
      </div>

      {/* ============================== HEADER ============================== */}
      <header className="pointer-events-none absolute inset-x-0 top-0 z-[1000] flex items-start justify-between gap-3 p-3 sm:p-4">
        <div className="pointer-events-auto flex items-center gap-3 rounded-xl border border-slate-700/70 bg-command-900/90 px-3.5 py-2.5 shadow-xl shadow-black/50 backdrop-blur-md">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-gradient-to-br from-sky-500 to-indigo-600 shadow-lg shadow-sky-900/50">
            <Snowflake className="h-5 w-5 text-white" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-sm font-bold leading-tight tracking-tight text-white sm:text-[15px]">
              Gulmarg Winter Emergency Response
            </h1>
            <p className="text-[10px] font-medium uppercase tracking-[0.16em] text-sky-300/90">
              Snowfall Impact Simulator · Baramulla, J&amp;K
            </p>
          </div>
        </div>
        <div className="pointer-events-auto flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTileMode((m) => (m === "dark" ? "terrain" : "dark"))}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700/70 bg-command-900/90 px-3 py-2 text-[11px] font-semibold text-slate-200 shadow-lg backdrop-blur-md transition hover:border-sky-500/60 hover:text-white"
            title="Switch base map"
          >
            <Layers className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
            {tileMode === "dark" ? "Dark map" : "Terrain map"}
          </button>
        </div>
      </header>

      {/* ============================== LEFT · CONTROLS ============================== */}
      <aside className="thin-scroll pointer-events-none absolute left-3 top-[76px] bottom-3 z-[1000] flex w-[300px] max-w-[calc(100vw-24px)] flex-col gap-2.5 overflow-y-auto pb-1 pr-1 sm:left-4 sm:top-[82px]">
        <Card>
          <CardTitle
            icon={MapPin}
            right={
              <span className="rounded-full bg-sky-500/15 px-2 py-0.5 font-mono text-[10px] text-sky-300">
                {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
              </span>
            }
          >
            Incident location
          </CardTitle>

          <div className="mb-2 text-[11px] leading-snug text-slate-300">
            <span className="font-semibold text-white">{point.label}</span>
            <span className="text-slate-500"> · click anywhere on the map to move the pin</span>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            {PRESETS.map((p) => {
              const active = point.presetId === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => selectPreset(p)}
                  className={`rounded-lg border px-2 py-1.5 text-left transition ${
                    active
                      ? "border-sky-400/70 bg-sky-500/20 text-white shadow-inner shadow-sky-900/40"
                      : "border-slate-700/80 bg-slate-800/40 text-slate-300 hover:border-slate-500 hover:bg-slate-800"
                  }`}
                >
                  <span className="block text-[11px] font-semibold leading-tight">{p.name}</span>
                  <span className="mt-0.5 block text-[9.5px] leading-tight text-slate-400">{p.note}</span>
                </button>
              );
            })}
          </div>
        </Card>

        <Card>
          <CardTitle
            icon={Snowflake}
            right={
              <span className="rounded-md border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 font-mono text-xs font-bold text-sky-200">
                {snowfall} cm
              </span>
            }
          >
            Snowfall / lying snow depth
          </CardTitle>
          <input
            type="range"
            min={0}
            max={100}
            step={1}
            value={snowfall}
            onChange={(e) => setSnowfall(Number(e.target.value))}
            className="cmd-slider w-full"
            aria-label="Snowfall in centimetres (0 to 100)"
            aria-valuetext={`${snowfall} centimetres`}
          />
          <div className="mt-1 flex justify-between font-mono text-[9.5px] text-slate-500">
            <span>0</span>
            <span>10</span>
            <span>25</span>
            <span>50</span>
            <span>100</span>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {[0, 10, 25, 50, 100].map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setSnowfall(v)}
                className={`rounded-md border px-2 py-0.5 font-mono text-[10px] transition ${
                  snowfall === v
                    ? "border-sky-400/70 bg-sky-500/20 text-sky-100"
                    : "border-slate-700/80 bg-slate-800/40 text-slate-400 hover:text-slate-200"
                }`}
              >
                {v} cm
              </button>
            ))}
          </div>
          <div className="mt-3 space-y-1.5">
            <Toggle
              checked={hasChains}
              onChange={setHasChains}
              icon={Car}
              title="4×4 with snow chains"
              desc="Hypothetical lever: reopens low-class roads the snow rule would close (up to 1.5× their threshold) at an assumed 0.45× speed. Ploughed higher-class roads unchanged."
            />
            <Toggle
              checked={isSnowing}
              onChange={setIsSnowing}
              icon={Snowflake}
              title="Snow is falling now"
              desc="Only affects depths under 1 cm (lying snow vs active snowfall)."
            />
            <Toggle
              checked={showHubs}
              onChange={setShowHubs}
              icon={Siren}
              title={`Show mapped emergency hubs (${hubCount})`}
              desc="Health facilities and police posts recorded in OpenStreetMap. Unverified."
            />
          </div>
        </Card>

        <Card>
          <details
            open={stormOpen}
            onToggle={(e) => setStormOpen(e.currentTarget.open)}
            className="group"
          >
            <summary className="flex cursor-pointer list-none items-center justify-between">
              <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
                <Mountain className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" /> Storm Lab scenario inputs
              </span>
              <ChevronDown
                className="h-4 w-4 text-slate-400 transition group-open:rotate-180"
                aria-hidden="true"
              />
            </summary>
            <p className="mt-2 text-[10px] leading-snug text-slate-400">
              Perturb the cached 7-day forecast for the valley-wide outlook. They do not change the
              per-route calculation above, which uses the lying-snow slider.
            </p>
            {Object.keys(stormSpecs).length === 0 ? (
              <p className="mt-2 text-[10px] text-amber-300/90">
                Storm Lab specs unavailable (backend metadata not loaded).
              </p>
            ) : (
              <div className="mt-2 space-y-2.5">
                {STORM_ORDER.map((key) => {
                  const spec = stormSpecs[key];
                  if (!spec) return null;
                  const value = typeof storm[key] === "number" ? storm[key] : Number(spec.default);
                  const isDefault = Math.abs(value - Number(spec.default)) < 1e-9;
                  return (
                    <label key={key} className="block">
                      <span className="flex items-center justify-between text-[11px] text-slate-300">
                        <span>{spec.slider_label || spec.label}</span>
                        <span
                          className={`font-mono text-[10px] ${isDefault ? "text-slate-500" : "text-sky-300"}`}
                        >
                          {formatStormValue(value, spec, key)}
                        </span>
                      </span>
                      <input
                        type="range"
                        min={spec.min}
                        max={spec.max}
                        step={spec.step}
                        value={value}
                        onChange={(e) =>
                          setStorm((s) => ({ ...s, [key]: Number(e.target.value) }))
                        }
                        className="cmd-slider mt-1 w-full"
                        aria-label={spec.slider_label || spec.label}
                      />
                    </label>
                  );
                })}
                <button
                  type="button"
                  onClick={resetStorm}
                  className="flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-800/50 px-2 py-1 text-[10px] text-slate-300 transition hover:border-slate-500 hover:text-white"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden="true" /> Reset to forecast (×1, 0 offsets)
                </button>
              </div>
            )}
          </details>
        </Card>

        <Card className="!p-3">
          <CardTitle icon={Route}>Map legend</CardTitle>
          <div className="grid grid-cols-2 gap-x-2 gap-y-1 text-[10px] text-slate-300">
            <LegendRow color="#fb7185" label="Hospital (OSM)" />
            <LegendRow color="#fbbf24" label="Clinic / PHC / CHC" />
            <LegendRow color="#38bdf8" label="Police post (OSM)" />
            <span />
            <div className="col-span-2 mt-1 flex items-center gap-2">
              <span className="inline-block h-1 w-5 rounded bg-sky-400" />
              Vehicle route (animated)
            </div>
            <div className="col-span-2 flex items-center gap-2">
              <span className="inline-block h-1 w-5 rounded bg-amber-400" />
              On-foot / off-road approach
            </div>
          </div>
        </Card>
      </aside>

      {/* ============================== RIGHT · TELEMETRY ============================== */}
      <aside className="thin-scroll pointer-events-none absolute bottom-3 left-3 right-3 z-[1000] flex max-h-[46%] flex-col gap-2.5 overflow-y-auto pr-1 sm:left-auto sm:right-4 sm:top-[84px] sm:bottom-4 sm:max-h-none sm:w-[372px] sm:pb-1">
        {metaError && (
          <Card className="!border-rose-500/40 !bg-rose-950/80">
            <div className="flex items-start gap-2 text-xs text-rose-100">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" aria-hidden="true" />
              <div>
                <p className="font-semibold">Backend metadata unavailable</p>
                <p className="mt-0.5 text-[11px] text-rose-200/90">{metaError}</p>
                <button
                  type="button"
                  onClick={retryMeta}
                  className="mt-1.5 flex items-center gap-1 rounded-md border border-rose-400/50 px-2 py-1 text-[11px] font-semibold text-rose-50 hover:bg-rose-500/20"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden="true" /> Retry metadata
                </button>
              </div>
            </div>
          </Card>
        )}

        {error && (
          <Card className="!border-rose-500/40 !bg-rose-950/80">
            <div className="flex items-start gap-2 text-xs text-rose-100">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" aria-hidden="true" />
              <div>
                <p className="font-semibold">Simulation failed</p>
                <p className="mt-0.5 text-[11px] leading-snug text-rose-200/90">{error}</p>
                <button
                  type="button"
                  onClick={retry}
                  className="mt-1.5 flex items-center gap-1 rounded-md border border-rose-400/50 px-2 py-1 text-[11px] font-semibold text-rose-50 hover:bg-rose-500/20"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden="true" /> Retry
                </button>
              </div>
            </div>
          </Card>
        )}

        {!result && loading && !error && (
          <Card>
            <div className="flex items-center gap-2 text-xs text-slate-300">
              <Loader2 className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
              Connecting to the simulation backend at <span className="font-mono">{API_URL}</span>…
            </div>
          </Card>
        )}
        {loading && error && (
          <div className="pointer-events-none flex justify-center">
            <span className="flex items-center gap-1.5 rounded-full border border-sky-500/40 bg-command-900/95 px-3 py-1 text-[11px] font-medium text-sky-200 shadow-lg">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" /> Waiting for backend… retrying
            </span>
          </div>
        )}

        {shownResult && (
          <>
            <EtaCard result={shownResult} loading={loading} />
            <MultiplierCard result={shownResult} />
            <DispatchCard result={shownResult} />
            <ImpactCard result={shownResult} />
            <ValleyCard result={shownResult} open={stormOpen} />
            <div className="pointer-events-auto flex items-center justify-between px-1 text-[10px] text-slate-500">
              <span className="flex items-center gap-1.5">
                {loading ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin text-sky-400" aria-hidden="true" /> Updating…
                  </>
                ) : (
                  <>
                    <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-400" /> Updated{" "}
                    {lastUpdated ? lastUpdated.toLocaleTimeString() : ""}
                  </>
                )}
              </span>
              <span className="font-mono">API {API_URL.replace(/^https?:\/\//, "")}</span>
            </div>
            <div className="pointer-events-auto rounded-lg border border-slate-800 bg-command-950/80 px-3 py-2 text-[10px] leading-snug text-slate-500">
              <span className="font-semibold text-slate-400">Simulation only. </span>
              {shownResult.disclaimer}
            </div>
          </>
        )}
      </aside>

      {loading && shownResult && (
        <div className="pointer-events-none fixed left-1/2 top-[76px] z-[1100] -translate-x-1/2 rounded-full border border-sky-500/40 bg-command-900/95 px-3 py-1 text-[11px] font-medium text-sky-200 shadow-lg backdrop-blur sm:top-[24px]">
          <span className="flex items-center gap-1.5">
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" /> Recomputing scenario…
          </span>
        </div>
      )}
    </div>
  );
}

